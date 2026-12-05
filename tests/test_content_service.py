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
from app.services.message_intake import MessageIntakeService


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
async def test_approval_and_multi_target_schedule_creates_durable_jobs(tmp_path: Path):
    database = Database(make_settings(tmp_path / "cms-schedule.db"))
    await database.initialize()
    service = ContentService(database.session_factory, default_timezone="Asia/Bangkok")
    content_id = await service.create_draft(
        title="Scheduled post",
        body_text="A post for two channels",
        telegram_user_id=42,
    )
    async with database.session() as session:
        first = TargetChannel(
            telegram_chat_id=-1001234567001,
            title="Target One",
            posting_permission_status="verified",
        )
        second = TargetChannel(
            telegram_chat_id=-1001234567002,
            title="Target Two",
            posting_permission_status="verified",
        )
        session.add_all([first, second])
        await session.flush()
        target_ids = [first.id, second.id]
        await session.commit()

    await service.approve_content(content_id, telegram_user_id=42)
    schedule_time = datetime.now(UTC) + timedelta(days=1)
    schedule_ids = await service.schedule_content(
        content_id,
        target_channel_ids=target_ids,
        scheduled_at=schedule_time,
        telegram_user_id=42,
    )
    assert len(schedule_ids) == 2
    schedules = await service.list_schedules(status="scheduled")
    assert {item["id"] for item in schedules} == set(schedule_ids)
    assert {item["target_channel_id"] for item in schedules} == set(target_ids)
    assert {item["job_status"] for item in schedules} == {"queued"}
    assert all(item["scheduled_at"].utcoffset().total_seconds() == 25200 for item in schedules)
    assert all(item["timezone"] == "Asia/Bangkok" for item in schedules)
    with pytest.raises(ValueError, match="active publish job"):
        await service.schedule_content(
            content_id,
            target_channel_ids=[target_ids[0]],
            scheduled_at=schedule_time + timedelta(hours=1),
            telegram_user_id=42,
        )

    async with database.session() as session:
        jobs = list((await session.scalars(select(PublishJob))).all())
        assert len(jobs) == 2
        assert len({job.idempotency_key for job in jobs}) == 2
        assert all(job.run_at is not None for job in jobs)
    await database.close()


@pytest.mark.asyncio
async def test_manual_cms_content_builds_publish_payload_without_repost_route(tmp_path: Path):
    database = Database(make_settings(tmp_path / "cms-manual-payload.db"))
    await database.initialize()
    content_service = ContentService(database.session_factory)
    content_id = await content_service.create_draft(
        title="Manual CMS post",
        body_text="Publish this manual draft",
        telegram_user_id=42,
    )
    await content_service.approve_content(content_id, telegram_user_id=42)
    async with database.session() as session:
        target = TargetChannel(
            telegram_chat_id=-1001234567888,
            title="Manual CMS destination",
            posting_permission_status="verified",
        )
        session.add(target)
        await session.commit()
        target_id = target.id

    intake = MessageIntakeService(database.session_factory)
    payload = await intake.build_publish_payload(
        content_id=content_id,
        target_channel_id=target_id,
    )
    assert payload is not None
    assert payload.text == "Publish this manual draft"
    assert payload.media == ()
    await database.close()


@pytest.mark.asyncio
async def test_schedule_pause_resume_reschedule_and_cancel(tmp_path: Path):
    database = Database(make_settings(tmp_path / "cms-schedule-controls.db"))
    await database.initialize()
    service = ContentService(database.session_factory)
    content_id = await service.create_draft(
        title="Schedule controls",
        body_text="Test schedule lifecycle",
        telegram_user_id=42,
    )
    async with database.session() as session:
        target = TargetChannel(
            telegram_chat_id=-1001234567999,
            title="Schedule controls target",
            posting_permission_status="verified",
        )
        session.add(target)
        await session.flush()
        target_id = target.id
        await session.commit()

    await service.approve_content(content_id, telegram_user_id=42)
    schedule_ids = await service.schedule_content(
        content_id,
        target_channel_ids=[target_id],
        scheduled_at=datetime.now(UTC) + timedelta(days=2),
        telegram_user_id=42,
    )
    schedule_id = schedule_ids[0]
    await service.pause_schedule(schedule_id, telegram_user_id=42)
    assert (await service.list_schedules(status="paused"))[0]["id"] == schedule_id
    await service.resume_schedule(schedule_id, telegram_user_id=42)
    await service.reschedule_schedule(
        schedule_id,
        scheduled_at=datetime.now(UTC) + timedelta(days=3),
        telegram_user_id=42,
    )
    await service.cancel_schedule(schedule_id, telegram_user_id=42)
    assert (await service.list_schedules(status="cancelled"))[0]["id"] == schedule_id
    async with database.session() as session:
        job = await session.scalar(select(PublishJob).where(
            PublishJob.schedule_id == schedule_id
        ))
        assert job.status == PublishJobStatus.CANCELLED.value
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
