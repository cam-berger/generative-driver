# Reply shapes: several frames, an echo, a prompt

Status: resolved (01 to 10), built on 2026-12-19 and in review. The owner approved the specification on 2026-12-19
with each choice as recommended.

Implements [ADR 0018](../../docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md). Seams: runtime
(`engine`, `transports`, `checks`, `qualify`, `behaviour`, `evidence`, `faults`, `meanings`), interpret
(`interpret_tasks`, the briefs) and `INTERFACE_MODEL.md`.

## Problem

Two device types of the owner's firmware benchmark failed at `2e149be` for a reason in the kit. A Modbus write is
answered by 8 bytes or by a 5-byte exception, and no receive rule reads both. A console echoes the request and ends its
reply with a prompt that has no line end, and the manual listed the echo as unsupported. The drivers that work around
both use a step that sends nothing, which the qualifier fails 0 of 7. The [experiment](experiment/README.md) holds the
scripts and their recorded output.

## Interfaces

Every addition needs `interface-model/9`. A model that names 8 or 7 and uses one is refused by the addition's name.

1. **`frames` receive** (UART, TCP). `{"mode": "frames", "max_bytes": N, "frames": [F, ...]}` with 1 to 8 frames. `F`
   holds `sync_hex`, `length` and optionally `check` and `end_hex`, as a `frame` receive does. `length` is the object
   of a `frame` receive or an integer, the frame's whole length. Validation refuses a `sync_hex` that starts another
   frame's, and a fixed length that does not cover the sync, check and end bytes or exceeds `max_bytes`. A reply that
   starts with no frame's sync fails `framing` at the first byte that rules every frame out. A wrong check fails
   `integrity`, and a length field beyond `max_bytes` fails `limit`.
2. **`expect` on `frames`.** The step needs `expect`. Its `prefix_hex` or `equals_hex` starts with the sync of exactly
   one frame, the accepted frame; with one frame alone it pins one byte more, as `frame` requires. Every other frame is
   a rejection frame: a `reject_prefix_hex` entry starts with its sync. Every `reject_prefix_hex` entry starts with
   some frame's sync. The transcript entry of a completed `frames` exchange holds `frame`, the index of the frame read.
3. **Integer `length` on `frame`** (UART, TCP), the same rule for one frame.
4. **`match` on `frames`.** As on a USB `frame` exchange: 1 to 8 `{tx_offset, rx_offset, size}`. The ranges lie within
   the accepted frame's bytes before its check, for a fixed length, or its header, for a length field. They are
   compared when the accepted frame arrives and not for a declared rejection: a rejection frame, or a reply with the
   accepted frame's sync that starts with a `reject_prefix_hex` entry.
5. **`echo`** on an `exchange` (UART, TCP). `{"over_parts": [first, end), "then_hex": h}`; `then_hex` is 0 to 8 bytes
   and may be left out. The echo is the encoded `tx` parts of the range, then the literal. Its largest length plus the
   receive bound is at most 65536. The stream reader reads exactly those bytes first, compares them as they arrive and
   fails `echo_mismatch` at the first difference with the bytes received kept. The echo shares the step's deadline. A
   completed entry holds every byte in `rx_hex` and the echo's length in `echo_bytes`; expectations, `match`, captures
   and decoders get the reply without it. An exchange that times out after its whole echo arrived holds `echo_bytes`
   too, and `answer_of` reads it as `silent`: an echo is not an answer.
6. **Recording and replay.** A recorded transaction of a step with `echo` holds `echo_hex`. Replay compares it with the
   echo the model asks for, as it compares `tx_hex` and `rx`, and fails `replay_mismatch` on a difference. The engine
   checks again that the recorded bytes start with the echo.
7. **Fault.** `echo_mismatch` is the model's fault once the identity verified in the same execution and the host's
   before it (`faults.classify_failure`), as `timeout` is.
