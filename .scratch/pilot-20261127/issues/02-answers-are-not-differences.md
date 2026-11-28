# The driver reproduces the firmware's answers, tracked row by row

Status: claimed

Seams: configurator/workers (interpret output, gateway, difference rule, briefs); runtime/package (one pure check).
Model format, package format and `preconditions` do not change.

Rewritten 2026-11-28 after the user chose a behaviour table with formal tracking. The earlier text of this ticket
called a rejection an answer once the operation had succeeded before; that rule is dropped.

## Problem

Two paths turn a faithful driver into one that forces requests through.

**Interpret adds commands.** On two pilot devices the worker noted that the firmware rejects a request in some mode,
then put a mode change in front of it so the request succeeds. Its notes: "To fulfill setting regardless of initial
mode the operation explicitly enters [the mode] first". The brief invites this:
`resources/toolchain/skills/interpret-interface/SKILL.md:12` says "Implement required transactions, including multiple
exchanges when needed", and `resources/interpret_tasks/CROSS_CHECK.md:32` lists "modes the firmware must be put in
first".

**Repair removes correct answers.** A third device's first draft sent each request as the firmware expects and said in
its notes where the firmware rejects or ignores it. Probe happened to send two such requests. The device answered as
the notes predicted. `_device_diff` (`src/generative_driver/configurator.py:458`) counts every live failure the runtime
attributes to the model, so `_outcome` (`:366`) returned "Run evidence contradicts the model", twice. Each repair added
a forced mode change. The draft scored 1455/1457 regraded; the repaired driver 1397.

In both cases the worker knew the firmware's behaviour and wrote it as prose in `NOTES.md`. No later stage reads that
prose, so nothing checked the driver against it and nothing tested it.

## Behaviour

### A. Operations reproduce the firmware

Rule for every text that tells a worker how to write or repair a model:

> An operation sends the commands the firmware requires for that task and nothing else. Where the firmware rejects or
> ignores the request, the operation still sends it, and the device's answer is the result. Never send a command that
> belongs to another task so that a request succeeds: the caller owns that step. Say in the operation's `description`
> when the firmware rejects or ignores it.

Several exchanges belong in one operation only where the firmware itself splits the task into commands, as arm, load,
commit.

Texts to change, each in its own voice:

- `resources/toolchain/skills/interpret-interface/SKILL.md`: step 1 and "Model rules".
- `resources/interpret_tasks/HANDLER.md:59` and `CROSS_CHECK.md:32–37`: a mode the firmware requires is a row of the
  behaviour table (part B), never a command to prepend.
- Repair briefs, `configurator.py:2176` and `supplied/candidate_context.py:97`: an answer the table predicts is not a
  defect; keep the operation.

### B. Interpret hands on a behaviour table

`behaviour.json`, schema `interface-behaviour/1`, beside `model.json` and `replies.json`. It is a required interpret
output, sealed and hashed with them. The configurator binds it in the interpret handoff's notes to the digest of the
model it describes, as it binds probe records.

```json
{"schema": "interface-behaviour/1",
 "operations": {
  "set_level": {"rows": [
   {"id": "set_level.running",
    "when": {"state": [{"observation": {"operation": "read_mode", "parameters": {}, "output": "mode"},
                        "operator": "eq", "expected": 3}]},
    "answer": "rejects", "effect": [],
    "replies": {"parameters": {"level": 40}, "steps": [{"lines": ["SET FAIL"]}]},
    "evidence_refs": ["0x080003e0"], "description": "Refused while running."},
   {"id": "set_level.low",
    "when": {"input": [{"parameter": "level", "operator": "lt", "value": 10}]},
    "answer": "rejects", "effect": [], "replies": {"parameters": {"level": 9}, "steps": [{"lines": ["SET FAIL"]}]},
    "evidence_refs": ["0x080003f4"], "description": "Below the lower bound."},
   {"id": "set_level.ok", "when": {},
    "answer": "accepts",
    "effect": [{"observation": {"operation": "read_level", "parameters": {}, "output": "level"},
                "becomes": {"parameter": "level"}}],
    "replies": {"parameters": {"level": 40}, "steps": [{"lines": ["SET DONE"]}]},
    "evidence_refs": ["0x08000410"], "description": "Stores the level."}]}}}
```

- Every operation of the model has at least one row. A row's `id` is unique in the table and stays the same across
  repairs while the row means the same thing.
