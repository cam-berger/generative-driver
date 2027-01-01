# Open notes

Status: needs-triage

Findings noticed while building and left unfixed, gathered from the finished Runs and workstreams in
[../resolved.md](../resolved.md). Each names the Run or workstream it came from. Every note was checked against the
tree on 2026-12-10 (`e8f30b7`): notes whose code was fixed or deleted were dropped, duplicates were merged,
and line numbers are today's. A note marked "not re-checked" describes a run or a timing that reading the code cannot
confirm. The original notes are in Git history: kit-fixes and untangle at `7b53448` under `docs/features/`, the others
at `e8f30b7` under `docs/features/<run>/noticed.md`, `.scratch/open-notes/`, `.scratch/unobserved-conditions/noticed.md`
and `.scratch/test-noise/`.

## Documents

- `docs/client-interface.md:5`: the document gives `call(method, params, home)` and names neither the options
  `autostart` and `read_timeout` of `call` (`src/generative_driver/client.py:339`) nor `GENERATIVE_DRIVER_HOME`, which
  `default_home()` reads (`client.py:205`). Its list of replies without `error` leaves out the one `call` gives with
  `autostart=False` when the service is not reachable (`client.py:373`). (untangle, kit-fixes)
- `docs/client-interface.md:196`: "saved candidates" of the replay executor are named but never defined. (untangle)
- `docs/codex.md:8`: the guide tells the user to run `codex --version`, though another program of that name may come
  first on `PATH`. The guide warns of this; `doctor` never runs a `codex` it finds on `PATH`. (kit-fixes)
- `docs/codex.md:75` and other guides say "the kit" where the code says "the tool". (package-format)
- `docs/extending-drivers-and-mcp.md:150`: the evidence kinds to label still include "native reference calibration",
  a term of the benchmark that left this repository. (untangle)
- `docs/setup.md:136`: a run that was queued or running is said to be blocked after a restart until it is resumed.
  The code keeps three earlier exceptions in which the run completes or fails without the operator. Not re-checked.
  (dispatch-outcome)
- `CONTEXT.md` has no row for "managed session", which the SDK and the guides use. (package-format)
- `STANDARDS.md:26` says a worktree links `.venv` to the main checkout's environment; worktrees since have made their
  own with `uv sync --extra dev`. It also says the serial suite takes about 13 minutes, where the untangle Run measured
  about 224 seconds (not re-measured). The file is the owner's to change. (package-format, untangle)
- `plugins/generative-driver/.codex-plugin/plugin.json:3`: the checked-in plugin keeps version `0.1.0`, and its
  `.mcp.json` passes no plugin build to the server, so `doctor` reports `unchecked` for a server started from it.
  (kit-fixes)
- `src/generative_driver/resources/docs/INTERFACE_MODEL.md:265`: a precondition's `id` is said to be unique in the
  operation; the engine also refuses an empty one (`src/interface_runtime/engine.py:421`). (package-format)
- `src/generative_driver/resources/toolchain/tools.json:659`: `acquire_register_sweep` still says "Class 4 only".
  Nothing interprets a sweep now. The input schema of `emit_package` gives `name` and `version` without a length, so a
  worker learns the limits (256 and 64 characters, at least one) only from the refusal. (package-format)

## Source

Paths are under `src/generative_driver/` unless they say otherwise.

- `_toolchain/acquire.py:51`: `acquire_firmware_artifact` tests `os.path.isabs`, which on Windows before Python 3.13
  takes a path without its drive as absolute. `acquire_stm32_flash` uses `Path.is_absolute`, which does not.
  (stm32-acquire)
- `_toolchain/acquire.py:186`: with `chunked`, `acquire_flash` reads 8 MB whatever the size of the flash. An
  application behind them is not handed on, and what the chip sends for addresses behind a smaller flash is kept as if
  it were flash. Ticket 03 of `firmware-acquisition` takes the size from the chip. (firmware-acquisition)
- `_toolchain/acquire.py:379`: `acquire_stm32_flash` catches an exception inside the read and returns it as a failed
  read, so no traceback reaches `daemon.log`. A `service_log.caught` in that catch would keep it. (stm32-acquire)
- `_toolchain/firmware_formats.py:153`, `_uf2`: a UF2 file may hold programs for several chip families, each from the
  same address. Such a file is refused as overlapping; it should give the program of the device's family.
  (firmware-acquisition)
