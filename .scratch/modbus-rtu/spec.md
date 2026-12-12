# Modbus RTU: a runtime profile and the device's register map

Status: needs-triage (until ADR 0017 is accepted). Ticket 01 is `ready-for-human` now, and ticket 03 waits for no
record.

Implements [ADR 0017](../../docs/adr/0017-a-standard-protocol-is-a-runtime-profile.md). Evidence: the
[research note](../../docs/research/2026-12-10-modbus-rtu.md) and the [experiment](experiment/README.md) behind it.
Seams: runtime (engine, transports, qualify, behaviour, a profile module), configurator (probe, ledger, verdict),
toolchain (acquire, interpret and device-first briefs), client interface.

## Terms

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

## Interfaces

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
   device left its state unchanged, which `.scratch/effect-labels` ticket 01 observes.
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
   - *From firmware:* a library's entry in `libraries.json` (`.scratch/interface-triage` ticket 06) holds, for each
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

## Tickets

1. [Seal the test devices and write the cells](issues/01-seal-test-devices.md)
2. [A simulated register-map device with planted disagreements](issues/02-simulated-register-map-provider.md)
3. [A reply that is data alone can qualify](issues/03-qualify-data-only-replies.md)
4. [The profile seam and the `modbus` step](issues/04-profile-and-modbus-step.md)
5. [The effect follows the function code](issues/05-effect-from-function-code.md)
6. [Qualifier and behaviour check for profile steps](issues/06-checks-for-profile-steps.md)
7. [Word order and 64-bit values](issues/07-word-order-and-64-bit.md)
8. [Link settings from the binding](issues/08-link-from-the-binding.md)
9. [Bus discipline](issues/09-bus-discipline.md)
10. [Conformance record at probe](issues/10-conformance-record.md)
11. [Register map from documents](issues/11-register-map-from-documents.md)
12. [Register map from firmware](issues/12-register-map-from-firmware.md)
13. [Acquire: identify, scan and sweep](issues/13-acquire-identify-scan-sweep.md)
14. [Anchors in the ledger and the verdict](issues/14-anchors.md)
15. [A graded start from documents](issues/15-start-from-documents.md)
16. [Scale from another register, and values that mean "not implemented"](issues/16-scale-register-and-sentinels.md)
17. [A native lane against an independent implementation](issues/17-native-lane.md)

Order: 01 first, and before 04. 03 and 07 at any time (07 after `.scratch/interface-model-8` ticket 01). Then 04, 05 and
06 together, 17, then 08, 09 and 10. 11 after 04 and 07; 13 after 08; 12 after `.scratch/interface-triage` ticket 06. 14
after `.scratch/honest-ledger` ticket 02. 15 after 11. 02 with the benchmark, before the first graded run. 16 waits for
a corpus entry that needs it.

## Rules for this work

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

## Check after

- The experiment's model, restated with `modbus` steps, passes the engine run, the qualifier and the behaviour check
  with both exception rows; the word-swapped float reads 21.5 and the 64-bit float 1234.5678.
- On the development set of ADR 0013, per cell: the pass rate with and without the profile (ADR 0013 decision 6), the
  departures per device, and the share of outputs under each anchor.
- On devices with a planted disagreement (ticket 02): the share whose driver follows the document and not the device,
  and among those the share whose planted output the kit's own `coverage` calls confirmed. That false-confirmation rate
  is reported beside every pass rate.

## Open points for the owner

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
- Whether a model written from firmware needs the warning of interface 10 as well. This spec asks for it in device-first
  interpretation only.
- Whether the device generator can emit Modbus slaves with random register maps. If it can, a cell can be drawn and not
  curated (ADR 0013 decision 3).

## Not verified

No line of the profile exists, so every interface here is a design, not a result. The idle-gap arithmetic, the serial
library's RS-485 mode on macOS and Windows, and the Renode and Zephyr statements are read from documents and source, not
run. The section numbers of the standards were read from a mirror; confirm them against the Modbus Organization's copies
before code cites them.
