---
name: interpret-interface
description: Derive a bounded executable interface model (interface-model/7) with the meaning of each operation from supplied firmware or protocol evidence, using only provided tools and inputs, and qualify it offline against its own predicted replies before finishing.
---

# Interpret an executable interface

Read `INTERFACE_MODEL.md`. Deliver `model.json` (`interface-model/7`), `replies.json`, `behaviour.json` (`interface-behaviour/1`) and `NOTES.md`; no target-specific runtime. Use only supplied evidence/tools, no internet. Installed analysis executables/libraries may run outside the workspace; outputs, projects, caches and logs stay here. Input seals establish integrity, not filesystem/network isolation.

## Inputs and analysis

1. Read supplied `TASKS.json`: required behavior, outputs, units and grants, not command bytes. An operation sends the commands the firmware requires for that task and nothing else; use several exchanges in one operation only where the firmware itself splits the task into commands, as arm, load, commit. Never send a command that belongs to another task so that a request succeeds: the caller owns that step.
2. On repair, read `REPAIR_CONTEXT.json` and its named feedback (`DEFECTS.json`, `repair/DEFECTS.json` or `defects.json`); read standalone `defects.json` when supplied. It contains device differences and configurator validation defects (`model_contract`), never a grade. Prior candidates, mappings, replies, probe records and live journals are authorized same-run evidence; instrument readings are device evidence. Start from the latest candidate, preserve sealed inputs, write root outputs and justify corrections from captures/measurements, not worker claims.
3. Use `BINDING_CONTEXT.json.runtime_channel` when supplied. Keep unresolved physical settings in notes; TCP does not verify UART baud, framing or pins. Bindings come from the host; never embed serial paths, destinations or FTDI URLs.
4. Before choosing a raw-image load base, run `python3 image_map_check.py image.bin`. Record its best mapping, absolute pointers/string targets, alternatives and any reset/header disagreement. A vector table alone is ambiguous. Carry the justified mapping into import and cite both mapped addresses and file offsets.
5. Inventory external interfaces separately from internal peripherals, with evidence/gaps. One model per channel/device; use separate directories for extras and identify the main output. An incidental peripheral cannot satisfy the requested mission.

Use the configured Python 3.11+ interpreter (full path on Windows). Record input hash, architecture/base, commands and output files. Verify exports exist and are nonempty; exit status alone is insufficient.

Navigation exports `references.tsv`, `strings.tsv`, `switches.tsv` help trace callers, strings and cases. Each defaults to 16 MiB (`--navigation-max-bytes` overrides); check `navigation.json` and `exports.truncated`. These are static facts, not proof code runs.

## Model rules

Every operation needs provenance, bounded typed arguments, effect and response guards. Identity must verify a response before other operations. Separate reads, writes and actuation; an effect label does not prove arbitrary bytes harmless. Where the firmware rejects or ignores a request, the operation still sends it and the device's answer is the result; never prepend another task's command to make it succeed, and say in the operation's `description` when the firmware rejects or ignores it. Keep unsupported clocks/framing/setup/decoders/operations explicit rather than inventing values or fake sensor measurements. Use host observations for unresolved physical facts.

Line replies: use `lines` ending at the firmware's completion line, never `up_to` or newline-only `until`. Set `max_lines` to the most lines the firmware sends in one reply, error replies included; one-line replies take 1. Identity separately pins firmware, version and machine tokens, plus `final_line_equals`/`final_line_token` and `reject_line_prefix`. Status pins its line shape; writes pin completion, not substring `ok`.

Binary frames: use `frame` with evidence-backed sync, length and integrity. TX `check` covers exactly the bytes verified by firmware, including arguments. Derive width/polynomial/init/shift/final complement and covered range from code. Pin response codes with `prefix_hex` and errors with `reject_prefix_hex`. Record unsupported framing rather than approximating it.

## Meanings

In `model.json`, write a `description` of each operation, parameter and output, the `unit` of each number, and an uncertainty where the evidence leaves a meaning open. A fresh agent that uses the emitted driver reads these and nothing of your evidence. `INTERFACE_MODEL.md` says how to write each of them, and when to narrow an output's `value` or write a precondition. `python3 validate.py .` lists what is still undocumented as `advice`.

## Finish

Run `python3 validate.py .` and fix defects. Predict replies from handlers/literals, independently of the model: `interface-replies/1` has one line array per exchange; `/2` has whole-frame `{"hex": ...}` replies including checks. Include completion lines and parameter values; exclude delay steps.

Run `python3 qualify.py . replies.json`; do not finish until every operation with replies qualifies. Write `behaviour.json` (`interface-behaviour/1`, see `INTERFACE_MODEL.md`) listing every answer (`accepts`, `rejects`, `silent`) the firmware gives per operation, and run `python3 behaviour_check.py . behaviour.json` until it passes. These test complete/fragmented/faulted predictions and table consistency, not device truth. Return model, replies, behaviour table, notes and exact gaps; later probes/grounding establish behavior. Do not modify validators, qualifier, checker, toolkit or sealed inputs. The host records usage; never invent token counts.
