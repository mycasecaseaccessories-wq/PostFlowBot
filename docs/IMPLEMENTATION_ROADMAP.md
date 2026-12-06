# PostFlowBot Implementation Roadmap

This roadmap is based on the current repository implementation and the protection-preserving product requirement.

## Non-negotiable Telegram content policy

PostFlowBot will not bypass Telegram protected-content restrictions. It will never disable or toggle source protection. Protected source messages are not downloaded, copied, or silently re-routed into an import path. Native forwarding is attempted only when Telegram permits it.

For content the operator owns or is authorized to reuse, Authorized Media Import must use an independently supplied original file, an owner-controlled archive, or an authorized export — not the protected Telegram message payload.

## Existing capabilities found in the codebase

- Telethon source listener for new, edited, and deleted messages.
- Source/target channel registration and routing rules.
- Text transformation filters for usernames, links, and keywords.
- Media intake and local persistent storage with size limits and retry tracking.
- Album grouping and caption handling.
- SQLAlchemy CMS content library.
- Durable publish jobs with idempotency keys.
- Scheduling, publishing worker, delivery receipts, retry/uncertain states, and audit events.
- Admin commands for sources, targets, routes, target permission checks, job history, and explicit retry/recovery.
- Publishing disabled by default.

## Implementation status

| Feature | Current state | Next action |
|---|---|---|
| Normal forwarding/reposting | Existing intake-to-publish pipeline; verify behavior and policy handling | Add protected-message rejection and tests |
| Protected source handling | Previously not explicitly guarded in listener | Never ingest or download protected messages |
| Authorized media import | Local media storage exists; standalone owner-provided upload flow needs completion | Add explicit upload/provenance/permission workflow |
| Multiple Telegram accounts | One Telethon client/session is currently wired into lifecycle | Design account registry, encrypted session storage, account-to-route assignment |
| Batch processing | Durable queue and worker exist | Add bounded batch/backpressure controls and admin batch actions |
| Caption editing | Existing route-level text transforms and CMS caption storage | Add safe admin editing and preview workflow |
| Media filters | Media typing exists; per-route filter UX/model needs audit | Add typed allow/deny filters and tests |
| Scheduling | APScheduler and schedule/job models exist | Complete admin schedule creation/edit/pause UX |
| Duplicate prevention | Unique job idempotency keys and source history constraints exist | Add race/restart/album regression tests |
| Admin control panel | Admin bot and channel/job commands exist; several dashboard buttons are placeholders | Implement source, target, content, queue, schedule, and history screens |

## Phase 1 — Protection-preserving intake and verification

1. Reject Telegram messages marked with \`noforwards\` before content intake.
2. Reject protected edited messages before content synchronization.
3. Prevent any media download retry when the fetched Telegram message is protected.
4. Mark blocked media records with an explicit status and reason.
5. Add tests proving that protected messages create no content, media download, or publish jobs.
6. Run the full test suite and inspect the diff before opening a review.

## Phase 2 — Authorized Media Import

- Admin uploads original media/text directly to the bot or supplies an approved owner-controlled asset.
- Require an ownership/permission declaration and provenance note.
- Validate file type, size, checksum, and destination permissions.
- Store files in the configured persistent media volume.
- Create CMS content and durable jobs without retrieving protected Telegram payloads.
- Provide preview, caption edit, and explicit publish confirmation.

## Phase 3 — Multiple account management

- Add account registry with stable account IDs and route assignment.
- Keep each Telethon session isolated; encrypt session files/material at rest.
- Enforce per-account concurrency and FloodWait handling.
- Add account health/status and explicit admin enable/disable.
- Do not use account rotation to evade Telegram restrictions.

## Phase 4 — Batch, filters, scheduling, admin UX

- Add bounded batch intake/publishing and backpressure.
- Add route-specific text/media filters and caption templates.
- Complete scheduler controls and queue/history views.
- Add dry-run, per-route pause, and global emergency stop.

## Phase 5 — Production readiness

- Full tests, migration verification, backup/restore drills, rate-limit tests, structured logs, health checks, staging deployment, and operator acceptance.
- Keep publishing disabled by default until explicit production approval.
