# The runtime's own reason

Status: ready-for-agent

Seams: agents (`execute`).

## What to build

Interface 4 of the spec. The event shapes are those of two third-party references of `codex exec --json`
(`{"type": "error", "message": ...}` and `{"type": "turn.failed", "error": {"message": ...}}`); no event of a real
runtime was at hand.

## Behaviours to test first

- R1. An `error` event and an exit with an error: the reason and `runtime_error` carry its message.
- R2. A `turn.failed` event likewise; the last event of either kind is the one kept.
- R3. A long message with line breaks arrives as one line of at most 500 characters.
- R4. An exit with an error and no such event keeps the reason as it was.
- R5. The run stops with that reason and category `host`.
