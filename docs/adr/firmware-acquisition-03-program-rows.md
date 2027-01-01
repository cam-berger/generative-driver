# Program rows

Status: needs-info
Blocked by: 02, and the owner's list of about ten devices, which decides the order of the rows

Seams: toolchain (the table, its check, the launch), CLI (an operator's own row), configurator (the reading of 02).

Workstream [`firmware-acquisition`](0020-one-reader-with-a-table-of-methods.md#workstream-firmware-acquisition).

## Problem

The ESP32 and the STM32 each have a reader of their own in `firmware_readers.py`, and for a worker a tool with its
settings and checks in `acquire.py`. A third chip, or a second program for one of these two, would need the same
again.

## What to build

One file for each reader under `resources/readers/`, with the tag `firmware-reader/1`, one check for all of them, and
one procedure that reads by them. A `program` row holds:

| Field | Meaning |
| --- | --- |
| `program` | The name under which `configure-program` keeps the command, or a program that the kit installs, such as `esptool` |
| `source` | The keys that a source of this reader takes, each with a pattern that its whole value must match |
| `needs` | The grants without which the source is skipped |
| `connect` | The arguments of every launch. A row may give one list for the `reset` grant and one without it |
| `identify` | Arguments, and the patterns that find the device's name, its size and its protection |
| `protected` | The values of the protection that close the source |
| `read` | Arguments with `{file}`, `{start}`, `{stop}` and `{size}`, and the size of a block |
| `confirmed` | A pattern that shows that the program compared a checksum which the device computed. Without a match the block is read until two readings in a row agree |
| `refused` | Patterns that show that the device refused |
| `leave` | Arguments that return the device to its application |

- A value of a source enters a launch inside one argument, after it matched its pattern. There is no shell.
- `esptool` with `espefuse` and `STM32_Programmer_CLI` become rows. Once these pass the tests of today's tools,
  `acquire_flash`, `acquire_stm32_flash`, `acquire_firmware_artifact` and the ladder of `acquire_classify` go, and so
  do the classes of `firmware_readers.py`.
- New rows: `gdb`, `avrdude` and `flashrom`.
- The operator adds a row with `generative-driver configure-reader ROW.json`. It is checked as the kit's are and kept in
  the home folder. No tool of a worker writes one.

What the trials showed, for the rows:

- `esptool` compares a checksum only while its own program, the stub, runs on the chip.
- `esptool` ends with 0 also where it says that the port cannot reset the chip, as `socket://` cannot. So `leave` needs
  a pattern beside the exit code.
- The fuses that `espefuse` prints tell the first ESP32 from the later chips. An ESP32 counts as open only when every
  fuse of one of the two kinds is off, so `protected` needs patterns for both answers, and no row needs a list of chip
  names.
- Optiboot answers every read with flash, whatever memory `avrdude` names, so that row offers flash only.
- `gdb` says "Cannot access memory" for an address that the chip does not have as well. That is `refused`, not
  `protected`.

## Behaviours to test first

- R1. A row with an unknown field, a placeholder that nothing fills or a pattern that does not compile is refused,
  naming the field.
- R2. Every argument that a row of the kit can launch is on a list in the test, and none of them unlocks, erases or
  writes.
- R3. A value that does not match its pattern, such as one that begins with `-`, is refused at the start.
- R4. The tests of today's ESP32 and STM32 tools pass with their rows, and `acquire.py` holds no code that reads one
  chip family.
- R5. `gdb` reads a Cortex-M and a RISC-V image from QEMU, `avrdude` reads 32 KB through Optiboot in simavr, and
  `flashrom` reads the chip it emulates itself. Each test is skipped where its program is not installed; the output of
  a run with all of them is kept in `.scratch/firmware-acquisition/experiment/`.
- R6. A block whose launch does not show the pattern of `confirmed` is read until two readings in a row agree.
- R7. A row of the operator is used as the kit's are.
