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
inventories "one command per callback entry" (ADR 0014, workstream `interface-triage`), which gives every FreeMODBUS device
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
   further library does in `interface-triage` ticket 06. *Alternative:* a protocol-description language now,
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
- Amends proposed records: ADR 0015 (format 8 gains the items of decisions 1, 2 and 6; `interface-model-8`
  ticket 01 can start when either record is accepted), ADR 0014 and `interface-triage` ticket 06 (the unit of
  the inventory), ADR 0016 (`coverage` gains anchors) and ADR 0013 (the new axis).
- `engine.py`, `transports.py`, `qualify.py`, `behaviour.py`, the acquire tools, `INTERFACE_MODEL.md`,
  `docs/support.md`, `docs/client-interface.md` and the interpret and device-first briefs change; digests change.
- The qualifier fails a correct reply that is data alone on any framed protocol. `modbus-rtu` ticket 03
  corrects that and waits for no part of this decision.
- Every device, document and library the research note names shaped this design, so each is development material under
  ADR 0013 decision 4. Someone other than the designer chooses and seals the test devices before the profile is written
  (`modbus-rtu` ticket 01).
- A package on a profile channel earns its verdict as any package does: its probe record replays through the profile,
  and fresh reuse runs the emitted package on the device. Emulated firmware shows the firmware path and cannot show bus
  timing; scripted tests show neither. The idle gap, direction control and echo handling are claimed only from recorded
  runs on physical RS-485 hardware.
- A reply later than the second deadline of decision 4 can still be taken for the next request of its shape, since a
  frame carries no transaction number. The profile bounds that case and the driver states it for every read with bytes
  that no `expect` pins (interfaces 5 and 6 of the workstream below); the profile does not remove it.
- Out of the first version: Modbus ASCII, Modbus TCP, broadcast, several units on one port within one run, a scale read
  from another register, and values that mean "not implemented".

## Workstream `modbus-rtu`

Modbus RTU: a runtime profile and the device's register map. Its tickets are `needs-triage` until this record is
accepted; ticket 01 is `ready-for-human` now, and ticket 03 waits for no record.

Evidence: the
[research note](../research/2026-12-10-modbus-rtu.md) and the [experiment](../../.scratch/modbus-rtu/experiment/README.md) behind it.
Seams: runtime (engine, transports, qualify, behaviour, a profile module), configurator (probe, ledger, verdict),
toolchain (acquire, interpret and device-first briefs), client interface.

### Terms

- **Profile**: the installed runtime's implementation of one published protocol. `modbus-rtu/1` frames a request as unit
  address, function code, data and CRC-16, as the serial-line standard does.
- **Request**: what a `modbus` step states: a function code with an address and a quantity or values.
- **Table**: one of the standard's four address spaces: `coils`, `discrete`, `input` and `holding`.
- **Wire address**: the address sent in a request, counted from zero. A document's "40001" or "register 1" is a
  notation, never a wire address.
- **Address bias**: the constant a firmware library adds to a wire address before it calls the application.
- **Register map**: the inventory of a register-map device, one row per item.
- **Link**: what the installation sets: unit address, baud rate, parity, stop bits and the bus options of interface 5.
- **Conformance record**: what one device did with the fixed requests of interface 7.
- **Anchor**: how the configurator knows an output's meaning was confirmed (ADR 0017, decision 9).
- **Development material**: a device, document or library the design was made from. The research note lists it.

### Interfaces

1. **Channel protocol.** A `uart` or `tcp` channel may hold `"protocol": {"profile": "modbus-rtu/1", "unit": 1,
   "ranges": {"holding": [[0, 20]]}, "functions": {}, "read_retries": 0}`. `profile` and `unit` (1 to 247) are required.
   `ranges` lists, for a table, the `[first, count]` ranges the documents or the firmware say exist; when a table has
   ranges, a `modbus` step outside them is refused before any I/O. The refusal binds the model's steps, not the kit's
   own requests of interfaces 7 and 9. `validate_model` refuses a profile the runtime does not hold, naming it and the
   profiles it holds. A profile channel takes `modbus` and `delay` steps only: an `exchange` step there could send a
   write the effect check never sees. A device that does not keep the standard's frame uses a channel without a profile,
   as today. On `tcp` the same frames travel over the stream (an emulated UART, a serial server); that is not Modbus
   TCP.
