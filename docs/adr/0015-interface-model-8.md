# 15. Interface model 8: what real device protocols need

Status: Proposed, 2026-12-04.

Note, 2026-12-12: the tag `interface-model/8` is now in use. It adds decoders and receive options for line replies, and `interface-model/7` is still read with no conversion
([ADR 0010](0010-a-package-is-data-in-one-format.md), amendment). None of the five decisions below is built. If this record is accepted, its additions need the next tag, or join 8 as
further fields; that choice is the owner's, and it holds for the additions of [ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md) too.

Note, 2026-12-19: the tag `interface-model/9` is in use too ([ADR 0018](0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md): a receive of several frames, the
echo of a request, a prompt as the end of a line reply). The additions below would need the tag after it. No decision of this record changes.

`interface-model/7` describes an operation as straight-line steps whose transmitted bytes are built only from
literals, parameters and checks (`interface_runtime/engine.py`, TX parts `hex`, `text`, `arg`/`format`, `check`).
Each call opens its own connection (ADR 0008, "How it runs" in `docs/design.md`). These limits keep a model
declarative and checkable, which ADR 0002 and ADR 0010 rightly protect. They also make common protocols
inexpressible:

| Need | Common in | Why /7 cannot express it |
| --- | --- | --- |
| Send bytes read earlier in the same operation | Read-modify-write of an I2C/SPI config register; echoed sequence numbers; challenge-response | TX parts cannot name a capture |
| Repeat an exchange until a reply shows readiness | Conversion-ready bits on ADCs and sensors; busy flags on flash and EEPROM | Steps are straight-line; only fixed delays |
| 24-bit integers; signed 8-bit arguments | 24-bit ADCs, pressure sensors; signed offsets | Decoder sizes 1/2/4/8; TX formats lack `i8` |
| Byte-stuffed frames | SLIP, COBS, HDLC | Frames need sync and a length field |
| Keep the connection open across calls | Boards that reset on serial open (DTR); sessions with a login | One connection per call |

The behaviour table (`interface-behaviour/1`) has the matching limit on the device side: a state test is `eq`/`ne` on
one output, and an effect sets an output to a constant or a parameter (`interface_runtime/behaviour.py`). Counters,
toggles and relative changes cannot be stated, so they end up as `unobservable` text that no call can test. Rows
cannot carry the requests that bring a device into their state, which the unobserved-conditions workstream parked
as future work (`.scratch/resolved.md`).

## Decision

A new model format `interface-model/8` and table format `interface-behaviour/2`, each a strict superset of its
predecessor. Nothing executes model-supplied code; every addition has fixed semantics the engine and the offline
qualifier both implement.

1. **Capture references in TX.** A TX part `{"capture": name, "offset": o, "size": n}` inserts bytes of an earlier
   capture of the same operation; `{"capture": name, "field": f}` inserts an integer field decoded as decoders do,
   then `{"transform": {"and": m, "or": v}}` may apply a bit mask and a parameter or literal. A capture used in TX
   must come from an earlier step; validation checks bounds.
2. **Bounded poll.** A step `{"op": "poll", "read": name, "parameters": {...}, "until": <tests on name's outputs>,
   "interval_ms": i, "max_tries": k}` runs a named `read` operation of the same model (its steps, without its
   preconditions) until the tests hold, at most `k` ≤ 64 times. A poll carries no exchange of its own, so it can only
   repeat a request the model declares as a read; there is nothing to match. Its parameters are literals or the
   enclosing operation's own arguments, and must satisfy the read's parameter schema, so any value the read accepts,
   interior values included, can be polled. The named read may not itself contain a poll. The enclosing operation's
   timeout budget counts every try. A poll that ends unsatisfied fails `poll_exhausted`. A poll step may appear in a
   `read` operation, or after the last effectful exchange of a `write`/`actuate` operation. The read label remains
   the model author's claim (`docs/support.md`); probe's instrument readings around a poll test it as for any read.
