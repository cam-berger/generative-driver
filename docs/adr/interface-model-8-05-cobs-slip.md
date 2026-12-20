# COBS and SLIP frames

Status: needs-triage
Blocked by: 01

Seams: runtime (`transports` framing, `engine` TX wrapping, `qualify` faults).

## Behaviours to test first

- F1. A COBS frame with embedded zeros decodes to the original bytes; check and length apply to decoded bytes.
- F2. A SLIP frame with escaped `END` and `ESC` decodes correctly.
- F3. A malformed COBS block fails `framing`.
- F4. Qualification's faults (truncation, changed byte) apply to the encoded stream and fail at the right step.
