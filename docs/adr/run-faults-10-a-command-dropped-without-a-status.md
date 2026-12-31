# A command the device drops without a status

Status: needs-triage

Seams: runtime (`behaviour.answer_of`, `behaviour_check`, one field of the engine's transcript) and the texts that
define `silent`. Amends [ADR 0018](0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md), decision 4.

## The workstream

`run-faults` corrects faults of the kit that runs with a model show. It has no decision record. Tickets
[01 to 06](../../.scratch/resolved.md#run-faults-tickets-01-to-06) and
[07 to 09](../../.scratch/resolved.md#run-faults-tickets-07-to-09) are resolved, and the rule of the first entry holds
for 10 and 11 too. The owner asked for 07 to 11 on 2026-12-27, said of 10 and 11 on 2026-12-28 that they can wait, and
asked on 2026-12-31 for this ticket to be rewritten around a stricter check. What these two say of the kit was seen with
scripted workers on invented devices: [script](../../.scratch/run-faults/experiment/faults.py),
[output](../../.scratch/run-faults/experiment/results.txt).

Order: 10 before the next run with a model, and [11](run-faults-11-a-write-the-device-refuses.md) before the next run on
a physical device, which its fault halts. Neither starts before the owner approves its design.

## State: open, and a wrong driver passes

A console can ignore a write and still print its prompt, and runs with a model have shown it. In the script's invented
shell, `level 7` returns its echo, `OK` and the prompt when it is carried out, and its echo and the prompt when it is
ignored. No answer of the table fits the second reply: `rejects` needs a reply that the step names as a rejection, and
the guide calls `silent` "no reply before the deadline". So a worker writes `accepts` with an empty `effect`, the check
wants that reply accepted, and the worker gives up the check of the confirmation. The driver then reports an ignored
write as done, and nothing stops it:

- `behaviour_check` passes. It asks whether the table and the model agree, and one worker wrote both.
- On the device the row is marked `agreed`.
- `qualify` refuses a driver that checks nothing but the end of the reply, and a run only notes that. It passes one that
  checks an echo it does not declare.
- The run starts no repair and ends "equivalent".

A driver that requires the confirmation reads the ignored request as no answer. That counts as the model's error and
starts a repair that no model can satisfy.

## What to build

On a console the echo of a request and the end of its reply come back whatever the device did. The end is the prompt,
the delimiter or the completion line that the step's receive rule names. The two alone are no answer, unless the table
says that the device accepts in this way.

1. **Reading: the end alone is silence.** `answer_of` looks for an acceptance and a declared rejection first, as today.
   Then it reads a completed reply that holds only its end, behind the echo the step declares, as `silent`, once the
   identity is verified, as for every silence. The engine marks such a reply (`end_alone`) in the transcript of a failed
   operation alone. Records of earlier packages still replay, since a record that verifies holds successful operations
   alone.
2. **Check: what the device tells apart, the driver tells apart.** The check compares two `accepts` rows of a write or
   an actuation that one request can meet, as far as its arguments tell. Where the device answers them differently and
   the driver reports the same for both, a row is a defect if it does not show what the request does in the other. A row
   shows the effects it lists, and where it lists none, the state its condition names. Where no read shows what the
   request does, the row is a defect when it holds the end alone and the other holds more. The defect names both rows
   and three ways out: the driver requires the confirmation, the row lists the state its reply confirms, or an output
   hands on the device's words.
3. **Check: the end alone against a `silent` row.** Where the unanswered step has an end, the check plays the echo and
   that end as well. A driver that accepts them is a defect, unless an `accepts` row states the same reply. Without this
   a worker can rename the row and keep the driver.
4. **Check: an echo is declared.** An accepted reply that begins with the request sent back, and holds more than that
   and its end, is a defect when the step declares no `echo`: the end alone cannot be seen behind it. Nothing is asked
   where another row states a reply without it, since the device then repeats the request as part of an answer, nor of
   models of 8 and 7, which cannot declare one.
5. **Texts: `silent` is defined by the same rule.** `INTERFACE_MODEL.md` ("Behaviour table", "An echo of the request"),
   the `interpret-interface` skill ("Behaviour") and "Answer" in `CONTEXT.md` say: "`silent`: the firmware gives no
   answer. Nothing comes back before the deadline, or only the echo and the end of the reply. The step still requires
   the confirmation. Where the firmware answers a request it ignored exactly as one it carried out, the row is `accepts`
   without an effect." An `effect` is what a read shows afterwards, also where that state held already.

Apart from `end_alone` no format changes. Within the limits below, a driver that reports the ignored request as done is
found whatever the worker writes:

| The row says | What finds the driver |
| --- | --- |
| `accepts`, with no effect or one that holds anyway | Part 2, if the other row lists an effect or this one holds the end alone |
| `silent` | Part 3, or part 4 where the driver checks the echo |
| `rejects` | The check as it is: the driver must report a rejection |
| `accepts`, with the effect that was asked for | The device, when a tester names the row: it reads back otherwise |
| Nothing, the row is missing | Part 4 where the driver checks the echo, else only what `qualify` refuses |

## Limits

- A line other than the echo that the device prints either way is not known as such. Only part 2 finds a driver that
  checks nothing but that line.
- Where neither row lists an effect, part 2 knows only the end alone. A driver that takes `BUSY` for `OK` then passes.
- `up_to` names no end, so parts 1 and 3 do not apply to it.
- A defect starts one repair in a run. If it stands afterwards, the run notes it and its verdict stays the same.

## On a physical device, and ticket 11

The same table and the same calls. A `silent` row of a write is still never sent, on any device. A driver that requires
the confirmation reports an ignored write as failed, so its effect stays uncertain (ADR 0011): the stage sends no later
write, and on the operator's binding the run stops. The wrong driver hid that. Ticket 11 as written settles refusals
alone, and an ignored write needs the same decision.

## Choices for the owner

1. **Every end counts (recommended).** A console read `until` its prompt's bytes, or up to a completion line, has the
   same fault. *Alternative:* only the prompt of a `lines` receive, as this ticket said before. The format already
   refuses such a model when it declares its echo and takes the prompt alone for an acceptance, so this would leave out
   the drivers that can go wrong.
2. **An undeclared echo is a defect (recommended).** A right driver that left the echo out is sent back for one more
   field. *Alternative:* `qualify` keeps such an echo in its unrelated reply, and so refuses a check that the echo alone
   meets. The right driver then stays as it is, but part 1 cannot read its ignored requests, and a run only notes what
   `qualify` refuses.

## Behaviours to test first

`tests/test_behaviour_table.py`; D2 and D8 in scripted runs:

- D1. The echo and the end alone read as `silent` for a prompt, a delimiter and a completion line. With one more line,
  or before the identity is verified, they show no answer, as today.
- D2. A read that the device drops this way, as a row says, starts no repair.
- D3. The transcript of a successful operation holds no mark, and a record made before this change replays.
- D4. Part 2 finds the driver under `until`, `up_to`, `lines` to a completion line, and `lines` to a prompt behind an
  undeclared echo, also where the row lists an effect that holds anyway, and where no read shows the effect.
- D5. Part 2 finds none where the device answers both rows alike, the arguments tell the rows apart, an output hands on
  the device's words, both rows show the requested state, or the end alone is the only acceptance.
- D6. Part 3 finds a driver that accepts the end alone, and none when an `accepts` row states that reply.
- D7. Part 4 asks for the echo, but not where only the end follows it, where a refusal comes without it, or in a model
  of 8 or 7.
- D8. A driver that takes the prompt alone for an acceptance goes back to interpretation, and the corrected one reports
  the ignored write as failed.
- D9. The three texts hold the definition of `silent`.

## Done when

D1 to D9 pass and decision 4 of ADR 0018 is amended. Two other ways to drop a command hold nothing up and are in the
[open notes](../../.scratch/open-notes/noticed.md): a device that confirms a write it ignored, and a command that never
has a reply.
