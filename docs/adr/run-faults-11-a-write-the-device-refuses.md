# A write the device refuses is an answer

Status: needs-triage

Seams: configurator (`dispatch_outcome`, `dispatch_record`), [ADR 0011](0011-what-leaves-an-effect-uncertain.md).

## The workstream

`run-faults` corrects faults of the kit that runs with a model show. It has no decision record. Tickets
[01 to 06](../../.scratch/resolved.md#run-faults-tickets-01-to-06),
[07 to 09](../../.scratch/resolved.md#run-faults-tickets-07-to-09) and
[10](../../.scratch/resolved.md#run-faults-ticket-10) are resolved, and the rule of the first entry holds for this one
too. The owner asked for it on 2026-12-27 and said on 2026-12-28 that it can wait. What it says of the kit was seen
with scripted workers on invented devices: [script](../../.scratch/run-faults/experiment/faults.py),
[output](../../.scratch/run-faults/experiment/results.txt).

It comes before the next run on a physical device, which its fault halts, and does not start before the owner approves
its design.

## State: open, and as decided

ADR 0011, decision 2: an effect stays uncertain when the command may have been sent "and its execution did not
succeed". A refused write was sent and did not succeed, so it is uncertain; `dispatch_outcome.read` never looks at the
reply. Another decision of the owner, also in force, points the other way: "A device refusal is an answer, not a
failure" ([learning-loop 01](learning-loop-01-tabletop.md)).

Seen with a write the device answers with an error line, which the model declares as a rejection and a row of the table
predicts:

- Each later write of that stage is refused before it is sent. Reads go on.
- On a supplied device the configurator replaces the device when the stage ends, and the run goes on.
- On the operator's binding the run stops after that stage, `blocked`, until the operator states that the effect is
  resolved. One plain refusal halts the run, so on a physical device this is no small fault.

It is also why a `rejects` row of a write is never sent, and so never shown on a device (`behaviour.UNCERTAIN_WRITE`).

A write that the device ignores ends the same way. Since ticket 10 a driver has to require the confirmation, so it
reports such a write as failed. The options below settle a declared rejection alone; whether what a read shows may
settle an ignored write too belongs to the same decision.

## Options

1. **Keep decision 2.** Nothing is cleared that a wrong model could have hidden.
2. **A declared rejection settles the effect.** Simple. But the model is under test: one that calls the acceptance a
   rejection would clear an effect that happened.
3. **A declared rejection settles the effect of a write when nothing speaks against it (recommended):**
   - The rejection is the answer to the operation's first exchange. A later refusal leaves what the earlier steps did,
     as in arm, load, commit.
   - Every accepting row of the operation, whatever its condition, lists an effect, and the kit reads back that none
     of these changes, with the parameters of the call, is there. Where one is there, or a row lists no effect, only the
     model says that the device refused, and the effect stays uncertain.
   - The same request is not sent again in that stage. A refusal is no reason to retry.

   An `actuate` operation stays uncertain, since a movement cannot be read back. So do a timeout, an answer the model
   does not declare, and a refused write that would have changed nothing, such as a stop of what is stopped.

Option 3 amends decision 2, and with it the term "Uncertain effect" in `CONTEXT.md`, so it needs the owner's decision
before anything is built.

## Behaviours to test first

`tests/test_dispatch_outcome.py`, and W1, W5 and W6 in scripted runs on both paths:

- W1. A write refused at its first exchange, whose listed effect is not there, leaves nothing uncertain, and another
  write is sent.
- W2. One refused at a later exchange stays uncertain.
- W3. One whose effect reads back as if it had been carried out stays uncertain, and is a difference from the model.
  So does one of an operation without an accepting row, or with an accepting row that lists no effect.
- W4. A refused `actuate` operation, a timeout and an undeclared answer stay uncertain.
- W5. The same request in the same stage is refused before the device is contacted.
- W6. On the operator's binding the run goes on to ground.

## Done when

The amendment of ADR 0011 is accepted, W1 to W6 pass, and a `rejects` row of a write whose effect can be read back can
be sent and marked.
