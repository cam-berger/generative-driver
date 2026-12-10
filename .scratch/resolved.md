# Resolved work

Finished Runs and workstreams whose files have left the tree. Each entry says what was built, where it landed, the
decisions of the user it recorded and what it left open. The full text of every removed file stays in Git history:
`git show e8f30b7:<path>` for everything removed on 2026-12-10. Code and tests cite these entries by name, such as
"pilot-20261127 ticket 02, part E". Findings noticed during this work and still open are in
[open-notes/noticed.md](open-notes/noticed.md).

## Runs, formerly under `docs/features/`

Each Run had a breakdown, one Spec per Feature with numbered Behaviours (`01-B1`, ...) that test names carry, and a
`noticed.md`. Removed 2026-12-10, from `docs/features/<run>/`.

### stm32-acquire

[PR 40](https://github.com/cam-berger/generative-driver/pull/40), merged 2026-11-20 (`1f1e0be`). Feature 01,
stm32-flash-read: the acquire tool `acquire_stm32_flash` reads an STM32's flash through STM32CubeProgrammer and an
ST-LINK probe the operator declares in the binding (`debug_probe`), read-only, and hands the image to interpret. The
program is the operator's own installation, saved with `configure-program` (`docs/setup.md`, "Read STM32 firmware
through a debug probe"). Behaviours 01-B1 to 01-B17, in `tests/test_stm32_*.py`. Evidence is scripted only: a
stand-in program, no probe and no chip.

### package-format

[PR 42](https://github.com/cam-berger/generative-driver/pull/42), merged 2026-11-20 (`978bff3`). Built the six
decisions of [ADR 0010](../docs/adr/0010-a-package-is-data-in-one-format.md). Feature 01, register-family, deleted the
register model family. Feature 02, driver-document, made `interface-model/7` the one driver format: each operation
holds its meaning beside its wire steps, and the driver contract and the declarative protocol are computed views.
Feature 03, package, made a package five files of data (`interface-package/3`) that the installed runtime runs in a
child process, served by `generative-driver serve PACKAGE --binding ...`, with one module rendering the tools on every
path. Behaviours 01-B1 to 01-B7, 02-B1 to 02-B14 and 03-B1 to 03-B17.

### dispatch-outcome

[PR 44](https://github.com/cam-berger/generative-driver/pull/44), merged 2026-11-20 (`9898909`). One module reads a
tool's result (`dispatch_outcome.py`) and one records every dispatch of the worker gateway, generated tools and device
sessions (`dispatch_record.py`). Both follow the five decisions of 2026-11-19 that
[ADR 0011](../docs/adr/0011-what-leaves-an-effect-uncertain.md) records. Behaviours 01-B1 to 01-B18.

### static-path-removal

[PR 46](https://github.com/cam-berger/generative-driver/pull/46), merged 2026-11-23 (`e7d7d51`). Deleted the older
static-only interpretation path: the skill `interpret-firmware-binary`, the tools `firmware_prepare`,
`firmware_collect` and `firmware_validate`, and `interface-model/2-experimental`, which is now refused by name. The
two Ghidra scripts moved beside the helper that runs them.

## Workstreams, formerly under `.scratch/`

### pilot-20261127, tickets 01 to 03

[PR 50](https://github.com/cam-berger/generative-driver/pull/50), merged 2026-11-28 (`0fd81e0`). PR 49 implemented
the same tickets from the same base; PR 50 kept its own implementation and took ADR 0012 from PR 49. The spec, with
the decisions of the user of 2026-11-28, and ticket 04 stay open in [pilot-20261127](pilot-20261127/spec.md).

- 01, a rejection line ends a line read. A complete line starting with a `reject_line_prefix` entry is a device
  rejection and ends the read at the first of the `end` line, `max_lines` lines or the deadline; `max_lines` counts
  every line of a reply, so a one-line rejection may declare 1. This reverses the rule of 2026-10-27 that a rejection
  counts only with its completion line, by the user's decision of 2026-11-28. `exchange(tx, rx, timeout_ms,
  rejects=())`; tests `test_pilot01_B1` to `B18`.
- 02, the driver reproduces the firmware's answers, tracked row by row. Part A: operations reproduce the firmware; a
  device rejection or silence the firmware explains is an answer, not a difference. Part B: interpret hands on a
  behaviour table, one row for each condition the handler checks (`behaviour.json`, `interface-behaviour/1`). Part C:
  the offline check marks each row listed and implemented (`behaviour_check`). Part D: a device call may name a row.
  Part E: the configurator computes the ledger from its own records (`behaviour_ledger.py`). Part F: what counts as a
  device difference. Part G: the probe and ground briefs (`device_answers.py`). Decision of the user, 2026-11-28: a
  repair that hands back the same model and table bytes keeps its marks. Tests `test_pilot02_*`.
- 03, a whole-valued float binds to an integer parameter of a `copy` binding, and a fraction is refused with
  "Integer parameter requires exact conversion". Tests `test_pilot03_B1` to `B3`.

Left open by ticket 02: testing a rejection or silence of a write on the device, which needs ADR 0011 to say that it
leaves no uncertain effect (future work, by the user's decision); checking a table complete against the kit analysis;
shipping the table and ledger inside the package (ADR 0010); making task mode the default. Sequences from reset stay
in [learning-loop](learning-loop/spec.md). The spec's check after 01 to 03 was the 2026-11-30 rerun below.

### unobserved-conditions

[PR 52](https://github.com/cam-berger/generative-driver/pull/52), merged 2026-12-01 (`77fdcf6`). Handoff from the
2026-11-30 rerun: kit `0fd81e0`, ten generated devices on the emulator, all ten drivers equivalent.

Decisions of the user, 2026-11-30:

- When a row's hidden condition was not established and the device does otherwise, the row is not tested and no
  repair is ordered. The worker is told what the row needs and to test it again.
- Accepted limit: the kit cannot catch a wrong row whose condition is hidden. Only an agreeing call counts for it.
  Rows that carry their own setup steps, which the kit would run itself, are future work.

Sections of the spec, as code cites them: 1, the row report says `not_observed` for a hidden condition and names the
candidate rows; 2, the ledger marks such a row `condition_not_observed`; 3, a difference no candidate row explains is
still `differed`; 4, what workers are told about a test the device could not confirm; 5 (ticket 02), a relative path
argument names a place in the stage workspace.

Left open: rows with setup steps, now `interface-model-8` ticket 08 under ADR 0015; writes the kit never sends, under
ADR 0011. Still to confirm on the next model run: the two affected fresh devices run again with no repair and no row
marked `differed` whose condition was `not_observed`.

### esp-riscv-images

[PR 54](https://github.com/cam-berger/generative-driver/pull/54) (`6404f18`) and
[PR 57](https://github.com/cam-berger/generative-driver/pull/57) (`66e9b87`), merged 2026-12-05. Ticket 01:
`esp_image_to_elf` writes `EM_RISCV` or `EM_XTENSA` from the chip id, carries memory maps for every chip id acquire
accepts (transcribed from esptool v5.7.0, not checked against the Technical Reference Manuals) and refuses an unknown
chip id; `acquire_flash` reports `chip_id` and `arch` (E1 to E5). Ticket 02: the kit analysis loads a 32-bit RISC-V
ELF as `RISCV:LE:32:default`, the only 32-bit RISC-V language of Ghidra 12.2 (K1, K2), and the real-Ghidra lane shows
an ELF from an ESP32-C3 image yielding both its functions (K3).

### analysis-front-end, ticket 02

[PR 54](https://github.com/cam-berger/generative-driver/pull/54) (`6404f18`), merged 2026-12-05. `image_map_check`
scans past the first 64 KiB for later vector tables at 128-byte alignment and reports one only when it is coherent
with the best mapping; a sparse table is listed under `later_candidates` and seeded only when the operator names it in
`vector_tables` (P1 to P5). The workstream's other tickets stay open in
[analysis-front-end](analysis-front-end/spec.md).

### honest-ledger, ticket 01

[PR 55](https://github.com/cam-berger/generative-driver/pull/55) (`602e19d`), merged 2026-12-05. `counts` adds
`condition_not_met`, `condition_not_observed` and `unobservable_listed`, `untested` names the three kinds apart, and
the dashboard shows the counts (H1 to H4). The verdict is unchanged; ticket 02 stays open in
[honest-ledger](honest-ledger/spec.md).

### test-noise, ticket 01

Half resolved. The `ResourceWarning` from `probe.py` went with the register model family (`c0d4181`). The
`ConnectionResetError` tracebacks of `tests/test_device_sessions.py` remain and are now an open note.

## Removed earlier

- 2026-11-18, `0ccf750`: the benchmark's workstreams (`benchmark-baseline`, `benchmark-lifecycle`,
  `benchmark-review`) and the effect-labels spec left with the benchmark. Their text is at `0ccf750^`.
- 2026-11-19, `7a3e170`: the kit-fixes and untangle Runs. Their text is at `7b53448` under `docs/features/`.
