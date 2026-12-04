# Bus bridge transport for I2C and SPI

Status: needs-triage

Seams: runtime (`interface_runtime/transports.py`).

## What to build

`bus-bridge/1`: one request and one reply per transaction over TCP, each a 2-byte big-endian length then a body.
I2C request body: `0x01`, 7-bit address, write length (2 bytes), write bytes, read length (2 bytes). SPI request body:
`0x02`, chip select, write bytes, read length. Reply: status byte (`0` ok, `1` nack, `2` bus error) then read bytes.
Write the specification into `INTERFACE_MODEL.md` beside the channel table.

## Behaviours to test first

`tests/test_engine_protocols.py` with a scripted bridge server:

- R1. An I2C register read sends one transaction and decodes the reply.
- R2. A nack fails with the code the FTDI adapter uses for a nack.
- R3. A short reply fails `length`; a closed socket fails `disconnect`.
- R4. An SPI exchange sends chip select and reads the declared length.
