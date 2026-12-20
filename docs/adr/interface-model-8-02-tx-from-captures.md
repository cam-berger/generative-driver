# TX from captures

Status: needs-triage
Blocked by: 01

Seams: runtime (`engine`, `qualify`).

## Behaviours to test first

`tests/test_engine_protocols.py`, scripted I2C device:

- C1. Read-modify-write: read a config byte, set bit 3 from a parameter, write it; the sent byte keeps the other bits.
- C2. A capture referenced before it is made is refused at validation.
- C3. An offset past the capture's receive bound is refused at validation.
- C4. A reply shorter than the referenced bytes fails before the next TX, and the TX is never sent.
- C5. Qualification derives the write from the predicted read reply.