- `_toolchain/firmware_readers.py:286`, `esp_protection_state`: an ESP32 with secure boot and without flash encryption
  counts as protected and is not read. Its flash can be read unless the chip is in Secure Download Mode, which is
  asked before. Ticket 03 writes the rule for a protected chip into the row. (firmware-acquisition)
- `_toolchain/firmware_source.py:155`, `unpacked`: a file of bare bytes counts as a flash from its first byte on. Some
  projects publish the flash of an ESP32 from its bootloader on, to be written at 0x1000. No partition table stands at
  0x8000 of such a file, so it is handed on as one image. An application image at its first byte, and a table at 0x7000,
  would tell it from others. (firmware-acquisition)
- `_toolchain/interface.py:42`: `unknown_format` only passes on to `format_refusal`. (package-format)
- `_toolchain/interface.py:24`: `RUNTIME` is the folder of `interface_runtime`; `replay.py:22` defines another
  `RUNTIME`, the text `'replay'`, so one name stands for two unrelated things. (untangle)
- `_toolchain/interface.py:492`, `_check_copy`: when the replay fails, `emit_check` returns before it compares
  `README.md` and `mcp.json`, so an edited rendered file is not named beside a failed replay. (package-format)
- `_toolchain/interface.py:677`: `model_qualify` has no `@core.tool` decorator, unlike its neighbours, so its calls
  leave no event. (package-format)
- `_toolchain/interpret.py:304` and `:319`: the interpret seal and the result of `interpret_run` still carry
  `schema_document`, which is always `INTERFACE_MODEL.md`. (package-format)
- `_windows_worker.py:56`: the Windows launch wrapper reports only the message of a launch that failed; the service's
  log gets no traceback for it. (kit-fixes)
- `agents.py:398`: a line a worker writes to standard error is saved but not passed on as an event, so
  `status.worker` shows no sign of life for a worker that writes only there. (kit-fixes)
- `agents.py:250`, `reported_version`: a run launches its configured command once more with `--version`, beside its
  first worker each time it is set going. A command that is not the Codex CLI may not expect that launch. A worker
  that ends before the answer has its result wait for it, at most 10 seconds, and a command that changes while a run
  is going is seen only at the next resume. (run-faults)
- `agents.py:403`: the two event shapes from which a runtime's own reason is kept (`error` with `message`,
  `turn.failed` with `error.message`) are from third-party references of `codex exec --json`; no event file of a
  real runtime was at hand. An event of another shape changes nothing. Not re-checked. (run-faults)
- `cli.py:83`: `setup` prints a raw traceback when the output folder holds something it did not generate
  (`ValueError`). A one-line message would tell the user what to do. (kit-fixes)
- `client.py:290`: on macOS the service socket is `<temporary directory>/gd-<20 hex>/owner.sock`. With a temporary
  directory longer than about 68 bytes the path is too long for a Unix socket, and the service cannot start. Each home
  also leaves an empty `gd-<identity>` folder there: the service removes only the socket (`daemon.py:165`). (kit-fixes)
- `client.py:182`, `code_identity`: a client refuses a service started from other source bytes, so an edit to any
  source file during a test run fails the tests that start a service. Two builders in one worktree can fail each
  other's whole run. (package-format)
- `client_interface.py:16`: `device_errors` is `device_client.descriptor_errors` under a second name, and `help()`
  shows it as `descriptor_errors`, a name the interface does not offer. (untangle)
- `start_request.py:141`: the form of `evaluation_token_sha256` is checked only for a run on a supplied device. A run
  without one keeps any value given under that key, unchecked. (untangle)
- `configurator.py:108` and `:118` and `device_recovery.py:27`: the reasons with which a stage stops for an uncertain
  effect still say "operator reconciliation". They are not the refusal of a dispatch, so the dispatch-outcome Run kept
  their texts. (dispatch-outcome)
- `device_evidence.py:328`, `stage_preparation.py:138`, `stage_check.py:85` and `device_first.py:48` name
  things "contract" against the wording rule of `STANDARDS.md`: `model_contract`, `candidate-task-contract/1` and
  `executable_model_contract`. (package-format)
