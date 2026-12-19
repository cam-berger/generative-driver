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
