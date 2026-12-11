# Measure generality across firmware families

Status: needs-triage (until ADR 0013 is accepted)

Implements [ADR 0013](../../docs/adr/0013-how-a-generality-claim-is-measured.md). The corpus, runner and grader live
with the benchmark, outside this repository; only ticket 01's provider touches the kit's interfaces, and it does so as
a client of `docs/client-interface.md`. The pilot rules still hold: no corpus device, firmware or command word in kit
text or tests.

## Terms

- **Cell**: one value on each axis of ADR 0013.
- **Corpus entry**: one firmware image with its provenance, licence, cell, emulator recipe, mission and answer key.
- **Release run**: every test-set entry, three seeds each, on one kit revision.

## Axes and first cells

The first corpus covers at least these cells; each needs three real images, split two to test and one or more to
development. Images named are candidates to confirm, not decisions. These cells are curated, not drawn from a
sampling frame, so the first release's numbers describe this corpus only and are labelled `curated` (ADR 0013
decision 3); a cell is labelled `drawn` only once its entries come by a recorded random draw from a committed frame that
enumerates every image meeting the cell's written inclusion criteria.
The random development/test split guards against tuning on test devices; it does not make the test set
representative of the wider firmware population.

| Cell | ISA / format | Interface kind | Transport / framing | Candidates |
| --- | --- | --- | --- | --- |
| A (today's) | Cortex-M raw | dispatcher | UART text lines | generated devices, plus three real command shells |
| B | AVR, Intel HEX | dispatcher, realtime bytes | UART text lines | grbl and two Arduino command-shell sketches |
| C | Cortex-M ELF | registration table | UART text lines | Zephyr shell sample, FreeRTOS+CLI demo |
| D | Cortex-M raw | protocol library | Modbus RTU frames with CRC | FreeMODBUS demo, two vendor Modbus examples |
| E | ESP32-C3 ELF | registration table | UART text lines | ESP-IDF console example |
| F | Cortex-M raw with bootloader | dispatcher | UART frames | an application behind a small bootloader |
| G | Cortex-M raw | register file | I2C (bus bridge) | STM32 HAL I2C slave example, two others |
| N (negative control) | any | interpreted | UART text lines | MicroPython REPL |

Cells E and G depend on esp-riscv-images (resolved, `.scratch/resolved.md`) and `.scratch/supplied-transports`.
Run cells A to D first.

## Interfaces

1. **Emulated device provider.** Implements the control endpoint's six requests (`status`, `observe`,
   `select_condition`, `set_running`, `replace`, `release`) over Renode (or QEMU): `set_running` pauses and resumes
   the emulation; `observe` reads named memory or peripheral values the corpus entry declares as instrument
   readings; `replace` restarts the machine from its snapshot and verifies the initial state; the binding is the
   emulated UART's TCP socket (or a bus bridge for cell G).
2. **Corpus manifest** `corpus-entry/1`: `{id, cell, firmware {path, sha256, origin, licence}, emulator {kind,
   recipe, snapshot}, instrument {units}, mission, answer_key_ref, split}`. The answer key stays in the evaluator's
   vault; the manifest names it only by reference.
3. **Pre-registration** `grading-rules/1`: the rules text and its sha256, committed before a release run; every
   verdict records the hash it was graded under.
4. **Report** `generality-report/1`: per cell, as ADR 0013 decision 3 lists: devices passing every seed with their
   Clopper-Pearson interval over devices, the device-level pass rate with its device-resampling bootstrap spread (descriptive),
   per-device pass counts and devices with mixed outcomes,
   tokens median and range, share of rows `condition_not_observed` (from `.scratch/honest-ledger`), and the
   pre-registered rules hash, and the cell's sampling label (`curated` or `drawn`, with the frame and draw seed when drawn).

## Tickets

1. [Emulated device provider](issues/01-emulated-device-provider.md)
2. [Corpus manifest and first cells](issues/02-corpus-manifest.md)
3. [Split and pre-register](issues/03-split-and-preregister.md)
4. [Release runner and report](issues/04-release-runner-and-report.md)
5. [Ablate the pilot fixes](issues/05-ablate-pilot-fixes.md)

Order: 01 and 02 together, then 03, then 04, then 05.

## Check after

The first release run on cells A to D and N, reported as `generality-report/1`, with the 2026-11-30 result restated
beside it in the form ADR 0013's consequences give.
