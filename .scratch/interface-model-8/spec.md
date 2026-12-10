# Interface model 8 and behaviour table 2

Status: needs-triage (until ADR 0015 is accepted; ticket 01 can also start once ADR 0017 is accepted)

Implements [ADR 0015](../../docs/adr/0015-interface-model-8.md). Seams: runtime (engine, transports, qualify,
behaviour), configurator (ledger, dispatch outcome), interpret briefs and `INTERFACE_MODEL.md`.

## Interfaces

1. **Format.** `validate_model` accepts `interface-model/8` and, for one release, `/7` (and `/6` or earlier stays
   refused by name), converting `/7` on load with no
   change in meaning; `validate_table` likewise for `interface-behaviour/2` and `/1`. `checks_run` names the format
   read and the format converted to. A package records the model format it carries in its manifest's driver entry.
2. **TX from captures.** TX part `{"capture": c, "offset": o, "size": n}` or `{"capture": c, "field": {...decoder
   integer fields...}, "format": f, "transform": {"and": m, "or": v | {"arg": p}, "shift": s}}`. `c` is a capture of
   an earlier step of the same operation. Validation checks that the capture exists earlier, offsets fit its receive
   bound and the result fits `f`. Qualification derives the bytes from the predicted replies.
3. **Poll step.** `{"op": "poll", "read": name, "parameters": {...}, "until": [{"output": o, "operator": op,
   "value": v}], "interval_ms": 0–1000, "max_tries": 1–64}` (ADR 0015, decision 2). `name` is a `read` operation of
   the model with no poll of its own; parameters are literals or the enclosing operation's arguments and must satisfy
   the read's schema; `until` tests the read's decoded outputs with `eq`, `ne`, `lt`, `le`, `gt`, `ge`. The last
   try's outputs are available to the enclosing operation as `<step>.<output>`. Allowed in a `read` operation or
   after the last non-poll exchange of a `write`/`actuate` operation. Failure code `poll_exhausted`
   (`execution_error` class). The transcript lists every try.
4. **Encodings.** Decoder `size` 3; TX formats `u24le`, `u24be`, `i24le`, `i24be`, `i8`; frame `codec`: `cobs` (frames
   end at `00`) or `slip` (RFC 1055), decoded before sync, length and check; TX part `{"wrap": "cobs" | "slip",
   "parts": [...]}`.
5. **Session mode.** Channel field `"session": true`. `DeviceAccess` and `serve` hold one transport per session;
   probe and ground hold one per stage. Identity runs at open and after any transport error. A lost transport fails
   the call `session_lost`; `dispatch_outcome` reads it as inconclusive for reads and uncertain for effects, per
   ADR 0011. Without the field nothing changes.
6. **Table operators and effects.** State operators `in`, `not_in` (list of 1–64 values); `becomes` `{"add": n}`
   (numeric output, relative to the value read before the request) and `{"toggle": [a, b]}`. `row_call` reads the
   observation before the request for every relative effect.
7. **Row setup.** Row field `setup`: 1–8 `{operation, parameters}` of the same model, no row's own operation. A call
   naming the row resets the device (the model's reset operation, or the provider's `replace` on a supplied device),
   runs the setup, then the request. The report marks the condition `established`; a hidden condition that was
   established counts like `met`. A failed setup call ends the row call with no mark and names the failing step.
   Needs the run's `reset` grant.

## Tickets

1. [Read format 8 and convert format 7](issues/01-format-8-and-conversion.md)
2. [TX from captures](issues/02-tx-from-captures.md)
3. [Bounded poll step](issues/03-bounded-poll.md)
4. [24-bit integers and signed bytes](issues/04-integer-widths.md)
5. [COBS and SLIP frames](issues/05-cobs-slip.md)
6. [Session mode](issues/06-session-mode.md)
7. [Table operators and relative effects](issues/07-table-operators-effects.md)
8. [Rows that establish their own state](issues/08-row-setup.md)

Order: 01 first. Then 02 to 05 in any order, 06, 07, and 08 last (08 needs 07's table format and a reset path).

## Rules for this work

- Made-up devices and scripted transports only (`tests/toy_protocols.py`, `tests/line_device.py`).
- Each capability gets its paragraph in `INTERFACE_MODEL.md` with a worked example of an invented device, and the
  interpret briefs say when to use it. Digests change; update pinned ones only where a test requires it.
- No capability executes model-supplied code, regex or paths.

## Check after

On the development set of ADR 0013: count models that use each capability and their pass rate; on stored revisions
of the 2026-11-30 rerun, confirm every `/7` model converts and replays unchanged.