8. **`prompt`.** `"end": {"prompt": text}` on a `lines` receive, 1 to 64 printable ASCII characters. The reply is whole
   lines, none starting with the prompt, then the prompt with no line end. The read ends at the first line start
   followed by exactly the prompt's bytes. Refused with `end_on_reject`. A rejection does not end the read at
   `max_lines`: the prompt still follows. Expectations and decoders get the lines without the prompt; a reply of the
   prompt alone has no line.
9. **`interface-replies/3`.** A reply may be `{"echo_hex": e, "lines": [...]}` or `{"echo_hex": e, "hex": h}`: the echo
   the worker predicts from the firmware, sent before the reply. A step that declares `echo` needs one. The last entry
   of a line reply to a `prompt` step is sent with no line end. Behaviour rows take the same reply forms. The
   interpret assembly tags its replies 3 when one states an echo.
10. **Qualifier.** A scripted device answers a step that sends nothing: its reply follows the reply of the step before
    it, unasked. For a `frames` step the cases are built from the frame that arrived (`corrupt_check`, `bad_length`
    where it has a length field, `bad_sync` to a byte that starts no frame) and one case `error:<i>` for each frame
    `i` that a `reject_prefix_hex` entry names: a well-formed frame that starts with the first such entry, its other
    bytes zero, must be read whole, completed and `device_rejected`, and the case fails where no well-formed frame
    starts with it (`checks.frame_starting` decides which, from the reader's own length rules). A content change
    recomputes the check and leaves the other bytes as changed. For a reply with an echo the cases `echo_changed`
    and `echo_missing` must fail.
11. **Behaviour check.** Listed gains a rule: every rejection frame of a `frames` receive is the reply of a `rejects`
    row that ends at that step. A rejection frame no row replies with is a defect that names the frame.
12. **Advice.** `meanings.advice` says of a `frame` step whose `reject_prefix_hex` entry does not start with its
    `sync_hex` that the rejection can never be read. It changes no model's validity.

## Behaviours

Scripted evidence only. Devices are invented: a register device that answers a write with one of two frames, and a
console that echoes (`tests/reply_shape_devices.py`).

`tests/test_qualify_unprompted.py`:

- Q1. An operation whose second step sends nothing qualifies when its replies are right, and its rows are implemented.

`tests/test_reply_shapes.py`:

- T1. A model tagged 9 validates; one tagged 8 or 7 that uses `frames`, an integer `length`, `echo` or `prompt` is
  refused by that name; 8 and 7 are read as before.
- F1. A `frames` write reads its 8-byte acceptance and its 5-byte rejection. The rejection ends completed with
  `device_rejected` and `frame` 1, and nothing is sent after it.
- F2. A reply that starts with no declared sync fails `framing` before the deadline.
- F3. A frame with a wrong check value fails `integrity`.
- F4. Every result is the same for a reply delivered whole and one byte at a time.
- F5. Validation refuses two frames where one sync starts the other, a frame that is neither pinned nor named as a
  rejection, and a rejection entry that names no frame.
- F6. `match` on `frames` refuses an acceptance that repeats another request, and is not applied to a rejection frame
  or to a reply with the accepted frame's sync that starts with a `reject_prefix_hex` entry.
- F9. Advice names a `frame` step whose rejection does not start with its sync.
- E1. An echo that follows an ASCII argument is read for 7, 42 and 100.
- E2. One changed echo byte fails `echo_mismatch` at that step, the bytes received are kept, and the fault follows the
  identity rule.
- E3. A recorded exchange with an echo replays. The same record with one echo byte changed does not.
- E4. Expectations and decoders get the reply without the echo. The transcript holds every byte and `echo_bytes`.
- P1. A `lines` reply ends at a prompt with no line end. Prompt bytes inside a line do not end it.
- P2. `final_line_equals` meets the last whole line, not the prompt.

`tests/test_reply_shapes_checks.py`:

- F7. The qualifier passes a `frames` write with `match` and fails it at `unrelated` without, reads each rejection
  frame whole, and builds no `bad_length` case for a fixed length. A read that is data alone still shows the
  `unrelated` gap. A reject prefix keeps its case when it states a whole frame, bytes before a length field, or the
  accepted frame's sync, and a prefix that no well-formed frame starts with fails its case. On eight small
  declarations the frame found for a prefix agrees with trying every body and padding length in turn.
- F8. The behaviour check reports a rejection frame that no `rejects` row replies with.
- E5. The qualifier sends the predicted `echo_hex`, fails a model whose `echo` differs from it, and rejects a changed
  and a missing echo. A step that declares `echo` needs a reply that states one. A model that reads the echo as a
  reply line shows both cases as guard gaps. The shell's rows are implemented, and a row that predicts another echo
  is not. Assembled replies are tagged 3 when one states an echo (`tests/test_interpret_tasks.py`, 06-B8).
- P3. The qualifier sends the prompt with no line end, under LF and CRLF, whole and in pieces, and reads a rejection
  through its prompt. A model that ends at the last line leaves the prompt unread and does not qualify.
- M1. The manual states each addition under its tag, every exchange it shows validates in a model, and the replies it
  shows for the shell qualify the steps it shows. "Unsupported" no longer lists the echo of a request.

`tests/test_reply_shape_run.py`:

- R1. One run through the service on each stand-in device hands off a model tagged 9 whose probe record replays, on
  the engine and through the served tools, and ends equivalent by the smoke's own conditions.

Differences from the approved specification, each for the owner to confirm:

- `match` on `frames` (interface 4, F6) was named and not designed. The build needed it: a write whose acceptance
  repeats the request has no byte a literal can pin, so the qualifier's `unrelated` case reported the flagship write as
  unguarded.
- An echo that arrived before a timeout is read as silence (interface 5).
- "Prompt bytes inside a line do not end the read" is a test of the reader (P1), not a case the qualifier builds for
  each model.
- A reply may state an echo for a step that declares none. The scripted device then sends it, and the model must
  read it as reply bytes; `echo_changed` and `echo_missing` show whether it checks them (E5).
- `echo_changed` changes the first byte of the echo. The specification did not say which.
- A `silent` row replays as no byte at all. A row cannot state an echo that silence follows.
- From the review of the pull request: the `error:<i>` case is never left out. It is built for every frame that a
  `reject_prefix_hex` entry names, the accepted frame included, and it fails where no well-formed frame starts with
  the entry (interface 10). A reply with the accepted frame's sync that starts with an entry is a declared rejection
  and is not compared by `match` (interface 4), so it ends `device_rejected` and not as a failed match.

## Tickets

1. [The scripted device answers a step that sends nothing](issues/01-unprompted-replies.md)
2. [ADR 0018 and the records it touches](issues/02-adr-0018.md)
3. [Tag interface-model/9](issues/03-tag-9.md)
4. [`frames` in the engine and the stream reader](issues/04-frames-runtime.md)
5. [`frames` in the qualifier and the behaviour check](issues/05-frames-checks.md)
6. [`echo` in the engine, the stream reader, recording and replay](issues/06-echo-runtime.md)
7. [`echo` in fixtures and checks](issues/07-echo-checks.md)
8. [`prompt` completion](issues/08-prompt.md)
9. [Manual and interpret briefs](issues/09-manual.md)
10. [One run per addition through the service](issues/10-service-runs.md)

Order: 01 and 02 first, then 03. After 03, the pairs 04 and 05, 06 and 07, and 08 do not depend on one another. 09 and
10 come last.

## Rules for this work

- Invented devices and scripted transports only. The manual's examples name no real protocol or product.
- No step branches and no rule reads silence (ADR 0018, decision 1).
- "Record unsupported behavior; do not approximate it" stays in the manual as written.