- **Rows are read in order, and the first whose `when` holds applies**, as the handler's own checks run. An empty
  `when` always holds.
- `when` holds any of: `state`, a list of equality tests on a read operation of the same model (the `observation`
  shape `preconditions` use; operators `eq`, `ne`); `input`, a list of tests on the operation's own parameters
  (`lt`, `le`, `gt`, `ge`, `eq`, `ne`); `unobservable`, text naming a condition no read operation reports, such as a
  pending flag. All listed tests must hold.
- `answer` is `accepts`, `rejects` or `silent`.
- `effect` lists what a read shows afterwards: `becomes` is `{"value": v}` or `{"parameter": name}`. Empty means no
  read operation changes. An effect no read shows goes in `description`.
- `replies` is the reply the firmware gives in this row, in the shape of one `replies.json` operation entry, with the
  parameters that reach the row. A `silent` row's requested command has no reply.
- `evidence_refs` cites the code the row was read from, as the model's provenance does.

Task mode: a handler's fragment carries its operation's rows, the assembly joins them, and the cross-check reviews
conditions that span commands.

### C. The pure check: listed and implemented

`behaviour_check(model, table)` in `interface_runtime`, shipped to the interpret workspace as `behaviour_check.py`
beside `validate.py` and `qualify.py`. It needs no device and reads no truth. It returns `{ok, defects, rows}`.

1. **Listed.** The table is valid: the schema above, every operation covered, every `observation` a read operation of
   the model without a precondition, every `parameter` and `output` one the model declares.
2. **Implemented.** Each row's `replies` are run through the real engine over the scripted device that qualification
   uses. The result must be the row's answer:
   - `accepts`: the call succeeds;
   - `rejects`: the call fails and the requested operation's last transcript entry is `completed` with
     `device_rejected: true`;
   - `silent`: error code `timeout`, that entry `attempted` with empty `rx_hex`.
3. **No other task's command.** A step of an operation before its last must not send a request that another
   operation's last step can send: equal bytes when both are literal; otherwise the other request's literal parts
   match in place and each argument field holds a value its parameter allows. A match is a defect naming both
   operations.

The interpret brief runs it before submitting. The configurator runs the same check on the handed-on files when it
prepares probe, where it runs the `capability_mapping` check (`supplied/stages.py:463`) and `model_validate`.

A defect, or a missing table, adds one `device_diff` entry `{source: 'behaviour', defects}` and so starts a repair.
Each defect is raised once per run: one already in the previous repair's feedback becomes an open question instead.
A run whose table is still missing goes on with today's difference rule.

### D. Device calls name a row

`probe_run` and `interface_execute` take an optional `row`, a row id of the assigned model's table, on live calls.
The gateway, before it sends:

1. Refuses an unknown id, or a row of another operation, as a tool refusal.
2. Refuses a `rejects` or `silent` row of a write or actuate operation: sending it would leave an uncertain effect
   (`docs/adr/0011`). The ledger records `not_tested`, reason `would leave a write uncertain`.
3. Evaluates the operation's rows in order: `input` tests from the call's parameters, `state` tests by running each
   observation afresh. Rows with `unobservable` are passed over and recorded as not observed. When the first row that
   holds is not the named one, nothing is sent and the result is `condition_not_met`, naming the row that holds and
   the values read.

Then it sends the request, reads the answer as in part C, and for an `accepts` row runs each `effect` observation and
compares. The tool result gains `row: {id, condition, answer, effects, mark}` where `condition` is `met` or
`not_observed` and `mark` is `agreed` or `differed`.

Reads need no grant and leave no uncertain effect, so every row of a read operation can be tested, rejections and
silence included.

`behaviour_status`, a managed call with no arguments, returns the ledger (part E) of the assigned model. Probe and
ground get it and `row` in `STAGE_TOOLS` and in the supplied stages' tool lists (`supplied/stages.py:196–204`,
`supplied/ground.py:72–80`).

### E. The ledger

The configurator computes it from its own records: the check of part C and the tool results of part D. A worker's
report never sets a mark. It is `configurator.behaviour` in `stage-notes/1`, handed on:

