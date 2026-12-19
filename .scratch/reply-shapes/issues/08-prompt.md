# `prompt` completion

Status: ready-for-agent
Blocked by: 03

Seams: runtime (`engine._end`, `engine._response`, `engine._visible`, `transports._Stream._line_end`, `qualify`).

## What to build

Interface 8 of the spec, with the last entry of a line reply sent with no line end (interface 9).

## Behaviours to test first

- P1 to P3 of the spec.
