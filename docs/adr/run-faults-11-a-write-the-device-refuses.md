# A write the device refuses is an answer

Status: needs-triage

Seams: configurator (`dispatch_outcome`, `dispatch_record`), [ADR 0011](0011-what-leaves-an-effect-uncertain.md).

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

## Options

1. **Keep decision 2.** Nothing is cleared that a wrong model could have hidden.
2. **A declared rejection settles the effect.** Simple. But the model is under test: one that calls the acceptance a
   rejection would clear an effect that happened.
3. **A declared rejection settles the effect of a write when nothing speaks against it (recommended):**
   - The rejection is the answer to the operation's first exchange. A later refusal leaves what the earlier steps did,
     as in arm, load, commit.
   - Where the accepting row lists an effect, the kit reads it back, and the value the write would have left is not
     there. If it is, the effect stays uncertain.
   - The same request is not sent again in that stage. A refusal is no reason to retry.

   An `actuate` operation stays uncertain, since a movement cannot be read back. So do a timeout and an answer the
   model does not declare.

Option 3 amends decision 2, so it needs the owner's decision before anything is built.

## Behaviours to test first

`tests/test_dispatch_outcome.py`, and W1, W5 and W6 in scripted runs on both paths:

- W1. A write refused at its first exchange leaves nothing uncertain, and another write is sent.
- W2. One refused at a later exchange stays uncertain.
- W3. One whose effect reads back as if it had been carried out stays uncertain, and is a difference from the model.
- W4. A refused `actuate` operation, a timeout and an undeclared answer stay uncertain.
- W5. The same request in the same stage is refused before the device is contacted.
- W6. On the operator's binding the run goes on to ground.

## Done when

The amendment of ADR 0011 is accepted, W1 to W6 pass, and a `rejects` row of a write can be sent and marked.
