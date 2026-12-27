# Names in the firmware are evidence

Status: needs-triage

Seams: brief texts (the prompt of `interpret_run`, the interpret skill, the task briefs).

## The workstream

`run-faults` corrects faults of the kit that runs with a model show. It has no decision record. Tickets 01 to 06 are
[resolved](../../.scratch/resolved.md#run-faults-tickets-01-to-06), and the rule of that entry holds for 07 to 11,
which the owner asked for on 2026-12-27. Each ticket states what is true at `40a2a5c`. For 08 to 11 that was seen with
scripted workers on invented devices: [script](../../.scratch/run-faults/experiment/faults.py),
[output](../../.scratch/run-faults/experiment/results.txt).

Order: 09, 08 and 07 before the next runs with a model, 10 and 11 later. 11 stops a run on a physical device, so it
comes before the next of those. None starts before the owner approves its design.

## State: open

A worker leaves the firmware's own names aside, or declines to decode them because it takes their encoding for a
protection. The driver then ties a command to the wrong task. No text a worker gets says that such names are evidence,
and none says what to do with text the firmware stores encoded.

| Text | Who reads it |
| --- | --- |
| `_prompt` in `_toolchain/interpret.py` (195 to 224) | the worker of an interpretation |
| `interpret-interface/SKILL.md`, "Meanings" (32) | the same worker, as `BRIEF.md` |
| `interpret_tasks/INVENTORY.md`, `HANDLER.md`, `CROSS_CHECK.md` | the workers of an interpretation that runs as tasks |

The workers of the last row get neither of the first two.

The prompt also says "Do not read passwords, plaintext oracle files or hidden final answers" (210). Two other texts say
whose they are, "evaluator passwords" (`agents.STAGE_BOUNDARY`, `candidate_context.py:118`). Without an owner the
sentence can be read as a ban on whatever the firmware keeps out of plain sight. Whether a worker ever read it so is a
guess.

## What to build

1. The owner's text, word for word, in all five: "Names, help texts and log messages in the firmware say what its
   operations mean, so use them as evidence. Where the firmware stores them encoded and decodes them itself when it
   runs, decoding them is part of this analysis."
2. One sentence after it: "A name is evidence, not proof: what the code does decides." A help text can be out of date,
   and the rule of this workstream is that no text tells a worker what to conclude.
3. The prompt, and `device_first.prompt` (88), say whose passwords must not be read: an evaluator's.

"Decodes them itself when it runs" is the right limit. The routine and its key are in the image, so nothing is
circumvented. An image that is itself encrypted, a readout protection and a secret the firmware checks stay outside.

## What this cannot show

This is a change of wording, and no check of the kit can replace it: a name that was misread or left aside looks like
any other description. The tests show that the text is there, not that a worker follows it. Only runs with a model show
that: count, before and after, the rounds that decline and the commands tied to the wrong task.

If rounds still decline, the next step is the operator's statement of authority over the firmware, which `start` would
record and the brief would quote. It has waited for the owner since tickets 01 to 06. The two do not overlap: this text
says what the analysis includes, and the statement says who may ask for it.

## On a physical device

A run on the operator's binding gives its worker the same prompt and brief. Only such a run interprets as tasks, so the
three task briefs matter there alone.

## Behaviours to test first

`tests/worker_texts.py` holds the text once.

- N1. The prompt that `interpret_run` returns and the `BRIEF.md` it seals hold it.
- N2. Each task's workspace holds it, for the inventory, a handler and the cross-check.
- N3. Each text that forbids a worker to read passwords says whose.

## Done when

N1 to N3 pass. The effect stays open until runs with a model are counted.
