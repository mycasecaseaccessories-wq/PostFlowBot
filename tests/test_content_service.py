from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.config.settings import load_settings
from app.database import Content, PublishJob, TargetChannel
from app.database.automation_models import PublishJobStatus
from app.database.database import Database
from app.database.cms_models import ContentOrigin, ContentStatus
from app.services.content_service import ContentService


def make_settings(path: Path):
    return load_settings(
        {
            "BOT_TOKEN": "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk",
            "API_ID": "12345",
            "API_HASH": "0123456789abcdef0123456789abcdef",
            "TELEGRAM_SESSION": "test-session",
            "ADMIN_USER_IDS": "42",
            "DATABASE_URL": f"sqlite+aiosqlite:///{path}",
        },
        dotenv_path=None,
    )


@pytest.mark.asyncio
async def test_manual_draft_create_list_get_and_update(tmp_path: Path):
    database = Database(make_settings(tmp_path / "cms-create.db"))
    await database.initialize()
    service = ContentService(database.session_factory)

    content_id = await service.create_draft(
        title="Draft title",
        body_text="Draft body",
        telegram_user_id=42,
    )
    content = await service.get_content(content_id)
    assert content is not None
    assert content.origin == ContentOrigin.MANUAL.value
    assert content.status == ContentStatus.DRAFT.value
    assert content.created_by is not None
    assert [item.id for item in await service.list_contents(status="draft")] == [content_id]

    updated = await service.update_draft(content_id, field="body", value="Updated body", telegram_user_id=42)
    assert updated.body_text == "Updated body"
    assert updated.caption == "Updated body"
    updated = await service.update_draft(content_id, field="title", value="Updated title", telegram_user_id=42)
    assert updated.title == "Updated title"

    await database.close()


@pytest.mark.asyncio
async def test_duplicate_creates_independent_manual_draft(tmp_path: Path):
    database = Database(make_settings(tmp_path / "cms-duplicate.db"))
    await database.initialize()
    service = ContentService(database.session_factory)
    source_id = await service.create_draft(
        title="Original",
        body_text="Original text",
        telegram_user_id=42,
    )

    duplicate_id = await service.duplicate_content(source_id, telegram_user_id=42)
    assert duplicate_id != source_id
    duplicate = await service.get_content(duplicate_id)
    assert duplicate is not None
    assert duplicate.title == "Original"
    assert duplicate.body_text == "Original text"
    assert duplicate.origin == ContentOrigin.MANUAL.value
    assert duplicate.status == ContentStatus.DRAFT.value

    await database.close()


@pytest.mark.asyncio
async def test_archive_and_delete_cancel_queued_jobs(tmp_path: Path):
    database = Database(make_settings(tmp_path / "cms-archive.db"))
    await database.initialize()
    service = ContentService(database.session_factory)
    content_id = await service.create_draft(
        title="Scheduled draft",
        body_text="Will be archived",
        telegram_user_id=42,
    )
    async with database.session() as session:
        target = TargetChannel(
            telegram_chat_id=-1001234567890,
            title="CMS test target",
            posting_permission_status="verified",
        )
        session.add(target)
        await session.flush()
        session.add(PublishJob(
            content_id=content_id,
            target_channel_id=target.id,
            idempotency_key="cms-archive-job",
            run_at=datetime.now(UTC) + timedelta(hours=1),
            status=PublishJobStatus.QUEUED.value,
        ))
        await session.commit()

    await service.archive_content(content_id, telegram_user_id=42)
    async with database.session() as session:
        content = await session.get(Content, content_id)
        job = await session.scalar(select(PublishJob).where(
            PublishJob.idempotency_key == "cms-archive-job"
        ))
        assert content.status == ContentStatus.ARCHIVED.value
        assert job.status == PublishJobStatus.CANCELLED.value
    archived = await service.list_contents(status="archived")
    assert [item.id for item in archived] == [content_id]
    archived = await service.list_contents(status="archived")
    assert [item.id for item in archived] == [content_id]

    await service.delete_content(content_id, telegram_user_id=42)
    assert await service.get_content(content_id) is None
    assert await service.list_contents() == []
    await database.close()
