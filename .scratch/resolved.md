# Resolved work

Finished Runs and workstreams whose files have left the tree. Each entry says what was built, where it landed, the
decisions of the user it recorded and what it left open. The full text of every removed file stays in Git history:
`git show e8f30b7:<path>` for everything removed on 2026-12-10, `git show 2e149be:<path>` for the spec files, issues
folders and map of plans removed on 2026-12-20, the commits of pull request 64, the last of them `17c1cff`, for
reply-shapes and run-faults 01 to 06, `fbe8102` of pull request 74 for run-faults 07 to 09, whose files never
reached the main branch, and `e209ac2` of pull request 76 for run-faults 10. Code and tests cite these entries by
name, such as "pilot-20261127 ticket 02, part E".
Findings noticed during this work and still open are in [open-notes/noticed.md](open-notes/noticed.md). Open work is
not here: tickets and decision records are in [docs/adr](../docs/adr/README.md).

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
the same tickets from the same base; PR 50 kept its own implementation and took ADR 0012 from PR 49. Ticket 04,
firmware alone still yields a driver, stays open as
[pilot-20261127 ticket 04](../docs/adr/pilot-20261127-04-firmware-alone-yields-a-driver.md).

The handoff came from the pilot of 2026-11-27/28: Codex `gpt-6.1-sol`, `assistive/1`, emulator only, five generated
devices, one driver of five equivalent. Two kit gaps explained the failed checks that were the kit's to fix. Its
words for what a device does after it was contacted, *device rejection*, *silence* and *answer*, and for the
*behaviour table* and its *ledger*, are in `CONTEXT.md`.

Decisions of the user, 2026-11-28:

