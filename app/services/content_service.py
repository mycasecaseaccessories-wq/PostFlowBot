"""Admin-facing CRUD for manually authored CMS content."""
from __future__ import annotations

from datetime import UTC, datetime
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from app.database import Admin, Content, ContentMedia, ContentTag
from app.database.automation_models import (
    ApprovalStatus, AuditEvent, ContentApproval, PublishJob, PublishJobStatus,
    Schedule, ScheduleStatus,
)
from app.database.cms_models import ContentOrigin, ContentStatus, ContentType
from app.database.models import TargetChannel


class ContentService:
    """Create and manage manual drafts without changing imported source records."""

    VALID_STATUSES = {item.value for item in ContentStatus}

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession],
        default_timezone: str = "UTC",
    ) -> None:
        self.session_factory = session_factory
        self.default_timezone = default_timezone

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

    async def approve_content(
        self, content_id: str, *, telegram_user_id: int
    ) -> None:
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            content = await session.get(Content, content_id)
            if content is None or content.deleted_at is not None or content.is_archived:
                raise LookupError("Active content was not found.")
            if content.status not in {
                ContentStatus.DRAFT.value, ContentStatus.IN_REVIEW.value,
            }:
                raise ValueError("Only drafts or in-review content can be approved.")
            now = datetime.now(UTC)
            approval = ContentApproval(
                content_id=content.id,
                requested_by=admin.id,
                reviewed_by=admin.id,
                status=ApprovalStatus.APPROVED.value,
                review_note="Approved by an authorized Telegram admin.",
                reviewed_at=now,
            )
            session.add(approval)
            content.status = ContentStatus.READY.value
            content.updated_at = now
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.approve",
                entity_type="content",
                entity_id=content.id,
            ))
            await session.commit()

    async def schedule_content(
        self, content_id: str, *, target_channel_ids: list[int],
        scheduled_at: datetime, telegram_user_id: int,
        timezone_name: str | None = None,
    ) -> list[str]:
        if not target_channel_ids:
            raise ValueError("Select at least one target channel.")
        if len(set(target_channel_ids)) != len(target_channel_ids):
            raise ValueError("Target channel IDs must be unique.")
        if len(target_channel_ids) > 20:
            raise ValueError("A single schedule can target at most 20 channels.")
        if scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None:
            raise ValueError("Schedule time must include a timezone offset.")
        run_at = scheduled_at.astimezone(UTC)
        now = datetime.now(UTC)
        if run_at <= now:
            raise ValueError("Schedule time must be in the future.")
        display_timezone = timezone_name or self.default_timezone
        try:
            ZoneInfo(display_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown IANA timezone.") from exc

        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            content = await session.get(Content, content_id)
            if content is None or content.deleted_at is not None or content.is_archived:
                raise LookupError("Active content was not found.")
            if content.status != ContentStatus.READY.value:
                raise ValueError("Approve the content before scheduling it.")
            targets = list((await session.scalars(
                select(TargetChannel).where(TargetChannel.id.in_(target_channel_ids))
            )).all())
            target_by_id = {target.id: target for target in targets}
            if len(target_by_id) != len(target_channel_ids):
                raise LookupError("One or more target channels were not found.")
            for target_id in target_channel_ids:
                target = target_by_id[target_id]
                if not target.is_active or target.posting_permission_status != "verified":
                    raise PermissionError(
                        f"Target #{target_id} is inactive or its posting permission is unverified."
                    )
                existing_job = await session.scalar(select(PublishJob.id).where(
                    PublishJob.content_id == content.id,
                    PublishJob.target_channel_id == target_id,
                    PublishJob.status.in_([
                        PublishJobStatus.QUEUED.value,
                        PublishJobStatus.PROCESSING.value,
                        PublishJobStatus.UNCERTAIN.value,
                    ]),
                ).limit(1))
                if existing_job is not None:
                    raise ValueError(
                        f"Content already has an active publish job for target #{target_id}."
                    )

            schedule_ids: list[str] = []
            for target_id in target_channel_ids:
                schedule = Schedule(
                    content_id=content.id,
                    target_channel_id=target_id,
                    created_by=admin.id,
                    status=ScheduleStatus.SCHEDULED.value,
                    scheduled_at=run_at,
                    timezone=display_timezone,
                )
                session.add(schedule)
                await session.flush()
                session.add(PublishJob(
                    schedule_id=schedule.id,
                    content_id=content.id,
                    target_channel_id=target_id,
                    idempotency_key=f"schedule:{schedule.id}",
                    status=PublishJobStatus.QUEUED.value,
                    run_at=run_at,
                ))
                schedule_ids.append(schedule.id)
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="content.schedule",
                entity_type="content",
                entity_id=content.id,
                details_json=json.dumps({
                    "schedule_ids": schedule_ids,
                    "target_channel_ids": target_channel_ids,
                    "scheduled_at_utc": run_at.isoformat(),
                    "timezone": display_timezone,
                }),
            ))
            await session.commit()
            return schedule_ids

    async def list_schedules(
        self, *, status: str | None = None, limit: int = 10
    ) -> list[dict]:
        valid_statuses = {item.value for item in ScheduleStatus}
        if status is not None and status not in valid_statuses:
            raise ValueError("Invalid schedule status.")
        limit = min(max(int(limit), 1), 30)
        async with self.session_factory() as session:
            statement = (
                select(Schedule)
                .options(
                    joinedload(Schedule.content),
                    joinedload(Schedule.target_channel),
                )
                .order_by(Schedule.scheduled_at.asc())
                .limit(limit)
            )
            if status is not None:
                statement = statement.where(Schedule.status == status)
            schedules = list((await session.scalars(statement)).unique().all())
            jobs = list((await session.scalars(select(PublishJob).where(
                PublishJob.schedule_id.in_([item.id for item in schedules])
            ))).all()) if schedules else []
            jobs_by_schedule = {job.schedule_id: job for job in jobs}
            result = []
            for item in schedules:
                scheduled_at = item.scheduled_at
                if scheduled_at.tzinfo is None:
                    scheduled_at = scheduled_at.replace(tzinfo=UTC)
                scheduled_local = scheduled_at.astimezone(ZoneInfo(item.timezone))
                result.append({
                    "id": item.id,
                    "status": item.status,
                    "content_title": item.content.title or "Untitled",
                    "target_title": item.target_channel.title or str(item.target_channel.telegram_chat_id),
                    "target_channel_id": item.target_channel_id,
                    "scheduled_at": scheduled_local,
                    "timezone": item.timezone,
                    "job_status": jobs_by_schedule[item.id].status if item.id in jobs_by_schedule else "missing",
                })
            return result

    async def cancel_schedule(
        self, schedule_id: str, *, telegram_user_id: int
    ) -> None:
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            schedule = await session.get(Schedule, schedule_id)
            if schedule is None:
                raise LookupError("Schedule was not found.")
            if schedule.status not in {
                ScheduleStatus.SCHEDULED.value, ScheduleStatus.PAUSED.value,
            }:
                raise ValueError("Only scheduled or paused items can be cancelled.")
            job = await session.scalar(select(PublishJob).where(
                PublishJob.schedule_id == schedule.id
            ))
            allowed_job_status = (
                PublishJobStatus.CANCELLED.value
                if schedule.status == ScheduleStatus.PAUSED.value
                else PublishJobStatus.QUEUED.value
            )
            if job is not None and job.status != allowed_job_status:
                raise ValueError("This schedule no longer has a cancellable queued job.")
            schedule.status = ScheduleStatus.CANCELLED.value
            if job is not None:
                job.status = PublishJobStatus.CANCELLED.value
                job.last_error = "Schedule cancelled by admin."
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="schedule.cancel",
                entity_type="schedule",
                entity_id=schedule.id,
            ))
            await session.commit()

    async def reschedule_schedule(
        self, schedule_id: str, *, scheduled_at: datetime,
        telegram_user_id: int, timezone_name: str | None = None,
    ) -> None:
        if scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None:
            raise ValueError("Schedule time must include a timezone offset.")
        run_at = scheduled_at.astimezone(UTC)
        if run_at <= datetime.now(UTC):
            raise ValueError("Schedule time must be in the future.")
        display_timezone = timezone_name or self.default_timezone
        try:
            ZoneInfo(display_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown IANA timezone.") from exc
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            schedule = await session.get(Schedule, schedule_id)
            if schedule is None or schedule.status != ScheduleStatus.SCHEDULED.value:
                raise LookupError("Active scheduled item was not found.")
            job = await session.scalar(select(PublishJob).where(
                PublishJob.schedule_id == schedule.id
            ))
            if job is None or job.status != PublishJobStatus.QUEUED.value:
                raise ValueError("Only a queued publish job can be rescheduled.")
            schedule.scheduled_at = run_at
            schedule.timezone = display_timezone
            schedule.updated_at = datetime.now(UTC)
            job.run_at = run_at
            job.updated_at = datetime.now(UTC)
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="schedule.reschedule",
                entity_type="schedule",
                entity_id=schedule.id,
                details_json=json.dumps({"scheduled_at_utc": run_at.isoformat()}),
            ))
            await session.commit()

    async def pause_schedule(
        self, schedule_id: str, *, telegram_user_id: int
    ) -> None:
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            schedule = await session.get(Schedule, schedule_id)
            if schedule is None or schedule.status != ScheduleStatus.SCHEDULED.value:
                raise LookupError("Active scheduled item was not found.")
            job = await session.scalar(select(PublishJob).where(
                PublishJob.schedule_id == schedule.id
            ))
            if job is None or job.status != PublishJobStatus.QUEUED.value or job.attempts:
                raise ValueError("Only an unattempted queued job can be paused.")
            schedule.status = ScheduleStatus.PAUSED.value
            job.status = PublishJobStatus.CANCELLED.value
            job.last_error = "Schedule paused by admin."
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="schedule.pause",
                entity_type="schedule",
                entity_id=schedule.id,
            ))
            await session.commit()

    async def resume_schedule(
        self, schedule_id: str, *, telegram_user_id: int
    ) -> None:
        async with self.session_factory() as session:
            admin = await self._active_admin(session, telegram_user_id)
            schedule = await session.get(Schedule, schedule_id)
            if schedule is None or schedule.status != ScheduleStatus.PAUSED.value:
                raise LookupError("Paused schedule was not found.")
            scheduled_time = schedule.scheduled_at
            if scheduled_time.tzinfo is None:
                scheduled_time = scheduled_time.replace(tzinfo=UTC)
            if scheduled_time <= datetime.now(UTC):
                raise ValueError("The paused schedule time has passed; reschedule it instead.")
            job = await session.scalar(select(PublishJob).where(
                PublishJob.schedule_id == schedule.id
            ))
            if job is None or job.status != PublishJobStatus.CANCELLED.value or job.attempts:
                raise ValueError("This schedule cannot be resumed safely.")
            schedule.status = ScheduleStatus.SCHEDULED.value
            job.status = PublishJobStatus.QUEUED.value
            job.run_at = schedule.scheduled_at
            job.last_error = None
            session.add(AuditEvent(
                actor_admin_id=admin.id,
                action="schedule.resume",
                entity_type="schedule",
                entity_id=schedule.id,
            ))
            await session.commit()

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
