# 18. A receive rule denotes a self-delimiting reply language

Status: Accepted, 2026-12-19. The owner approved the specification with each choice as recommended.

Two device types of the owner's firmware benchmark failed at `2e149be` for a reason in the kit, not in the worker.

- **A refusal shorter than the acceptance.** A Modbus write of one register is answered by 8 bytes, or by a 5-byte
  exception whose function code has its top bit set. Every worker wrote `exact` 8, which waits out its deadline on a
  refusal. One wrote in its notes that the language "cannot express both lengths".
- **A console that echoes.** A FreeRTOS shell sends the request back, then its reply, then a prompt `> ` with no line
  end. `INTERFACE_MODEL.md` listed the echo under "Unsupported" and said not to approximate it, so the workers recorded
  the limit and wrote no driver.

The benchmark's reference drivers work around both with a second step that sends nothing: read 5 bytes with the refusal
named, then 3 more; read the echo by its length, then read to the prompt. We rebuilt such drivers and ran them through
the engine, the qualifier and the behaviour check over simulated devices
([recorded output](../../.scratch/reply-shapes/experiment/results.txt); scripted evidence, with no worker, no emulated
firmware and no physical device):

| Driver | On the simulated device | Qualifier |
| --- | --- | --- |
| Write, `exact` 8 | A refused write ends `timeout`, `fault: model`, and no answer is read | Qualifies, 7 of 7 |
| Write, `exact` 5 then `exact` 3 with nothing sent | A refused write ends `rejects` | Fails, 0 of 7 |
| Console, `exact` echo then `until` `> ` | Passes for a fixed command; an argument of another width fails | Fails, 0 of 7 |
| Console, `until` `> ` on a reply that holds `> ` | Returns the cut reply with `ok: true` | Not run |

So a change to the manual alone would not have held: the kit's own check passed the driver that fails and failed the
driver that works. The Modbus half was measured before, on 2026-12-10
([ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md)).

## Decision

1. **The principle.** A receive rule, with the request of its step, denotes a set of byte strings, its **reply
   language**. The language is **self-delimiting**: no reply is the start of another. The bytes alone then say where a
   reply ends, however they arrive, and a replay decides the same thing the live read decided. `exact`, `until`, `lines`
   and `frame` already are; `up_to` is not, and stays restricted as before. Every addition below keeps the property, and
   validation enforces the conditions it needs. No step branches, and no rule reads silence.
2. **`frames`.** On UART and TCP a receive may list 1 to 8 frames. Each has the fields of `frame`, and `length` may be
   an integer, the frame's whole length. No frame's `sync_hex` is the start of another's, so a reply belongs to one
   frame. A reply that starts with none fails `framing` at the first byte that rules every frame out. `expect` still
   says what a reply means: its positive `prefix_hex` or `equals_hex` pins exactly one frame, the accepted one, and
   every other frame is named by a `reject_prefix_hex` entry. The transcript records which frame arrived.
3. **`match` on `frames`.** A `frames` exchange may compare ranges of its accepted frame with the request, as a USB
   `frame` exchange can. The build showed the need: a write whose acceptance repeats the request has no byte a literal
   can pin, and the qualifier rightly reports that reply as unguarded.
