# Bus bridge transport for I2C and SPI

Status: needs-triage

Seams: runtime (`interface_runtime/transports.py`).

## What to build

`bus-bridge/1`: one request and one reply per transaction over TCP. Every multi-byte integer is unsigned big-endian.

| Message | Field | Width |
| --- | --- | --- |
| Every message | body length, excluding itself | 2 bytes |
| I2C request body | kind `0x01` | 1 byte |
| | 7-bit address in bits 0–6, bit 7 zero | 1 byte |
| | write length *w*, 0–4096 | 2 bytes |
| | write bytes | *w* bytes |
| | read length *r*, 0–4096 | 2 bytes |
| SPI request body | kind `0x02` | 1 byte |
| | chip select, 0–255 | 1 byte |
| | write length *w*, 0–4096 | 2 bytes |
| | write bytes | *w* bytes |
| | read length *r*, 0–4096 | 2 bytes |
| Reply body | status: `0` ok, `1` nack, `2` bus error | 1 byte |
| | read bytes: exactly *r* when status is `0`, none otherwise | *r* or 0 bytes |

A body whose length disagrees with its fields, an unknown kind or status, or a length beyond these bounds fails
`framing` on whichever side reads it.
Write the specification into `INTERFACE_MODEL.md` beside the channel table.

## Behaviours to test first

`tests/test_engine_protocols.py` with a scripted bridge server:

- R1. An I2C register read sends one transaction and decodes the reply.
- R2. A nack fails with the code the FTDI adapter uses for a nack.
- R3. A short reply fails `length`; a closed socket fails `disconnect`.
- R4. An SPI exchange sends chip select and reads the declared length.