- `configurator.py:115`: a stage whose differences find no repair left notes "continuing with best revision". The run
  goes on with the latest one or, in the repair of a finished driver, puts that driver back. Tests pin the text.
  (warning-repair)
- `configurator.py:407`: when `resume` finds an integrity fault on a cancelled run, it calls
  `RunStore.state(run_id, 'blocked', ...)`, which changes nothing while the run is cancelled. The run stays `cancelled`
  and no event records the fault. (kit-fixes)
- `start_request.py:53`: `start` checks `budget_seconds` and not `max_revisions`. A value that is no number fails the
  run in its first stage, with the error of `int()` as the reason. (warning-repair)
- `start_request.py:81`: `_configured_executors` raises on a `config.json` that is not valid JSON or not an object. A
  `start` is then refused with the bare `JSONDecodeError` or `AttributeError` text, which does not name the file.
  (kit-fixes)
- `configurator.py:555`: a run whose budget runs out during a stage has that stage accepted first and is blocked
  before the next, so a resume does not repeat the stage. Not re-checked. (stm32-acquire)
- `configurator.py:821`: a failed cleanup before the verdict no longer keeps the binding's lease; the event
  `cleanup.failed` and the log entry are the only trace. (dispatch-outcome)
- `stage_preparation.py:193` and `supplied/stages.py:388`: an interpret stage is prepared inline, with no deadline, so a
  preparation that hangs holds its run. Each makes a `gd-candidate-*` workspace in the system temporary directory, and
  each interpret task a `gd-task-*` one (`interpret_tasks.py:450`); nothing removes them. (kit-fixes)
- `stage_check.py:187`: the emit part keeps its own success condition for `emit_check`. (dispatch-outcome)
- `worker_gateway.py:129`: the refusal of a `condition_id` says "sampled-sensor", a device family the tool no longer
  knows. The texts a worker gets on a supplied device call it "the provided emulator" and "the emulated device"
  (`supplied/stages.py:26` and others), and the approval for such a run is the value `emulator` (`mcp.py:90`, `cli.py`,
  `docs/setup.md`, `docs/client-interface.md`). The tool's term is "supplied device"; renaming the approval changes the
  client interface. `mcp.py:14` says `driver_doctor` checks "optional analysis and emulator tools", and `doctor`
  reports no emulator. (untangle)
- `configurator.py`: the service sends `release` to a supplied device whenever the run's worker ends, also when the
  run only stops and can still be resumed. `docs/client-interface.md` says so, and a client must expect `release`
  before the run is over. Not re-checked. (untangle)
- `configurator.py`: after a restart, a blocked run that is not uncertain holds no lease on its binding, although a
  read of its worker may still run in a child of the stopped configurator. Decision 3 of ADR 0011 widened this to a
  run granted `write` or `actuate` with no pending effect. The reviewer named it as worth the owner's eye. Not
  re-checked. (dispatch-outcome)
- `device_evidence.py:421`, `absent_model`: a device-first interpretation that leaves no model reads the device again
  on its repair, read-only as before. (run-faults)
- `device_evidence.py:94`, `_probe_records`: a stage hands on the newest record that `interface_execute` left of each
  operation. An operation can repeat the identity's request for one value of a parameter and ask for something else
  with another. When a worker calls it last with the first value, the older record, which ran a function, is not
  handed on, and the verdict can rest on the identity alone. The newest record of each distinct call would close
  this, for more inputs. `probe_run` is not affected: every record of its own is handed on. (run-faults)
- `interpret_tasks.py:165`, `:206` and `:341`: the workers of an interpretation that runs as tasks get decompiled code
  and tables of strings, and no image. Their briefs say that decoding the names a firmware stores encoded is part of
  the analysis, but they can do it only where the encoded bytes are in that code or those tables. The single worker
  has the image. (run-faults)
- `start_request.py:46`: a start on a supplied device may name `vector_tables` and `interpretation`. Both are
  checked and stored, and nothing on that path reads them: `supplied.stages.stage_options` hands on the two analysis
  homes only, and no kit analysis is made there. `docs/client-interface.md` promises `vector_tables` a use.
  (split-configurator)
- `start_request.py:48`: a start's `vector_tables` are put in one spelling, lower case with eight digits, also in the
  request that the run keeps, and `configurator.py:463` compares a repeated `request_id` with that request as it comes.
  An identical retry is therefore refused as "already used with different inputs" where an address was written in
  another way, as `0x8010000` for `0x08010000`. CodeRabbit found this in the review of pull request 54.
  (analysis-front-end)
