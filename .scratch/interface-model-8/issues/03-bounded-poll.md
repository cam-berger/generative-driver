# Bounded poll step

Status: needs-triage
Blocked by: 01

Seams: runtime (`engine`, `qualify`), configurator (`dispatch_outcome` reads `poll_exhausted`).

## Behaviours to test first

- P1. A device ready on the third try: three exchanges in the transcript, outputs decoded from the third.
- P2. Never ready: `poll_exhausted` after `max_tries`, within the operation's time budget.
- P3. A poll before a write's last effectful exchange is refused at validation.
- P4. `poll_exhausted` on a read leaves no uncertain effect.
- P5. A poll naming a `write` operation, or a name that is no operation, is refused at validation, naming the step.
- P6. A poll of a read whose one-byte argument ranges 0 to 2, with argument 1, is accepted and sends what the read
  sends for 1.
- P7. A poll whose parameters break the read's schema, or that names a read containing a poll, is refused.
