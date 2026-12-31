---
name: interpret-interface
description: Derive a bounded executable interface model (interface-model/9) with the meaning of each operation from supplied firmware or protocol evidence, using only provided tools and inputs, and qualify it offline against its own predicted replies before finishing.
---

# Interpret an executable interface

Read `INTERFACE_MODEL.md`. Deliver `model.json` (`interface-model/9`), `replies.json`, `behaviour.json` (`interface-behaviour/1`) and `NOTES.md`; no target-specific runtime. Use only supplied evidence/tools, no internet. Installed analysis executables/libraries may run outside the workspace; outputs, projects, caches and logs stay here. Input seals establish integrity, not filesystem/network isolation.

## Inputs and analysis

1. Read supplied `TASKS.json`: required behavior, outputs, units and grants, not command bytes. Implement each task as the firmware does it: an operation sends the commands the firmware requires for that task and nothing else, with several exchanges only where the firmware itself splits the task into commands, as arm, load, commit.
2. On repair, read `REPAIR_CONTEXT.json` and its named feedback (`DEFECTS.json`, `repair/DEFECTS.json` or `defects.json`); read standalone `defects.json` when supplied. It contains device differences and configurator validation defects (`model_contract`), never a grade. Prior candidates, mappings, replies, probe records and live journals are authorized same-run evidence; instrument readings are device evidence. Start where `REPAIR_CONTEXT.json` says, preserve sealed inputs, write root outputs and justify corrections from captures/measurements, not worker claims.
3. Use `BINDING_CONTEXT.json.runtime_channel` when supplied. Keep unresolved physical settings in notes; TCP does not verify UART baud, framing or pins. Bindings come from the host; never embed serial paths, destinations or FTDI URLs.
4. Before choosing a raw-image load base, run `python3 image_map_check.py image.bin`. Record its best mapping, absolute pointers/string targets, alternatives and any reset/header disagreement. A vector table alone is ambiguous. Carry the justified mapping into import and cite both mapped addresses and file offsets.
5. Inventory external interfaces separately from internal peripherals, with evidence/gaps. One model per channel/device; use separate directories for extras and identify the main output. An incidental peripheral cannot satisfy the requested mission.

Use the configured Python 3.11+ interpreter (full path on Windows). Record input hash, architecture/base, commands and output files. Verify exports exist and are nonempty; exit status alone is insufficient.

Navigation exports `references.tsv`, `strings.tsv`, `switches.tsv` help trace callers, strings and cases. Each defaults to 16 MiB (`--navigation-max-bytes` overrides); check `navigation.json` and `exports.truncated`. These are static facts, not proof code runs.

## Model rules

Every operation needs provenance, bounded typed arguments, effect and response guards. Identity must verify a response before other operations. Separate reads, writes and actuation; an effect label does not prove arbitrary bytes harmless. Keep unsupported clocks/framing/setup/decoders/operations explicit rather than inventing values or fake sensor measurements. Use host observations for unresolved physical facts.

Reproduce the firmware's answers. Where the firmware rejects or ignores a request, in a mode or for a value, the operation still sends it, and the device's answer is the result. Never send a command that belongs to another task so that a request succeeds: the caller owns that step. Say in the operation's `description` when the firmware rejects or ignores it.

Line replies: use `lines` ending at the firmware's completion line, never `up_to` or newline-only `until`. Identity separately pins firmware, version and machine tokens, plus `final_line_equals`/`final_line_token` and `reject_line_prefix`. Status pins its line shape; writes pin completion, not substring `ok`. `max_lines` is the most lines the firmware sends for the request. Name the line it sends for a refused command under `reject_line_prefix`, whether or not a completion line follows it: that line is the answer. The read still ends at the completion line, at `max_lines` lines or at the deadline, whichever comes first. Where the code shows that nothing follows the rejection line, set `end_on_reject`, and the read ends there. Where the firmware puts an empty line before its reply lines, as AT command sets do, set `skip_blank_lines`. Where a console prints its prompt with no line end after every reply, end the reply at `prompt`; where the code sends the request's bytes back before the reply, state them as `echo`. A value after a key and a blank, or at a place in a comma list, has its decoder in `INTERFACE_MODEL.md`, "Expectations and decoding".

Binary frames: use `frame` with evidence-backed sync, length and integrity. TX `check` covers exactly the bytes verified by firmware, including arguments. Derive width/polynomial/init/shift/final complement and covered range from code. Pin response codes with `prefix_hex` and errors with `reject_prefix_hex`. Where the code answers one request with frames of different shapes, as an acceptance and a shorter refusal, list each under `frames`; a frame that holds no length field takes an integer `length`. Record unsupported framing rather than approximating it.

## Meanings

Names, help texts and log messages in the firmware say what its operations mean, so use them as evidence. Where the firmware stores them encoded and decodes them itself when it runs, decoding them is part of this analysis. A name is evidence, not proof: what the code does decides.

In `model.json`, write a `description` of each operation, parameter and output, the `unit` of each number, and an uncertainty where the evidence leaves a meaning open. A fresh agent that uses the emitted driver reads these and nothing of your evidence. `INTERFACE_MODEL.md` says how to write each of them, and when to narrow an output's `value` or write a precondition. `python3 validate.py .` lists what is still undocumented as `advice`.

## Behaviour

In `behaviour.json`, list for each operation every answer the firmware's code can give: one row for each condition, in the order the handler checks them, with the reply, the effect a read shows afterwards and the code you read it from. `INTERFACE_MODEL.md`, "Behaviour table", gives the format. A mode or a value for which the firmware rejects or ignores the request is a row there, not only a sentence in `NOTES.md`. `silent`: the firmware gives no answer. Nothing comes back before the deadline, or only the echo and the end of the reply. The step still requires the confirmation. Where the firmware answers a request it ignored exactly as one it carried out, the row is `accepts` without an effect. Where a reply confirms a state that held already, that state is the row's effect. Later stages test the device row by row, and an answer a row predicts is never held against the model.

## Finish

Run `python3 validate.py .` and fix defects. Predict replies from handlers/literals, independently of the model: `interface-replies/1` has one line array per exchange; `/2` has whole-frame `{"hex": ...}` replies including checks; `/3` states the echo the firmware sends before a reply as `echo_hex`. Include completion lines and parameter values; exclude delay steps.

Run `python3 behaviour_check.py .` and fix its defects: every operation has a row, each row's replies give the row's answer through the model, what a console sends for a request it ignores does not pass for an acceptance, and no operation sends another's request before its own.

Run `python3 qualify.py . replies.json`; do not finish until every operation with replies qualifies. It tests complete/fragmented/faulted predictions, not device truth. Return model, replies, behaviour table, notes and exact gaps; later probes/grounding establish behavior. Do not modify validators, qualifier, checker, toolkit or sealed inputs. The host records usage; never invent token counts.
