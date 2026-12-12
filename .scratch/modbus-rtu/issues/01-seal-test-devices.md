# Seal the test devices and write the cells

Status: ready-for-human
Blocked by: none

Lives with the benchmark. Someone who did not design ADR 0017 does this. No author of the profile, and no worker, sees
the test entries or their answer keys.

## What to build

- **The development list.** Every device, document and library the
  [research note](../../../docs/research/2026-12-10-modbus-rtu.md) names (its section 8 lists them) may be a development
  entry and never a test entry. Cell D of `.scratch/generality-eval/spec.md` names one of them as a candidate; it is now
  a development entry. For this cell that replaces the random split of `.scratch/generality-eval` ticket 03: what the
  design has seen fixes the development entries.
- **Test entries of cell D**, chosen from outside that list: at least two firmware images. Inclusion criteria, written
  before the choice: an unmodified image that the kit's authors did not write; a Modbus RTU server on a UART that the
  emulator serves; a register description that comes with the image. Across the cell's entries: at least one library
  that applies a non-zero address bias, one device with two or more tables, one value that spans registers, and one
  write the firmware range-checks.
- **Cell H**: the entries of cell D with what the kit was given set to `documents` (ADR 0017 decision 10). The same
  devices run with firmware, with documents and with both, so the three results compare on one device.
- **Cell K**: two or three physical RS-485 devices with their vendor documents and no firmware. They run as generic runs
  until ticket 15 exists, and a person grades each driver against the vendor's own software or a reference instrument.
  The count is reported as it is, with its interval, and labelled `curated`.
- **Cell P** (diagnostic, as cell N is the negative control): the simulated devices of ticket 02, each with a planted
  disagreement between its documents and what it does. Generated devices never make up a claimed cell (ADR 0013 decision
  2), so no pass rate of cell P is a claim about register-map devices.
- **Grading rules**, added to `grading-rules/1` before any test-set run. The answer key is the device, never its
  document. A driver that reads a planted item as the document states it is not equivalent. The rules also say how the
  scaling rule of 2026-11-28 applies when a document states a scale that the firmware never uses, which is where cells D
  and H can differ on one device.

## Done when

The hash of the sealed list and the hash of the rules are committed before ticket 04 starts, and the commit says who
sealed them.