2. **The `modbus` step.** `{"op": "modbus", "function": 3, "address": 2, "quantity": 1, "timeout_ms": 1000, "capture":
   "r", "expect": {"equals_hex": "1234"}}`.
   - Functions of `/1`: reads 1, 2, 3 and 4 (`address`, `quantity`); writes 5 (`address`, `value` of 0 or 1), 6
     (`address`, `values` of two bytes), 15 (`address`, `quantity`, `values` of packed bits) and 16 (`address`, `values`
     of an even length); with ticket 13, the identification reads 17 and 43 with `"mei": 14`. Another code is declared
     (interface 3) or refused by name.
   - `address` is an integer, or `{"arg": name, "base": b, "stride": s}` over an integer parameter whose bounds keep the
     whole request inside 0 to 65535 and inside one declared range. `quantity` is an integer within the standard's limit
     for the function. `values` are TX parts (`hex`, `arg` with `format`), with no `check` part.
   - The profile reads the unit and the function code, then an exception code, or the byte count and data of a read, or
     the four echoed bytes of a write, then the CRC. A bad CRC is error `integrity`, as on a `frame` today. Another
     unit, another function code, a byte count that does not fit the request and an echo that differs from the request
     are error `protocol`. Both carry `fault: host`, as `integrity` does today: on a profile channel the model cannot
     state a frame wrongly, so neither is a reason to repair it.
   - The capture is the reply's data: for a read, the bytes after the byte count, so offset 0 is the first register.
     `expect` (`equals_hex`, `prefix_hex`) is over the capture. `reject_prefix_hex` has no use here.
   - A transcript entry holds the whole frames as `tx_hex` and `rx_hex`, and `modbus: {function, address, quantity}`. An
     exception adds `device_rejected: true` and `exception`, and the call ends as a rejection does today, so `answer_of`
     reads `rejects`. A deadline with nothing received, and nothing in the listening that follows it (interface 5),
     reads `silent`.
   - Identity is a `read` operation of `modbus` steps. It pins data with `expect` where the device holds a constant
     item. Where the device holds none, the operation carries the uncertainty `identity_by_address`, and only then is an
     identity step without `expect` accepted; the tools of every `write` and `actuate` operation repeat the warning.
3. **Effect and declared functions.** A `read` operation holds only functions 1, 2, 3, 4, 17 and 43 with `mei` 14. An
   operation that holds 5, 6, 15, 16 or a declared function is `write` or `actuate`. A declared function is
   `"functions": {"66": {"request": {"max_bytes": n}, "reply": {"bytes": n}}}`, for a code in the standard's
   user-defined ranges (65 to 72, 100 to 110) or a public code `/1` does not implement; a step sends it with `"data"` as
   TX parts, and its exception reply has the standard's shape. `docs/support.md` then says what the check shows: on a
   profile channel a `read` operation sends only requests the standard defines as reads. It does not show that the
   device left its state unchanged, which `effect-labels` ticket 01 observes.
4. **Word order and 64-bit values.** Decoders `integer` (size 4 or 8) and `float32`, and a new decoder `float64`, take
   `"word_swap": true`: the value's 16-bit words are reversed, then `byteorder` applies. TX formats gain `u64le`,
   `u64be`, `i64le`, `i64be`, `f64le` and `f64be`, and an `arg` part of four or eight bytes takes `word_swap` with the
   same meaning. This interface needs no profile.

   | A value `ABCD` arrives as | `byteorder` | `word_swap` |
   | --- | --- | --- |
   | `ABCD` | `big` | absent |
   | `CDAB` | `big` | `true` |
   | `DCBA` | `little` | absent |
   | `BADC` | `little` | `true` |
