# Superseded: Owner-Controlled Protected Forwarding

**Status:** Superseded — do not implement this proposal.

This earlier proposal suggested temporarily disabling and restoring Telegram channel protection. That does not match the user's explicit requirement.

## Current requirement

- Telegram source protection must remain ON at all times.
- PostFlowBot must never toggle or disable source protection.
- Telegram native forwarding of protected messages is blocked by Telegram.
- PostFlowBot must not bypass that restriction or attempt to extract protected message payloads.
- For content the operator owns or has permission to reuse, use the independently supplied original file, an owner-controlled archive, or an authorized export through the separate Authorized Media Import workflow.

Use the corrected design as the only implementation source:

[Protection-Preserving Architecture](PROTECTION_PRESERVING_ARCHITECTURE.md)

Do not implement the temporary protection-toggle workflow described in the prior version of this file.