```json
{"table": {"name": "behaviour.json", "sha256": "…"}, "model_sha256": "…",
 "rows": [{"id": "set_level.ok", "operation": "set_level", "answer": "accepts",
           "implemented": true, "checked": "agreed", "condition": "met",
           "evidence_kind": "live", "dispatches": ["41", "43"]},
          {"id": "set_level.running", "operation": "set_level", "answer": "rejects",
           "implemented": true, "checked": "not_tested", "reason": "would leave a write uncertain"}],
 "counts": {"listed": 3, "implemented": 3, "agreed": 1, "differed": 0, "not_tested": 2}}
```

- `checked` is `agreed`, `differed`, `condition_not_met` or `not_tested`. The newest result for a row wins, except
  that `differed` is kept until the model is repaired.
- Marks belong to one model digest and one table digest. A stage starts from the marks of the handoff before it when
  both digests are the same; a repaired model starts with every row `not_tested`.
- The ledger of the emit handoff is the run's final one. Run status shows its counts. The verdict does not change.
- When interpret hands on a repaired table, the configurator lists the row ids added, removed and changed against the
  previous one as `configurator.behaviour_changes`, so a row cannot be dropped unseen.
- Nothing in the ledger stops a run. Rows left `not_tested` are open questions in the notes.

### F. What counts as a device difference

In `_device_diff`, for a live failure of the assigned model that the runtime attributes to the model after the
transport opened:

- The call named a row: `differed` is a difference and names the row; `agreed` is not.
- The call named no row, or the named row was passed as `not_observed`: when the answer is a rejection or silence and
  a row of that operation has that answer and was not shown false by the reads of part D, it is a **predicted
  answer**, not a difference. It is listed as `configurator.device_answers`, each
  `{dispatch_id, operation, answer, rows}`, and given to a later repair as context.
- A call that succeeds where the named row says `rejects` or `silent` is `differed`: a difference.
- Everything else is a difference as today: any other failure, `probe_diff` defects, `model_contract` defects.

What leaves an effect uncertain is unchanged (`docs/adr/0011`).

### G. Probe and ground briefs

- Call `behaviour_status` first. Name the `row` on every device call.
- Test each row of a read operation and each `accepts` row of a write once; then stop. List rows you could not reach
  under `unresolved`, with the reason.
- Never send a write to provoke a rejection or silence.
- A `condition_not_met` result is information: bring the device to the row's condition with the operations the model
  has, or test another row.

## Red tests

Made-up devices only. One test red, then green, per behaviour.

- `tests/test_behaviour_table.py` (new), runtime/package seam:
  - a valid table passes; a table missing an operation, naming an unknown output, or with a duplicate id has a defect;
  - an `accepts`, a `rejects` and a `silent` row each replay to their answer; a `rejects` row whose reply the model's
    reject list does not name is not implemented;
  - a two-step operation whose first step is another operation's literal command has the defect; so does a literal
    step that another operation's request with an argument can produce; a firmware-split arm, load, commit has none.
- `tests/test_configurator.py`, over recorded tool events:
  - a call naming an `accepts` row that the device rejects, no other row predicting it: a difference naming the row;
  - a call naming no row, rejected, and the table has a `rejects` row with an `unobservable` condition: no
    difference, one `device_answers` entry, outcome `advance`;
  - a read naming a `rejects` row that succeeds: a difference;
  - a missing table gives one `behaviour` entry and outcome `revise`; the same defect after one repair is an open
    question and the outcome is `advance`;
  - the ledger appears in the notes with counts, carries to ground for the same digests and resets after a repair;
  - a repaired table with a row removed lists it in `behaviour_changes`.
- Gateway (`tests/test_supplied_runs.py` or `tests/test_package_tools.py`), over a scripted device:
  - `row` naming a row whose state test does not hold: nothing dispatched, `condition_not_met` with the values read;
  - `row` naming a `rejects` row of a write: refused before contact, nothing uncertain;
  - `row` naming an `accepts` row: effect read back; a wrong read-back gives `differed`;
  - `behaviour_status` returns the ledger.
- Briefs: assert the rule of part A and the lines of part G where `tests/test_supplied_stages.py` and
  `tests/test_supplied_stage_files.py` already assert brief text.

## Also change

- `resources/docs/INTERFACE_MODEL.md`: a short "Behaviour table" section with the format and the check.
- `docs/design.md`, amendment item "The device drives repair" (line 82), and `CONTEXT.md`: define *answer*,
  *behaviour table* and *ledger* once; say a predicted answer is not a difference. `CONTEXT.md`'s "Outcome" stays a
  dispatch's outcome.
