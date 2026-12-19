# The runtime's own reason

Status: resolved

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

## Done

`agents.execute` keeps `runtime_error` (in `handle_stdout_line`) and gives it as the reason of an exit with an error;
`tests/test_agents.py`. The run's stop carries the reason unchanged (`configurator._runtime_stop`), and the worker's
record under `reports` keeps `runtime_error` beside `cause`.

Left: the two event shapes are not confirmed against a real runtime's event file. An event of another shape changes
nothing: the reason is then the one from before.
