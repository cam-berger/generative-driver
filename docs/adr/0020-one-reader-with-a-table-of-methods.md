# 20. One reader acquires firmware, and each way to read it is a row of data

Status: Accepted, 2027-01-01. The owner approved the design and its five steps before any of it was built.

A device gives up its firmware through its chip's built-in loader, its own bootloader, a console, a debug port or its
memory chip, and the same firmware may be had as a file. `acquire` knew three of these sources: an ESP32 on a serial
port, an STM32 behind an ST-LINK probe, and a file. Each had code, settings and checks of its own, and it showed:

- An ESP32 that had been updated over the air was read right and understood wrong. The tool handed on the first
  application of the partition table, not the one the bootloader starts.
- An STM32 was read once, and nothing confirmed the reading.
- Files in Intel HEX, S-record and UF2 were handed on unread, though the kit had parsers for them.
- The load address, the chip and its protection were recorded and never reached interpretation.
- A reading runs inside a worker's tool call, which ends after 570 seconds. 8 MB at 115,200 baud need 728 at least.
- A third of `acquire.py` served two chip families, and a third family would have needed as much again.

The ways to read a device differ in data and not in procedure. Each chooses a source, enters, identifies the device,
checks its protection, plans the regions, reads, verifies and leaves. An installed program takes an address, a size
and a file, in an order of its own. A loader that no program knows answers one question, "N bytes at address A", and
an interface model can already ask it.

A prototype of 120 lines, with each way to read as a row of data, was tried twelve times before this decision. It read
nine images back byte for byte and reported the other three as refused. Three readings made beside those trials ended
with a success code and were wrong: `avrdude` handed out flash as the EEPROM, `stm32flash` passed on flipped bits of a
noisy line, and U-Boot printed memory from address 0 when it could not parse the address it was given.

## Decision

1. **The operator lists the sources.** A start request holds `firmware_sources` in order of preference, and the first
   complete reading is used. Each connection is leased as a binding is. No port is tried that is not listed.
2. **A reader is a row of data,** of one of three kinds:

   | Kind | A row holds | Written by |
   | --- | --- | --- |
   | `program` | The arguments with which an installed program identifies, reads and leaves, and patterns for what it prints | The kit or the operator. Never a worker, since it is a command on the operator's computer |
   | `model` | An interface model with one read operation, its block size, and the knock: what is sent until the device listens | The kit, the operator, or a worker whose row the operator approves |
   | `file` | The format and the origin | The operator |

3. **The configurator reads, before the acquire worker starts.** Blocks are kept as they arrive, so a reading goes on
   after a restart and no tool call cuts it off. No worker takes part in a reading that the table describes.
4. **A reading that stops or restarts the application needs the `reset` grant.** Without it the source is skipped and
   nothing is sent. A device that was stopped is returned to its application, and the record says whether that worked.
5. **Protection is checked before reading, where the chip reports it.** No row of the kit unlocks, erases or writes.
   The operator checks the rows that the operator or a worker adds.
6. **Without a size there is no reading.** Regions come from the chip, the program or the operator.
7. **Every block is confirmed.** It is read twice, or once with a checksum that the device computes. A block that
   differs is read again, at most three times, until two readings in a row agree.
8. **A reading ends in one of seven states,** and only a `complete` one is used:

   | State | Meaning |
   | --- | --- |
   | `complete` | Every block of every region is there and confirmed |
   | `unsettled` | No two readings in a row of some block agreed |
   | `blank` | Every byte has the same value |
   | `protected` | The chip reports that its protection is on |
   | `refused` | The device answered and gave nothing, and no protection was seen |
   | `failed` | Nothing answered, or the reading broke off |
   | `skipped` | The reading was not begun, because a grant, its program or a size is missing |

9. **A flash is not a program.** An image is unpacked by its own structure, such as the addresses in an Intel HEX file
   or the partitions of an ESP32. Every program found is handed on. The one that the device starts is marked, with the
   evidence for it.
10. **One record, `firmware-readout/2`, whatever the source.** It holds the source, the reader, the device and its
    protection, the regions and the programs with their hashes, the load address and the processor. Interpretation gets
    what the record says of the device and of the image. It never gets the `source`, because it works blind.

`acquire_flash`, `acquire_stm32_flash`, `acquire_firmware_artifact` and the ladder of `acquire_classify` go once rows
pass the same tests. A binding's `debug_probe` still works and becomes a source. The acquire worker keeps listening on
a serial port, USB descriptors, bus scans and documents.

## Choices

1. **Rows, not one class for each program (recommended, chosen).** A row is cheaper to add and can be checked before it
   runs. It cannot express everything, so a hook in code is allowed, but only after a row has failed. *Alternative:* a
   class for each program, as the runners of Zephyr's `west` are.
2. **No search for ports (recommended, chosen).** The kit may list what is attached as a suggestion. *Alternative:* try
   every port. USB ids name candidates and prove nothing, since many boards share one serial chip, and opening a port
   restarts some boards.
