# 24-bit integers and signed bytes

Status: needs-triage
Blocked by: 01

Seams: runtime (`engine` encoders and decoders).

## Behaviours to test first

- W1. Decoder size 3, big and little endian, signed and unsigned, at the end of a capture.
- W2. TX `i24be` of -1 sends `ffffff`; `i8` of -128 sends `80`; out-of-range arguments fail before TX.
- W3. Parameter bounds wider than the format are refused at validation.
