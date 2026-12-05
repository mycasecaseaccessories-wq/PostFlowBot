"""Admin-facing CRUD for manually authored CMS content."""
from __future__ import annotations

from datetime import UTC, datetime
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database import Admin, Content, ContentMedia, ContentTag
from app.database.automation_models import AuditEvent, PublishJob, PublishJobStatus
from app.database.cms_models import ContentOrigin, ContentStatus, ContentType


class ContentService:
    """Create and manage manual drafts without changing imported source records."""

    VALID_STATUSES = {item.value for item in ContentStatus}

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def _active_admin(self, session: AsyncSession, telegram_user_id: int) -> Admin:
        admin = await session.scalar(
            select(Admin).where(Admin.telegram_user_id == telegram_user_id)
        )
        if admin is None:
            admin = Admin(telegram_user_id=telegram_user_id, is_active=True)
            session.add(admin)
            await session.flush()
        if not admin.is_active:
            raise PermissionError("This admin account is inactive in the database.")
        return admin

    async def create_draft(
        self, *, title: str, body_text: str, telegram_user_id: int
    ) -> str:
        title = title.strip()
        body_text = body_text.strip()
        if not title and not body_text:
            raise ValueError("A title or body is required.")
        if len(title) > 255:
            raise ValueError("Title must be 255 characters or fewer.")
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            content = Content(
                title=title or body_text[:255],
                body_text=body_text or None,
                caption=body_text or None,
                content_type=ContentType.TEXT.value,
                origin=ContentOrigin.MANUAL.value,
                status=ContentStatus.DRAFT.value,
                created_by=admin.id,
            )
            session.add(content)
            await session.flush()
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.create",
                entity_type="content",
                entity_id=content.id,
                details_json=json.dumps({"origin": ContentOrigin.MANUAL.value}),
            ))
            await session.commit()
            return content.id

    async def list_contents(
        self, *, status: str | None = None, limit: int = 10
    ) -> list[Content]:
        if status is not None and status not in self.VALID_STATUSES:
            raise ValueError("Invalid content status.")
        limit = min(max(int(limit), 1), 30)
        async with self.session_factory() as session:
            statement = (
                select(Content)
                .where(Content.deleted_at.is_(None))
                .order_by(Content.updated_at.desc())
                .limit(limit)
            )
            if status is not None:
                statement = statement.where(Content.status == status)
                if status == ContentStatus.ARCHIVED.value:
                    statement = statement.where(Content.is_archived.is_(True))
                else:
                    statement = statement.where(Content.is_active.is_(True))
            else:
                statement = statement.where(Content.is_active.is_(True))
            return list((await session.scalars(statement)).all())

    async def get_content(self, content_id: str) -> Content | None:
        async with self.session_factory() as session:
            content = await session.get(Content, content_id)
            if content is None or content.deleted_at is not None:
                return None
            return content

    async def update_draft(
        self, content_id: str, *, field: str, value: str,
        telegram_user_id: int,
    ) -> Content:
        if field not in {"title", "body"}:
            raise ValueError("Editable fields are title and body.")
        value = value.strip()
        if not value:
            raise ValueError("The new value cannot be empty.")
        if field == "title" and len(value) > 255:
            raise ValueError("Title must be 255 characters or fewer.")
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            content = await session.get(Content, content_id)
            if content is None or content.deleted_at is not None:
                raise LookupError("Content was not found.")
            if (
                content.origin != ContentOrigin.MANUAL.value
                or content.status != ContentStatus.DRAFT.value
            ):
                raise ValueError("Only manually authored drafts can be edited.")
            if field == "title":
                content.title = value
            else:
                content.body_text = value
                content.caption = value
            content.updated_at = datetime.now(UTC)
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.update",
                entity_type="content",
                entity_id=content.id,
                details_json=json.dumps({"field": field}),
            ))
            await session.commit()
            return content

    async def duplicate_content(
        self, content_id: str, *, telegram_user_id: int
    ) -> str:
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            source = await session.get(Content, content_id)
            if source is None or source.deleted_at is not None:
                raise LookupError("Content was not found.")
            duplicate = Content(
                title=source.title,
                description=source.description,
                body_text=source.body_text,
                caption=source.caption,
                content_type=source.content_type,
                origin=ContentOrigin.MANUAL.value,
                status=ContentStatus.DRAFT.value,
                category_id=source.category_id,
                collection_id=source.collection_id,
                formatting_entities=source.formatting_entities,
                priority=source.priority,
                created_by=admin.id,
            )
            session.add(duplicate)
            await session.flush()
            media_links = list((await session.scalars(
                select(ContentMedia).where(ContentMedia.content_id == source.id)
            )).all())
            tag_links = list((await session.scalars(
                select(ContentTag).where(ContentTag.content_id == source.id)
            )).all())
            for link in media_links:
                session.add(ContentMedia(
                    content_id=duplicate.id,
                    media_id=link.media_id,
                    display_order=link.display_order,
                    album_group_key=link.album_group_key,
                ))
            for link in tag_links:
                session.add(ContentTag(content_id=duplicate.id, tag_id=link.tag_id))
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.duplicate",
                entity_type="content",
                entity_id=duplicate.id,
                details_json=json.dumps({"source_content_id": source.id}),
            ))
            await session.commit()
            return duplicate.id

    async def archive_content(
        self, content_id: str, *, telegram_user_id: int
    ) -> None:
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            content = await session.get(Content, content_id)
            if content is None or content.deleted_at is not None:
                raise LookupError("Content was not found.")
            now = datetime.now(UTC)
            content.is_archived = True
            content.is_active = False
            content.archived_at = now
            content.status = ContentStatus.ARCHIVED.value
            content.updated_at = now
            jobs = list((await session.scalars(select(PublishJob).where(
                PublishJob.content_id == content_id,
                PublishJob.status == PublishJobStatus.QUEUED.value,
            ))).all())
            for job in jobs:
                job.status = PublishJobStatus.CANCELLED.value
                job.last_error = "Content was archived before publication."
                job.updated_at = now
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.archive",
                entity_type="content",
                entity_id=content.id,
            ))
            await session.commit()

    async def delete_content(
        self, content_id: str, *, telegram_user_id: int
    ) -> None:
        """Soft-delete content; never physically remove its delivery history or media."""
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            content = await session.get(Content, content_id)
            if content is None or content.deleted_at is not None:
                raise LookupError("Content was not found.")
            now = datetime.now(UTC)
            content.is_active = False
            content.is_archived = True
            content.archived_at = content.archived_at or now
            content.deleted_at = now
            content.status = ContentStatus.DELETED.value
            content.updated_at = now
            jobs = list((await session.scalars(select(PublishJob).where(
                PublishJob.content_id == content_id,
                PublishJob.status == PublishJobStatus.QUEUED.value,
            ))).all())
            for job in jobs:
                job.status = PublishJobStatus.CANCELLED.value
                job.last_error = "Content was deleted before publication."
                job.updated_at = now
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.delete",
                entity_type="content",
                entity_id=content.id,
            ))
            await session.commit()
