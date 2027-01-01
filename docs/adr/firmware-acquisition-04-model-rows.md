# Model rows

Status: ready-for-agent
Blocked by: 03

Seams: toolchain (the table of 03, a loop over blocks), runtime (the engine that runs an interface model, unchanged).

Workstream [`firmware-acquisition`](0020-one-reader-with-a-table-of-methods.md#workstream-firmware-acquisition).

## Problem

A loader, a console or a memory chip for which no program is installed still answers "N bytes at address A". An
interface model can state that question and the engine can ask it. What is missing is the loop over addresses, the way
in, and the table's row for it.

## What to build

- A `model` row holds an interface model with an identity and one operation that reads a block, and beside it:

  | Field | Meaning |
  | --- | --- |
  | `enter` | The knock: what is sent, the answers that end it, and how long it is tried |
  | `read` | The operation, the parameter that takes the address and its form, the size of a block, the output and how it is decoded |
  | `confirm` | An operation that returns a checksum which the device computes over a region, if it has one |
  | `protected` | The declared rejection that means protection. Any other rejection is `refused` |
  | `leave` | An operation that returns the device to its application |

- The knock is sent on the connection that then reads, since many boards restart when their port is opened. After the
  known answer the reader waits until the line is quiet: an answer to an earlier knock must not pass for a block.
- The decoder `hex_dump` takes a line only when it prints the address that was asked for.
- Rows for U-Boot's console, Optiboot, the boot ROM of an STM32 (ST's AN3155), and SPI and I2C flash behind an FTDI
  adapter.

## Behaviours to test first

- M1. 64 KB are read through the console of U-Boot in QEMU, and U-Boot's own CRC-32 confirms them.
- M2. 32 KB are read through Optiboot in simavr, whose chip restarts when the port is opened.
- M3. 64 KB are read from a scripted STM32 boot ROM. One that is protected ends `protected`.
- M4. 128 KB are read from a scripted SPI flash, and 32 KB from a scripted I2C memory.
- M5. A late answer to the knock is never taken for a block.
- M6. A dump whose line prints another address fails the block.
- M7. A bit that flips on the line in one reading does not reach the image.
- M8. A row whose model declares another effect than `read` is refused.

M1 and M2 are skipped where QEMU, U-Boot or simavr is not installed, as in ticket 03. To repeat them: QEMU's `virt`
machine needs `-nic none`, or U-Boot tries the network first. simavr must set the external reset flag in `MCUSR`, or
Optiboot starts the application at once, and it must not run faster than the clock, or Optiboot's watchdog ends it.
