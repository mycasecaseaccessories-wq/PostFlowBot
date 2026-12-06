# PostFlowBot — Protection-Preserving Architecture (Corrected)

**Status:** Corrected design / replaces earlier protected-forwarding proposals  
**Non-negotiable requirement:** Telegram source protection must remain ON. PostFlowBot must never disable, toggle, or otherwise alter source protection.

## 1. Product goal

Build a single PostFlowBot workflow with two supported delivery paths:

1. **Normal Forwarding** — use Telegram native forwarding only when Telegram permits it.
2. **Authorized Media Import** — publish content from an independently available, authorized original source (for example, files supplied by the channel owner, the owner's content archive, or an authorized export). This path does not extract or copy the protected Telegram message itself.

The product must not claim that a protected Telegram message can be forwarded while its protection remains enabled. Telegram blocks native forwarding of protected messages. If the requested source message is protected, mark the native-forward job as blocked and explain the supported owner-provided import alternative.

## 2. Hard invariants

- Source protection remains ON for the entire lifetime of the workflow.
- Do not call \`messages.toggleNoForwards\` or any other API to change protection state.
- Do not attempt to defeat Telegram's protected-content restrictions.
- Do not use alternate accounts, scraping, cache extraction, unofficial clients, or other workarounds to retrieve protected message content.
- For third-party content, require documented permission and an independently supplied authorized source file; permission does not make Telegram's protected-message forwarding API permit a forward.
- Clearly distinguish a Telegram message link/reference from the original media file. A link to a protected message is not an importable media source.

## 3. Supported workflow

### A. Normal Forwarding

1. Admin configures source and target.
2. PostFlowBot checks source access and target posting permission.
3. When a message arrives, check the Telegram response and attempt native forwarding only where allowed.
4. If Telegram returns a protected-content restriction (such as \`CHAT_FORWARDS_RESTRICTED\`), stop that delivery and mark it \`blocked_by_source_protection\`.
5. Do not fall back to downloading/copying the protected message.

### B. Authorized Media Import

1. Admin creates an import job and selects a destination.
2. Admin supplies the original media/text from an authorized source: local upload, owner-controlled archive, or an authorized export.
3. Admin confirms ownership/permission and intended target use.
4. Validate file type, size, checksum, malware scan status where available, caption, and target rights.
5. Store the asset in private persistent storage and enqueue a delivery job.
6. Upload the supplied asset as a new Telegram message.
7. Record source provenance, approver, destination message IDs, and outcome.

This path imports the independently supplied original asset. It must not fetch the payload from a protected Telegram message.

## 4. Admin UX

- **Sources:** list channels and show protection status as informational only; never offer a toggle.
- **Targets:** verify the bot/user has permission to post.
- **Forwarding Rules:** choose source, target, filters, schedule, and Normal Forwarding mode.
- **Import Jobs:** upload authorized original files, enter provenance, confirm permission, and select target.
- **Queue:** pending, processing, delivered, blocked, failed.
- **History:** show the exact reason for each blocked or failed job.
- **Dry Run:** preview intended action without publishing.
- **Emergency Stop:** stop all delivery workers without changing source protection.

The UI must not label Authorized Media Import as "restricted message forwarding" or imply that it extracts protected Telegram messages.

## 5. Data model

Keep existing Phase 0 tables and integer IDs. Add migrations as needed:

- \`DeliveryJob\`: route ID, source chat/message reference (optional), target chat ID, mode, state, attempt count, next attempt, lease metadata, error code, destination message IDs.
- \`ContentAuthorization\`: approver Telegram user ID, declaration version, provenance/source description, intended target scope, approved_at, revoked_at.
- \`MediaAsset\`: job ID, media type, original filename, size, checksum, private storage key, scan status, cleanup state.
- \`AuditEvent\`: actor, action, entity, timestamp, outcome, safe metadata.

Never store bot tokens, API hashes, raw session strings, OTPs, or passwords in these tables.

## 6. Job states and reliability

Suggested states:

\`created -> policy_check -> queued -> processing -> delivered\`

Other states:

- \`blocked_by_source_protection\`
- \`authorization_required\`
- \`source_asset_missing\`
- \`skipped_by_filter\`
- \`retry_wait\`
- \`failed_permanent\`

Use an idempotency key based on route ID + source reference or asset checksum + target chat ID + mode. Group owner-supplied album assets using an explicit album/job manifest. Retry only transient network/rate-limit errors with bounded backoff. Never retry a policy denial as a transient error.

## 7. Security and privacy

- Verify admin identity on every command and callback.
- Require explicit permission confirmation for each import job or approved reusable authorization scope.
- Store media in a private persistent directory with file-size limits, retention rules, and cleanup.
- Keep credentials and Telethon session material outside Git and ordinary database rows; encrypt session material at rest.
- Maintain audit history for imports, approvals, revocations, retries, and manual delivery.
- Provide per-route disable and global emergency stop.
- Back up the database and test restoration.

## 8. Implementation phases

### Phase 1 — Foundation
- Add delivery job, authorization, media asset, and audit models/migrations.
- Add idempotent queue and policy-check service.
- Add tests for existing schema compatibility and restart recovery.

### Phase 2 — Normal Forwarding
- Implement source/target validation and native forwarding for messages Telegram permits.
- Map protected-content errors to \`blocked_by_source_protection\`.
- Ensure there is no import fallback from a protected message.

### Phase 3 — Owner-Provided Authorized Import
- Implement file upload and private media storage.
- Implement provenance and permission confirmation.
- Implement media validation, caption handling, albums, and delivery.
- Do not fetch content from protected Telegram message payloads.

### Phase 4 — Admin UX and scheduling
- Add rules, import jobs, queue/history, filters, scheduler, dry-run, and emergency stop.

### Phase 5 — Production hardening
- Add encrypted session storage, rate limits, monitoring, backups, restore drills, and staging tests.
- Keep publishing disabled by default until end-to-end tests and operator review pass.

## 9. Acceptance criteria

- Protection state is never modified by PostFlowBot.
- No code path invokes a protection-toggle API.
- A protected source message is reported as blocked; no copy/download/import fallback is attempted.
- Owner-provided original assets can be imported after permission/provenance confirmation.
- Third-party imports require permission and an independently supplied authorized asset.
- Duplicate deliveries are prevented across retries/restarts.
- Admin-only access is enforced on all commands and callbacks.
- Dry Run sends nothing.
- Global Emergency Stop halts workers without touching source protection.
