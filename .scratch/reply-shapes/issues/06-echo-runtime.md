# `echo` in the engine, the stream reader, recording and replay

Status: ready-for-agent
Blocked by: 03

Seams: runtime (`engine`, `transports._Stream.exchange`, `evidence.RecordingFactory`, `evidence.ReplayFactory`, `faults.classify_failure`, `behaviour.answer_of`).

## What to build

Interfaces 5 to 7 of the spec. The engine passes `echo=` to a transport only for a step that declares one, as it
passes `rejects`.

## Behaviours to test first

- E1 to E4 of the spec.
