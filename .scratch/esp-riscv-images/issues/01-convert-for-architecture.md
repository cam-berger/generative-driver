# Convert an ESP image for its architecture

Status: ready-for-agent

Seams: toolchain (`resources/tools/esp_image_to_elf.py`, `_toolchain/acquire.py`).

## What to build

Per the [spec](../spec.md), interfaces 1, 2 and 4.

## Behaviours to test first

`tests/test_toolkit.py` or a new `tests/test_esp_image.py`:

- E1. A chip id 5 image becomes an ELF whose `e_machine` is 243.
- E2. A chip id 0 image still becomes an ELF whose `e_machine` is 94, byte for byte as today.
- E3. A chip id the table does not know is refused, and the message names the id.
- E4. A chip id 2 (ESP32-S2) segment at a DROM address is mapped read-only, not `other rwx`.
- E5. `acquire_flash` on a stand-in esptool reports `chip_id` and `arch`.

## Out of scope

Bootloader and partition handling beyond today's app carving.
