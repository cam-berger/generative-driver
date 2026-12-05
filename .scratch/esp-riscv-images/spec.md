# ESP images are converted for the chip they were built for

Status: ready-for-agent

A correction, not a design change: no ADR. Seams: toolchain (acquire), configurator (kit analysis).

## Problem

`acquire_flash` accepts every ESP32 variant esptool names, including the RISC-V chips C2, C3, C5, C6, C61, H2 and P4
(`_toolchain/acquire.py`, `_ESP_MODERN_SUFFIXES`). It then converts the carved app with
`resources/tools/esp_image_to_elf.py`, which:

- writes `e_machine = EM_XTENSA` (94) for every image (`write_elf`);
- knows memory maps for chip id 0 (ESP32) and 9 (ESP32-S3) only, and silently uses the ESP32 map for every other
  chip id (`region`).

The kit analysis maps machine 94 to `Xtensa:LE:32:default` (`kit_analysis.ELF_LANGUAGES`) and has no entry for
RISC-V (243). An ESP32-C3 image is therefore decompiled as Xtensa, and an ESP32-S2 image gets the wrong segment
permissions. Nothing reports either.

## Interfaces

- `esp_image_to_elf.parse` returns `arch` (`xtensa` | `riscv`) beside `chip_id`. `write_elf` writes `EM_XTENSA` or
  `EM_RISCV` (243) from it. An unknown chip id raises with the id named; there is no fallback map.
- `MAPS` gains entries for every chip id the kit accepts. As built (ticket 01), the new entries are transcribed
  from `MEMORY_MAP` in esptool v5.7.0 (`9873d4ea`), `esptool/targets/<chip>.py`, and the comment says so; they
  were not checked against the Technical Reference Manuals. Where esptool gives code and data one shared window,
  the region is `flash` (`r-x`) or `ram` (`rwx`).
- `kit_analysis.ELF_LANGUAGES` maps `(243, 32, '<')` to `RISCV:LE:32:default`. Ghidra 12.2's `riscv.ldefs` has
  no other 32-bit RISC-V language (no `RV32IMC`), so the language is not chosen per chip, and the decision's `why`
  does not name the chip: the ELF carries no chip id, and adding one would break E2's byte-for-byte ESP32 output.
- `acquire_flash`'s result names `chip_id` and `arch`. When the converter refuses an image, the carved image is
  handed on as before and `not_converted` gives the converter's reason.

Chip ids follow `esp_chip_id_t` in ESP-IDF's `esp_app_format.h`, checked at v6.1.1 (`051e4c4e`): 0 ESP32,
2 S2, 5 C3, 9 S3, 12 C2, 13 C6, 16 H2, 18 P4, 20 C61, 23 C5, 25 H21, 28 H4, 32 S31. Architectures come from that
revision's root `Kconfig`: 0, 2 and 9 are Xtensa and the rest are RISC-V.

## Tickets

1. [Convert an ESP image for its architecture](issues/01-convert-for-architecture.md)
2. [Load a RISC-V ELF in the kit analysis](issues/02-load-riscv-elf.md)

Order: 01 then 02. Each is one commit.

## Rules for this work

- Tests build tiny synthetic ESP app images in the test (header, one or two segments of filler bytes). No real
  firmware, no esptool run, no Ghidra run in the default suite; `tests/native_ghidra.py` stays the only real-Ghidra
  lane.