3. **Encodings.** Decoder `size` 3 and TX formats `u24le`, `u24be`, `i24le`, `i24be`, `i8`. Frame codec `cobs` and
   `slip` on UART, TCP and USB `frame` receive and as a TX wrapper.
4. **Session mode.** A channel may declare `"session": true`. A managed session, `serve` and fresh reuse then keep
   one transport open for the session's life; a run's probe and ground keep one per stage. Identity is verified once
   at open and again after any transport error. This amends ADR 0008's "every call opens the connection for that
   call" for such channels only.
5. **Table states and effects.** `interface-behaviour/2` adds state operators `in` and `not_in` (a list),
   effects `{"add": n}` and `{"toggle": [a, b]}`, and an optional `setup` on a row: up to 8 calls of the model's own
   operations, run in order after the configurator's reset and before the row's request, whose success
   **establishes** the row's hidden condition. A call naming a row with `setup` runs it.

`interface-model/7` and `interface-behaviour/1` stay readable for one release and are converted on load with no
change in meaning. `interface-model/6` and earlier stay refused by name, as today. A package keeps
`interface-package/3` and records the model format it carries.

## Choices

1. **One format bump carrying all five (recommended).** One migration for clients. *Alternative:* five separate
   bumps, more migrations but each smaller to review.
2. **A poll names a read operation (recommended).** It repeats only an operation the model declares as a read, so ADR 0011's rule needs no change. *Alternative:* allow polls anywhere with an explicit `idempotent` flag, which is a model author's
   claim the kit cannot check.
3. **Session mode opt-in per channel (recommended).** Unchanged behaviour for every existing model.
   *Alternative:* sessions for all channels, which changes how identity and uncertain effects are scoped everywhere.
4. **Row `setup` runs after a reset (recommended).** Needs a `reset` grant and a reset operation or a provider
   reset; rows without one stay hidden. *Alternative:* run setup without a reset, which leaves the starting state
   unknown and the test unsound.

## Consequences

- `engine.py`, `qualify.py`, `behaviour.py`, `INTERFACE_MODEL.md` and the three interpret briefs change; skill and
  toolchain digests change.
- A worker can now state read-modify-write correctly instead of writing a full byte that clobbers other bits.
- Poll and session add new failure codes (`poll_exhausted`, `session_lost`) that `dispatch_outcome` must classify.
- Unsolicited messages and continuous streams stay out of scope; a later ADR may add a subscription model.

## Workstream `interface-model-8`

Interface model 8 and behaviour table 2. Its tickets are `needs-triage` until this record is accepted; ticket 01 can
also start once ADR 0017 is accepted.

Seams: runtime (engine, transports, qualify,
behaviour), configurator (ledger, dispatch outcome), interpret briefs and `INTERFACE_MODEL.md`.

### Interfaces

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

### Tickets

1. [Read format 8 and convert format 7](interface-model-8-01-format-8-and-conversion.md)
2. [TX from captures](interface-model-8-02-tx-from-captures.md)
3. [Bounded poll step](interface-model-8-03-bounded-poll.md)
4. [24-bit integers and signed bytes](interface-model-8-04-integer-widths.md)
5. [COBS and SLIP frames](interface-model-8-05-cobs-slip.md)
6. [Session mode](interface-model-8-06-session-mode.md)
7. [Table operators and relative effects](interface-model-8-07-table-operators-effects.md)
8. [Rows that establish their own state](interface-model-8-08-row-setup.md)

Order: 01 first. Then 02 to 05 in any order, 06, 07, and 08 last (08 needs 07's table format and a reset path).

### Rules for this work

- Made-up devices and scripted transports only (`tests/toy_protocols.py`, `tests/line_device.py`).
- Each capability gets its paragraph in `INTERFACE_MODEL.md` with a worked example of an invented device, and the
  interpret briefs say when to use it. Digests change; update pinned ones only where a test requires it.
- No capability executes model-supplied code, regex or paths.

### Check after

On the development material of ADR 0013 (decision 4): count the models that use each capability, and those of them that
pass; on stored revisions of the 2026-11-30 rerun, confirm every `/7` model converts and replays unchanged.
