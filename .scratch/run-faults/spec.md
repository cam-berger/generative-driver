# Run faults: six tool faults a run of the owner's benchmark showed

Status: resolved (01 to 06). The owner approved the six fixes on 2026-12-19 ("Approve 6 fixes"), after asking
that each be stated for a physical device.

No ADR: no decision of the design changes; `docs/design.md` gains one sentence, on the absent model. Seams: toolkit
(`toolkit.call_tool`), supplied stages (`capabilities`, `observe_stage`), analysis kit (`ghidra_run.py`), agents
(`execute`, `reported_version`), configurator (the run's thread, `result`, `_outcome`, `_check`).

## Problem

The owner's firmware benchmark ran 30 emulated devices at `2e149be` and reported the kit's own faults beside the
models' errors. Six have a fix that is stated without the benchmark:

1. A worker that named a file that did not exist was answered with a Python error (`FileNotFoundError: [Errno 2]`),
   and the result had no `ok`.
2. The check of a capability mapping answered every decoding and parsing failure with one sentence, and a worker
   whose other parser accepted the file could not tell what to change.
3. A worker asked Ghidra for a language id the installed Ghidra lacks and learnt it from Ghidra's log.
4. A runtime that exited on its account's usage limit left only "Configured runtime exited with an error; inspect
   retained stderr"; its own message was in the worker's event file.
5. No run recorded the version of the runtime it launched (`.scratch/open-notes/noticed.md`, `agents.py`).
6. A worker that left no model was not sent back: a repair starts only from a difference found at probe or ground,
   and an absent model yields none.

## The rule each fix keeps

A fix is worded without a device, type or task of the benchmark; its failing test is built from an invented device
or a scripted worker in this repository; it gives a worker only what the kit observed itself, never an expected
value; and it changes what the kit can check or report, never what a worker is told to conclude.

## The two paths

A supplied run reaches an emulated device as a byte stream over TCP (`supplied/` stages). A physical device takes
the generic path: an operator binding, with probe and ground under the operator's effect grants. Fixes 1, 3, 4, 5 and
6 sit in code both paths share or are built on both. Fix 2 concerns a file that only a supplied run has.

## Interfaces

1. **Absent input.** `toolkit.call_tool` answers for the inputs listed in its table: a path argument of a tool that
   must name something already written. A call that names an absent one is refused before the tool runs:
   `{"ok": false, "defects": [{"where": <argument as named>, "what": <what is missing and what writes it>}],
   "transport_open_attempted": false, "_exit": 1}`. A tool that is not in the table refuses an absent input of its
   own by name, as `model_validate` and `emit_check` do.
2. **Mapping bytes.** `capabilities.read_mapping(raw)` returns the mapping or the reason it cannot be read: bytes
   that are not UTF-8 by the offset of the first, a byte order mark as that, text that is not JSON by line, column
   and the parser's message. The workspace helper and the probe stage's check both use it. What is accepted does not
   change.
3. **Language id.** `ghidra_run.py` reads, as XML, the language ids of every `.ldefs` file the Ghidra it is given can
   load when the helper launches it: those under its `Ghidra` and `GPL` folders and under the settings folder of the
   workspace, links followed. An id that is not among them is refused before Ghidra is launched, with the installed
   ids of the same processor name. Nothing is refused when there is no such file, when one of them cannot be read,
   or when the installation's `support/launch.properties` cannot be read or names `ghidra.external.modules` in a
   line that is no comment, the Java property by which Ghidra loads modules kept elsewhere: the existing reasons
   say when the folder is no Ghidra.
4. **Runtime's reason.** `agents.execute` keeps the message of the last `error` event (`message`) or `turn.failed`
   event (`error.message`) the runtime prints, as `runtime_error`: whitespace runs made one space, at most 500
   characters. When the runtime exits with an error the reason is "Configured runtime exited with an error: "
   followed by it; with no such event the reason is as before. The cause stays `exit_error` and the stop's category
   `host`: nothing is decided from the message's words.
5. **Observed version.** A run on the Codex runtime asks the configured command for `--version`, as `doctor` does,
   beside its first worker each time it is set going: no worker is held back for the answer. The answer is a
   `runtime.observed` event; the run's `result` gives the last one as `agent.version_observed`, or as null with
   `agent.version_reason` when the command reported no version. Both are null for a run with no answer: one that
   has launched no worker, one cancelled before its first answer, since a cancel ends the asking with nothing
   recorded, and one on another runtime. A worker that ends before the answer has its result held until the answer
   comes, at most the 10 seconds the asking has, and no longer once the run is cancelled. Each worker
   result's `runtime_version` is the version known when that result is recorded. A version the client states stays
   `agent.version`. Another runtime is asked nothing.
6. **Absent model.** An interpretation whose worker ran and left no `model.json` behind an intact seal is a
   difference of source `model_contract` with the defect `{"where": "model.json", "what": "missing"}`, the answer
   `model_validate` gives for a folder with no model. It revises as any difference does, while repairs remain, and
   no probe worker is launched before the repair. With the budget spent the run goes on as it did. An interpretation
   that was skipped is not repaired: no worker can change why.

## Evidence

Scripted only, on both paths: invented devices and scripted workers. No model run, emulator or physical device.

## Out of scope

The operator's statement of authority over the firmware, the repair of an invalid mapping file by a second probe,
raw images that are not Cortex-M, and the switch that turns sub-agents off: each waits for the owner.

## Tickets

- 01 [Absent inputs are refused by name](issues/01-absent-inputs.md)
- 02 [The mapping check says where the file fails](issues/02-mapping-bytes.md)
- 03 [A language id that is not installed](issues/03-language-ids.md)
- 04 [The runtime's own reason](issues/04-runtime-reason.md)
- 05 [The version a run launched](issues/05-observed-version.md)
- 06 [An absent model starts a repair](issues/06-absent-model.md)