- `daemon.py:122`: the service logs every refused request, so a client that polls `status` by a `request_id` that
  started no run adds one line to `daemon.log` per poll. (untangle)
- `daemon.py:125`: a reply that cannot be written as JSON, such as a result that holds NaN, raises `ValueError`, which
  the `suppress(OSError, EOFError)` around it does not catch. The request thread ends without a reply, and the client
  reports a lost reply. (kit-fixes)
- `dashboard.py:15` imports `equivalence_label` from `configurator`, which only passes the name on from
  `verdict_labels`. (untangle)
- `device_access.py:1`: the module doc still says "leases and dispatch records". The dispatches are now the dispatch
  record's. (dispatch-outcome)
- `device_access.py:102`: the `reason` of `device.recovered` says "confirm prior execution has stopped before
  reconciliation" also for a session with no uncertain effect, which needs no statement. (dispatch-outcome)
- `device_access.py:253`: the reply `invocation_pending` takes `uncertain_effect` from the owner's flag, not from that
  invocation's dispatch. (dispatch-outcome)
- `device_access.py:412` and `:420`: `worker_tool` checks the effect grant itself, and `_effectful` checks it again.
  Without the `reset` grant, a call on a device that resets when opened is refused with `_effectful`'s general
  sentence (`:146`), which does not name the grant. (dispatch-outcome, package-format)
- `device_access.py:443` and `:461`: `worker_tool` records the dispatch before `invoke_package` checks the package's
  copy. When the copy is refused or cannot be read back, the call ends as `tool.abandoned`, and a write stays
  uncertain although nothing reached the device. The dispatch-outcome Spec left the clearing out of scope (01-B10).
  (dispatch-outcome, package-format)
- `device_recovery.py:34` (`_generated`) and `:88` raise on a stored result that is truthy and no object;
  `diagnostic_faults` guards its own call. (dispatch-outcome)
- `device_recovery.py:174`, `reconcile`: when the device is replaced after the worker of `probe` has ended, the
  journal of device calls that `ground` reads does not say so. It does when the worker asked for the new device
  (`supplied/stages.py:664`, `record_replacement`). `ground` may take a setting that is gone for a fault. (run-faults)
- `dispatch_outcome.py:149`: `_outcome` imports `interface_runtime.faults` inside the function, so each reading of an
  outcome passes the import statement again. (dispatch-outcome)
- `integrity.py:33`: the hash of a directory lists its files in the order of `sorted(path.rglob('*'))`, and `pathlib`
  sorts Windows paths with letter case folded. The same files can hash differently on Windows and macOS, for example a
  folder that holds `NOTICE.md` and `case.json`, so a replay candidate recorded on one system would be refused on the
  other. `client.py:173` sorts the same way. Shown with `PurePosixPath` and `PureWindowsPath`, not run on Windows.
  (untangle)
- `resources/tools/workspace/ghidra_run.py:168`, `build_env`: the launch keeps Ghidra's settings in the workspace, so
  a processor extension the operator installed through Ghidra's own extension manager is not loaded by a run. It has
  to sit under the installation's `Ghidra/Extensions`. Not decided whether that should change. (run-faults)
- `resources/tools/workspace/ghidra_run.py:393`, `names_external_modules`: the Java property
  `ghidra.external.modules` is looked for by its name in the installation's `support/launch.properties` only. One
  that reaches the launch from text that file takes from elsewhere, a `${variable}` the launcher expands (Ghidra
  12.2) or a file of Java options a line names, is not seen, and an id of such a module is then refused before a
  launch that would accept it. A `.ldefs` file Ghidra would not load, in a `build` folder or an uninstalled
  extension, still counts, so its ids are let through to Ghidra. (run-faults)
- `resources/tools/workspace/image_map_check.py:64`, `find_vector_tables`, and `:91`, `later_tables`: a vector table
  counts only with a stack pointer from 0x20000000 to 0x30000000. A program of an STM32 that keeps its stack in the
  core-coupled memory at 0x10000000 is not found, also where the image's load address is recorded.
  (firmware-acquisition)