3. **The program `gdb` as a row (recommended, chosen).** *Alternative:* a client of its remote protocol in the kit. A
   prototype of one read four emulated architectures, and the installed program does the same from a row.
4. **Left out:** unlocking and glitching, the search for debug pins, updates captured from a network, raw NAND, and
   loaders that answer over CAN.

## Consequences

- A graded run is given its firmware, so this changes nothing that the benchmark measures.
- What counts is how many of an owner's devices give a complete image, and not how many rows there are.
  `docs/support.md` calls a row supported only after it has read a physical device.
- A reading takes at least twice as long where the device computes no checksum.
- Rows for OpenOCD and pyOCD need a real probe and wait for one.

## Not verified

No physical device was read for this decision or for tickets 01 and 02. The trials ran on emulators, on scripts that
answer as a chip's document says, and on a file. Those show no wiring, no baud-rate errors, no reset circuits and no
real protection. That an STM32 stays halted between two launches of ST's program is taken from a user's report.

## Workstream `firmware-acquisition`

`acquire` reads firmware by one procedure from any source that a row describes.

Seams: client interface (start request), configurator (leases, reading, restart), toolchain, stage preparation.

### Terms

- **Source**: a place where a run's firmware may be, with its reader and its connection, as the operator lists it.
- **Reader** and **row**: a way to read firmware, and the data that describes it.
- **Reading**: one attempt at one source. It ends in one state.
- **Region**: a stretch of memory, by its address and size. **Block**: a part of a region that is read at once.
- **Knock**: what is sent, and repeated until a known answer, so that a loader or a console listens.

### Interfaces

1. The start request, as it is since ticket 02. `u-boot` needs the rows of ticket 04:

   ```json
   {"firmware_sources": [
     {"reader": "stm32-programmer", "probe": "0669FF383236"},
     {"reader": "u-boot", "port": "/dev/ttyUSB0", "start": "0x9f000000", "size": "0x800000"},
     {"reader": "file", "path": "/firmware/pump-3.1.hex", "origin": "public_release"}]}
   ```

2. A row (tickets 03 and 04 settle the fields):

   ```json
   {"id": "gdb", "kind": "program", "needs": ["reset"], "refused": ["Cannot access memory"],
    "connect": ["-batch", "-ex", "target remote {host}:{port}"],
    "read": ["-ex", "dump binary memory {file} {start} {stop}"]}

   {"id": "u-boot", "kind": "model", "model": "u-boot.json", "enter": {"send_hex": "03", "until": "=> "},
    "read": {"operation": "dump", "parameter": "address", "block": 1024, "decode": "hex_dump"}}
   ```

3. The record, as `firmware_readout` makes it since ticket 02. What is not known is left out:

   ```json
   {"schema": "firmware-readout/2", "state": "complete",
    "source": {"reader": "esptool", "origin": "device_dump", "mac": "..."},
    "confirmed_by": "device_checksum", "returned_to_application": true,
    "device": {"name": "ESP32-S3 (QFN56)", "protection": "off"},
    "regions": [{"start": "0x00000000", "size": 8388608, "sha256": "..."}],
    "programs": [
      {"name": "ota_0", "offset": "0x00010000", "size": 1048576, "sha256": "...", "starts": false},
      {"name": "ota_1", "offset": "0x00110000", "size": 1048576, "sha256": "...", "starts": true,
       "evidence": "The newest valid entry of the OTA data is number 6, which selects ota_1 of 2 update slots.",
       "image": {"size": 912384, "sha256": "...", "processor": "xtensa", "converted_from": "esp32-application"}}],
    "image": {"size": 912384, "sha256": "...", "processor": "xtensa", "converted_from": "esp32-application"}}
   ```

   `confirmed_by` is `second_reading`, `device_checksum` or `expected_sha256`. A reading that nothing confirmed is not
   `complete`, and it leaves no record. `image` is the file that interpretation gets, and may also hold `load_address`,
   `entry` and `evidence`. The `image` of a program is the file made of it. `returned_to_application` is false when a
   device that the reading stopped could not be started again.

### Tickets

Each is one pull request, useful without the next one, and starts when the one before it is merged.

1. Correct what exists: resolved, see [resolved work](../../.scratch/resolved.md#firmware-acquisition-ticket-01)
2. Sources, and a reading that the configurator makes: resolved, see
   [resolved work](../../.scratch/resolved.md#firmware-acquisition-ticket-02)
3. [Program rows](firmware-acquisition-03-program-rows.md)
4. [Model rows](firmware-acquisition-04-model-rows.md)
5. [A row written by a worker](firmware-acquisition-05-a-row-written-by-a-worker.md)

### Rules

- Code that reads one chip family goes only when a row passes the tests of that code.
- Evidence is labelled scripted, emulated or physical, and a row's label is that of its best reading.
- Before ticket 03 the owner lists about ten devices of theirs. That list orders the rows, and the share of it that
  gives a complete image measures the result.
