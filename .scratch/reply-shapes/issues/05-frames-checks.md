# `frames` in the qualifier and the behaviour check

Status: ready-for-agent
Blocked by: 01, 04

Seams: runtime (`qualify.binary_fault`, `qualify.operation_suite`, `qualify.run_case`, `behaviour.behaviour_check`).

## What to build

Interfaces 10 and 11 of the spec. A reply that is data alone still fails the `unrelated` case, as in a `frame`
receive (`.scratch/modbus-rtu` ticket 03, the owner's choice).

## Behaviours to test first

- F7 and F8 of the spec.
