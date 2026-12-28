# A command the device drops without a status

Status: needs-triage
Blocked by: `interface-model-8` 07, for part 2 alone

Seams: runtime (`behaviour.answer_of`, `row_call`, the check of the table).

## The workstream

`run-faults` corrects faults of the kit that runs with a model show. It has no decision record. Tickets
[01 to 06](../../.scratch/resolved.md#run-faults-tickets-01-to-06) and
[07 to 09](../../.scratch/resolved.md#run-faults-tickets-07-to-09) are resolved, and the rule of the first entry holds
for 10 and 11 too. The owner asked for 07 to 11 on 2026-12-27, and said of 10 and 11 on 2026-12-28 that they can wait.
What these two say of the kit was seen with scripted workers on invented devices:
[script](../../.scratch/run-faults/experiment/faults.py), [output](../../.scratch/run-faults/experiment/results.txt).

Order: 11 before the next run on a physical device, which its fault halts, then 10. Neither starts before the owner
approves its design.

## State: open in three of four cases

A row of the behaviour table answers `accepts`, `rejects` or `silent`. A device drops a command in one of four ways:

| The device | What a row can say | What the kit does |
| --- | --- | --- |
| sends nothing where an accepted command is answered | `silent` | Covered |
| returns its prompt alone, with no status line | `accepts` and `rejects` are defects; `silent` passes the check, but the call shows no answer | The call counts as the model's error and starts a repair that no model can satisfy |
| answers as if it had accepted | `accepts` with an empty `effect` | The row is marked `agreed`, whether the device dropped the command or carried it out |
| sends nothing, and never answers this command | On USB, `accepts` with an empty reply. On a serial or TCP channel nothing: a row and an entry of `replies.json` both need at least one byte | The model is valid and its driver sends the command, but the row is a defect of the table and starts one repair that no table can satisfy |

The request does not say which case the runs showed. This ticket takes the last three.

## What to build

No fourth answer. An answer is what comes back on the wire, and in the third case the wire shows an acceptance. In the
fourth it shows nothing either way, and only a reading of the state can tell.

1. **A prompt alone is silence.** Decision 4 of [ADR
   0018](0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md) reads an echo and then nothing as the
   device's silence, since a console echoes before it parses. A console prints its prompt whatever it did, so the same
   holds there. `answer_of` reads an exchange that ended at the prompt with no line before it as `silent`, and a
   `silent` row may state the echo and the prompt in `replies`. This amends decision 4 and closes a point that
   reply-shapes left open.
2. **An effect may say `unchanged`.** `{"observation": …, "becomes": {"unchanged": true}}` is read before the request
   and after it. `interface-model-8` [07](interface-model-8-07-table-operators-effects.md) builds that first reading
   for `add` and `toggle`, so `unchanged` belongs in the same `interface-behaviour/2`. The `accepts` row of a dropped
   command then states what makes it a drop, and a device that stored the value differs from it. Equal readings show a
   drop only where a stored value would have differed. So they give the row no mark when the observation already held
   what the request would have stored: the value of its parameter, or the one another `accepts` row of the operation
   lists.
3. **A step that receives nothing may say so.** Where the receive rule is `exact` with length 0, `{"hex": ""}` is the
   reply in `behaviour.json` and in `replies.json` on every channel, as on USB today (`behaviour._replies`,
   `qualify.validate_replies`). The faults that qualification puts into a reply do not apply to such a step.

A console that accepts a command with its prompt alone stays unsupported, as `INTERFACE_MODEL.md` says.

## On a physical device

The same table and the same calls. A row of a write that is answered `silent` is never sent, on any device, because its
effect would stay uncertain; [11](run-faults-11-a-write-the-device-refuses.md) changes that for refusals alone.

## Behaviours to test first

`tests/test_behaviour_table.py`, and D3 in a scripted run:

- D1. An exchange that returned its echo and the prompt and no line is `silent`; one with an undeclared line shows no
  answer, as today.
- D2. A `silent` row that states the echo and the prompt passes the check.
- D3. A read that the device drops this way, as a row says, starts no repair.
- D4. `unchanged` differs when the readings are not equal, whatever the first one was. When they are equal it agrees,
  but there is no mark if the observation already held what the request would have stored. Without a first reading
  there is no mark either.
- D5. On a serial channel, a command that never has a reply passes the check of the table and qualifies; an empty reply
  to a step that receives something stays a defect.

## Done when

D1 to D5 pass. Parts 1 and 3 can be built alone.
