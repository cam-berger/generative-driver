# Session mode

Status: needs-triage
Blocked by: 01

Seams: runtime (`engine` execution context), configurator (`device_access`, `serve`, probe and ground gateways),
`dispatch_outcome`. Amends ADR 0008 for opted-in channels.

## Behaviours to test first

- S1. A UART model with `session: true` served by `serve`: three calls, one open, identity once.
- S2. A transport error mid-session: that call fails `session_lost`; the next call reopens and re-verifies identity.
- S3. `session_lost` during a write leaves the effect uncertain; during a read it does not.
- S4. A model without the field opens per call, as today.
- S5. Closing a session with an uncertain effect is refused, as today.
