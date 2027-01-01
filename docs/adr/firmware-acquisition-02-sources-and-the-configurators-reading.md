# Sources, and a reading that the configurator makes

Status: ready-for-agent

Seams: client interface (`firmware_sources` in the start request), configurator (leases, the reading, restart), stage
preparation (what interpretation gets).

Workstream [`firmware-acquisition`](0020-one-reader-with-a-table-of-methods.md#workstream-firmware-acquisition).

## Problem

- Each source is named in its own way: a port in the binding and a `flash_backend` that the worker passes, a
  `debug_probe` in the binding, or an input file whose origin and hash the worker declares.
- A reading runs inside a worker's tool call. It ends with that call, after 570 seconds at most, and starts from
  nothing after a restart.
- Interpretation gets one image or none. Of an ESP32 with several applications it learns of the others by name only,
  and with two binary files among the acquired ones it is skipped.
- On a supplied device interpretation gets its client's file as it is and no load address. The acquire stage's import
  converts a file in Intel HEX, S-record or UF2, and that image is not the one interpreted.

## What to build

- **The request.** `firmware_sources` as in the ADR's interface 1. Addresses and sizes are hex text. A file source
  names its `origin` and may name its `sha256`. A start with a wrong source is refused, naming the source by its number
  and the key. A run on a supplied device takes no sources, since its client gives the firmware.
- **Leases.** The connection of each source is leased with the run's own, under the key that a binding of the same port
  has. A source on the run's own port needs no second lease.
- **The reading.** Before the acquire worker is assigned, the configurator tries the sources in order and stops at the
  first `complete` one. It works within the run's budget, and a cancel or a shutdown stops it, as they stop the kit
  analysis. Until ticket 03 the readers are the code of today's three tools, behind one interface: identify, read a
  block, leave.
- **Blocks.** A block that is confirmed is kept in the run's folder under its address, size and hash. After a restart
  the device is identified again and the reading goes on at the first block that is missing. Another device starts it
  anew.
- **What the acquire worker learns**: the state of each source, never its connection. With a complete reading it has no
  firmware to fetch.
- **What interpretation gets**: every program of the record. `image.bin` is the one that the device starts, or the only
  one. The others lie beside it, and `TASKS.json` names each by its offset.
- **The record** gains `returned_to_application`, which is false when a stopped device could not be started again.
- A binding's `debug_probe` becomes a source, tried after the listed ones.
- Interpretation of a supplied device gets the converted image and its load address, as it does for an imported file.
  The owner decided on 2027-01-01 that such a file is converted and not refused.

## Behaviours to test first

- S1. A start with an unknown reader, an unknown or a missing key, a relative path, a wrong hash or two sources on one
  connection is refused, naming the source and the key.
- S2. The first complete reading is used and later sources are not contacted. A protected STM32 followed by a file gives
  the file's image, and the run's events hold both states.
- S3. A source whose connection another run holds is refused at the start. It is free again once that run has ended.
- S4. Without the `reset` grant a source that needs it ends `skipped`, and its program is not launched.
- S5. After a restart only the missing blocks are read. A kept block whose bytes have changed is read again.
- S6. A reading that takes longer than the limit of a tool call completes.
- S7. A block that differs is read again until two readings in a row agree, three more times at most. Then the source
  ends `unsettled` and no image is handed on.
- S8. Interpretation gets every application of an ESP32's flash, and `image.bin` is the one that starts.
- S9. An ESP32's flash given as a file yields the same programs as the same flash read from the chip.
- S10. No file that the interpret worker gets names the port, the probe, the path or the address of a source.
- S11. `debug_probe` in a binding gives the same reading as the same probe under `firmware_sources`.
- S12. Without a complete reading the run goes on as it does today without a firmware image.
- S13. On a supplied device, a file in Intel HEX, S-record or UF2 is interpreted as the bytes it places, with their load
  address. One that is malformed or cut short is refused at the start.
