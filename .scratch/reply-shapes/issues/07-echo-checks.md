# `echo` in fixtures and checks

Status: ready-for-agent
Blocked by: 01, 06

Seams: runtime (`qualify.validate_replies`, `qualify._script`, `behaviour._replies`), interpret (`interpret_tasks`).

## What to build

Interface 9 of the spec and the echo cases of interface 10. The qualifier sends the echo the fixture predicts and
never one built from the model's own `echo`, so a declaration cannot confirm itself.

## Behaviours to test first

- E5 of the spec.
