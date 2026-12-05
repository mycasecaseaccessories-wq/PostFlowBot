"""Admin commands for source/target channel and route management."""
from __future__ import annotations

from typing import Any
from datetime import datetime
from html import escape

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup

from app.core.status import StatusService
from app.services.content_transform import transform_text

FOUNDATION_NOTICE = "This feature is not available yet."
CMS_PLACEHOLDER_BUTTONS = {
    "🏠 Dashboard", "📝 Content", "📅 Scheduler", "📚 Library",
    "📊 Analytics", "⚙️ Settings",
}


def admin_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏠 Dashboard"), KeyboardButton(text="📝 Content")],
            [KeyboardButton(text="📢 Channels"), KeyboardButton(text="📅 Scheduler")],
            [KeyboardButton(text="📚 Library"), KeyboardButton(text="📊 Analytics")],
            [KeyboardButton(text="⚙️ Settings")],
        ],
        resize_keyboard=True,
    )


def build_router(
    status_service: StatusService,
    source_service: Any | None = None,
    target_service: Any | None = None,
    routing_service: Any | None = None,
    permission_service: Any | None = None,
    media_service: Any | None = None,
    publishing_service: Any | None = None,
    content_service: Any | None = None,
) -> Router:
    router = Router(name="admin")

    @router.message(CommandStart())
    async def start_handler(message: Message) -> None:
        status_service.admin_bot_online = True
        await message.answer(
            "PostFlow Bot\n\n"
            f"{'🟢' if status_service.database_connected else '🔴'} Database: "
            f"{'Connected' if status_service.database_connected else 'Disconnected'}\n"
            f"{'🟢' if status_service.telethon_connected else '🔴'} Telethon: "
            f"{'Connected' if status_service.telethon_connected else 'Disconnected'}\n"
            f"{'🟢' if status_service.listener_running else '🔴'} Listener: "
            f"{'Running' if status_service.listener_running else 'Stopped'}\n\n"
            "Channel commands: /sources /targets /routes\n"
            "/source_add @username\n/target_add @username\n"
            "/route_add SOURCE_ID TARGET_ID\n/target_check TARGET_ID",
            reply_markup=admin_keyboard(),
        )

    @router.message(Command("status"))
    async def status_handler(message: Message) -> None:
        await message.answer(status_service.snapshot().as_message())

    @router.message(Command("sources"))
    async def sources_handler(message: Message) -> None:
        if source_service is None:
            await message.answer("Source channel service is unavailable.")
            return
        rows = await source_service.list_sources(limit=100)
        await message.answer("\n".join(
            f"#{row.id} · {row.title or row.telegram_chat_id} · "
            f"{'ON' if row.is_active else 'OFF'}"
            for row in rows
        ) or "No source channels registered.")

    @router.message(Command("targets"))
    async def targets_handler(message: Message) -> None:
        if target_service is None:
            await message.answer("Target channel service is unavailable.")
            return
        rows = await target_service.list_targets(limit=100)
        await message.answer("\n".join(
            f"#{row.id} · {row.title or row.telegram_chat_id} · "
            f"{row.posting_permission_status} · {'ON' if row.is_active else 'OFF'}"
            for row in rows
        ) or "No target channels registered.")

    @router.message(Command("routes"))
    async def routes_handler(message: Message) -> None:
        if routing_service is None:
            await message.answer("Routing service is unavailable.")
            return
        rows = await routing_service.list_routes(limit=100)
        await message.answer("\n".join(
            f"#{row.id} · source {row.source_channel_id} → target {row.target_channel_id} · "
            f"{'ON' if row.is_active else 'OFF'}"
            for row in rows
        ) or "No routes configured.")

    @router.message(Command("source_add"))
    async def source_add_handler(message: Message) -> None:
        if source_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /source_add @channelusername")
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) != 2:
            await message.answer("Usage: /source_add @channelusername")
            return
        try:
            resolved = await source_service.resolve(parts[1])
            result = await source_service.add_source(resolved, message.from_user.id)
            await message.answer(f"Source saved: #{result.channel.id} · {result.channel.title}")
        except Exception as exc:
            await message.answer(f"Could not add source: {str(exc)[:500]}")

    @router.message(Command("target_add"))
    async def target_add_handler(message: Message) -> None:
        if target_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /target_add @channelusername")
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) != 2:
            await message.answer("Usage: /target_add @channelusername")
            return
        try:
            resolved = await target_service.resolve(parts[1])
            result = await target_service.add_target(resolved, message.from_user.id)
            await message.answer(
                f"Target saved: #{result.channel.id} · {result.channel.title}\n"
                "Run /target_check before creating an active route."
            )
        except Exception as exc:
            await message.answer(f"Could not add target: {str(exc)[:500]}")

    @router.message(Command("route_add"))
    async def route_add_handler(message: Message) -> None:
        if routing_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /route_add SOURCE_ID TARGET_ID")
            return
        parts = message.text.split()
        if len(parts) != 3:
            await message.answer("Usage: /route_add SOURCE_ID TARGET_ID")
            return
        try:
            route = await routing_service.create_route(
                int(parts[1]), int(parts[2]), message.from_user.id
            )
            await message.answer(
                f"Route saved: #{route.id} · {route.source_channel_id} → {route.target_channel_id}"
            )
        except Exception as exc:
            await message.answer(f"Could not create route: {str(exc)[:500]}")

    @router.message(Command("route_filters"))
    async def route_filters_handler(message: Message) -> None:
        if routing_service is None or not message.from_user or not message.text:
            await message.answer(
                "Usage: /route_filters ROUTE_ID usernames=on links=off keywords=spam,scam"
            )
            return
        parts = message.text.split(maxsplit=2)
        if len(parts) < 3:
            await message.answer(
                "Usage: /route_filters ROUTE_ID usernames=on links=off keywords=spam,scam\n"
                "Use keywords=none to clear keyword filters."
            )
            return
        try:
            route_id = int(parts[1])
            updates: dict[str, Any] = {}
            update_keywords = False
            keywords: str | None = None
            for token in parts[2].split():
                if "=" not in token:
                    raise ValueError(f"Invalid filter setting: {token}")
                key, value = token.split("=", 1)
                value = value.strip()
                if key in {"usernames", "links"}:
                    normalized = value.lower()
                    if normalized not in {"on", "off", "true", "false", "1", "0"}:
                        raise ValueError(f"{key} must be on or off.")
                    updates["remove_usernames" if key == "usernames" else "remove_links"] = (
                        normalized in {"on", "true", "1"}
                    )
                elif key == "keywords":
                    update_keywords = True
                    keywords = None if value.lower() in {"none", "off"} else value
                else:
                    raise ValueError(f"Unknown filter: {key}")
            route = await routing_service.update_route_filters(
                route_id, message.from_user.id,
                remove_usernames=updates.get("remove_usernames"),
                remove_links=updates.get("remove_links"),
                remove_keywords=keywords,
                update_keywords=update_keywords,
            )
            await message.answer(
                f"Route #{route.id} filters saved\n"
                f"Remove usernames: {'ON' if route.remove_usernames else 'OFF'}\n"
                f"Remove links: {'ON' if route.remove_links else 'OFF'}\n"
                f"Remove keywords: {route.remove_keywords or 'none'}"
            )
        except Exception as exc:
            await message.answer(f"Could not update route filters: {str(exc)[:500]}")

    @router.message(Command("route_preview"))
    async def route_preview_handler(message: Message) -> None:
        if routing_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /route_preview ROUTE_ID text to preview")
            return
        parts = message.text.split(maxsplit=2)
        if len(parts) != 3:
            await message.answer("Usage: /route_preview ROUTE_ID text to preview")
            return
        try:
            route = await routing_service.get_route(int(parts[1]))
            preview = transform_text(
                parts[2],
                remove_usernames=route.remove_usernames,
                remove_links=route.remove_links,
                remove_keywords=route.remove_keywords,
            )
            await message.answer(f"Preview for route #{route.id}:\n\n{preview[:3500] or '(empty)'}")
        except Exception as exc:
            await message.answer(f"Could not preview route: {str(exc)[:500]}")

    @router.message(Command("content_new"))
    async def content_new_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Content service is unavailable.")
            return
        raw = message.text.partition(" ")[2]
        title, separator, body = raw.partition("|")
        if not separator:
            await message.answer("Usage: /content_new TITLE | BODY")
            return
        try:
            content_id = await content_service.create_draft(
                title=title.strip(),
                body_text=body.strip(),
                telegram_user_id=message.from_user.id,
            )
            await message.answer(
                "Draft created.\n"
                f"ID: <code>{escape(content_id)}</code>\n"
                "Use /content_show ID to review or /content_edit ID title|value to edit."
            )
        except Exception as exc:
            await message.answer(f"Could not create draft: {escape(str(exc)[:400])}")

    @router.message(Command("contents"))
    async def contents_handler(message: Message) -> None:
        if content_service is None or not message.text:
            await message.answer("Content service is unavailable.")
            return
        parts = message.text.split()
        if len(parts) > 2:
            await message.answer("Usage: /contents [draft|in_review|approved|ready|archived]")
            return
        status = parts[1].lower() if len(parts) == 2 else None
        try:
            rows = await content_service.list_contents(status=status, limit=12)
            if not rows:
                await message.answer("No content records found.")
                return
            lines = ["CMS content" + (f" · {escape(status)}" if status else "")]
            for item in rows:
                title = item.title or "Untitled"
                lines.append(
                    f"\n{escape(title[:70])} · {escape(item.status)}"
                    f"\nID: <code>{escape(item.id)}</code>"
                    f"\nUpdated: {item.updated_at:%Y-%m-%d %H:%M} UTC"
                )
            lines.append("\nUse /content_show ID for details.")
            await message.answer("\n".join(lines))
        except Exception as exc:
            await message.answer(f"Could not list content: {escape(str(exc)[:400])}")

    @router.message(Command("content_show"))
    async def content_show_handler(message: Message) -> None:
        if content_service is None or not message.text:
            await message.answer("Usage: /content_show CONTENT_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /content_show CONTENT_ID")
            return
        try:
            item = await content_service.get_content(parts[1])
            if item is None:
                await message.answer("Content not found.")
                return
            body = item.body_text or item.caption or "—"
            await message.answer(
                "Content details\n"
                f"ID: <code>{escape(item.id)}</code>\n"
                f"Title: {escape(item.title or 'Untitled')}\n"
                f"Status: {escape(item.status)} · Origin: {escape(item.origin)}\n"
                f"Type: {escape(item.content_type)}\n\n"
                f"{escape(body[:2800])}\n\n"
                "Commands: /content_edit ID title|value · /content_duplicate ID · "
                "/content_archive ID · /content_delete ID"
            )
        except Exception as exc:
            await message.answer(f"Could not read content: {escape(str(exc)[:400])}")

    @router.message(Command("content_edit"))
    async def content_edit_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /content_edit CONTENT_ID title|new title")
            return
        parts = message.text.split(maxsplit=2)
        if len(parts) != 3:
            await message.answer(
                "Usage: /content_edit CONTENT_ID title|new title\n"
                "Or: /content_edit CONTENT_ID body|new body"
            )
            return
        field, separator, value = parts[2].partition("|")
        if not separator:
            await message.answer("Separate the field and new value with |.")
            return
        try:
            item = await content_service.update_draft(
                parts[1],
                field=field.strip().lower(),
                value=value,
                telegram_user_id=message.from_user.id,
            )
            await message.answer(f"Draft updated: <code>{escape(item.id)}</code>")
        except Exception as exc:
            await message.answer(f"Could not edit draft: {escape(str(exc)[:400])}")

    @router.message(Command("content_duplicate"))
    async def content_duplicate_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /content_duplicate CONTENT_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /content_duplicate CONTENT_ID")
            return
        try:
            duplicate_id = await content_service.duplicate_content(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer(
                f"Draft duplicated: <code>{escape(duplicate_id)}</code>"
            )
        except Exception as exc:
            await message.answer(f"Could not duplicate content: {escape(str(exc)[:400])}")

    @router.message(Command("content_archive"))
    async def content_archive_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /content_archive CONTENT_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /content_archive CONTENT_ID")
            return
        try:
            await content_service.archive_content(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer("Content archived. Queued publish jobs were cancelled.")
        except Exception as exc:
            await message.answer(f"Could not archive content: {escape(str(exc)[:400])}")

    @router.message(Command("content_delete"))
    async def content_delete_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /content_delete CONTENT_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /content_delete CONTENT_ID")
            return
        try:
            await content_service.delete_content(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer("Content soft-deleted. Delivery history and media records are preserved.")
        except Exception as exc:
            await message.answer(f"Could not delete content: {escape(str(exc)[:400])}")

    @router.message(Command("content_approve"))
    async def content_approve_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /content_approve CONTENT_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /content_approve CONTENT_ID")
            return
        try:
            await content_service.approve_content(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer(
                "Content approved and marked READY. "
                "Use /content_schedule to assign target channels and a publish time."
            )
        except Exception as exc:
            await message.answer(f"Could not approve content: {escape(str(exc)[:400])}")

    @router.message(Command("content_schedule"))
    async def content_schedule_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer(
                "Usage: /content_schedule CONTENT_ID ISO_DATETIME TARGET_IDS"
            )
            return
        parts = message.text.split(maxsplit=3)
        if len(parts) != 4:
            await message.answer(
                "Usage: /content_schedule CONTENT_ID ISO_DATETIME TARGET_IDS\n"
                "Example: /content_schedule ID 2026-12-06T08:00:00+06:30 1,2"
            )
            return
        try:
            scheduled_at = datetime.fromisoformat(parts[2].replace("Z", "+00:00"))
            target_ids = [int(value) for value in parts[3].split(",") if value]
            schedule_ids = await content_service.schedule_content(
                parts[1],
                target_channel_ids=target_ids,
                scheduled_at=scheduled_at,
                telegram_user_id=message.from_user.id,
            )
            await message.answer(
                f"Scheduled for {len(schedule_ids)} target channel(s).\n"
                + "\n".join(f"<code>{escape(value)}</code>" for value in schedule_ids)
            )
        except Exception as exc:
            await message.answer(f"Could not schedule content: {escape(str(exc)[:400])}")

    @router.message(Command("schedules"))
    async def schedules_handler(message: Message) -> None:
        if content_service is None or not message.text:
            await message.answer("Schedule service is unavailable.")
            return
        parts = message.text.split()
        if len(parts) > 2:
            await message.answer("Usage: /schedules [scheduled|paused|cancelled|completed|failed|uncertain]")
            return
        status = parts[1].lower() if len(parts) == 2 else None
        try:
            rows = await content_service.list_schedules(status=status, limit=12)
            if not rows:
                await message.answer("No schedules found.")
                return
            lines = ["Content schedules"]
            for item in rows:
                lines.append(
                    f"\n{escape(item['status'].upper())} · {escape(item['content_title'][:50])}"
                    f"\nTarget: {escape(item['target_title'][:45])} (#{item['target_channel_id']})"
                    f"\nTime: {item['scheduled_at']} · {escape(item['timezone'])}"
                    f"\nJob: {escape(item['job_status'])}"
                    f"\nID: <code>{escape(item['id'])}</code>"
                )
            await message.answer("\n".join(lines))
        except Exception as exc:
            await message.answer(f"Could not list schedules: {escape(str(exc)[:400])}")

    @router.message(Command("schedule_cancel"))
    async def schedule_cancel_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /schedule_cancel SCHEDULE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /schedule_cancel SCHEDULE_ID")
            return
        try:
            await content_service.cancel_schedule(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer("Schedule cancelled; its queued publish job was cancelled.")
        except Exception as exc:
            await message.answer(f"Could not cancel schedule: {escape(str(exc)[:400])}")

    @router.message(Command("schedule_reschedule"))
    async def schedule_reschedule_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /schedule_reschedule SCHEDULE_ID ISO_DATETIME")
            return
        parts = message.text.split(maxsplit=2)
        if len(parts) != 3:
            await message.answer("Usage: /schedule_reschedule SCHEDULE_ID ISO_DATETIME")
            return
        try:
            scheduled_at = datetime.fromisoformat(parts[2].replace("Z", "+00:00"))
            await content_service.reschedule_schedule(
                parts[1],
                scheduled_at=scheduled_at,
                telegram_user_id=message.from_user.id,
            )
            await message.answer("Schedule time updated.")
        except Exception as exc:
            await message.answer(f"Could not reschedule: {escape(str(exc)[:400])}")

    @router.message(Command("schedule_pause"))
    async def schedule_pause_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /schedule_pause SCHEDULE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /schedule_pause SCHEDULE_ID")
            return
        try:
            await content_service.pause_schedule(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer("Schedule paused. It can be resumed before its scheduled time.")
        except Exception as exc:
            await message.answer(f"Could not pause schedule: {escape(str(exc)[:400])}")

    @router.message(Command("schedule_resume"))
    async def schedule_resume_handler(message: Message) -> None:
        if content_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /schedule_resume SCHEDULE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /schedule_resume SCHEDULE_ID")
            return
        try:
            await content_service.resume_schedule(
                parts[1], telegram_user_id=message.from_user.id
            )
            await message.answer("Schedule resumed.")
        except Exception as exc:
            await message.answer(f"Could not resume schedule: {escape(str(exc)[:400])}")

    @router.message(Command("media_status"))
    async def media_status_handler(message: Message) -> None:
        if media_service is None:
            await message.answer("Media storage status is unavailable.")
            return
        try:
            summary = await media_service.media_storage_status(failed_limit=5)
            lines = [
                "Media storage status",
                f"Stored: {summary['stored']}",
                f"Pending: {summary['pending']}",
                f"Failed: {summary['failed']}",
            ]
            for item in summary["failed_items"]:
                lines.append(
                    f"• {escape(item['filename'])}: {escape(item['error'])}"
                )
            await message.answer("\n".join(lines))
        except Exception as exc:
            await message.answer(f"Could not read media status: {escape(str(exc)[:300])}")


    @router.message(Command("publish_jobs"))
    async def publish_jobs_handler(message: Message) -> None:
        if publishing_service is None:
            await message.answer("Publishing job controls are unavailable.")
            return
        parts = (message.text or "").split()
        if len(parts) > 2:
            await message.answer("Usage: /publish_jobs [queued|processing|published|failed|uncertain|cancelled]")
            return
        status = parts[1].lower() if len(parts) == 2 else None
        try:
            jobs = await publishing_service.list_jobs(status=status, limit=8)
            if not jobs:
                await message.answer("No publishing jobs found.")
                return
            lines = ["Recent publishing jobs" + (f" · {escape(status)}" if status else "")]
            for job in jobs:
                lines.append(
                    f"\n{escape(job['status'].upper())} · {escape(job['content_title'][:55])}"
                    f"\nTarget: {escape(job['target_title'][:45])}"
                    f"\nID: <code>{escape(job['id'])}</code>"
                    f"\nAttempts: {job['attempts']}/{job['max_attempts']}"
                )
            lines.append("\nUse /publish_job JOB_ID for details.")
            await message.answer("\n".join(lines))
        except Exception as exc:
            await message.answer(f"Could not list publishing jobs: {escape(str(exc)[:300])}")

    @router.message(Command("publish_job"))
    async def publish_job_handler(message: Message) -> None:
        if publishing_service is None or not message.text:
            await message.answer("Usage: /publish_job JOB_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /publish_job JOB_ID")
            return
        try:
            job = await publishing_service.get_job(parts[1])
            if job is None:
                await message.answer("Publishing job not found.")
                return
            lines = [
                "Publishing job details",
                f"ID: <code>{escape(job['id'])}</code>",
                f"Status: {escape(job['status'].upper())}",
                f"Content: {escape(job['content_title'] or 'Untitled')}",
                f"Target: {escape(job['target_title'])} ({job['target_chat_id']})",
                f"Attempts: {job['attempts']}/{job['max_attempts']}",
                f"Primary Telegram message ID: {job['telegram_message_id'] or '—'}",
                f"Last error: {escape((job['last_error'] or '—')[:700])}",
                "Attempt history:",
            ]
            for attempt in job["attempt_history"][-5:]:
                lines.append(
                    f"• #{attempt['number']} {escape(attempt['outcome'])}"
                    + (f" · {escape((attempt['error'] or '')[:180])}" if attempt["error"] else "")
                )
            receipt_ids = [str(item["message_id"]) for item in job["receipts"]]
            lines.append("Delivery receipts: " + (", ".join(receipt_ids) if receipt_ids else "none recorded"))
            await message.answer("\n".join(lines))
        except Exception as exc:
            await message.answer(f"Could not read publishing job: {escape(str(exc)[:300])}")

    @router.message(Command("publish_retry"))
    async def publish_retry_handler(message: Message) -> None:
        if publishing_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /publish_retry JOB_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer(
                "Usage: /publish_retry JOB_ID\n"
                "Only use after manually checking the target channel and confirming the post was not delivered."
            )
            return
        try:
            job = await publishing_service.retry_job(
                parts[1], operator_telegram_user_id=message.from_user.id
            )
            await message.answer(
                f"Job <code>{escape(job.id)}</code> re-queued. "
                "The action was recorded in the audit log."
            )
        except Exception as exc:
            await message.answer(f"Could not retry job: {escape(str(exc)[:400])}")

    @router.message(Command("publish_recover"))
    async def publish_recover_handler(message: Message) -> None:
        if publishing_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /publish_recover JOB_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer(
                "Usage: /publish_recover JOB_ID\n"
                "Only processing jobs locked for at least 10 minutes can be recovered."
            )
            return
        try:
            job = await publishing_service.recover_stale_job(
                parts[1], operator_telegram_user_id=message.from_user.id
            )
            await message.answer(
                f"Job <code>{escape(job.id)}</code> moved to UNCERTAIN. "
                "Check the target channel before using /publish_retry."
            )
        except Exception as exc:
            await message.answer(f"Could not recover job: {escape(str(exc)[:400])}")

    @router.message(Command("target_check"))
    async def target_check_handler(message: Message) -> None:
        if permission_service is None or not message.text:
            await message.answer("Permission verification is unavailable.")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /target_check TARGET_ID")
            return
        try:
            allowed, detail = await permission_service.verify(int(parts[1]))
            await message.answer(("🟢 " if allowed else "🔴 ") + detail)
        except Exception as exc:
            await message.answer(f"Permission check failed: {str(exc)[:500]}")

    @router.message(Command("source_refresh"))
    async def source_refresh_handler(message: Message) -> None:
        if source_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /source_refresh SOURCE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /source_refresh SOURCE_ID")
            return
        try:
            source = await source_service.refresh_source(int(parts[1]), message.from_user.id)
            await message.answer(f"Source refreshed: {source.title or source.telegram_chat_id}")
        except Exception as exc:
            await message.answer(f"Could not refresh source: {str(exc)[:500]}")

    @router.message(Command("target_refresh"))
    async def target_refresh_handler(message: Message) -> None:
        if target_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /target_refresh TARGET_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /target_refresh TARGET_ID")
            return
        try:
            target = await target_service.refresh_target(int(parts[1]), message.from_user.id)
            await message.answer(
                f"Target refreshed: {target.title or target.telegram_chat_id}. "
                "Run /target_check again to verify current posting permission."
            )
        except Exception as exc:
            await message.answer(f"Could not refresh target: {str(exc)[:500]}")

    @router.message(Command("source_on"))
    async def source_on_handler(message: Message) -> None:
        if source_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /source_on SOURCE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /source_on SOURCE_ID")
            return
        try:
            await source_service.enable_source(int(parts[1]), message.from_user.id)
            await message.answer("Source enabled. Re-enable its routes separately with /route_on.")
        except Exception as exc:
            await message.answer(f"Could not enable source: {str(exc)[:500]}")

    @router.message(Command("target_on"))
    async def target_on_handler(message: Message) -> None:
        if target_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /target_on TARGET_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /target_on TARGET_ID")
            return
        try:
            await target_service.enable_target(int(parts[1]), message.from_user.id)
            await message.answer("Target enabled. Run /target_check before enabling routes.")
        except Exception as exc:
            await message.answer(f"Could not enable target: {str(exc)[:500]}")

    @router.message(Command("source_off"))
    async def source_off_handler(message: Message) -> None:
        if source_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /source_off SOURCE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /source_off SOURCE_ID")
            return
        try:
            await source_service.remove_source(int(parts[1]), message.from_user.id)
            await message.answer("Source disabled; its routes are disabled too.")
        except Exception as exc:
            await message.answer(f"Could not disable source: {str(exc)[:500]}")

    @router.message(Command("target_off"))
    async def target_off_handler(message: Message) -> None:
        if target_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /target_off TARGET_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /target_off TARGET_ID")
            return
        try:
            await target_service.remove_target(int(parts[1]), message.from_user.id)
            await message.answer("Target disabled; its routes are disabled too.")
        except Exception as exc:
            await message.answer(f"Could not disable target: {str(exc)[:500]}")

    @router.message(Command("route_off"))
    async def route_off_handler(message: Message) -> None:
        if routing_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /route_off ROUTE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /route_off ROUTE_ID")
            return
        try:
            await routing_service.disable_route(int(parts[1]), message.from_user.id)
            await message.answer("Route disabled.")
        except Exception as exc:
            await message.answer(f"Could not disable route: {str(exc)[:500]}")

    @router.message(Command("route_on"))
    async def route_on_handler(message: Message) -> None:
        if routing_service is None or not message.from_user or not message.text:
            await message.answer("Usage: /route_on ROUTE_ID")
            return
        parts = message.text.split()
        if len(parts) != 2:
            await message.answer("Usage: /route_on ROUTE_ID")
            return
        try:
            await routing_service.enable_route(int(parts[1]), message.from_user.id)
            await message.answer("Route enabled; ensure both channels are active and target permission is verified.")
        except Exception as exc:
            await message.answer(f"Could not enable route: {str(exc)[:500]}")

    @router.message(Command("help"))
    async def help_handler(message: Message) -> None:
        await message.answer(
            "/start /status /help\n/sources /targets /routes\n"
            "/source_add @username\n/target_add @username\n"
            "/source_refresh SOURCE_ID\n/target_refresh TARGET_ID\n"
            "/route_add SOURCE_ID TARGET_ID\n/route_on ROUTE_ID\n/route_off ROUTE_ID\n"
            "/route_filters ROUTE_ID usernames=on links=off keywords=spam,scam\n"
            "/route_preview ROUTE_ID text to preview\n"
            "/media_status\n/publish_jobs [status]\n/publish_job JOB_ID\n"
            "/publish_recover JOB_ID\n/publish_retry JOB_ID (after checking target channel)\n"
            "/target_check TARGET_ID\n/source_on SOURCE_ID\n/source_off SOURCE_ID\n"
            "/target_on TARGET_ID\n/target_off TARGET_ID\n"
            "/content_new TITLE | BODY\n/contents [status]\n/content_show ID\n"
            "/content_edit ID title|value\n/content_duplicate ID\n"
            "/content_archive ID\n/content_delete ID\n/content_approve ID\n"
            "/content_schedule ID ISO_DATETIME TARGET_IDS\n/schedules [status]\n"
            "/schedule_cancel ID\n/schedule_reschedule ID ISO_DATETIME\n"
            "/schedule_pause ID\n/schedule_resume ID"
        )

    @router.message(lambda message: message.text in CMS_PLACEHOLDER_BUTTONS or message.text == "📢 Channels")
    async def navigation_handler(message: Message) -> None:
        if message.text == "📢 Channels":
            await message.answer("Channel management commands: /sources /targets /routes")
        elif message.text == "📅 Scheduler":
            await message.answer(
                "Scheduling commands:\n/content_approve ID\n"
                "/content_schedule ID ISO_DATETIME TARGET_IDS\n/schedules [status]\n"
                "/schedule_cancel ID\n/schedule_reschedule ID ISO_DATETIME\n"
                "/schedule_pause ID\n/schedule_resume ID"
            )
        elif message.text == "📝 Content":
            await message.answer(
                "Content commands:\n"
                "/content_new TITLE | BODY\n/contents [status]\n/content_show ID\n"
                "/content_edit ID title|value\n/content_duplicate ID\n"
                "/content_archive ID\n/content_delete ID\n/content_approve ID\n"
                "/content_schedule ID ISO_DATETIME TARGET_IDS\n/schedules [status]\n"
                "/schedule_cancel ID\n/schedule_reschedule ID ISO_DATETIME\n"
                "/schedule_pause ID\n/schedule_resume ID"
            )
        else:
            await message.answer(FOUNDATION_NOTICE)

    return router
