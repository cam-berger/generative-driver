# A native lane against an independent implementation

Status: needs-triage
Blocked by: 04

Seams: `tests/native_modbus.py`, a workflow beside `.github/workflows/real-ghidra.yml`.

## What to build

The profile's scripted tests and the profile have one author, so both can hold the same misreading of the standard. This
lane runs the profile against a Modbus server the kit's authors did not write: the experiment's `slave.py`, a pymodbus
server of RTU frames on a local TCP socket. The server is pinned by version and hash, is installed in this lane only,
and is never a dependency of the kit.

Agreement with one other implementation shows that the two interoperate. It does not show that either keeps the
standard, and it shows nothing about a physical bus.

## Behaviours to test first

`tests/native_modbus.py`, named as `tests/native_ghidra.py` is so that `python -m unittest discover -s tests` does not
collect it:

- I1. The model of the experiment, restated with `modbus` steps and extended to the discrete inputs and to writes with
  functions 5, 15 and 16, passes every operation against the server, and both exception rows read `rejects`.
- I2. For each request of the lane, the frame the profile sends is, byte for byte, the frame the server's own client
  sends for the same request.
- I3. With ticket 07, the word-swapped float reads 21.5 and the 64-bit float reads 1234.5678.
- I4. No configuration is a failure and never a skip, as in the Ghidra lane.
- I5. The kit's wheel has no dependency on the server's package.
