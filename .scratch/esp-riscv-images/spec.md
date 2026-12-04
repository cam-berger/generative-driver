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
- `MAPS` gains entries for every chip id the kit accepts, taken from each chip's Technical Reference Manual, with
  the manual and section cited in a comment per entry.
- `kit_analysis.ELF_LANGUAGES` maps `(243, 32, '<')` to the installed Ghidra's RV32 language that covers the chip's
  extensions (RV32IMC for C3). The decision's `why` names the chip when the ELF came from an ESP image.
- `acquire_flash`'s result names `chip_id` and `arch`.

Chip ids follow `esp_chip_id_t` in ESP-IDF's `esp_app_format.h`; verify each against a pinned revision of that
header before relying on it.

## Tickets

1. [Convert an ESP image for its architecture](issues/01-convert-for-architecture.md)
2. [Load a RISC-V ELF in the kit analysis](issues/02-load-riscv-elf.md)

Order: 01 then 02. Each is one commit.

## Rules for this work

- Tests build tiny synthetic ESP app images in the test (header, one or two segments of filler bytes). No real
  firmware, no esptool run, no Ghidra run in the default suite; `tests/native_ghidra.py` stays the only real-Ghidra
  lane.