- `scripted_worker.py:57`: `_sha256` imports `digest` inside the function, though it comes from the tool's own
  `integrity` module. (untangle)
- `serve.py`, `serve`: the MCP server cannot be ended by a signal while it reads standard input, so the command ends
  the process itself after its one close attempt. A Ctrl+C on Windows was never tried, and the signal test is skipped
  there. A SIGINT or SIGTERM that arrives after `_session` opened the session and before the handlers are installed
  ends the process with the session open. (package-format)
- `setup.py:42`: `configure` reads `config.json` with `read_text()`, no encoding, and raises `JSONDecodeError` when it
  is not valid JSON. `doctor` names such a file, but the user must fix or remove it by hand. (kit-fixes,
  stm32-acquire)
- `setup.py:57`, `:107` and `:265`: three copies of the same atomic JSON write, in `configure`, `configure_program`
  and `_record`. (kit-fixes, stm32-acquire)
- `setup.py:290`: the result keys `build`, `replaced` and `replaced_build` are in double quotes, where `STANDARDS.md`
  asks for single quotes. (kit-fixes)
- `setup.py:457`: `doctor` takes `platform.platform()`, which on macOS runs `uname -p` and `file -b` from `PATH`: two
  programs the operator did not configure, whose answer can change with `PATH`. (kit-fixes, stm32-acquire)
- `supplied/_files.py:1`: the file holds two things, the finder of an artifact in a handoff and the writer of a
  stage's JSON files, against one responsibility per file. (untangle)
- `supplied/capabilities.py:1`: the module has a one-line doc only, because a probe worker gets the file as its rules
  file. `STANDARDS.md` names no exception. (untangle)
- `supplied/capabilities.py:6`, `read_mapping`: the check now says where a mapping file's bytes fail. Why the file of
  the benchmark's report failed is not established: the file was not at hand. Not re-checked. (run-faults)
- `supplied/stages.py:647`: `package-events.jsonl` is opened to append with no encoding, and `docs/client-interface.md`
  names this file for clients to read. (untangle)
- `tool_process.py:24`: the service looks whether a tool call's limit has passed only every 0.05 seconds, so a tool
  that ends just after its limit still returns its result. (kit-fixes)
- `src/interface_runtime/behaviour.py:106`, `_status`, and `driver.py:142`: a state test and a precondition compare a
  reading exactly. One that expects 21.9 is never met by a register of 219 that is scaled by 0.1 and reads
  21.900000000000002, nor one that expects `ABCD` by a `hex` output, which gives lower case, and no check says so. The
  effect of a row is compared by `_confirms`, which knows both. (run-faults)
- `src/interface_runtime/behaviour.py:340`, `row_call`: a device can confirm a write that it ignored. The row is
  `accepts` without an effect and is marked `agreed`, whether the device dropped the command or carried it out. An
  effect `{"observation": …, "becomes": {"unchanged": true}}`, read before the request and after it, would tell. It
  needs `interface-behaviour/2`; the reading before a write is there since run-faults 11 (`WriteCheck`). Equal readings
  give no mark when the observation already held what the request would have stored: the value of its parameter, or the
  one another `accepts` row of the operation lists. (run-faults)
- `src/interface_runtime/behaviour.py:547`, `_replies`: on a serial or TCP channel a row and an entry of `replies.json`
  (`qualify.validate_replies`) need at least one byte. A command that the device never answers has no valid row there,
  and the defect starts one repair that no table can satisfy. Where the receive rule is `exact` with length 0,
  `{"hex": ""}` could be the reply on every channel, as on USB today. The faults that qualification puts into a reply do
  not apply to such a step. (run-faults)
- `src/interface_runtime/contracts.py:18`: `operation_warnings` has no docstring. `UNDOCUMENTED` there has no
  caller outside its module but a test. (package-format)
- `src/interface_runtime/package.py:141`: for a manifest whose `name` or `version` breaks the rule, the check says "it
  holds exactly schema, name, version, drivers and files", which names neither the field nor the limit.
  (package-format)
- Line length: 328 lines under `src/` and 425 under `tests/`, in 76 files, are longer than the 120 columns
  `STANDARDS.md` allows; 63 are in `configurator.py`, whose longest is 172 (`:566`), and 283 in
  `tests/test_configurator.py`. (kit-fixes, untangle, package-format)