- `docs/client-interface.md` if it lists the keys of `stage-notes/1`.
- `.scratch/learning-loop/spec.md`, open question 3: note that the hypothesis is a declarative table, per operation.

## Order inside the ticket

A, then B with C (format and pure check), then E and F over recorded events, then D, then G. Commit each.

## Not in this ticket

- Testing a rejection or silence of a write on the device. It needs `docs/adr/0011` to say that a declared rejection,
  or a predicted silence confirmed by read-back, leaves no uncertain effect. Future work, by the user's decision.
- Checking that the table is complete against the kit analysis: every rejection reply, branch and written variable
  mapped to a row.
- Sequences from reset and the conformance suite of `.scratch/learning-loop/spec.md`.
- Shipping the table and ledger inside the package: it changes the package format (`docs/adr/0010`).
- Making task mode the default.

## Done when

The red tests pass and the engine, configurator and supplied-stage suites pass. A run whose probe meets a rejection
the table predicts advances without a repair, and a model that prepends another task's command is sent back to
interpret once.

## Comments

- 2026-11-28, implementing agent: parts A to G are implemented with their tests in the working tree of
  `mdk/pilot-fixes`. Nothing is committed: the commit was declined in the session, so the "commit each" step is open.
  No model run and no device run was made.
  - Where it is: the table and its offline check, `row_call` and `predicted_answer` in
    `src/interface_runtime/behaviour.py`; the shipped `behaviour_check.py`, the kit tools `behaviour_check` and
    `behaviour_status` and the `row` argument in `_toolchain/`; the ledger in
    `src/generative_driver/behaviour_ledger.py`; the difference rule, the ledger in the notes and the gateway's
    `behaviour_status` in `configurator.py`; the brief texts in `device_answers.py`.
  - Choices where the ticket left room, or differs from what was built:
    1. A row's `replies` has the shape of a `replies.json` entry (`{"steps": [["SET FAIL"]]}`). The ticket's example
       wrote `[{"lines": [...]}]`, which no other file uses.
    2. A `rejects` or `silent` row for a value the model's declared range refuses before contact is listed as not
       implemented and is no defect, so a model keeps its ranges. An `accepts` row like that is a defect.
    3. The check runs when probe and ground are observed, where `model_validate` runs, not when probe is prepared:
       its defects go back to interpret together with that stage's device differences, in one repair. The interpret
       handoff's notes hold no ledger; `behaviour_changes` is in the notes of the first probe of the repaired model.
    4. The device tools read the table: a result holds `row` when the call named one and `predicted` when it named
       none and rows give the device's rejection or silence. The configurator takes both from its own record of the
       result. A refused row is a finished call with `transport_open_attempted: false`, not a `tool.refused` event.
    5. A condition that was not met never replaces `agreed` or `differed`. The ticket said the newest result wins.
    6. `counts.not_tested` counts every row no call agreed or differed on, `condition_not_met` included.
    7. A `device_answers` entry also has `source` and, when its probe record is handed on, `probe`. A named row that
       agreed with a rejection or silence is listed too. A `probe_diff` over such a record is not a difference; the
       ticket kept every `probe_diff` defect a difference, which would have repaired a predicted answer.
    8. In task mode a handler writes a condition on device state as `unobservable`, and the cross-check turns it into
       a `state` test where a read operation reports it.
    9. Run status shows the counts for each stage as `stage_notes[].behaviour`.
    10. The smoke's stand-in model ships a table (`resources/smoke/behaviour.json`), and the self-describing skill
        asks for one, since a model handed on without a table spends one repair.
  - Cost to know: every interpretation that writes no table spends one repair on it, then goes on with an open
    question. Test fixtures that hand on a model now write its table.
  - Not verified: whether a model writes a correct table from firmware (no model run); task mode with real workers;
    a row call on a binary or USB device (the offline check has a binary case, the live calls are line devices);
    the pilot rerun, which is the user's to start.
- 2026-11-28, implementing agent: review of PR 50 (CodeRabbit), 14 findings; 13 fixed, each with a test.
  - A row is tested on one connection where the channel resets the device when opened (`D17`): the condition
    reads, the request and the effect reads no longer restart the device between them.
  - An effect that could not be read back leaves the row unmarked (`D16`).
  - The check reports, and no longer stops on, a test operator, an answer or a reply value of the wrong type
    (`C21`); a row that an earlier row always takes first (`C22`); a reply the driver never asks for (`C23`); a
    request two operations can both send inside their ranges, by sampling the ends of every range (`C24`). Matching
    adjacent number fields stays within their ranges (`C25`).
  - The emit handoff carries the ledger of the model and table emit was given (`E12`).
  - Not changed: a repair that hands back the same model and table bytes keeps its marks. Marks belong to the two
    digests, and the same bytes are the same model; a model with other bytes starts `not_tested` (`E11`).
