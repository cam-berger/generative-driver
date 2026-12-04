# Bounded poll step

Status: needs-triage
Blocked by: 01

Seams: runtime (`engine`, `qualify`), configurator (`dispatch_outcome` reads `poll_exhausted`).

## Behaviours to test first

- P1. A device ready on the third try: three exchanges in the transcript, outputs decoded from the third.
- P2. Never ready: `poll_exhausted` after `max_tries`, within the operation's time budget.
- P3. A poll before a write's last effectful exchange is refused at validation.
- P4. `poll_exhausted` on a read leaves no uncertain effect.
- P5. A trailing poll in a write whose exchange sends a request no read operation sends (an increment command) is
  refused at validation, naming the poll step.
- P6. A poll whose exchange matches a read operation's request at both ends of its argument range is accepted.