- The firmware's behaviour is tracked formally, in a behaviour table with a ledger, not in notes (ticket 02).
- A rejection or silence of a write is not provoked on a device for now: by `docs/adr/0011` it would leave an
  uncertain effect. Such rows are verified offline and marked `not_tested`. Amending that ADR is future work (done
  for rejections: [run-faults ticket 11](#run-faults-ticket-11)).
- Verification labels the output; it never withholds it. Firmware alone yields a driver marked untested; an attached
  device yields one with its device marks (ticket 04).
- A scale the firmware never uses is not required of a driver: a value must be interpretable from how the firmware
  uses it, and otherwise the value as the firmware gives it should pass. That is a grading matter; no kit ticket
  covers it.
- Grading stays apart: the handoff changed the kit to match firmware, never to match a grader. Tests are the kit's
  own, on scripted transports and made-up devices, and name no benchmark device, command word or table layout.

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
in the [learning-loop tabletop](../docs/adr/learning-loop-01-tabletop.md).

What the pilot showed. "Regrade" is a stored revision graded again on the emulator, no model run. Columns apply the
fixes cumulatively, by hand.

| Device | As graded | Answers kept (ticket 02) | + rejection line read (01) |
|---|---|---|---|
| 1 | 108/136 | 132/136 | 136/136, equivalent |
| 2 | 368/368, equivalent | | |
| 3 | 549/646 | 551/646 | n/a |
| 4 | 1035/1118 | n/a | 1042/1118 |
| 5 | 1397/1457 | 1455/1457 | n/a |

Device 5's "answers kept" figure is its first draft; two repairs then lowered it to 1448 and 1397, for about 1.5 M
tokens, half the trial. Most of what remained on devices 3 and 4 was value scaling; with scaling set aside by hand
in a regrade they reach 645/646 and 1116/1118. The check after 01 to 03 was the 2026-11-30 rerun below: ten generated
devices at `0fd81e0`, all ten drivers equivalent, emulator only. Kit-side findings with timings are in the owner's
private pilot report (`~/bench/pilot-20261127/reports/findings.md`).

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

### analysis-front-end, ticket 01

[PR 54](https://github.com/cam-berger/generative-driver/pull/54) (`6404f18`), merged 2026-12-05, seeds every handler
that a vector table names, not the reset handler alone (V1, V2).
[PR 81](https://github.com/cam-berger/generative-driver/pull/81) corrects the script and adds the test with the real
Ghidra (V3). The script set the decoder's context for each handler, which Ghidra refuses where an instruction stands
already. So it ended at the first handler that code read before had reached, and no handler after that one got a
function: no decompiled code, and no entry in the index that a worker reads first. The helper still answered `ok`, and
nobody was told. CodeRabbit had named the cause in its review of PR 54; it was confirmed on 2027-01-01, and the owner
chose to correct it in a pull request of its own.

- What is seeded: every entry of a table that is not zero, is odd and points inside the image. An odd entry that points
  outside is left out and counted. The decision lists this for each table under `programs` (`vector_file_offset`,
  `load_base`, `role` `first` or `later`, `seeds`, `seeds_skipped`). The script is given the addresses of the tables,
  never those of the handlers, and finds the same handlers by the same rule.
- `SeedCortexM.java` sets the context only where no instruction begins. One that was read across the start of a handler,
  by code that ran past its own end, is undone, since the table says where the handler begins. Nothing behind the
  handler's first instruction is touched, since another function may stand right there (V3: seven handlers, four of them
  reached by other code first and one of these across its start).
- The kit analysis looks for the decision's handlers in its export. Those without a function are
  `handlers_without_function` in the event `kit_analysis.finished`, in the stage's notes and, if there are any, in the
  single worker's `TASKS.json` (V4). `reported` says in the first two that a script ended with an error (V5).

Evidence: Ghidra 12.2 on public firmware, no device and no model. With the old script the analysis of INAV 7.1.2 had no
function for 46 of 52 handlers on the MATEKF722 and for 51 of 56 on the MATEKH743, though the instructions of all but
one stood in the listing. With the new one it lacks none. Four images of Betaflight 4.3.2 lacked none before. What this
changes for drivers is not measured.

Limits. An ELF gets no such comparison: the kit reads no vector table from it. The inventory of task mode is not told of
a missing handler. The workstream's other tickets stay open, from
[ticket 03](../docs/adr/analysis-front-end-03-firmware-file-formats.md), which now holds its terms and rules.

### analysis-front-end, ticket 02

[PR 54](https://github.com/cam-berger/generative-driver/pull/54) (`6404f18`), merged 2026-12-05. `image_map_check`
scans past the first 64 KiB for later vector tables at 128-byte alignment and reports one only when it is coherent
with the best mapping; a sparse table is listed under `later_candidates` and seeded only when the operator names it in
`vector_tables` (P1 to P5).

### honest-ledger, ticket 01

[PR 55](https://github.com/cam-berger/generative-driver/pull/55) (`602e19d`), merged 2026-12-05. `counts` adds
`condition_not_met`, `condition_not_observed` and `unobservable_listed`, `untested` names the three kinds apart, and
the dashboard shows the counts (H1 to H4). The verdict is unchanged; ticket 02 stays open in
[honest-ledger](../docs/adr/0016-the-verdict-says-what-was-tested.md#workstream-honest-ledger).

### test-noise, ticket 01

Half resolved. The `ResourceWarning` from `probe.py` went with the register model family (`c0d4181`). The
`ConnectionResetError` tracebacks of `tests/test_device_sessions.py` remain and are now an open note.

### serve-over-http

[PR 58](https://github.com/cam-berger/generative-driver/pull/58) (`5530c73`), merged 2026-12-13. Two parts: `serve`
speaks Streamable HTTP, and the server it starts earns the driver's evidence ("verified serving"). The text of both
removed files is at `2e149be` under `.scratch/serve-over-http/`.

Serving, Behaviours H1 to H5 in `tests/test_serve_http.py`:

1. `serve` takes `--transport stdio|streamable-http` (default `stdio`), `--host` (default `127.0.0.1`), `--port`
   (default 8000, 0 for a free port) and `--token-env NAME`. Over HTTP it opens the same one session and serves the
   same tools at `http://HOST:PORT/mcp`, written to standard error as `serving URL`.
2. Any host other than the loopback is refused before a session opens unless `--token-env` names a variable with a
   value; then every request needs `Authorization: Bearer <token>` and is otherwise answered 401.
3. Over HTTP the command ends on SIGINT or SIGTERM, lets a running call end and makes the one close. A server that
   cannot listen closes its session and exits 1.
4. A package's `README.md` gains "Use from an MCP client": a Codex `[mcp_servers.<server>]` table with
   `startup_timeout_sec = 30`, and the Open WebUI command and URL.

The server is the MCP Python SDK's low-level `Server`, because a package's tools are data with their own JSON schemas
(ADR 0010).

Verified serving. Decision of the user, 2026-12-06: what ships beside the driver earns the same evidence as the
driver, through the same pipeline, and no formal proof is asked of either. Its interfaces, which code and tests cite
by number:

1. **Served replay at emit.** `emit_check` also replays the probe record through the served path: the package's tools
   on a Streamable HTTP server (`device_mcp.serve_tools`, loopback, port 0, a fresh bearer token), called by the
   SDK's HTTP client, each call running in the child runtime over a checked copy with the sample's recorded
   transactions. Each sample's outputs, `ok` and transcript must equal the probe's. The result gains `served_replay`
   with `status` (`passed`, `failed` or `not_run`) and a reason; a failed one fails the check. A replay the served
   path cannot reproduce from the probe is `not_run`, named, never a pass: the probe's channel declares
   `resets_on_open`, or the probe's operation has preconditions.
2. **Fresh reuse over HTTP.** The configurator marks the reuse gateway `streamable-http`; the worker launch starts it
   on loopback with a per-assignment bearer token and gives Codex `mcp_servers.stage.url` and `bearer_token_env_var`
   in place of a command. The verdict's live operations then pass through the same HTTP transport, adapter and child
   runtime as `serve`.
3. `docs/extending-drivers-and-mcp.md` says which layers each check covers.

Not done: OAuth (a static bearer token covers a single operator), the SSE transport (deprecated in MCP), and the
configurator's reuse gateway module on standard input and output is unchanged as a command. Not covered: `serve`'s
managed-session bookkeeping, of which reuse exercises the run-assignment twin, not the same function.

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
receive ([modbus-rtu](../docs/adr/0017-a-standard-protocol-is-a-runtime-profile.md#workstream-modbus-rtu) ticket 03, the owner's choice). A `silent` row replays as no byte at all,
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

### test-speed, ticket 01

[PR 65](https://github.com/cam-berger/generative-driver/pull/65). The owner asked on 2026-12-21 for the suite to take
less time, by running tests in parallel or removing unnecessary and redundant ones. No ticket file was written: the
work was measured and built in the one pull request. No ADR.

Measured at `ea67567`: the serial suite took 9 min 12 s on Linux, of which the processor was busy for under 5 min,
and the Windows jobs spent 24 and 27 minutes testing (run 50655563729). There, the 76 tests of 5 s or more took 52% of
the time and the 985 under 1 s took 11%, so no removal of small tests could save much. Of the slow ones, eight whole
smokes of `tests/test_service_smoke.py` ran three scenarios over again for tests that read different facts of one run.

- `tests/parallel.py` runs the tests `unittest` discovers in `tests/` in worker processes, handing out one test at a
  time; a class or module with a fixture of its own goes to one worker whole. Workers default to twice the
  processors, as many on Windows. CI's "Installed package" jobs run it with `-v --durations 30`. Linux, 4
  processors: 1 min 33 s with 8 workers, against 9 min 12 s serial; every one of the 1,369 tests passes.
- A test that stood in for a module with `patch.dict(sys.modules, ...)` removed, on leaving, every module first
  imported inside it. Packages kept the removed copies, so a later `patch('generative_driver.x.NAME')` patched a
  second copy the code did not use. Two tests (`test_kit_analysis` 06-B3 index bound, `test_configurator`'s emit
  check the host could not run) passed only because alphabetical order imported those modules first; run after
  `test_acquisition_pipeline`'s USB tests in one process, the first failed. `tests/stand_in_modules.py` restores
  only the names it replaced; its 17 uses replace every `patch.dict(sys.modules, ...)`.
- `tests/test_service_smoke.py`: one smoke for each of the three shared scenarios, run once for its class
  (`PassingSmokeTests`, `KeptSmokeTests`, `FailingSmokeTests`), so eight smokes became three. Every test and assertion
  stays.
- The demonstration device of `tests/test_device_sessions.py`, used 58 times, polls for shutdown every 0.05 s, not
  every 0.5 s: its module went from 17.1 s to 6.7 s.
- CI tests a pull request's commit once, by its `pull_request` run, and a push only on `main`; a newer commit cancels
  a pull request's run in progress; a run can be started by hand; and a job stops after 30 minutes, not 60.
- On Windows the bound was the disk of the temporary folder, not waits or processors. With it on C:, 8 workers and 4
  gave the same test step (950 to 1,146 s, against 1,445 and 1,649 s serial), and tests ran up to 61 times slower than
  alone, the worst of them ones that only commit small SQLite databases in a temporary folder (`test_dispatch_record`).
  The Windows jobs now point `TEMP` and `TMP` at the runner's own temporary folder, on D: with the workspace: 618 s
  and 646 s for the runner's 1,377 tests (run 50754544005, `d229dcd`), the slowest test at most 4 times its serial time.
  Whole jobs went from 25 and 28 minutes to 11.5 and 12 on Windows, and from 10 and 11.5 to 3.5 and 4 on macOS.
- Under that load three tests failed on their own clocks. Two waits in `tests/test_service.py` for a run to reach a
  stage now allow 60 s (they end when the stage comes); the smoke test of a service that stops answering bounds the
  time after acquire and interpret by 15 s, not the whole smoke, with a 60 s run budget it must not wait for.
- On the owner's second ask the same day, to consolidate tests while keeping their intent, tests that check one rule
  with different data became one test whose table names each case as a subtest, and smokes that differed only in
  their setting became one. `KeptSmokeTests` runs its smoke with three operator homes and a `codex` on `PATH` (03-B4)
  and with the package copied to a folder that only `PYTHONPATH` names (03-B8), and holds 02-B12 from the deleted
  `tests/test_smoke_contract.py`; `SpentBudgetSmokeTests` holds 03-B6's spent budget and 03-B7's failing smoke, which
  hung in ground and now hangs in probe. 15 smokes became 11; on the Windows runners the four took 32 to 95 s each.
  Twelve tables replaced 25 tests: `test_dispatch_record` 01-B5, 01-B6 and 01-B10 for a run and a session,
  `test_client_interface`'s 03-B2 records with no fault (three), `test_line_replies`' value after a blank and line
  bound, `test_reply_shapes_checks`' 05-F7 prefixes before a length field, `test_shared_helpers`' 02-B1 digests,
  `test_configurator`'s runtime that cannot start or exits with an error, `test_rejection_framing`'s one-line
  rejection, `test_supplied_runs`' 06-B10 refusals and `test_engine_protocols`' toy store. 1,377 tests became 1,364.
  Left as they were: tests that look alike but check different rules (a scan of same-shape tests in one class found
  44, most of them such), and whole runs on different devices, which the runner runs side by side only as separate
  tests.

Left open: `STANDARDS.md`'s test command, which only the owner changes, still runs one process per module with
`xargs`; the slowness of `tests/test_configurator.py` on Windows is an open note.

### generality-eval, ticket 06

[PR 68](https://github.com/cam-berger/generative-driver/pull/68), merged 2026-12-24 (`89739c9`). The kit's own verdict
on graded runs, [ADR 0013](../docs/adr/0013-how-a-generality-claim-is-measured.md) decision 7. A run on a supplied
device ended with `"equivalence": "pending"`, and the rule that ends every other run (`_self_evidence`) was never asked,
so nobody could say how often it is wrong. Removed 2026-12-24, from `docs/adr/`.

- `progress` of a finished supplied run holds `own_verdict`, `{equivalent, basis, diff}`: the rule's answer over that
  run's records, asked after reuse, so no worker of the run sees it. Posting a verdict neither reads nor changes it (V1
  to V5). Grants that permit no function of the driver leave it null (V6).
- The supplied emit check states `verified_by` and `candidates` as the generic one does. `_verified_by` is the one
  rule for both, and `_judged` gathers the records for both verdicts.
- A run whose emit check did not state it, made by an earlier version, gets the same answer: the rule compares the
  package's probe bytes with the live probes in the run's events. So a service that starts on a run whose stages were
  done records it too, and a package in a format this version does not read leaves it null (V7).
- It never stops a run. Where a file of the run changed or cannot be read, `equivalent` is null, `diff` says why and
  the service log has the error (V8).
- Client interface version 6 (V9).
- `generality-eval/experiment/stored_verdicts.py` asks the rule over the graded runs a service holds, without a new
  run, and prints counts alone. The [experiment](generality-eval/experiment/results.txt) tries it on scripted runs.

Left open: no home of the benchmark was read, so the share of false claims among the runs already made is not known
here; whoever holds those homes can run `stored_verdicts.py` on them. The experiment also showed that the verdict
followed the order of the worker's probes, and not in the same way on the two paths: resolved in the next entry.

### generality-eval, after ticket 06: the record a package holds

[PR 69](https://github.com/cam-berger/generative-driver/pull/69), merged 2026-12-24 (`8b8de84`). A package holds one
probe record, and the kit's verdict rests on it. Emit took the newest record on the operator's binding and the first of
the newest probe or ground handoff on a supplied device, so the order in which a worker probed decided the verdict of a
right and of a wrong driver alike, and in opposite ways on the two paths. The user chose the rule on 2026-12-24.

- Both paths package the newest record of a function beyond the identity, and the newest of all only when no function
  was recorded (V10). `_packaged_record` chooses, and `_ran_function` says what a function is, there and in the verdict.
- The model is chosen as before: a function that an earlier model ran does not put that model in the package (V11).
- A worker that reads the identity before and after the functions gets a verdict on the last function, on both paths
  (V12). The [experiment](generality-eval/experiment/results.txt) now gives every order and both paths one verdict.

The change takes chance out of the verdict and removes no false claim: the wrong driver is "equivalent" in every order
too, so on a physical device more runs end "equivalent", those of wrong drivers among them. The stricter rule of
[ADR 0016](../docs/adr/0016-the-verdict-says-what-was-tested.md) would not refuse this driver either: its table makes
the model's mistake, so the device agrees with every row. A check from outside the kit tells the two drivers apart. A
package frozen before the change keeps the record it holds, so `stored_verdicts.py` can still count one as
`identity alone`. The evidence is scripted runs, no model, emulator or device.

### dead-code

[PR 70](https://github.com/cam-berger/generative-driver/pull/70), merged 2026-12-26 (`b9c9e48`). On 2026-12-25 the user
asked for a review of the codebase for simplification and readability, with the bitter lesson in mind, and chose the
first two of its changes: to remove the code that nothing reaches, and then to split `configurator.py` by moving code.
This entry is the first. What was removed is at `8b8de84`, and no run behaves differently without it.

- Four tools with their schemas: `usage_record`, `usage_summary`, `bus_prepare` and `image_map_check`. No stage offered
  them, the service did not call them and no guide named them. Interpret workers still run the script
  `image_map_check.py` in their workspace.
- The launch of a Claude CLI agent by `interpret_run` and the audit of its transcript by `interpret_collect`. The
  toolkit already refused that mode, so `interpret_run` only seals a workspace now, and `interpret_collect` needs the
  hash of the seal.
- The gateway's reading of `driver/model.json` in the package a worker names to `emit_test_live`. No package has held
  that file since [ADR 0010](../docs/adr/0010-a-package-is-data-in-one-format.md), and no stage offers the tool. The
  tool itself stays, for the command line.
- Helpers without a caller. One was a self-test of the checksum presets that nothing ran; it is a test now (D3).

Two tests keep it so: a tool that no stage offers needs a stated use (D1), and the device tools a stage offers are the
ones the gateway binds (D2).

Left open: `capabilities.bind_task` has no caller in the kit, only in tests.

### split-configurator

[PR 71](https://github.com/cam-berger/generative-driver/pull/71), merged 2026-12-26 (`ac047c5`), the second change the
user chose on 2026-12-25 (see dead-code). `configurator.py` held 3,705 lines, and a reader of one rule about a run had
to find it among all the others. The code is moved, not rewritten, and no run behaves differently. What is left in the
file is the life of a run: its start, the loop over its stages, its stop and resume, and the requests of its clients.
The rest stands in modules named for what they answer:

| Module | What a reader finds there |
|---|---|
| `run_store.py` | What is recorded about a run, and how it is read and written |
| `start_request.py` | What a start asks for, checked before anything of its run exists |
| `stage_preparation.py` | What a stage's worker is given |
| `worker_gateway.py` | What answers the worker's tool calls |
| `stage_check.py` | What a finished stage hands on |
| `device_evidence.py` | What the tool calls of a stage show about the device and the model |
| `emitted_package.py` | Which packages an emit hands on, and what a package's bytes say of its driver |
| `handoffs.py` | The notes on a handoff, and the check that nothing it handed on has changed |
| `verdict.py` | The tool's own verdict on the driver |

The kit tools the configurator runs for a run joined `tool_process.py` as `KitTools`, and what names a lease joined
`device_access.py`. A rule is a function that is given the store and whatever else it asks; a class stands only where
the service holds something as long as it runs. No module but the daemon takes a name from the configurator (S1); four
did so from inside their functions before.

A name that another module takes lost its leading underscore. What earlier entries call `_self_evidence`, `_judged`,
`_verified_by` and `_packaged_record` are `verdict.self_evidence`, `verdict.of_run`, `emitted_package.verified_by` and
`emitted_package.packaged_record`.

Four things are more than a move or a new name. `_start_new` is cut in two where it begins to record the run. The
handoffs a run accepted and the tool calls it started and finished are each read by one method of `RunStore`, where the
query stood in several places or the client's `result` was asked. The hash that names a lease and the search for a run's
cancel event each stood twice.

Left open: five functions are as long as they were, since cutting them is no move: `Controller._run` (291 lines),
`WorkerGateway._dispatch` (246), `Controller.call` (239), `stage_preparation.prepare` (215) and
`stage_check.check_stage` (188). `DeviceAccess` and `device_recovery` still take the controller's lock, operations and
closing flag from it.

A test older than the split is corrected with it: in `tests/test_dashboard.py`,
`test_reconnect_only_read_has_a_reply_deadline_without_retrying_the_owner` waited forever when a busy machine needed
more than 50 ms to reach the owner, and so held the pull request's first run on Windows until its limit. It did not
notice a client that asks twice either, and now does.

### warning-repair

[PR 72](https://github.com/cam-berger/generative-driver/pull/72), merged 2026-12-27 (`6c22df0`). On 2026-12-26 the
user asked that a warning of the last testing stage start a repair, and that the repair break no correct driver. The
rule and its six choices are [ADR 0019](../docs/adr/0019-a-testers-warning-starts-a-repair.md), accepted with the merge.
`warning_repair.py` holds the rule for both paths, and the configurator only takes the step it names. Tests
`test_warn_*`.

Three faults stood in the way and are corrected with it:

- After a repair a run went on with its latest revision, not with its best. A driver the run had finished now stays
  until a repaired one earns its place (W6 to W22).
- The calls of fresh reuse were saved for the whole run under the request ids the worker chose, so the second fresh
  worker of a run could be given the first driver's reading (W1, W4). Fresh reuse ran once in a run before this.
- The handoffs were read in the order of the clock. A clock set back in a repair made the driver before it the latest
  (W32). They are read in the order they were written, as `docs/client-interface.md` says.

No model ran. Left open: how often an interpreter takes up a true warning and refuses a false one.

### run-faults, tickets 07 to 09

[PR 74](https://github.com/cam-berger/generative-driver/pull/74). Three faults of the kit that runs with a model
showed: a worker that leaves the firmware's own names aside, a repair that starts from a model without operations, and
a right model that ends without a driver for want of a record. The owner asked for them on 2026-12-27 and approved the
three tickets as written on 2026-12-28. They keep the rule of [01 to 06](#run-faults-tickets-01-to-06). No ADR.
Evidence is scripted, on invented devices and scripted workers. The scripted runs that ended without a package at
`40a2a5c` end with one, on a supplied device and on an operator's binding, the path of a physical device. Removed
2026-12-28, from `docs/adr/`.

- 07, all five texts that a worker interprets a firmware by hold the owner's words: the names, help texts and log
  messages in the firmware are evidence, and decoding what the firmware decodes itself is part of the analysis. One
  sentence follows: what the code does decides. Two prompts now say that the passwords a worker must not read are an
  evaluator's (N1 to N3; the text stands once in `tests/worker_texts.py`).
- 08, a `model.json` that names no operation is no model (`device_evidence.absent_model`). The repair after a round
  that left none starts from the newest model with operations, or without one from the firmware, and
  `REPAIR_CONTEXT.json` alone says which. What the device did against that model stays in its feedback, and the notes
  of the round go on as the claims of a worker that did not finish (`unfinished_round.py`; A8 to A13, W44).
- 09, a live `interface_execute` that succeeds leaves the `interface-probe/1` record that `emit_package` needs, as
  `probe_run` does, and a stage hands on the newest of each operation. The owner's first choice was that the
  configurator runs `probe_run` before packaging. That opens the device once more after the workers are done, and needs
  a read beyond the identity, which not every model has. A record that the host cannot write takes nothing from the
  result of either tool, which says why it is missing (`record_error`); a write that the device confirmed stayed
  uncertain before, and stopped the run (V13 to V18).

Left open: whether workers follow the text of 07, which only runs with a model show. Count the rounds that decline
and the commands tied to the wrong task, before and after. If rounds still decline, the operator's statement of
authority over the firmware is the next step; it waits for the owner as before. Two limits are in the open notes.

### run-faults, ticket 10

[PR 76](https://github.com/cam-berger/generative-driver/pull/76). A console can ignore a request and still send the echo
and the end of its reply: the prompt, a delimiter or a completion line. A driver that took these for an acceptance
reported an ignored write as done, and nothing sent it back, since one worker writes the table and the model. The owner
asked on 2026-12-31 for a ticket around a stricter check and approved it the same day with both choices as recommended:
every end of a reply counts, not the prompt alone, and an echo that a step does not declare is a defect. It amends
decision 4 of [ADR 0018](../docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md). Evidence is
scripted, on invented devices and scripted workers; no model ran. Removed 2026-12-31, from `docs/adr/`.

- The echo and the end of a reply alone read as `silent` (`behaviour.answer_of`). The engine marks such a reply,
  `end_alone`, in the transcript of an operation that failed on it and nowhere else, so the records of earlier packages
  still replay (D1 to D3).
- `behaviour_check` finds a driver that reports the same success for two accepted answers of the device, when one does
  not show what the request does in the other (D4, D5); a driver that takes the end alone for an acceptance where a row
  says `silent` (D6); and an echo that the step does not declare (D7).
- The model document, the interpretation skill and `CONTEXT.md` define `silent` by the same rule (D9). In a scripted run
  the wrong driver goes back to interpretation once, and the corrected one reports the ignored write as failed (D8).

The build made five points of the ticket exact. An end that says more than its rule names, such as `stored BUSY` for the
token `stored`, is an answer. Where another row with the same reply shows the effect, the device itself hides the
difference, and nothing is asked of the driver. A row is compared with rows that only another request can meet when none
that its own request can meet lists an effect. Replies and effects that differ only by the arguments for which their
rows are stated count as the same, each argument compared with its own value in the other row. A row must list each
state that takes an argument of the request; of fixed states one is enough, since which of them the request is for is
not known.

Limits. A line other than the echo that the device prints either way is not known as such. Where neither row lists an
effect, only the end alone is known, so a driver that takes `BUSY` for `OK` passes. `up_to` names no end. Between rows
stated for different arguments, a code that equals an argument in both is taken for it, while words that follow the
argument, such as `OFF` for `0`, and a check of the reply that the model does not declare count as another answer until
both rows are stated for the same ones. A row that the table lacks is found only behind an undeclared echo, or by
`qualify`. A defect starts one repair in a run; if it stands afterwards, the run notes it and its verdict stays the
same.

Left open: a driver that requires the confirmation reports an ignored write as failed, so its effect stays uncertain and
a run on the operator's binding stops. Ticket 11 settles refused writes alone. Two other ways to drop a command are in
the open notes.

### run-faults, ticket 11

[PR 77](https://github.com/cam-berger/generative-driver/pull/77), corrected by
[PR 78](https://github.com/cam-berger/generative-driver/pull/78). One write that the device refused left an uncertain
effect. Every later write of its stage was refused, and on the operator's binding the run stopped until the operator's
statement. The owner was shown three options on 2026-12-31 and answered "trust then check it": a declared rejection
settles the effect when the configurator's own readings show that nothing changed. That is decision 6 of
[ADR 0011](../docs/adr/0011-what-leaves-an-effect-uncertain.md). On 2027-01-01 the owner named two gaps of PR 77, and
PR 78 closes both. A refusal settles also when the device held the requested state already, and a refused request may
be sent again once the device accepted another write. Evidence is scripted, on invented devices and scripted workers;
no model ran. Removed 2027-01-01, from `docs/adr/`.

- `behaviour.WriteCheck` reads every state that the operation's rows list as an effect, before a write and again after a
  refusal. `probe_run`, `interface_execute` and the generated tools of a run use it, and the result holds its report as
  `rejection` (W1 to W4). A package holds no table, so the configurator takes the one it accepted with the package's
  model (`device_evidence.accepted_table`). The fresh worker is told neither the table nor the report.
- `dispatch_outcome` clears a settled refusal, and `dispatch_record` keeps its request by run, stage and revision: the
  same one is not sent again in that stage, also when the stage is resumed, and may be sent after a repair (W5). The
  record forgets the refused requests when the device accepts a write or an actuation, when an uncertain effect is
  resolved and when the client attaches another device. On the operator's binding a run now reaches its verdict after
  refused writes in probe, ground and fresh reuse (W6).
- A write that the device refused and carried out all the same is a difference from the model, which holds the
  readings. A model that calls the acceptance a refusal goes back to interpretation once, and the corrected one
  completes the run (W3).
- A `rejects` row of a write can be named and marked when its refusal can be settled. For the others `behaviour_check`
  gives the reason (`unsent`).

The build added a reading before the request, which the ticket did not ask for. With the reading after it alone, a right
model is sent back when the device already held the requested state, and a device that stores the nearest value it
allows and answers with an error passes for unchanged. Where the requested state was there already, the readings settle
the effect but do not tell a refusal from an acceptance: the report says `already_there`, and a `rejects` row that the
call named gets no mark. A probe of several samples reads before each, so a later sample that the device refuses can
be settled too. A `rejects` row that lists an effect leaves the write uncertain.
A connection whose opening resets the device stays open after a refusal, since opening it again puts the states back.
A reading shows a requested value also in another form: hex digits in the other case, and a fraction to the digits of a
32-bit float. A row that gives a number to a text output, or the reverse, leaves the write uncertain.

Limits. The check is as good as the table: it misses a change that no row lists, that no read reports or that comes
only later. The effect still stays uncertain when a state cannot be read, for example while the device runs, and when
no row is stated for the argument that selects where the value goes. A refused actuation stays uncertain whatever the
readings say. A request that was refused for a moment only, as a busy device does, or under another development
condition stays blocked until the device accepts another write or actuation. The kit's own verdict counts a refused
call of fresh reuse as failed, as it does a refused read.

Left open: an ignored write stays uncertain, as was recommended to the owner, since the device may still be at work on
it. So does a refusal of a later exchange, since the device can hold a part of the write back. After either, a worker
can have a supplied device replaced within its stage since ticket 12. A managed session and `serve` have no table, so a
refusal still stops them. Testers are still told never to send a write to provoke a refusal, so most `rejects` rows of
writes stay `not_tested`.

### run-faults, ticket 12

[PR 80](https://github.com/cam-berger/generative-driver/pull/80). Ticket 11 rightly leaves a write uncertain when the
device refuses a later request of the call, or ignores the write. Where a task takes several requests, one such write
still blocked every later write of its stage, and the configurator replaced a supplied device for it only after the
worker had ended. On 2027-01-01 the owner asked that a worker can have the device replaced within the stage, with a
small limit, no wider rule for refusals and no change on an operator's binding. The owner then approved three
replacements for each stage, fresh reuse included. That is decision 7 of
[ADR 0011](../docs/adr/0011-what-leaves-an-effect-uncertain.md). Evidence is scripted, on invented devices and scripted
workers; no model ran. The ticket had no file of its own.

- The worker of `probe`, `ground` or `reuse` calls `replace_device` while a write or an actuation is uncertain
  (`device_recovery.for_worker`), and its next write goes to the new device (R1). Only a run on a supplied device that
  may write or actuate has the tool (R3). It is the configurator's own: no package holds it, and both tool servers list
  it beside the tools they had (R9).
- One transaction records the new session and binding, the binding of the worker's assignment, the lease, the settled
  effect and the event `emulator.recovered`, and forgets which requests the old device refused (R2).
- The run's events hold the count. So an attempt that fails counts, a resumed stage goes on counting, and a repair
  starts a new count. The replacement after the worker has ended is not counted (R4).
- The tool refuses while nothing is uncertain, and for an effect that is not the model's fault (R5). The refusal of a
  write names the tool, and how many replacements are left, only where the tool would work. A provider that refuses, a
  receipt that is not verified, a commit that fails, and a run or a call that is cancelled or out of time settle
  nothing (R6).
- The journal of device calls that `ground` reads and the calls that a repair gets say where the device was replaced
  (R8). The client interface is version 8, since `replace` can now come while a worker runs (R7).

The build settled two points that the design left open. A generated tool of the same name keeps the name, and fresh
reuse of that package then has no replacement. A call of the tool replaces nothing when it was cancelled while it
waited for its turn, or has less than a minute left by then. A cancel of the run that comes before the commit leaves
nothing of the replacement recorded; one that comes later waits for the commit. The tool takes no request id, since a
second call after one that worked finds nothing uncertain.

Limits. Three is a judgement that no run has measured. What the earlier calls set is gone with the old device, and the
worker has to set it again. When the provider has replaced the device but the configurator could not verify or record
it, the run knows only the old session, so it stops for safety. The kit's own check of fresh reuse counts the write that
failed as failed, as before.

Left open: an operator's binding, a managed session and `serve` have no device to replace, so an uncertain write still
waits for the operator there. No client's provider was tried with `replace` during a stage.

### firmware-acquisition, ticket 01

[PR 79](https://github.com/cam-berger/generative-driver/pull/79), the first of the five steps of
[ADR 0020](../docs/adr/0020-one-reader-with-a-table-of-methods.md), which the owner chose to build on 2027-01-01: what
the readers of `acquire` got wrong is corrected before they are replaced. The ticket had no file of its own. Evidence is
scripted: no physical device was read and no model ran. Behaviours 01-A1 to 01-A9, in
`tests/test_firmware_acquisition.py`, `tests/test_firmware_formats.py`, `tests/test_stm32_*.py` and
`tests/test_kit_analysis.py`.

- **ESP32** (A1). `esp32_flash.applications` marks the application that the bootloader starts, by the rule of ESP-IDF
  v5.5: the newest valid entry of the OTA data, then the factory application, and past a slot whose image is missing or
  damaged. `acquire_flash` took the factory application or the first of the table, also on a device that had been
  updated. Of 20,000 random layouts 13,894 start an application, and there the rule agreed each time with a port of
  Espressif's code, which was written for the comparison only. In 7,259 of them the first choice holds no intact image.
  Where the application that starts was not read whole, no other one is handed on in its place, and the result says so.
  `chunked` reads the first 8 MB only, so this happens on a larger flash. `test_toolkit.py` expected the next
  application there and was corrected.
- **Every reading is confirmed** (A3, A4). The owner decided on 2027-01-01 that a reading which nothing confirmed is not
  `complete`. A flash is read until two readings in a row agree, five at most, and nothing is handed on otherwise. One
  reading of an ESP32 is enough while the stub of `esptool` runs on the chip, since the chip then sends a checksum. In
  the comparison above, one byte that was read wrong and not noticed gave another application 1,036 times.
- **STM32** (A3). All readings share 450 seconds, where one had 300. Under the `reset` grant the chip stays halted from
  the first reading to the last. One more launch is to start it again, and `returned_to_application` says whether it
  did. A reset between two readings would let the application run, and one that counts its starts in flash would make
  them differ.
- **Files** (A5, A6). `acquire_firmware_artifact` hands on the bytes that an Intel HEX, S-record or UF2 file places, and
  keeps the file beside them. A file that is malformed or cut short is refused and nothing is written. The parsers had
  never been called, and three faults in them came to light. The start address of a type 3 record is a segment and an
  offset. A gap above 1 MiB now separates two regions, since it refused every UF2 file that `picotool` makes for an
  RP2350. A file cut short between two records or blocks passed for a whole one. The blocks of a UF2 file are counted
  for each chip family, as a device counts them. An S-record file is refused where it holds fewer data records than it
  counts, as `srec_cat` does. GNU `objcopy` writes no count, and then a lost line goes unnoticed. A start address of
  zero counts in Intel HEX and not in an S-record, since GNU `objcopy` writes one into every S-record file, and zero
  where it knows none.
- **One record** (A2, A7, A9). `firmware_readout` writes `firmware-readout/2` for the three readers. `TASKS.json` gives
  the interpret worker, under `acquisition`, what the record says of the device and of the image. Nothing it gets names
  the source.
- **The load address** (A8, and F6 of analysis-front-end ticket 03). The kit analysis decides a raw image at the address
  that was recorded, also one whose vector table stands behind a loader, as on an RP2040. Where no Cortex-M vector table
  fits that address the map check decides as before, and the reason names the address.

Limits. Four things that the flash does not show can change what an ESP32 starts: a pin that selects the factory or the
test application, the fuses of a bootloader with anti-rollback, the kind and revision of the chip, which the bootloader
compares with the image, and a bootloader built to start images unchecked. In an image without a SHA-256 a wrong byte
outside the data of its segments can go unnoticed, as it does in the bootloader. Of several applications in a flash only
the one that starts is handed on; the record names the others. An ESP32's flash given as a file is not unpacked.
Interpretation of a supplied device gets its client's file unconverted. Ticket 02 changed these three for the sources
that a run lists and for a supplied device.

Left open: tickets 02 to 05, and F7 and F8 of analysis-front-end ticket 03 for AVR and MSP430 files.

### firmware-acquisition, ticket 02

[PR 82](https://github.com/cam-berger/generative-driver/pull/82), the second of the five steps of
[ADR 0020](../docs/adr/0020-one-reader-with-a-table-of-methods.md): a run lists where its device's firmware may be had,
and the configurator reads it before the first worker starts. Evidence is scripted, with stand-ins for `esptool` 5,
`espefuse` and ST's program, and files. The reading of an ESP32 was also tried by hand with the real `esptool` 5.7.0 on
Espressif's emulator: 4 MB came out as they were loaded, and each fuse that protects the flash ended the reading. No
physical device was read and no model ran. Behaviours 02-S1 to 02-S13, in `tests/test_firmware_sources.py` and
`tests/test_stm32_probe_runs.py`.

- **The request** (S1, S3). `firmware_sources.py` checks the list and refuses a wrong source by its number and key. A
  file keeps the hash that it has at the start, and an STM32 the command of ST's program that is configured then. A
  damaged file is refused at the start, and so is a part of an ESP32's flash that ends before the application that
  starts. A port is leased under the key of a binding with the same port. Runs that read through a debug probe share
  one lease, whichever probe they name.
- **The reading** (S2, S4 to S7, S12). `firmware_reading.py` tries the sources in order and stops at the first complete
  one. Each is one call of `read_firmware_source` in a process of its own, which the limit of a worker's tool call does
  not reach. A flash is read in blocks of 1 MiB, and each is confirmed and kept before the next one is read. A launch
  that failed is made once more, at 115,200 baud for an ESP32. `esptool` 5 is needed, since 4 names its commands
  otherwise.
- **The fuses say whether an ESP32 is protected** (S4). A list of chip names stood in front of them. It refused every
  ESP32-C5, C61, H21, H4 and S31, and packages that hold flash, such as ESP32-C6FH4, whatever their fuses said. The
  rule now reads the fuses alone. It was right about each text that `espefuse` 5.7.0 printed for 13 kinds of chip,
  fresh and with one fuse burnt. The fourteenth kind, the ESP32-E22, is refused, since no fuse for its flash encryption
  is printed.
- **After a stop** (S5). A cancel, a shutdown or a spent budget ends the process, and the configurator then returns the
  chip to its application. A worker's tool call that was stopped left an STM32 halted. A resumed run identifies the
  chip again and reads what is missing. ST's program names no id of a single chip, so an STM32 is read anew.
- **What the workers get** (S8 to S11). The acquire worker learns the number, the reader, the state and the reason of
  each source, and never the connection. Interpretation gets every intact application of an ESP32's flash:
  `image.bin` is the one that starts, and the others are `program-0x<offset>.bin`.
- **Files** (S9). An ESP32's flash in a file gives the same programs as the chip. A file that `esptool merge-bin` wrote
  ends with its last image, and as HEX or UF2 it begins where the first one does. So an application counts where its
  image is intact, also when its partition goes on behind the end of the file, and every region of a file counts as part
  of the flash. This was tried with 16 files of `esptool` 5.7.0. A file that also fills memory behind 128 MB is no
  flash of an ESP32. Interpretation gets each region of memory that any other file fills: one is `image.bin`, and the
  others are `region-0x<address>.bin`. Before, the record only named these.
- **A supplied device** (S13). The owner decided on 2027-01-01 that a client's file in Intel HEX, S-record or UF2 is
  converted. Interpretation gets the bytes that the file places, and `TASKS.json` their load address. A damaged file is
  refused at the start.
- **Replaced.** With a `debug_probe` in its binding a run gave the worker the tool `acquire_stm32_flash` and filled in
  its arguments. The probe is now the last source of the list, also of a run that an earlier version started and that is
  resumed, and `debug_probe.py` is gone. The tool stays, as `acquire_flash` does, until a row passes its tests
  (ticket 03), but no run assigns it.

Choices that the ticket left open. A source names a port and no USB id. A size that the source gives is read as it is,
also where the chip reports another. In a run that lists sources `acquire_classify` reads no flash, so that only listed
ports are tried. Without listed sources the acquire worker reads an ESP32 on the run's own port, as before.

Limits. A device that updates itself between a stopped reading and the one that goes on can leave blocks of two
versions. An application mixed from both is damaged and is passed over, but the OTA data can be of the older one.
Without the `reset` grant an STM32 runs on while it is read. An ESP32 with secure boot is not read, also where its
flash could be. A file of bare bytes counts as a flash from its first byte on, so one that is made to be written at
0x1000 is handed on as one image.

Left open: tickets 03 to 05.

## Removed earlier

- 2026-12-20, pull request 64: every `spec.md`, every `issues/` folder and the map of plans left `.scratch/`. Open
  tickets moved to `docs/adr/`, beside the decision records; an open spec became the workstream section of the record
  it builds, or part of its tickets; finished ones are the entries above. The files as they were are at `2e149be`.
- 2026-11-18, `0ccf750`: the benchmark's workstreams (`benchmark-baseline`, `benchmark-lifecycle`,
  `benchmark-review`) and the effect-labels spec left with the benchmark. Their text is at `0ccf750^`.
- 2026-11-19, `7a3e170`: the kit-fixes and untangle Runs. Their text is at `7b53448` under `docs/features/`.
