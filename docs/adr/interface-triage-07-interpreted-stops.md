# Interpreted firmware stops interpretation

Status: needs-triage
Blocked by: 03

Seams: configurator (interpret stage outcome), stage notes.

## Behaviours to test first

- S1. Kind `interpreted` with no device bound: interpret hands off empty with `interpreted firmware`; no model is
  emitted; the verdict is not `true`.
- S2. Kind `interpreted` with a device bound: the run continues device first.
