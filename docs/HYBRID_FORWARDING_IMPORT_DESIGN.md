# Hybrid Forwarding & Authorized Content Import

**Status:** Approved design  
**Scope:** Architecture and implementation contract; this document does not enable publishing by itself.

## 1. Product decision

PostFlowBot will support two distinct processing modes behind one admin workflow:

1. **Normal Forwarding** — use Telegram's native forward operation when the source message is forwardable. This preserves Telegram's forwarding semantics and source attribution.
2. **Authorized Content Import** — for content the operator owns or has explicit permission to reuse, import the message/media into PostFlowBot's processing pipeline and publish a new message to the destination. This is not a protection bypass. If Telegram marks content as protected or prevents retrieval/download/copy, stop and report it as unavailable; do not attempt to defeat that restriction.

The operator must select a mode per routing rule. There is no silent fallback from Normal Forwarding to Import.

## 2. High-level architecture

    Telegram Sources
          |
          v
    Telethon User Client (authorized account)
          |
          v
    Source Listener / Backfill
          |
          v
    Policy & Permission Gate
          |
          +-------------------------------+
          |                               |
          v                               v
    Normal Forwarding              Authorized Import
    (native forward)               (retrieve permitted content,
          |                         download permitted media,
          |                         transform/re-upload)
          +---------------+---------------+
                          |
                          v
                 Durable Job Queue
                          |
                          v
                 Delivery Worker
                          |
                          v
                  Target Channels

    aiogram Admin Bot ---> Rules / Sources / Targets / Jobs / History
    SQLAlchemy Database ---> Config, permission records, idempotency, job state
    Secret Store / ENV ---> Bot token, API credentials, session key material

## 3. Mode behavior

### A. Normal Forwarding

- Accept source messages only from channels/groups the connected account can access.
- Validate that the message can be forwarded before enqueueing delivery.
- Use Telegram's native forward operation; retain source attribution as Telegram provides it.
- Respect source restrictions and Telegram API errors. A protected message or CHAT_FORWARDS_RESTRICTED becomes a terminal blocked_by_source_policy result.
- Do not automatically switch to Authorized Import after a forwarding failure.

### B. Authorized Content Import

- Require an explicit per-route authorization declaration: "I own this content or have permission to reproduce and publish it to the selected targets."
- Record who approved the route, when it was approved, the source, and the intended targets.
- Import only content that the connected account is permitted to retrieve and that Telegram allows the client to access/download.
- Re-upload permitted media as a new destination message. Source attribution is not automatic; support an optional attribution/caption template.
- If content is protected, inaccessible, or download is disallowed, mark it blocked_by_source_policy or source_unavailable; do not scrape caches, use alternate accounts to evade restrictions, or bypass Telegram controls.
- Re-confirm authorization when a route's targets or intended use materially changes.

## 4. Routing rule model

Each rule should include:

- Name and enabled state
- Source channel/chat ID
- One or more target channel/chat IDs
- Mode: forward or authorized_import
- Authorization declaration and approver metadata (required for import)
- Content filters: text, photo, video, document, audio, voice, animation, sticker
- Caption policy: keep, replace, prepend, append, or template
- Optional keyword include/exclude rules
- Schedule / quiet hours / timezone
- Duplicate policy and retry policy
- Created/updated timestamps

A rule may not be enabled if its source, target, mode, or required import authorization is missing.

## 5. Job lifecycle and reliability

Persist every message-target delivery as an idempotent job. Suggested states:

discovered -> policy_check -> queued -> processing -> delivered

Terminal or retry states:

- skipped_by_filter
- blocked_by_source_policy
- source_unavailable
- retry_wait
- failed_permanent

Use a uniqueness key based on source chat ID + source message ID + target chat ID + route ID + mode. This prevents duplicate sends during restarts and retries. For media albums, group messages by Telegram media-group ID and create one logical delivery job per album/target.

- Retry transient network and rate-limit errors with bounded exponential backoff and Telegram FloodWait delays.
- Never retry policy denials as if they were transient failures.
- Store Telegram message IDs returned by successful sends.
- Make worker shutdown graceful and recover leased/in-progress jobs after restart.
- Add per-account and per-target rate limits.

## 6. Admin bot workflow

Recommended commands and screens:

- /start — dashboard
- **Sources** — add/list/check source access
- **Targets** — add/list/check target posting rights
- **Routing Rules** — create/edit/enable/disable; choose mode
- **Import Authorization** — show and confirm the permission declaration, approver and scope
- **Queue** — pending, processing, retrying, blocked
- **History** — delivered/failed/skipped jobs with source and destination links where available
- **Settings** — timezone, concurrency, retry policy, default caption behavior
- **Dry Run** — preview matched messages and intended actions without publishing

Publishing remains disabled until a route is explicitly enabled and a dry run is reviewed.

## 7. Data model additions

Keep existing Phase 0 tables and integer IDs. Add migrations for:

- ContentAuthorization: route ID, approver Telegram user ID, declaration version, scope/targets, approved_at, revoked_at
- DeliveryJob: route ID, source/target IDs, source message ID, mode, state, attempt count, next_attempt_at, lease metadata, error code, destination message IDs
- MediaAsset: job ID, media type, file metadata, local storage key, checksum, cleanup state
- RouteFilter (or normalized filter fields on RepostRule): allowed media/text/keyword rules

Do not store bot tokens, API hashes, raw session strings, or encryption keys in application tables.

## 8. Security and operations

- Keep Telethon user sessions and bot credentials outside Git and outside ordinary database rows.
- Restrict admin actions to configured Telegram user IDs; verify authorization on every command and callback.
- Encrypt session material at rest using a key supplied separately through the deployment secret environment.
- Never log tokens, session strings, phone numbers, OTPs, or two-factor passwords.
- Store downloaded media in a private persistent directory; enforce file-size limits and retention/cleanup policies.
- Use least-privilege target permissions and provide a route disable / global publishing kill switch.
- Back up the database and media metadata; test restore before production use.
- Keep an audit log for rule changes, authorization approvals/revocations, and manual retries.

## 9. Suggested implementation phases

### Phase 1 — Foundation and schema
- Add the mode enum, authorization model, delivery-job model, and migrations.
- Add repository/service interfaces for source access, policy checks, queueing, and delivery.
- Add tests for migration compatibility and idempotency.

### Phase 2 — Normal Forwarding
- Implement source/target validation, native forwarding, FloodWait handling, duplicate prevention, and delivery history.
- Add dry-run and disabled-by-default publishing controls.

### Phase 3 — Authorized Content Import
- Implement permission declaration and audit record.
- Import permitted text/media, captions, and albums.
- Explicitly reject protected/inaccessible content without attempting a bypass.

### Phase 4 — Admin workflow and scheduling
- Implement rule management, queue/history views, filters, schedules, and operational controls.

### Phase 5 — Production hardening
- Add encrypted session storage, rate limits, health checks, backup/restore tests, structured logs, and staging tests.
- Enable production routes only after end-to-end tests and operator review.

## 10. Acceptance criteria

- A route explicitly selects exactly one mode.
- Normal Forwarding uses native Telegram forwarding and reports protected-message restrictions without fallback.
- Authorized Import requires a recorded permission declaration and imports only retrievable/permitted content.
- Protected or inaccessible content is reported clearly and is never bypassed.
- Retries cannot create duplicate deliveries.
- Restarting the worker recovers pending jobs safely.
- Admin-only access is enforced on every command and callback.
- Dry Run produces no Telegram posts.
- Publishing is off by default and has a global kill switch.
- Tests cover text, media, albums, duplicates, FloodWait, protected content, revoked authorization, and restart recovery.