5. **Link and bus discipline.** For a profile channel, a binding may hold `"link": {"unit", "baudrate", "parity",
   "stopbits", "read_retries", "idle_gap_ms", "rts", "local_echo"}`, each optional and each overriding the model's
   default; a `tcp` binding takes `unit`, `read_retries` and `idle_gap_ms`. `binding_identity` ignores `link`, so the
   lease stays the port. Before each request the profile reads and discards pending input (kept in the transcript as
   `discarded_hex`), waits until the line has been idle for the larger of 3.5 character times and 1.75 ms (or
   `idle_gap_ms`, if larger), and sends the frame in one write. After a try that ended without a valid reply, the
   profile listens for a further `timeout_ms` and discards what arrives, kept in the entry as `late_hex`, before it
   sends anything else or returns: a reply carries no transaction number, so one that comes late would be read as the
   reply to the next request of the same shape. A reply accepted on a later try is followed by the same listening, since
   it may answer an earlier try and leave another on the way. This bounds the lateness the profile tolerates at one
   further deadline and does not remove the case. The identity read that opens every call refuses a late reply that does
   not meet its pin. A late reply to an earlier identity read holds the pinned data and passes, and the reply to the
   current one can then arrive during the next read and be decoded there if that read has the same shape; the statement
   of interface 6 covers this case and the rest. A request of a read function in an operation labelled `read` is
   repeated after silence or an `integrity` or `protocol` error, at most `read_retries` times (0 to 3, default 0), each
   try a transcript entry. `silent` needs every try silent through its listening; a try with `late_hex` is a `timeout`,
   since the device answered. A write, a declared function and every request of an operation labelled `write` or
   `actuate` are sent once: a read that changes the device is labelled so (interface 3), and repeating it would repeat
   its effect. `rts` (`high_on_send`, `low_on_send`) uses the serial library's RS-485 mode where the platform has one,
   never a toggle from user space. With `local_echo`, the profile reads back exactly the bytes it sent before the reply;
   other bytes are a `protocol` error. Unit 0 is refused in the model and in the binding.
6. **Checks.** In `replies.json` and in a row's `replies`, a `modbus` step's reply is `{"data_hex": ...}`,
   `{"exception": code}` or silence, and the kit builds the frames. The qualifier's faults for a `modbus` step are an
   exception reply, another unit, another function code, a wrong byte count, a bad CRC, a truncated reply and split
   delivery. It decodes `data_hex` for stable outputs. A step with `expect` is also tested with its pinned data changed.
   `unrelated` does not apply to bytes no `expect` pins, because a register read's reply names neither its address nor
   its request. Where a read step has such bytes, with no `expect` or with one that pins part of its data, the result
   holds `undiscriminated: ["address"]` once for the channel, and the driver states that a stale reply of the same shape
   would be decoded for them. `behaviour_check` reads `rejects` from an exception reply and `silent` from silence.
7. **Conformance record.** A read-only tool, `modbus_conformance`, offered at probe and in device-first interpretation.
   The kit fixes its requests from the model's channel; a worker chooses when it runs and nothing else.

   | Request | Conforms when |
   | --- | --- |
   | The first request of the identity operation | A valid reply; its latency is recorded |
   | The same frame with its CRC inverted | Silence until the step's deadline |
   | Function 17, and function 43 with `mei` 14 | A valid reply or exception 01 |
   | For each declared range, one item at its first and at its last address | Data |
   | With the operator's opt-in, for each declared range, one item just below and just above it, where that address exists (0 to 65535) and no other range holds it | Exception 02 |

   The result, `protocol-conformance/1`, lists each request with what was expected and observed and names the
   departures. It also names each request it did not send and why: no opt-in, no such address, or an address inside
   another range. The tool's requests are the kit's own, so the range refusal of interface 1 does not apply to them. It
   is an artifact of the probe handoff, hashed and bound to the model that wrote it as a probe record is, and the
   handoff's configurator check says `recorded`, `not_run` or the number of departures. A package's five files stay as
   they are, so a departure reaches a package's reader only where the model states it as a caveat. A departure is no
   defect of the model. The behaviour table states what the device does, such as `silent` for a function it does not
   serve.
8. **Register map.** `registers.json`, `register-map/1`: `{"limits": {"registers_per_read", "source"}, "items":
   [{"name", "table", "address", "count", "type", "byteorder", "word_swap", "scale", "unit", "access", "hazard",
   "notation": {"as_written", "rule"}, "source"}]}`. Addresses are wire addresses. `notation` keeps what the source
   printed and the rule applied to it, one rule per table and source. `hazard` is `link` (the item changes the unit
   address, baud rate or parity) or `irreversible` (a calibration, a counter reset, a factory reset); such an item is
   left out of the model unless the mission names it. The map is the inventory of interpretation, not a file of the
   package: the model stays the one statement of the driver (ADR 0010). An offline check, `register_check(model, map)`,
   says whether every `modbus` step addresses whole items of the map and nothing between them, whether each output's
   decoder agrees with its item, and which items no operation serves. One operation may read neighbouring items in one
   request, within the device's stated limit.
   - *From documents:* written first in device-first interpretation, from the supplementary documents, before any
     request beyond identity.
   - *From firmware:* a library's entry in `libraries.json` (`interface-triage` ticket 06) holds, for each
     table, a hint to its callback and the address bias. The rows are the address ranges a callback accepts, with the
     bias removed, and a callback's range check becomes a `rejects` row.
