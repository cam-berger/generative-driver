# Pilot fixes: reproduce what the firmware does when it says no

Status: resolved (01 to 03); ready-for-agent (04, whose first step, ADR 0012, waits for the user's acceptance)

Handoff from the 2026-11-27/28 pilot: Generative Driver, Codex `gpt-6.1-sol`, `assistive/1`, emulator only, five
generated devices. One driver of five was equivalent. Two kit gaps explain the failed checks that are the kit's to
fix. This spec gives one ticket per gap, a third for a small binding fix, and a fourth so that a run without a device
still emits a driver.

## Terms

`CONTEXT.md` uses *refused* for a call stopped before the device was contacted. This spec adds two words for what a
device does after it was contacted:

- **Device rejection**: the device replied with what the model declares as an error (`reject_line_prefix`,
  `reject_prefix_hex`). The runtime marks the transcript entry `device_rejected`.
- **Silence**: the device sent nothing before the deadline.

Both are **answers**, as is the third: the device **accepts**. A driver is equivalent to its firmware when it sends
the request and reports the answer.

- **Behaviour table**: interpret's list, for each operation, of every answer the firmware's code can give, one **row**
  for each condition, with the effect on state and the code it was read from.
- **Ledger**: the configurator's record of three marks for each row: *listed*, *implemented* (the driver gives the
  row's answer when the device replies as the row predicts, checked offline) and *checked* (the device answered that
  way in that condition).

## Decisions of the user, 2026-11-28

- The firmware's behaviour is tracked formally, in a behaviour table with a ledger, not in notes (ticket 02).
- A rejection or silence of a write is not provoked on a device for now: by `docs/adr/0011` it would leave an
  uncertain effect. Such rows are verified offline and marked `not_tested`. Amending that ADR is future work.
- Verification labels the output; it never withholds it. Firmware alone yields a driver marked untested; an attached
  device yields one with its device marks (ticket 04).
- A scale the firmware never uses is not required of a driver (below).

## What the pilot showed

"Regrade" is a stored revision graded again on the emulator, no model run. Columns apply the fixes cumulatively, by
hand.

| Device | As graded | Answers kept (ticket 02) | + rejection line read (01) |
|---|---|---|---|
| 1 | 108/136 | 132/136 | 136/136, equivalent |
| 2 | 368/368, equivalent | | |
| 3 | 549/646 | 551/646 | n/a |
| 4 | 1035/1118 | n/a | 1042/1118 |
| 5 | 1397/1457 | 1455/1457 | n/a |

Device 5's "answers kept" figure is its first draft. Two repairs then lowered it to 1448 and 1397, for about 1.5 M
tokens, half the trial.

Most of what remains on devices 3 and 4 is value scaling: the drivers took and gave whole numbers where the grade
expected scaled ones. On 2026-11-28 the user decided that a scale the firmware never uses is not required of a driver:
a value must be interpretable from how the firmware uses it, and otherwise the value as the firmware gives it should
pass. That is a grading matter, recorded apart; no kit ticket covers it. With scaling set aside by hand in a regrade,
devices 3 and 4 reach 645/646 and 1116/1118.

## Tickets

1. A rejection line ends a line read. Runtime. Small and certain. Resolved, see
   [resolved work](../resolved.md#pilot-20261127-tickets-01-to-03).
2. The driver reproduces the firmware's answers, tracked row by row. Resolved, see
   [resolved work](../resolved.md#pilot-20261127-tickets-01-to-03).
   The behaviour table, its offline check, the ledger, device calls that name a row, and what the configurator counts
   as a device difference. The largest gain and the largest ticket.
3. A whole-valued float binds to an integer parameter. Capability binding. Small. Resolved, see
   [resolved work](../resolved.md#pilot-20261127-tickets-01-to-03).
4. [Firmware alone still yields a driver, marked untested](issues/04-firmware-alone-yields-a-driver.md). Starts with
   an ADR the user accepts before any code.

Do them in order. 01 and 03 are one commit each; 02 and 04 commit by part. 02's rejection reading uses
`device_rejected`, which line replies only get after 01. 04's ledger line needs 02.

## Rules for this work

**Grading stays apart.** This handoff changes the kit to match firmware. It does not change the kit to match a grader.

- Tests are the kit's own behaviour tests: scripted transports and made-up devices in `tests/`. Do not use, read or
  copy generated devices, their firmware, hidden steps, answer keys or reference drivers. Do not mount the generator
  volume or the answer vault.
- Name no benchmark device, command word or table layout in kit text, tests or these tickets.
- Leave benchmark code alone: `benchmark.py`, `benchmark_support/`, the bench harness and their tests. Where a kit
  change would need a benchmark edit, keep today's behaviour for benchmark runs and note it in
  `.scratch/benchmark-review/`.
- Grading findings from the pilot are recorded in the private pilot report, not here. Two are named so nobody fixes
  them in the kit: models keep declaring parameter ranges, so do not widen or drop them; and interpret is not told to
  look for a scale the firmware does not use.

**Process.**

- Read `CONTEXT.md`, `docs/design.md`, `STANDARDS.md` and `docs/adr/` first.
- For each change, see one behaviour test fail, implement, see it pass, through the seam the ticket names.
- No model runs and no physical operations. The primary agent reruns the pilot afterwards.
- Run one module: `.venv/bin/python -m unittest discover -s tests -p test_engine_protocols.py`. From a worktree, add
  `PYTHONPATH="$PWD/src"` and unset `GD_TEST_WHEEL` and `GD_TEST_SDIST`. Do not edit `src/` during a full run.
- Skill and brief texts are hashed (`skills_revision`, `toolchain_revision`). Update a pinned digest only where a test
  requires it.

## Check after 01–03 (primary agent)

Done on 2026-11-30: a rerun of ten generated devices at `0fd81e0` found all ten drivers equivalent (emulator
only; [resolved work](../resolved.md#unobserved-conditions)). The prediction below is kept as written.

Regrade or rerun the five devices. Predicted from the hand-applied regrades: device 1 equivalent; device 5 within two
steps of it; devices 3 and 4 within two steps once grading follows the scaling decision above. A rerun also shows
whether workers follow the new instructions, which a regrade cannot.

## Background

- Decision already made by the user, `.scratch/learning-loop/spec.md`: "A device refusal is an answer, not a
  failure." Ticket 02 honours it and takes the first slice of that spec: a declarative table for each operation.
  Sequences from reset and the conformance suite stay parked there.
- Kit-side findings with timings: `~/bench/pilot-20261127/reports/findings.md`.
