# The scripted device answers a step that sends nothing

Status: ready-for-agent
Blocked by: none

Seams: runtime (`qualify.ScriptedSerial`, `qualify._script`, `qualify.run_case`, `behaviour._replay`).

## What to build

`ScriptedSerial.write` releases a scripted reply only when the driver writes, and the stream reader writes nothing
for an empty `tx`. So an operation with a step that sends nothing fails every positive case, and its `accepts` rows are
reported as silence. This is a defect of the qualifier and needs no part of ADR 0018.

The reply of a step that sends nothing follows the reply of the step before it: the device sends both without being
asked again. `expected_tx` lists only the requests that are written. An operation whose first exchange sends nothing
stays as it is: it would read bytes no request of its own asked for.

## Behaviours to test first

- Q1. An operation whose second step sends nothing qualifies when its replies are right, whole and in pieces, and its `accepts` and `rejects` rows are implemented. A fault on its first step still stops the run there.
