# Superseded: Hybrid Forwarding & Import Design

**Status:** Superseded by the protection-preserving architecture.

The earlier version of this document did not fully reflect the user's explicit requirement that Telegram source protection must remain ON at all times.

Use the corrected implementation specification instead:

[Protection-Preserving Architecture](PROTECTION_PRESERVING_ARCHITECTURE.md)

Key decisions:
- Normal Forwarding is available only where Telegram permits native forwarding.
- A protected Telegram message must be marked blocked; do not attempt a download/copy/import fallback from that protected message.
- Authorized Media Import accepts an independently supplied original asset from the owner, an owner-controlled archive, or an authorized export.
- PostFlowBot must never disable, toggle, or otherwise alter source protection.
- Third-party content requires permission and an independently supplied authorized asset.

The former design should not be used as an implementation specification.