## Tests and evidence

- Behaviour IDs repeat across Runs: `test_01_B…` names of several Runs stand in `tests/test_cli.py`,
  `tests/test_doctor.py`, `tests/test_toolkit.py` (three `test_01_B6_…`, `:312`, `:385`, `:820`) and the STM32 test
  files (named `test_01_B<n>_stm32_…`), and `tests/test_service_smoke.py` has three `test_03_B6_…` of an earlier
  Run beside the package-format Run's. With the Specs in history only, an ID no longer says which Run it belongs to.
  (dispatch-outcome, package-format, stm32-acquire)
- Tests named for the benchmark: `tests/test_tool_process.py:159` (`benchmark_run`, and the test at `:810`),
  `tests/test_owner_generated_integration.py:132` and `tests/test_emitted_package_calls.py:46`
  (`BenchmarkPackageGateTests`). The tool knows no benchmark. (untangle, dispatch-outcome, package-format)
- About 85 tests of the tool's own behaviour left with the benchmark's tests in commit `23028c6`, by the owner's
  decision of 2026-11-18. Which behaviours now have no test was not checked. (untangle)
- No hosted job installs the hardware extras, so `runner.FtdiI2c`, the acquire tools that open it and a child's import
  of `serial` run only against stand-ins. (package-format)
- STM32CubeProgrammer has never been started by the tool, and no probe or chip was used. The output texts the tool
  reads come from ST's command-line page for version 2.23.0 and from the stand-in. A first read of a real chip is the
  operator's to run. (stm32-acquire)
- `tests/test_checkout.py:11`: the skip reason says "checkout contract". (untangle)
- `tests/test_cli.py` (`:51`, `:87`, `:90`, `:107`, `:121`, `:152`, `:167`, `:204`, `:219` and `:228`): ten child
  launches of `python -m generative_driver` get the inherited environment, not that of `tests/package_env.py`.
  (kit-fixes)
- `tests/test_client_calls.py:250` and `tests/test_supplied_runs.py:1294` wait until `status` leaves `queued` and
  `running` without waiting for `stopping` to be false. A benchmark test once failed on Windows after such a wait.
  Whether the code after each needs the worker stopped was not checked. (untangle)
- `tests/test_client_surface.py:272`, `tests/test_service_log.py:268` and `tests/test_supplied_runs.py:1091` patch the
  private `Controller._release`, and `tests/test_service_log.py` also calls `_release` (`:289`) and
  `device_recovery.reconcile` (`:340`). Tests write run rows straight into the home's database
  (`tests/test_service_log.py:220` and `:246`, `tests/test_run_status.py:144`, `tests/test_tool_process.py:172`), so a
  change of those names or tables breaks them. (untangle, kit-fixes)
- `tests/test_dashboard.py:149` has the sample reason `emit_test_live failed on the device (dispatch 9)`, which the
  verdict no longer says. (package-format)
- `tests/test_configurator.py` took 400 s of the 27 minutes the Windows 3.11 job spent testing `ea67567`, and 73 s on
  macOS 3.13 (run 50655563729). Single tests ran up to 75 times slower there, such as `DeviceRepairTests`'
  `test_unobserved01_C2_…` (15.2 s against 0.2 s), while tests that wait on a clock ran at about the same speed. Each
  call of `RunStore.db` opens a new SQLite connection and sets WAL. The runner's disk is most of the cost: with the
  temporary folder on D: instead of C: (`d229dcd`) its slowest tests ran 2 to 4 times faster in CI. Whether a connection
  for each call multiplies the flushes, on a Windows machine whose temporary folder is on a slow disk, was not
  measured. (test-speed)
- `tests/test_device_client.py:72` (`test_03_B8_daemon_thread_start_failure_…`) failed in one Windows job on each of
  2026-12-04, 2026-12-06, 2026-12-10 and 2026-12-19 (Python 3.13, 3.11, 3.11, 3.13), and passed in the other Windows
  run of the same commit each time. All four are alike: ten seconds, no ping answered, the thread that runs
  `daemon.serve` still alive. Holding `Controller` for 12 s before the endpoint opens gives the same failure on Linux,
  so the daemon thread lives and opens no endpoint for ten seconds or more; the logs do not say where it is held.
  Since 2026-12-19 the test fails there with what a ping raises and the stack of every thread. Not re-checked.
  (reply-shapes)
