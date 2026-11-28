---
name: interpret-selfdescribing
description: Derive and qualify an executable interface model (interface-model/7) with the meaning of each operation from USB descriptors and any supplied protocol specification or vendor client source. Use when the workspace holds descriptor.json from the self-description rung.
---

# Interpret USB self-description

Produce `model.json` (`interface-model/7`), `replies.json`, `behaviour.json` (`interface-behaviour/1`) and `NOTES.md` using `INTERFACE_MODEL.md`.

## Evidence

- `descriptor.json`: raw/parsed USB descriptors and read-only request log; `ENDPOINT.md`: selected channel/binding.
- Optional `spec/` and split `spec/sections/NNN.txt`: named protocol specification.
- Optional `client/`: vendor source or offset excerpts of a hash-pinned original. Trace selection, framing, parsing and callers; names alone prove no semantics. Never execute it or assume firmware equivalence.
- Retry: revise from `defects.json` and supplied `previous/` files.

One model covers one channel. Select functional endpoints/interface exactly from descriptors. CDC is host UART; note it as unmodelled unless evidence defines its protocol.

Identity uses descriptor bytes: `usb_control` GET_DESCRIPTOR with request_type 128, request 6, value 256, index 0, exact length 18. Copy `device.raw_hex` into `prefix_hex` through vendor/product IDs.

## Operations

Descriptors alone do not define commands. Cite every `operations.<name>` and `operations.<name>.outputs.<output>` using a descriptor JSON pointer, quoted spec section or client source range. Use literal `recalled` only for prior knowledge of a protocol named by the descriptor when supplied evidence is absent; mark it as a probe hypothesis. Label source-assisted analysis and separate predictions from later observations.

Effects: `read` changes nothing; `write` changes state/configuration; `actuate` drives pins/outputs/targets. Choose the stronger effect when uncertain. Omit unsupported fields or use null where allowed; never guess bounds/replies.

USB `up_to` uses descriptor packet size, or a larger multiple only when protocol short-packet termination is supported. Use `exact` only for fixed unpadded replies. Length-framed replies need justified `max_bytes`/`max_reads`; composite length/padding needs source-backed bit layout. Use `match` only for proven echoed fields; a client parser alone does not prove echo. Pin reply headers and known error prefixes. Record data-dependent frame counts, unproved sequence rules and other runtime gaps instead of assuming short packets or leaving replies unguarded.

## Meanings

In `model.json`, write a `description` of each operation, parameter and output, the `unit` of each number, and an uncertainty where the evidence leaves a meaning open. A fresh agent that uses the emitted driver reads these and nothing of your evidence. `INTERFACE_MODEL.md` says how to write each of them, and when to narrow an output's `value` or write a precondition. `python3 validate.py .` lists what is still undocumented as `advice`.

## Finish

Use configured Python 3.11+ (full path on Windows). Run `python3 validate.py .`, fixing each reported defect. Write `interface-replies/2` with one `{"hex": ...}` per exchange/control, empty hex for no response. Derive bytes from descriptors/spec/source, never from the model. Run `python3 qualify.py . replies.json` until all covered operations qualify; list uncovered operations in notes.

Write `behaviour.json` as `INTERFACE_MODEL.md` describes under "Behaviour table": for each operation, a row for each answer the descriptors, specification or source state, in the order they give its conditions, citing them in `evidence_refs`. An operation sends its own request and nothing else; where the device refuses or ignores it, that answer is the result. Run `python3 behaviour_check.py .` and fix its defects.

Notes list each operation/decoder's source, predicted replies for probing, omitted interfaces, null/unsupported values and reasons. Work only here; no fetching/searching or USB/serial/network discovery/access. Preserve inputs, `validate.py`, `qualify.py`, `behaviour_check.py` and `_toolkit/`. Stop when the checks pass or after two hours.
