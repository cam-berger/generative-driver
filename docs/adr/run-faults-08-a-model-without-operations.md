# A model without operations is no model

Status: needs-triage

Seams: configurator (the check of interpretation and the inputs of a repair, on both paths), brief texts.

## State: partly done

Since ticket 06 an interpretation that leaves no `model.json` starts a repair at once, and later stages take the newest
model there is. A `model.json` whose `operations` is empty still counts as a model:

- The check of interpretation finds the defect, "requires 1–64 operations", and the run goes on to probe. The probe
  worker can do nothing: each call is refused before the device is opened.
- The next round gets the empty model as its latest candidate and is told to start from it, by the context file and by
  the prompt.
- The empty model hides a better one. A first model with one wrong operation, then two rounds without operations: the
  run on a supplied device ends without a package. When those two rounds leave no file at all, it ends with the package
  of the first model. An empty file costs more than none.

Two gaps concern a round without a file as well:

- The prompt says "Start from the latest candidate" also when there is none.
- The third round's feedback is the missing model alone. What the device did against the first model, which started the
  repair, is no longer in it.

## What to build

1. **One rule beside `device_evidence.absent_model`:** a model whose `operations` is missing or empty is no model. Both
   checks of interpretation use it (`supplied/stages.py` 461 to 493, `stage_check.py` 65 to 89), with the defect "names
   no operation". The file is not handed on; it is listed with the dropped artifacts and that reason. The repair then
   starts without a probe worker, and whatever looks for the newest model finds one with operations.
2. **One place that names the start.** `REPAIR_CONTEXT.json` gets `start`, the folder of the newest model with
   operations or null, and one sentence that goes with it. The prompt and `SKILL.md` (13) say to start where that file
   says. Without such a model the sentence is the owner's: "The previous round ended without a usable model. Start from
   the firmware." A device-first interpretation has no firmware; there it ends "Start from the device."
3. **The notes of the unfinished round.** Its `NOTES.md` is handed on, labelled as the claims of a round that did not
   finish. It is no artifact of the handoff: `stage_preparation._stage_inputs` takes the latest interpretation with
   artifacts, so notes alone would hide the older model.
4. **The feedback of the start.** The device's differences from the model that is the start stand beside the new
   `model_contract` entry.

The tasks still open need nothing: after a round without operations they are all of `TASKS.json`, which each round
gets.

Rule 1 was tried in a scratch copy, 25 changed lines: the run that lost its driver ends with the first model's package.
2 to 4 were not tried.

## Where this differs from the request

The request hands on the notes and the open tasks. On a supplied device the notes of an empty round are handed on
today, so the rounds that failed this way had them. If the worker stopped because it declined, its notes argue for
declining, hence the label in 3. Whether notes help or harm is not known. The records of the runs can say how many of
those rounds had declined; for these, ticket 07 is the cause and this one the consequence.

## What it changes in the tests in force

`test_interpreted_model_is_handed_off_with_validation_notes_and_only_a_broken_seal_stops` hands on two files that name
no operation. The rule it holds, that a model is handed on whether or not it validates, stays for every model with an
operation.

## Not in this ticket

A model with operations that fails validation goes to probe as before, although the runtime refuses it there too. A
round without operations still spends one of the two repairs.

## On a physical device

The same rule in `stage_check.py`. The run no longer launches a probe worker that has nothing to test.

## Behaviours to test first

In `tests/test_absent_model.py`, on both paths unless one is named:

- A8. A round whose model names no operation starts a repair, and no probe worker is launched.
- A9. The next workspace holds no model of that round, `start` is null, and neither the context file nor the prompt
  speaks of a latest candidate.
- A10. After a model with operations, `start` is that model, and the device's differences from it are in the feedback.
- A11. One wrong operation, then rounds without operations until the budget is spent: the run ends with a package of
  the first model.
- A12. The notes of the unfinished round are in the next workspace under their label, and hide no older model.
- A13. A device-first repair is told to start from the device.

## Done when

A8 to A13 pass, and the note on `absent_model` leaves [the open notes](../../.scratch/open-notes/noticed.md).
