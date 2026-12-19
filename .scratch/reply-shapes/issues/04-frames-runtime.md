# `frames` in the engine and the stream reader

Status: ready-for-agent
Blocked by: 03

Seams: runtime (`checks.frames_spec`, `checks.select_frame`, `transports._Stream`, `engine`, `meanings.advice`).

## What to build

Interfaces 1 to 4 and 12 of the spec. A fixed length is a length field of no bytes, so `frame_total`,
`verify_frame`, `frame_data_end` and `build_frame` serve it unchanged.

## Behaviours to test first

- F1 to F6 and F9 of the spec.