- 2026-11-28, user: keep the marks when a repair hands back the same model and table bytes. Pinned by
  `test_pilot02_E13`.
- 2026-11-28, implementing agent: second review of PR 50, three findings, all fixed with tests.
  - The offline check and qualification refused every row of a model whose channel resets when opened: scripted
    execution asked for no reset grant. It grants it now; no device is behind a script (`C26`).
  - The other-task check tries every combination of the range ends, not one argument at a time (`C27`), and lists
    an exchange with more combinations than it tries under `inconclusive` (`C28`).
- 2026-11-28, implementing agent: `main` took PR 49, a second implementation of tickets 01 to 03 from the same base.
  PR 50 merges `main` and keeps this implementation for every file both changed; each side's tests fail on the
  other's code. Kept from PR 49: ADR 0012 (Proposed; ticket 04, step 1) and three findings of its review that held
  here too, fixed with tests: the boot wait in scripted runs (`C29`), the bytes a USB exchange received before a
  timeout (`test_pilot01_B14`), and the brief for a model without a table (`G1`).
- 2026-11-28, implementing agent: third review of PR 50, two findings, both fixed with tests.
  - A row is also found never to apply when an earlier row's tests are written differently but hold whenever its
    own do, such as `mode != 4` before `mode == 3` (`C30`); a rejection only such a row gives is not predicted
    (`F13`). Tests are compared one with one: what only several tests together give is not found.
  - The other-task check tries each combination once, so none is left out when there are exactly as many as it
    tries (`C31`).
- 2026-11-28, implementing agent: fourth review of PR 50, sixteen findings on this ticket; twelve fixed with tests.
  - A named row that stands after a row that is not valid is not sent: the table cannot say which applies first
    (`D19`). Rows before the invalid one are tested as ever.
  - The offline check sends a reply given as lines with the newline its step declares (`C32`), and matches a
    request sent through a bytes field up to the parameter's `max_length`, not 64 bytes (`C33`).
  - A table nested too deep to parse is one defect at its file (`B14`), and a task-mode repair takes such an
    earlier table as absent (`B15`).
  - `behaviour_changes` also lists the rows a repair `moved` among those it kept (`E14`).
  - `behaviour_status` is refused while the model in the workspace is not the bytes assigned (`D20`).
  - The repair brief no longer says to keep answered rows as they are: a predicted answer alone is no reason to
    change a row, and a difference listed for the same row still is (`G3`).
  - On a supplied device, probe gets the table bytes that were checked against their hash (`B12`), and emit gets
    the table beside the model, so its handoff keeps the ledger (`B13`).
  - Wording: a named call is not sent when another row applies; a condition the device cannot show does not hold
    it back. `C25` now requires the check to pass, so it cannot pass without reaching the matcher.
  - Not changed, with the reason on each review thread: each new table defect still starts a repair (part C: "each
    defect is raised once per run"); a row's reply parameters are checked against its own input tests only; the
    scripted worker's interpret handoff already carries `behaviour.json` beside `model.json`, and probe and ground
    of a smoke run keep its ledger with no repair; `run_samples` is given the session's own model by its only
    callers.
- 2026-11-28, implementing agent: follow-up to the third review. A call that names no row is not read as answered by
  a row that, for the call's own parameters, an earlier row always takes first, such as `mode == 3` behind
  `level == 40 and mode == 3` at level 40 (`F14`). The table keeps the row: it applies at other levels.
- 2026-11-28, implementing agent: follow-up to the fourth review. `behaviour_status` reads the configurator's own
  copy of the assigned model, checked against the assignment, as a device call does: a table rewritten in the
  workspace between that check and the tool's read is never reported (`D21`).
- 2026-11-28, implementing agent: second follow-up to the fourth review. A task-mode repair reads the earlier table
  within 1 MiB and takes one nested more than 64 levels deep as absent: such a table can parse and still be more
  than a copy can follow, which stopped the repair (`B15`, second case).
