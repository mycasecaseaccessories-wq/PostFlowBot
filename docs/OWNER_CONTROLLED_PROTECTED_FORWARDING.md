# Owner-Controlled Protected Channel Forwarding

**Purpose:** Support forwarding from the operator's own Telegram channels when channel-wide content protection is enabled, using Telegram's documented owner-only protection setting. This is not a bypass of another owner's restrictions.

## Key Telegram behavior

Telegram's official MTProto method \`messages.toggleNoForwards\` enables or disables content protection on a channel, group, or private chat. Telegram documents that only the owner can invoke this method. When protection is enabled, forwarding protected messages raises \`CHAT_FORWARDS_RESTRICTED\`. The Bot API also explicitly states that messages with protected content cannot be forwarded.

References:
- https://core.telegram.org/api/content-protection
- https://core.telegram.org/method/messages.toggleNoForwards
- https://core.telegram.org/bots/api

## Proposed PostFlowBot mode

Add a route mode named \`owner_controlled_protected_forward\` for channels where the connected Telethon user account is the actual owner.

### Workflow

1. Resolve source channel and verify the connected user is the channel owner.
2. Read the current channel protection state.
3. If protection is already disabled, perform ordinary native forwarding.
4. If protection is enabled, show the admin a confirmation screen that clearly warns that disabling protection temporarily changes the channel's privacy behavior.
5. Only after explicit confirmation, call the official owner-only toggle method to disable protection.
6. Verify the protection state is disabled.
7. Forward the selected messages using Telegram's native forwarding operation.
8. In a guaranteed cleanup/finalization path, re-enable protection immediately after the forwarding attempt.
9. Verify protection is enabled again and record the result.
10. If re-enabling protection fails, raise a critical alert, stop all further forwarding for that source, and provide an immediate owner action to restore protection.

## Safety controls

- Never use this mode on channels where the connected user is not the owner.
- Never silently disable protection.
- Never operate on third-party protected channels.
- Never leave protection disabled intentionally after the job.
- Use a global lock per source channel so two jobs cannot race the protection state.
- Disable parallel forwarding jobs for the same source while the setting is changed.
- Apply a strict maximum time window and small batches.
- Require an explicit opt-in per source channel and explicit confirmation per run (or a separately configured, clearly disclosed owner policy if later approved).
- If Telegram rejects the toggle, stop. Do not try alternate accounts, scraping, cache extraction, or other workarounds.
- Log who approved the change, old/new state, start/end times, message IDs and outcome. Never log credentials/session strings.
- Provide a manual emergency restore action and alert if protection remains off.

## Important privacy warning

While channel-wide protection is disabled, channel members may be able to forward or save content during that interval. PostFlowBot cannot guarantee that nobody else will copy content in that window. The admin confirmation must explain this clearly.

## Third-party protected sources

If the connected user is not the owner, PostFlowBot must not attempt to change protection or bypass it. The job should be marked \`blocked_by_source_policy\`. Content can be imported only when the operator has permission and obtains the content through an allowed, independent source such as the original media files or an authorized export.

## Acceptance tests

- Owner account can read protection state.
- Non-owner account cannot activate this mode.
- Protected source requires explicit confirmation.
- Protection is verified off before forwarding.
- Native forwarding succeeds for permitted source messages when Telegram allows it.
- Protection is restored after success, failure, cancellation, timeout, and worker shutdown.
- Concurrent jobs for the same source are serialized.
- Failure to restore protection triggers a critical alert and blocks subsequent jobs.
- Third-party protected source is rejected without attempting a toggle or extraction.
