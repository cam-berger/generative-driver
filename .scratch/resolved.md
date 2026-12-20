# Resolved work

Finished Runs and workstreams whose files have left the tree. Each entry says what was built, where it landed, the
decisions of the user it recorded and what it left open. The full text of every removed file stays in Git history:
`git show e8f30b7:<path>` for everything removed on 2026-12-10, and the commits of pull request 64, the last of
them `17c1cff`, for reply-shapes and run-faults. Code and tests cite these entries by name, such as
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

### reply-shapes, tickets 01 to 10

[PR 64](https://github.com/cam-berger/generative-driver/pull/64). Built
[ADR 0018](../docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md) as `interface-model/9`, with 8
and 7 still read. The owner approved the specification on 2026-12-19 with each choice as recommended. Two device types
of the owner's firmware benchmark had failed at `2e149be` for a reason in the kit; the
[experiment](reply-shapes/experiment/README.md) keeps the scripts and their recorded output. Evidence is scripted
only, on two invented devices (`tests/reply_shape_devices.py`). Removed 2026-12-20, from `.scratch/reply-shapes/`.

- 01, the scripted device of the qualifier and the behaviour check answers a step that sends nothing (Q1).
- 02, ADR 0018, the amendment to ADR 0010 and the notes in ADRs 0015 and 0017.
- 03, the tag: a model that names 8 or 7 and uses an addition is refused by the addition's name (T1).
- 04 and 05, `frames`: a receive of 1 to 8 frames told apart by `sync_hex`, an integer `length`, also on `frame`,
  `match`, and `frame` in the transcript. The qualifier builds `corrupt_check`, `bad_length`, `bad_sync` and one
  `error:<i>` for each frame a `reject_prefix_hex` entry names; the behaviour check wants a `rejects` row for every
  rejection frame (F1 to F9).
- 06 and 07, `echo` on an exchange: read first and compared (`echo_mismatch`), kept as `echo_bytes` and `echo_hex`,
  checked again on replay; a reply states it under `interface-replies/3`, and the qualifier's `echo_changed` and
  `echo_missing` must fail (E1 to E5).
- 08, `prompt` as the `end` of a `lines` receive (P1 to P3).
- 09, the manual states each addition under its tag (M1). 10, one run through the service on each device ends
  equivalent (R1).

Built beside the approved specification, each for the owner to confirm: `match` on `frames` was named there and not
designed; an echo that arrived before a timeout is read as silence; "prompt bytes inside a line do not end the read"
is a test of the reader, not a case built for each model; a reply may state an echo for a step that declares none;
`echo_changed` changes the echo's first byte; `error:<i>` is built for the accepted frame too and fails where no
well-formed frame starts with the entry.

Left open: a read that is data alone fails the qualifier's `unrelated` case in a `frames` receive as in a `frame`
receive ([modbus-rtu](modbus-rtu/spec.md) ticket 03, the owner's choice). A `silent` row replays as no byte at all,
so a row cannot state an echo that silence follows. Unsupported, and said so in the manual: an echo with line editing,
a reply that only silence ends, a reply line that starts with the prompt, an accepted console reply that is the prompt
alone, a sync that depends on an argument, unsolicited lines.

### run-faults, tickets 01 to 06

[PR 64](https://github.com/cam-berger/generative-driver/pull/64). Six faults of the kit that a run of the owner's
firmware benchmark showed at `2e149be`. The owner approved the six fixes on 2026-12-19 ("Approve 6 fixes"), after
asking that each be stated for a physical device: 01, 03, 04, 05 and 06 are on the path of a run on an operator's
binding, which a physical device takes, and 02 is on a supplied run only, where the mapping file exists. No ADR.
Evidence is scripted, on invented devices and scripted workers; the real-Ghidra jobs also run L1 against Ghidra 12.2.
Removed 2026-12-20, from `.scratch/run-faults/`.

The rule each fix keeps: it is worded without a device, type or task of the benchmark; its failing test is built
from an invented device or a scripted worker; it gives a worker only what the kit observed itself, never an expected
value; and it changes what the kit can check or report, never what a worker is told to conclude.

- 01, a tool input that does not exist is refused by its argument's name before the tool runs (`toolkit._INPUTS`;
  I1 to I3).
- 02, the check of a capability mapping says where the file's bytes fail: the offset of the first byte that is not
  UTF-8, a byte order mark, the line and column of text that is not JSON (`capabilities.read_mapping`; M1 to M4).
- 03, `ghidra_run.py` refuses, before Ghidra is launched, a language id that no `.ldefs` file the launch can load
  lists, and names the ids it has for that processor. The files are those under the installation's `Ghidra` and `GPL`
  folders and the workspace's settings, read as XML. Nothing is refused when one cannot be read, or when the
  installation's `support/launch.properties` names `ghidra.external.modules` (L1 to L8).
- 04, the runtime's own message is the reason of an exit with an error, as `runtime_error`; the cause stays
  `exit_error` and the category `host` (R1 to R5).
- 05, a run asks its Codex command for `--version` beside its first worker each time it is set going; the answer is
  a `runtime.observed` event, `agent.version_observed` and `version_reason` in `result`, and each worker result's
  `runtime_version` (`docs/client-interface.md`; V1 to V8).
- 06, an interpretation that leaves no `model.json` is a difference of source `model_contract` and starts a repair
  while repairs remain (`configurator.absent_model`; A1 to A7).

Left open, each waiting for the owner: the operator's statement of authority over the firmware, the repair of an
invalid mapping file by a second probe, raw images that are not Cortex-M, and the switch that turns sub-agents off.
What the six fixes themselves leave is in the open notes.

## Removed earlier

- 2026-11-18, `0ccf750`: the benchmark's workstreams (`benchmark-baseline`, `benchmark-lifecycle`,
  `benchmark-review`) and the effect-labels spec left with the benchmark. Their text is at `0ccf750^`.
- 2026-11-19, `7a3e170`: the kit-fixes and untangle Runs. Their text is at `7b53448` under `docs/features/`.
