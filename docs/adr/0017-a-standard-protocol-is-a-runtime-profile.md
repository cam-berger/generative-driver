# 17. A standard protocol is a runtime profile, and the package carries the device's dictionary

Status: Proposed, 2026-12-10.

Note, 2026-12-19: [ADR 0018](0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md) added a receive of
several frames (`frames`, `interface-model/9`), so a model without a profile can now state an exception reply and
receive it as the answer `rejects`: the second row of the table below describes `interface-model/7` and 8. The other
rows stand, and so does every decision here. The `echo` of ADR 0018 is the firmware's echo of a request; the local
echo of an RS-485 adapter stays with the binding (decision 4).

The kit was built for devices whose protocol is the unknown. On a Modbus RTU device the protocol is published and
identical on every device. The unknown is the **register map**: which addresses exist, in which of four tables, with
what type, word order, scale, unit, access and side effect. `interface-model/7` has a worker restate the standard's
frame in every operation, and cannot state all of it. We wrote such a model by hand, ran it through the engine against a
simulated device, and ran the offline qualifier and behaviour check on it
([research note](../research/2026-12-10-modbus-rtu.md); scripted evidence, with no worker, no emulated firmware and no
physical device):

| Case | With `interface-model/7` |
| --- | --- |
| Register and coil reads, one register write | Work |
| An exception reply, the standard's refusal, to a `frame` read or an `exact` write | `framing`, or `timeout` at the step's deadline; `fault: model`; `answer_of` reads no answer, so no `rejects` row can be implemented |
| The qualifier on six correct reads with a checked CRC | Five fail, as does an invented non-Modbus device: a reply that is data alone has nothing to pin, and one of the two failing guards tests a frame it did not change |
| A 32-bit float stored low word first; a 64-bit float | Decodes to 2.36e-41; has no decoder |

Read from the code, not measured: the unit address and serial settings are literals of the model, though the
installation sets them; the serial transport does not wait for an idle line before a request and has no RS-485 direction
control or echo handling (`transports.open_transport`); a `read` label on UART or TCP is the model author's claim
(`docs/support.md`), though a Modbus function code says whether a request writes; and kind `protocol_library` (ADR 0014)
inventories "one command per callback entry" (`.scratch/interface-triage/spec.md`), which gives every FreeMODBUS device
the same four application callbacks.

A register read of any valid address gets a well-formed reply, so replay and ledger agreement (ADR 0016) say little
about whether an address, a scale or a word order is right: "frame checks do not prove decoding, physical meaning or
state sequencing" (`docs/support.md`).

## Decision

1. **A profile.** A **profile** is the installed runtime's implementation of one published protocol: its framing, reply
   rules and refusals. A `uart` or `tcp` channel may name one, as `"protocol": {"profile": "modbus-rtu/1", "unit": 1}`.
   A package stays data (ADR 0010) and names the profile it needs; a runtime without that profile and version refuses
   the model by name. `modbus-rtu/1` is the first.
2. **A profile step states the request, not the frame.** `{"op": "modbus", "function", "address", "quantity" | "values",
   "timeout_ms", "capture", "expect"}`. The profile builds the frame, reads the reply by the function code's rule, and
   checks its unit, function code, length and CRC, and a write's echo. A capture holds the reply's data alone. An
   exception reply is the answer `rejects`, with its code in the transcript; no reply is `silent`; a reply that is no
   valid frame is a transport fault and says nothing about the model.
3. **The effect follows the function code.** The profile knows which function codes of the standard write, and
   validation refuses a `read` operation that holds one. Any other function code is declared in the channel as data (the
   code and the shapes of its request and reply) and is never a `read`.
4. **The link belongs to the binding.** The unit address, baud rate, parity and stop bits are defaults in the model that
   the binding may override. Before each request the profile discards pending input, waits for the standard's idle gap
   and sends the frame in one write. After a try that got no valid reply it listens through a second deadline and
   discards what arrives, because a late reply carries nothing that tells it from the next one. A read request of a
   `read` operation may be repeated after silence or an invalid reply, up to a count the link states, with every try in
   the transcript. No request of a `write` or `actuate` operation is repeated, whatever its function code (ADR 0011).
   Unit 0, the broadcast address, is refused.
5. **Conformance is measured on each device.** A fixed set of read requests, chosen by the kit and not by a worker, runs
   on each device at probe, and what the device did is kept with the probe handoff. A departure from the standard is a
   fact about the device, stated as rows of the behaviour table and never assumed away.
6. **The model carries the device's dictionary.** Decoders and TX formats gain a word order for values that span
   registers, and a 64-bit float. A channel may list the address ranges each table serves, and the profile then refuses
   a model's request outside them before any I/O. These, the profile field and the step join `interface-model/8` (ADR
   0015).
7. **The inventory of a register-map device is its register map.** One row per item: table, **wire address** (the number
   sent in the request, counted from zero), count, type, word order, scale, unit, access and source, with the source's
   own notation and the rule that converts it to a wire address. From documents it is written in device-first
   interpretation (ADR 0009). From firmware, kind `protocol_library` supplies the library's callbacks and its **address
   bias** (the constant it adds to a wire address before it calls the application), and the rows are the address ranges
   those callbacks accept, not the callbacks.
8. **Acquire can question a register-map device.** Read-only and opt-in, as the I2C scan and sweep are: the standard's
   identification requests, a scan of link settings that starts from the documents', and a sweep of the four tables that
   reports where the device begins to refuse.