9. **Acquire.** Three tools, read-only and opt-in, each for an explicit port, as `acquire_bus_scan` and
   `acquire_register_sweep` are.
   - `acquire_modbus_identify`: functions 43 with `mei` 14 and 17; the reply is kept as identity evidence.
   - `acquire_modbus_scan`: listens first (`acquire_serial_listen`); if another host is already polling, it reports the
     frames it saw and sends nothing. Otherwise it tries the documents' link settings, then a bounded list the operator
     gives, one read request each. Never unit 0.
   - `acquire_modbus_sweep`: functions 1 to 4 over windows the operator bounds; it splits a refused block to find where
     the device begins to refuse, and compares snapshots for constant and changing words, as the I2C sweep does. A
     device that answers every address gives no edges, and the result says so.

   `protocols.json` gains `modbus-rtu`, with pinned sources of the two standards for `acquire_protocol_spec`.
10. **Anchors.** The configurator computes, for each `operation.output`, the strongest of `reference`, `pinned`,
    `readback` and `none`, from its own records and never from a worker's report. `reference`: an instrument comparison
    of `supplied/instrument_evidence` that agreed. `pinned`: a step `expect` covers every byte the output decodes, the
    output states the one value those bytes stand for as a `value` rule (an `enum` of one member, or bounds no further
    apart than one millionth of the larger one's magnitude, room for a float32's rounding), and the run's first live
    exchange with that request already ran under both and succeeded. Validation refuses a model whose pinned bytes
    decode outside that rule, so a pinned output reads the stated value or the model fails before any I/O, and the
    engine checks every reading against the rule as it does today. An `enum` of several members pins nothing:
    `enum: [1, 256]` admits the bytes `0001` read in either byte order. Bytes that are all `00` or all `ff` pin nothing,
    since a register nobody set reads the same. An `expect` or a rule written after the device had answered that request
    anchors nothing, since the device's own reply would then confirm itself. A pin confirms the value its decoder gives
    at the requested address, and a pinned output stays out of `outputs_unconfirmed`; which item that address holds
    rests on the documents, since a reply does not name its address, and the unit stays the document's. `readback`: an
    `agreed` row report with an effect that read back through the output. `coverage` gains `outputs` (the anchor of
    each) and `outputs_unconfirmed` (those with neither `reference` nor `pinned`). The stage notes name the unconfirmed
    outputs as one open question for ground. In device-first interpretation the brief asks for the uncertainty
    `not_confirmed_on_device` on each output it does not pin in this way, as it asks for `not_exercised` on a write
    today, and the tool renders it as a `Warning:` line. When ground is observed in such a run, an unconfirmed output
    without it is one `anchor` entry of the device diff: it starts a repair once and is then an open question, as a
    behaviour defect is. The notes also name a confirmed output that still carries it.
11. **Start from documents.** `start` accepts `documents`, a list of `{path, sha256}`, with `device` and `mission`, and
    with or without `firmware`. Without `firmware` the descriptor holds no `firmware_sha256`. The service hashes each
    document as it hashes the firmware. Without `firmware`, interpretation runs device first with the documents laid out
    as supplementary documents; with it, interpretation is firmware first as today. The verdict is the evaluator's, as
    for any supplied run, and names what the kit was given: `firmware`, `documents` or `both`. The client interface
    takes its next version.

### Tickets

