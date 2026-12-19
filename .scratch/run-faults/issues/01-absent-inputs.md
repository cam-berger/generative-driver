# Absent inputs are refused by name

Status: ready-for-agent

Seams: toolkit (`call_tool`).

## What to build

Interface 1 of the spec. Measured at `dd0f26b`: `interface_describe` (`model_dir`), `interface_execute` and
`probe_run` (`replay`), `model_qualify` (`model_dir`, `replies`), `probe_diff` and `emit_package` (`model_dir`,
`probe`) answer an absent input with an `OSError`'s text, four of them with no `ok`.

## Behaviours to test first

- I1. Each input in the table, named absent, is refused before its tool runs: `ok` false, exit 1, one defect whose
  `where` is the argument as the caller named it, `transport_open_attempted` false.
- I2. Over every tool of `tools.json` and every path argument that names an input, an absent path is never answered
  with an `OSError`'s text, and always with `ok` false or `available` false.
- I3. The service's log gets no entry with a traceback for the refusal.
