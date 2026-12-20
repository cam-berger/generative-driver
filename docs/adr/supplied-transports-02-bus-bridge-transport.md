# Bus bridge transport for I2C and SPI

Status: needs-triage
Blocked by: the decision in [03](supplied-transports-03-decide-how-an-emulated-bus-reaches-the-runtime.md)

Seams: runtime (`interface_runtime/transports.py`).

## What to build

`interface_runtime.transports` gains a bridge adapter for `i2c` and `spi` with the same `exchange` semantics and
error codes as the FTDI adapters; `capabilities()` lists it. Its binding is `{"bridge": {"host", "port"}}`.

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
| | read bytes, clocked in after the write bytes (SPI is half-duplex, as the runtime's SPI exchange is): exactly *r* when status is `0`, none otherwise | *r* or 0 bytes |

A reply with status `0` and a different number of read bytes than *r* fails `length`, as a short read does on the
FTDI adapters. A body whose length disagrees with the bytes that follow it, an unknown kind or status, or a length
beyond these bounds fails `framing` on whichever side reads it. A socket that closes before a declared body is
complete fails `disconnect`, not `framing`: `framing` is only for bytes that arrived and are malformed.
Write the specification into `INTERFACE_MODEL.md` beside the channel table.

## Behaviours to test first

`tests/test_engine_protocols.py` with a scripted bridge server:

- R1. An I2C register read sends one transaction and decodes the reply.
- R2. A nack fails with the code the FTDI adapter uses for a nack.
- R3. A status-0 reply with fewer read bytes than requested fails `length`; a body length that disagrees with the
  bytes sent fails `framing`; a closed socket fails `disconnect`, including one that closes after two of a
  declared three body bytes.
- R4. An SPI exchange sends chip select and reads the declared length.
