# A test the device cannot confirm is not a difference

Status: ready-for-agent

Handoff from the 2026-11-30 rerun: kit `0fd81e0`, Codex `gpt-6.1-sol`, `assistive/1`, emulator only, ten generated
devices, one run each. All ten drivers were equivalent (the pilot: one of five). Two kit gaps remain. This spec gives
one ticket for each.

## Terms

`CONTEXT.md` defines *behaviour table*, *row*, *ledger* and *answer*. This spec adds:

- **Hidden condition**: a condition of a row that the device cannot show: the row's `when.unobservable` text, or a
  `state` test whose read failed. A call that names such a row, or a row behind one, reports the condition
  `not_observed`.
- **Candidate row**: a row that may have applied instead of the named row, as far as the device can show. These are
  the rows before it with a hidden condition and, when the named row's own condition is hidden, the rows after it
  up to and including the first whose condition holds.
- **Established**: the device was brought into the hidden state by a known sequence of requests before the row's
  request, for example a reset followed by the requests that lead there.

## Decisions of the user, 2026-11-30

- When a row's hidden condition was not established and the device does otherwise, the row is not tested and no
  repair is ordered. The worker is told what the row needs and to test it again.
- Accepted limit: the kit cannot catch a wrong row whose condition is hidden. Only an agreeing call counts for it.
  Rows that carry their own setup steps, which the kit would run itself, are future work.

## What the rerun showed

| | Runs | Equivalent | Repairs | Tokens |
|---|---:|---:|---:|---:|
| Pilot devices, written again | 5 | 5 | 2 | 7.62 M |
| Fresh devices | 5 | 5 | 4 | ≥9.69 M |

- **Needless repairs.** All four repairs on the fresh devices followed a test of a row with a hidden condition
  that the worker had not established. The device did what a candidate row says; the kit marked the named row
  `differed`. The answer keys confirm the models were right.
  - Cost: about 3.0 M tokens, 31% of that suite.
  - Both affected runs spent their whole allowance of two repairs, so a real fault found later would have had none.
  - Both drivers were emitted with one row still marked `differed`.
- **Refused paths.** In 7 of 10 runs a worker named its own `model` folder by a relative path and was refused. Each
  refusal cost one round trip.

## Interfaces

### 1. Row report

The `row` of a `probe_run` or `interface_execute` result, written by `interface_runtime.behaviour.row_call`. For a
request that was sent it is `{id, condition, answer, mark, readings, effects}`, with `predicted_by` and `unobserved`
in the cases below. Nothing changes for a call that was refused or not sent.

| What the device did | `condition: met` | `condition: not_observed` |
|---|---|---|
| The row's answer; every listed effect read back as listed | `agreed` | `agreed` |
| The row's answer; an effect read back otherwise | `differed` | a candidate row explains the device: no mark, `predicted_by`, `unobserved`. Otherwise `differed` |
| Another answer | `differed` | a candidate row explains the device: no mark, `predicted_by`, `unobserved`. Otherwise `differed` |
| No answer shown, or an effect could not be read back | no mark | no mark |

- A candidate row explains the device when it gives the device's answer and, for an accepted request, none of the
  effects it lists reads back otherwise. Its effects are read back for this, each observation once. An effect that
  cannot be read back does not count against it.
- `unobserved` is present exactly when the call says nothing about the named row because a candidate row may have
  applied. It lists each hidden condition, the candidate rows' included, in table order: `{row, unobservable}` with the row's own text, or
  `{row, observation, error}` for a state read that failed.
- `predicted_by` names the candidate rows that explain the device, those after the named row included. It is
  present whenever `unobserved` is, so the configurator reads the call as an answer of the table.
- Ordering: every condition, the candidate rows' included, is read before the request is sent. Effects are read
  after it, as today.
- Error modes: none added.

### 2. Ledger

`generative_driver.behaviour_ledger`. A row's `checked` gains the value `condition_not_observed`.

- It is recorded when a report holds `unobserved`, and only while no call has agreed or differed on the row. This
  is the rule `condition_not_met` follows today. The newer of the two replaces the other.
- It counts as `not_tested`.
- The open question names it: `(its condition could not be observed)`.

### 3. Device diff

`configurator._device_diff` keeps its shape and its code. A call whose report holds `unobserved` also holds
`predicted_by`, so it is read as an answer of the table: it adds no entry, and a rejection or silence is listed under
`device_answers`, as today.

### 4. What workers are told

One rule, in three places: `device_answers.TESTING`, the descriptions of `probe_run`, `interface_execute` and
`behaviour_status` in `resources/toolchain/tools.json`, and the behaviour table section of
`resources/docs/INTERFACE_MODEL.md`.

> A result whose `row` holds `unobserved` did not count: the device cannot show the condition it names. Bring the
> device into that state by a known sequence of the model's operations and name the row again. If you cannot, list
> the row under unresolved with that reason.

`docs/design.md` (the paragraph on rows) and the Ledger entry of `CONTEXT.md` take the new value and rule.

### 5. Tool path arguments

The configurator's gateway check of a worker's path arguments (`toolkit._PATH_ARGUMENTS`).

- A relative path is read against the stage workspace, not the configurator's working directory.
- The result must lie inside the workspace. Otherwise the call is refused with today's reason, `Tool path is
  outside this stage workspace: <argument>`.
- The tool receives the absolute path. An absolute path is handled as today.

## Tickets

1. [A test the device cannot confirm is not a difference](issues/01-a-test-the-device-cannot-confirm.md):
   interfaces 1–4.
2. [A relative path names a place in the stage workspace](issues/02-relative-tool-paths.md): interface 5.

Both go on one branch and one pull request.

## Not in this Feature

- **Setup steps on a row.** The kit running a row's setup itself would let it catch a wrong hidden-condition row.
  No run has shown one: all 14 such rows in the rerun were right.
- **Writes the kit never sends.** 83 of the 190 rows in the rerun say a write is rejected or ignored, and stay
  `not_tested` by `docs/adr/0011`. The evaluator's checks on them all passed.
- **Repair cost.** A repair returns to interpret and costs 0.5–1 M tokens. With the needless repairs gone, the
  rerun had two repairs in ten runs.

## Confirmation

- Tests use made-up devices and hand-written tables only.
- The whole kit test command passes.
- On the next model run, the two affected fresh devices are run again. Expected: no repair, and no row marked
  `differed` whose condition was `not_observed`.