9. **The verdict says how each meaning was confirmed.** For every output of every model, on any channel, the
   configurator records an **anchor** from its own records:

   | Anchor | What the configurator holds | What it confirms |
   | --- | --- | --- |
   | `reference` | An instrument reading of the same unit that agreed within the mission's tolerance | The value: item, encoding, scale and unit |
   | `pinned` | A live reply that met the bytes and the decoded value the model stated before the device first answered that request | The value its decoder gives at the requested address, for an item that is constant; which item the address holds rests on the documents, and the unit stays the document's |
   | `readback` | An `agreed` row whose effect read back through this output | That the output reads what the write changes; a scale or word order wrong in both still agrees |
   | `none` | A well-formed reply | Nothing about the meaning |

   `coverage` (ADR 0016) lists each output's anchor, and an output with neither `reference` nor `pinned` goes to ground
   as an open question. In device-first interpretation, where no firmware stands behind a meaning, such an output
   carries a warning in the model, so the tool an agent reads says its meaning was not confirmed on the device.
10. **A run on a supplied device may start from documents.** `start` accepts `device`, `documents` and `mission` without
    `firmware`, and interpretation is then device first. Evaluation under ADR 0013 gains an axis for what the kit was
    given: firmware, documents or both.

## Choices

1. **A profile in the runtime (recommended).** The standard is written and tested once, a `read` label is checked, and a
   model moves to another link by changing its channel. The accepted design names the place: "new behavior uses a shared
   runtime capability" (`docs/design.md`). *Alternatives:* widen the generic frame primitives, after which every
   operation still restates and requalifies the frame, under the cap of 64 operations; or expand a register map into
   generic frames at emit, which welds a package to one link and unit address and leaves `read` unchecked at run time.
2. **One profile in code now (recommended).** A further profile needs a corpus cell that uses it (ADR 0013), as a
   further library does in `.scratch/interface-triage` ticket 06. *Alternative:* a protocol-description language now,
   fitted to a sample of one.
3. **A function code the profile does not know is never a `read` (recommended).** In the manuals read, such codes are
   commands (a reset, a calibration), and the kit cannot check the claim. *Alternative:* the model labels it, as on any
   channel today.
4. **Conformance measured on each device (recommended).** `INTERFACE_MODEL.md` tells a worker to derive a check "from
   evidence, not protocol familiarity"; measuring each device against the standard keeps that rule. *Alternative:* trust
   the standard, and meet each departure as an unexplained failure.
5. **Anchors label and do not withhold (recommended).** `equivalent` keeps the rule of ADR 0016. *Alternative:* `true`
   needs `reference` or `pinned` on every output the mission requires, which is stricter but turns most runs on real
   hardware without an instrument to `null`.
6. **A start from documents (recommended).** In our judgement most deployed register-map devices come with a manual and
   closed firmware, so a grader that needs an image cannot measure the common case. *Alternative:* grade firmware cells
   only and leave document runs to self-evidence, the weakest verdict where a wrong meaning is likeliest.
7. **A write that changes the link or cannot be undone stays out of the model unless the mission names it
   (recommended).** *Alternative:* emit it as an `actuate` operation with a warning.

## Consequences

- The runtime grows by one protocol's rules, and each later profile adds more. It carries one version of a profile and
  refuses another by name, as it does for formats. This does not bring back the register model family that ADR 0010
  deleted: that family shipped a conversion module a worker wrote, and a profile is the installed tool's own code.
- Conflicts with accepted text, each amended only as stated here: ADR 0009's last sentence ("A run on a supplied device
  always has an image"); the client interface's rule that `device`, `firmware` and `mission` come together;
  `INTERFACE_MODEL.md`'s "automatic reconnect/retry" among unsupported features, for the reads of a `read` operation on
  a profile channel; and the engine's rule that an identity read pins data, since a device with no constant item is
  identified by its unit address alone, and its model must say so.
- Decisions 9 and 10 need no profile and apply to every channel. They can be accepted without decisions 1 to 8, and
  those without them.
- Amends proposed records: ADR 0015 (format 8 gains the items of decisions 1, 2 and 6; `.scratch/interface-model-8`
  ticket 01 can start when either record is accepted), ADR 0014 and `.scratch/interface-triage` ticket 06 (the unit of
  the inventory), ADR 0016 (`coverage` gains anchors) and ADR 0013 (the new axis).
- `engine.py`, `transports.py`, `qualify.py`, `behaviour.py`, the acquire tools, `INTERFACE_MODEL.md`,
  `docs/support.md`, `docs/client-interface.md` and the interpret and device-first briefs change; digests change.
- The qualifier fails a correct reply that is data alone on any framed protocol. `.scratch/modbus-rtu` ticket 03
  corrects that and waits for no part of this decision.
- Every device, document and library the research note names shaped this design, so each is development material under
  ADR 0013 decision 4. Someone other than the designer chooses and seals the test devices before the profile is written
  (`.scratch/modbus-rtu` ticket 01).
- A package on a profile channel earns its verdict as any package does: its probe record replays through the profile,
  and fresh reuse runs the emitted package on the device. Emulated firmware shows the firmware path and cannot show bus
  timing; scripted tests show neither. The idle gap, direction control and echo handling are claimed only from recorded
  runs on physical RS-485 hardware.
- A reply later than the second deadline of decision 4 can still be taken for the next request of its shape, since a
  frame carries no transaction number. The profile bounds that case and the driver states it for every read with bytes
  that no `expect` pins (spec interfaces 5 and 6); the profile does not remove it.
- Out of the first version: Modbus ASCII, Modbus TCP, broadcast, several units on one port within one run, a scale read
  from another register, and values that mean "not implemented".