4. **`echo`.** An exchange on UART or TCP may state which of its sent bytes the device sends back first: a range of its
   own `tx` parts, then up to 8 literal bytes. The runtime reads exactly those bytes, compares them as they arrive and
   fails `echo_mismatch` at the first difference. The transcript keeps every byte and counts the echo; expectations,
   captures and decoders get the reply without it. An echo that matches ties a reply to its request. It is never an
   acceptance: a console echoes before it parses. So an echo and then nothing before the deadline is the device's
   silence.

   Amended 2026-12-31, by the owner's decision: a console also ends its reply to a request that it ignored. So an
   echo and then only the end of the reply is the device's silence too. The end is the prompt, the delimiter or the
   completion line that the receive rule names. Where the device does accept with the end alone, an `accepts` row
   says so. The two other ways the owner was shown: only a prompt counts, or an echo that a step does not declare
   is no defect ([run-faults ticket 10](../../.scratch/resolved.md#run-faults-ticket-10)).
5. **`prompt`.** The `end` of a `lines` receive may be `{"prompt": text}`: whole lines, none starting with the prompt,
   then the prompt with no line end. Expectations and decoders get the lines without it.
6. **The tag.** The additions are `interface-model/9`. The tool still reads 8 and 7 as the same language without the
   later additions, and refuses each addition by its name in a model that names an earlier tag
   ([ADR 0010](0010-a-package-is-data-in-one-format.md), amended).
7. **The checks follow.** The qualifier builds each declared rejection frame and requires it to be read whole as the
   device's rejection. It sends the echo the worker predicted in `replies.json` (`interface-replies/3`, `echo_hex`),
   never one built from the model's own `echo`, so a declaration cannot confirm itself, and a changed and a missing
   echo must both fail. The behaviour check reports a rejection frame that no `rejects` row replies with. The scripted
   device sends the reply of a step that sends nothing after the reply before it, unasked, as a device does.

## Choices

1. **One receive rule with several frames (recommended, chosen).** Steps stay a straight line, which the qualifier, the
   behaviour check and the test for another task's command rely on. *Alternative:* a conditional step ("if byte 1 has
   its top bit set, read 3 more"), which makes a model a program and each check a path analysis.
2. **A verified echo (chosen).** It is the only check a console protocol offers that a reply answers this request, and
   it costs nothing at run time. *Alternative:* discard the same number of bytes unread, which accepts a stream that
   is out of step.
3. **`echo` on each step (chosen).** It is explicit, and a console may echo a command and not a password.
   *Alternative:* once on the channel, which is less to write and one more thing every step inherits unseen.
4. **`prompt` included (chosen).** Without it a console driver reads `until` the prompt's bytes, and a reply that holds
   them is cut and returned as a success. *Alternative:* frames and echo only, with that hole documented.
5. **A new tag (chosen).** It follows the decision of 2026-12-12 and lets a benchmark name the language beside the pin.
   *Alternative:* further fields under tag 8, which a runtime at the earlier pin refuses as unknown fields.

## Consequences

- `engine.py`, `transports.py`, `checks.py`, `qualify.py`, `behaviour.py`, `evidence.py`, `faults.py`,
  `INTERFACE_MODEL.md` and the interpret skills change; digests change.
- A refused request is read at once and as the device's answer, where it was a timeout blamed on the model.
- `echo_mismatch` is the model's fault once the identity has verified in the same execution and the host's before it,
  as a timeout is. On a write it leaves an uncertain effect ([ADR 0011](0011-what-leaves-an-effect-uncertain.md),
  unchanged).
- A replayable probe record holds successful executions only, so a rejection frame is shown on a device only by a
  `rejects` row the ledger records as `agreed`. The probe brief forbids a write sent to provoke a refusal, so such a
  row is usually `not_tested`; the counts of [ADR 0016](0016-the-verdict-says-what-was-tested.md) would show it.
- Still unsupported, and said so in `INTERFACE_MODEL.md`: a reply that only silence ends, such as a console that can
  print a line starting with its own prompt; an echo with line editing; unsolicited lines; a sync that depends on an
  argument. The local echo of a two-wire RS-485 adapter is a fact of the host's link and stays with the binding
  ([ADR 0017](0017-a-standard-protocol-is-a-runtime-profile.md), decision 4).
- `frames` states an exception reply without a profile. ADR 0017's profile is still the proposal for a standard
  protocol: it checks the effect from the function code and owns the unit address and the idle gap. If it is accepted,
  a Modbus device has two statements and the manual prefers the profile.
- A reply that is data alone still fails the qualifier's `unrelated` case in a `frames` receive, as in a `frame` receive
  (`modbus-rtu` ticket 03, the owner's choice).
- The two device types shaped this design, so they are development material for any claim about the kit
  ([ADR 0013](0013-how-a-generality-claim-is-measured.md), decision 4). The claim here is scripted: the reader and the
  engine implement the semantics. That a firmware echoes or refuses this way is claimed only from a run on emulated
  firmware or a device.