1. [Seal the test devices and write the cells](modbus-rtu-01-seal-test-devices.md)
2. [A simulated register-map device with planted disagreements](modbus-rtu-02-simulated-register-map-provider.md)
3. [A reply that is data alone can qualify](modbus-rtu-03-qualify-data-only-replies.md)
4. [The profile seam and the `modbus` step](modbus-rtu-04-profile-and-modbus-step.md)
5. [The effect follows the function code](modbus-rtu-05-effect-from-function-code.md)
6. [Qualifier and behaviour check for profile steps](modbus-rtu-06-checks-for-profile-steps.md)
7. [Word order and 64-bit values](modbus-rtu-07-word-order-and-64-bit.md)
8. [Link settings from the binding](modbus-rtu-08-link-from-the-binding.md)
9. [Bus discipline](modbus-rtu-09-bus-discipline.md)
10. [Conformance record at probe](modbus-rtu-10-conformance-record.md)
11. [Register map from documents](modbus-rtu-11-register-map-from-documents.md)
12. [Register map from firmware](modbus-rtu-12-register-map-from-firmware.md)
13. [Acquire: identify, scan and sweep](modbus-rtu-13-acquire-identify-scan-sweep.md)
14. [Anchors in the ledger and the verdict](modbus-rtu-14-anchors.md)
15. [A graded start from documents](modbus-rtu-15-start-from-documents.md)
16. [Scale from another register, and values that mean "not implemented"](modbus-rtu-16-scale-register-and-sentinels.md)
17. [A native lane against an independent implementation](modbus-rtu-17-native-lane.md)

Order: 01 first, and before 04. 03 and 07 at any time (07 after `interface-model-8` ticket 01). Then 04, 05 and
06 together, 17, then 08, 09 and 10. 11 after 04 and 07; 13 after 08; 12 after `interface-triage` ticket 06. 14
after `honest-ledger` ticket 02. 15 after 11. 02 with the benchmark, before the first graded run. 16 waits for
a corpus entry that needs it.

### Rules for this work

- Tests use made-up devices and scripted transports (`tests/toy_protocols.py`, `tests/line_device.py`), with a made-up
  register-map device beside them. No product name, register address or quotation of development material appears in kit
  text, briefs or tests; the research note is the one place that names it.
- The profile is written from the two standards, with each rule's section cited in the module, not from another
  implementation's code.
- Each capability gets its paragraph in `INTERFACE_MODEL.md` with a worked example of an invented device, and the briefs
  say when to use it. Digests change; update pinned ones only where a test requires it.
- No capability executes model-supplied code, regex or paths.
- Every claim names its evidence: scripted test, native lane, emulated firmware or physical device. Timing, direction
  control and echo handling are claimed from a physical device only.
- `CONTEXT.md` gains Profile, Register map, Wire address and Anchor with the first ticket that uses each.

### Check after

- The experiment's model, restated with `modbus` steps, passes the engine run, the qualifier and the behaviour check
  with both exception rows; the word-swapped float reads 21.5 and the 64-bit float 1234.5678.
- On the development set of ADR 0013, per cell: the pass rate with and without the profile (ADR 0013 decision 6), the
  departures per device, and the share of outputs under each anchor.
- On devices with a planted disagreement (ticket 02): the share whose driver follows the document and not the device,
  and among those the share whose planted output the kit's own `coverage` calls confirmed. That false-confirmation rate
  is reported beside every pass rate.

### Open points for the owner

- Whether a device with no constant item may have `write` operations at all, or only with the warning of interface 2.
- Whether the conformance record's reads just outside a declared range run by default, or only with the opt-in of the
  sweep. Ticket 10 assumes the opt-in.
- Whether a reply that is data alone may qualify with a stated caveat, or keeps failing (ticket 03).
- Whether the operator of a generic run may state a reading, such as a handheld meter's value, as a reference. Without
  one, a measurement read from real hardware has no anchor, because instrument readings come only from a supplied
  device's control endpoint.
- Whether an output whose `value` rule is a range the mission states gets a fifth anchor. The engine already refuses a
  reading outside the rule, so the check costs no hardware, and it would catch a scale wrong by ten and most wrong word
  orders. A range that contains zero would not catch the word-swapped float of the experiment, which decodes to
  2.36e-41.
- Whether a pinned value must be one that few registers hold. A reply does not name its address, so a common value such
  as 1 also matches a neighbouring register that the model reads by mistake.
- Whether a model written from firmware needs the warning of interface 10 as well. This workstream asks for it in device-first
  interpretation only.
- Whether the device generator can emit Modbus slaves with random register maps. If it can, a cell can be drawn and not
  curated (ADR 0013 decision 3).

### Not verified

No line of the profile exists, so every interface here is a design, not a result. The idle-gap arithmetic, the serial
library's RS-485 mode on macOS and Windows, and the Renode and Zephyr statements are read from documents and source, not
run. The section numbers of the standards were read from a mirror; confirm them against the Modbus Organization's copies
before code cites them.