- `tests/test_device_sessions.py:27`: the demonstration device reads with `iter(self.rfile.readline, b'')`, and
  `socketserver` prints a `ConnectionResetError` traceback when a client resets its connection: twice in a run on Linux
  on 2026-12-10, and three `WinError 10054` tracebacks in every hosted Windows run as of 2026-11-19. The tests pass.
  Decide whether the test device or the tests change, then keep the output free of it. (test-noise, untangle,
  dispatch-outcome)
- `tests/test_dispatch_outcome.py:533`: the tests that a module holds no copy of a rule (01-B1, 01-B3, 01-B4) read
  that module's source, so they check the structure of the code and break when it is rearranged. (dispatch-outcome)
- `tests/test_distribution.py:3`: `Path` is imported and not used. (untangle)
- `tests/test_guides.py:33`: `GONE` is a case-sensitive substring check, so `'schema 2'` would match a lowercase
  "schema 2020-12"; `docs/extending-drivers-and-mcp.md` passes only because it writes "JSON Schema 2020-12".
  (static-path-removal)
- `tests/test_owner_generated_integration.py`: five of the Controllers it makes are never closed (`:19`, `:66`,
  `:121`, `:214`, `:307`). (dispatch-outcome)
- `tests/test_package_child.py:122`: `StartedOneWayTests` asserts that `serial` is not in `sys.modules`, but removes
  the module only after each test. In a run of the whole suite in one process with pyserial installed,
  `tests/test_cli.py` imports it first, and the class's first test fails; alone it passes. No hosted job installs
  pyserial. (unobserved-conditions)
- `tests/test_package_engine.py:105` still uses `interface-model/2-experimental` as one more schema the runtime
  refuses. (static-path-removal)
- `tests/test_service_lifecycle.py:318` covers a shutdown during a tool call that runs in a child process. No test
  seems to cover a shutdown while a call runs inline, as the calls of a run on a supplied device and of a device
  session do. Not re-checked. (kit-fixes)
- `tests/test_service_log.py:8` imports `re` without use, and `:348` reaches `emit_test_live` through the gateway by
  patching `STAGE_TOOLS`. (dispatch-outcome, package-format)
- `tests/test_service_repair.py:54`: the `finally` block uses `run`, which is assigned inside the `try` at `:27`. If
  `start` raises, the test fails with a `NameError` that hides the first error. (untangle)
- `tests/test_service_smoke.py:443`: the Ctrl-C test sends the interrupt a fixed 2 seconds after the probe folder
  appears and then waits 120 seconds. It times out when the test process itself ignores the interrupt, as one started
  with `&` by a non-interactive shell does, and it timed out once under load. Not re-checked. (untangle,
  package-format)
- `tests/test_supplied_stage_files.py:135`: `if __name__ == '__main__'` stands before the last test classes, so run as
  a script the file skips them. (untangle)
- `tests/test_tool_process.py:758`: the test of an `emit_check` that timed out failed once with `KeyError: 'rejected'`
  and passed in every other run. Not re-checked. (untangle)
- `tests/test_toolkit.py:414`: the test replaces the whole tool `acquire_datasheet`, not its network call, so it would
  not notice a change in that tool's result shape. (package-format)
- One full parallel run had four `FileNotFoundError` errors for a service's `service.json` in
  `tests/test_device_sessions.py` and `tests/test_mcp.py`, which looks like a race at the start of a service. It did
  not repeat. Not re-checked. (dispatch-outcome)
- To run one test by its name, `tests` must be on `PYTHONPATH` beside `src`. The discover command of `STANDARDS.md`
  does not need it. (dispatch-outcome)
- `uv.lock:172`: `cryptography` is still locked, as a dependency of `mcp` through `pyjwt[crypto]`. The tool no longer
  requires it, so nothing is wrong unless the lock was expected to drop it. (untangle)
- `tests/parallel.py` sets no limit on a test, so one that waits forever holds the whole run until the CI job's 30
  minutes are over, and only the stack printed at the end names it. `tests/owner_ipc_fixture.py:64` can still wait so:
  it dials its owner to end it, and the owner's thread is gone if a client hung up during the handshake. The same fault
  in `tests/test_dashboard.py` is corrected. (split-configurator)
