# Modbus RTU and the kit

Primary-source research and one scripted experiment, 2026-12-10. No model run, no emulated firmware and no physical
device. Unmarked statements restate the linked source. **Measured** marks a result of the experiment in section 1, run
on `main` at `66e9b87`. **Synthesis** marks our conclusions, **Differs** a disagreement between sources, **Unverified**
a claim we could not check against the source that owns it. It is the evidence behind [ADR 0017][adr17].

## Summary

- A Modbus device's protocol is published; its unknown is the register map. The standard fixes the frame and leaves
  every register's meaning, type, word order and scale to the vendor ([Application Protocol §4.2][app], three vendor
  manuals in section 4).
- **Measured:** `interface-model/7` states the success path of Modbus RTU. It cannot receive the standard's refusal as a
  rejection with a checked CRC, its qualifier fails five of six correct reads, and it cannot decode a word-swapped or
  64-bit value (section 1).
- **Measured:** the qualifier's failure is not specific to Modbus. On an invented framed device, a read whose reply is
  data alone fails the same two guards, and one of the two is a defect of the qualifier (section 1).
- The off-by-one in addressing is built into the standard's own numbering ([Application Protocol][app]) and into
  firmware: one library adds 1 to the address before it calls the application and another adds nothing
  ([FreeMODBUS][fm-holding], [Zephyr][z-sample]).
- Three vendor manuals use three address notations, two word orders and settings that differ from the standard's
  defaults, and one manual contradicts itself ([PZEM][pzem], [SDM630][sdm], [Danfoss][danfoss]). **Synthesis:** a
  document is a hypothesis about the device.
- Existing tools already pair one protocol stack with a per-device table of fields ([Telegraf][telegraf],
  [ESP-Modbus][espmb]). **Synthesis:** raw register access is a commodity; the kit's contribution is a map whose
  meanings were checked.
- **Synthesis:** a valid register read proves almost nothing about meaning, so the verdict has to say how each meaning
  was confirmed.

## 1. Experiment: a Modbus device with today's model

*Setup.* The device was a [pymodbus][pymodbus] 3.16.3 server speaking RTU frames over a TCP socket as unit 1, with
holding registers 0 to 19, input registers 0 to 9 and coils 0 to 7. pymodbus's own client read it first, as an
independent check of what it holds. We wrote an `interface-model/7` by hand, with `frame` receive and the `crc16_modbus`
check where the format allows, and ran it through `interface_runtime.engine.execute` and the TCP transport. The offline
qualifier (`interface_runtime.qualify`) and behaviour check (`interface_runtime.behaviour`) ran on the same model. The
scripts and their recorded output are in `.scratch/modbus-rtu/experiment/`.

| Case | Result (**Measured**) | Detail |
|---|---|---|
| Read holding registers, input registers, coils | Works | `01040600d701e003f5d43c` decodes to 21.5, 48.0 and 1013 |
| Write one register | Works; the echo's CRC is not checked | `exact` receive has no check, and `frame` needs a length field the echo lacks |
| Exception reply to a `frame` read (`01 83 02`) | `framing`, `fault: model`, no rejection | `frame` demands its sync bytes at the start of the reply (`checks.py`) |
| Exception reply to an `exact` write (`01 86 02`) | `timeout` after 1003 ms, `fault: model` | `exact` waits for 8 bytes and 5 arrive |
| The same read with `up_to` receive | The exception is recognised as a rejection | No CRC check; the qualifier fails it on `truncated` |
| Float32 stored low word first | 2.36e-41 as big-endian, -2.74e-12 as little-endian; the value is 21.5 | No decoder has a word order |
| Float64 | No decoder | Readable as an integer or as hex |
| Qualifier, 8 operations with replies | 2 qualify | 5 of 6 CRC-checked reads fail on the `unrelated` and `mutate` guards |
| The frame the qualifier builds for that `mutate` case | The positive reply, unchanged | It changes a byte of the header and then rebuilds the header (`results-followup.txt`) |
| A reply with a wrong CRC to a `frame` read | `integrity`, `fault: host` | Wrong sync bytes are `framing`, `fault: model` (`results-followup.txt`) |
| Behaviour check with exception rows | `ok: false` | Both `rejects` rows are reported as "the driver fails otherwise" (`framing`, `timeout`) and not implemented |
| Invented framed device, reply repeats the opcode | Qualifies, 16 of 16 faults rejected | |
| Invented framed device, reply is data alone | Fails, 14 of 16, on the same two guards | |

**Synthesis.** Three causes sit under these results.

1. A frame has one shape. A Modbus reply has two, normal and exception, and the normal shape depends on the request's
   function code. [libmodbus][libmodbus] computes the expected reply length from the function code for this reason
   (`compute_meta_length_after_function`).
2. The qualifier assumes a reply has something to pin beyond its header. A register read's reply is unit, function code,
   byte count and data. The one read that qualified, the identity read, passed because its data is constant. Of the two
   guards that fail, `unrelated` follows from that assumption, and `mutate` is a defect of the qualifier: it tests a
   frame it did not change.
3. The model fixes what the installation decides: the unit address and the serial settings are literals of `model.json`,
   and a binding names only the port.

*Limits.* The engine, the qualifier and the behaviour check were called directly; no run with workers was made. In a
supplied run a failed qualification is a recorded note and the model is handed on (`supplied/stages.py`: "both are
notes"), so these failures would waste a worker's effort and mislabel evidence, not stop a run. The interpret briefs
still tell a worker to continue "until every operation with replies qualifies", which a correct Modbus read does not do
today. How the configurator treats a `framing` fault at probe was not traced.

## 2. The standard

| Finding | Source | Consequence for the kit (**Synthesis**) |
|---|---|---|
| The application unit is the PDU: a function code plus data. The unit address and the CRC belong to the serial line, and the same PDU travels over RTU, ASCII and TCP. | [Application Protocol][app] | An operation should state a request; the channel should own the framing |
| An exception reply sets the top bit of the function code and carries one code: 01 illegal function, 02 illegal data address, 03 illegal data value, 04 device failure, 05 acknowledge, 06 busy. | [Application Protocol][app] | A rejection has its own frame shape and its own vocabulary |
| Frames are delimited by silence: at least 3.5 character times between frames and at most 1.5 inside one, with fixed values of 1.75 ms and 750 µs recommended above 19200 baud. | [Serial Line §2.5.1][serial] | The host sends a request in one write, after an idle line |
| There is no transaction number. A unit stays silent on a bad CRC, on another unit's address and on a broadcast (address 0). | [Serial Line][serial] | Silence is an answer, and a late reply can be taken for the next one |
| "A MODBUS data numbered X is addressed in the MODBUS PDU X-1." | [Application Protocol][app] | The off-by-one is in the standard's own numbering |
| A register is 16 bits, most significant byte first. Nothing larger is defined. | [Application Protocol §4.2][app] | Word order, floats and scale are vendor choices |
| One request reads at most 125 registers or 2000 coils and writes at most 123 registers. | [Application Protocol][app] | A map larger than one request needs block reads |
| Even parity is the required default and 19200 baud the default rate; 9600 must also be supported. | [Serial Line][serial] | See section 4: none of three manuals ships with these defaults |
| Read Device Identification (`0x2B`/`0x0E`) and Report Server ID (`0x11`) exist. | [Application Protocol][app] | A device can describe itself, when it implements them |
| Diagnostics (`0x08`) can restart communications or force listen-only mode. | [Application Protocol][app] | Not every function code that is not a write is a read |

**Unverified:** both specifications were read from a mirror at Argonne's Advanced Photon Source, because modbus.org was
not reachable from the session. The Application Protocol read is V1.1b; the Modbus Organization's current edition is
V1.1b3. Check quotations and section numbers against the owner's copies before code relies on them.

## 3. Firmware stacks

| Finding | Source | Consequence (**Synthesis**) |
|---|---|---|
| FreeMODBUS dispatches function codes by a loop over a data table of code and handler pairs (`xFuncHandlers`), and has no command strings. | [mb.c][fm-mb] | The dispatcher ranking (switch cases and command strings, `analysis_index.py`) is likely to miss it. **Unverified:** no image was analysed |
| The whole register map sits behind four application callbacks (`eMBRegInputCB`, `eMBRegHoldingCB`, `eMBRegCoilsCB`, `eMBRegDiscreteCB`). | [mb.c][fm-mb] | The unit of inventory is the address range a callback accepts, not the callback |
| FreeMODBUS adds 1 to the wire address before it calls the application (`usRegAddress++`). Zephyr passes the wire address unchanged. | [mbfuncholding.c][fm-holding], [Zephyr sample][z-sample] | The same array index in source is a different wire address under each library |
| The NuttX example starts its input registers at 1000 and its 130 holding registers at 2000, so their first wire addresses are 999 and 1999. | [modbus_main.c][nuttx-example] | A ready-made case of the address bias, and of a table larger than one request |
| A callback's `MB_ENOREG` becomes exception 02 and `MB_ETIMEDOUT` exception 06; any other error becomes 04. | [mbutils.c][fm-utils] | A callback's range checks predict the behaviour table's `rejects` rows |
| The CRC is two 256-byte constant tables. | [mbcrc.c][fm-crc] | A library marker that survives a stripped image |
| A frame ends when a 3.5-character timer expires. FreeMODBUS fixes it at 1.75 ms above 19200 baud; Zephyr computes it from the baud rate up to 38400 and holds it at about 1.0 ms above. | [mbrtu.c][fm-rtu], [modbus_serial.c][z-serial] | Firmware enforces the silence rule, each in its own way, so the host has to be conservative |
| Zephyr's RTU server sample has three coils and eight holding registers, and drives a transceiver-enable pin from its devicetree overlay. | [Zephyr sample][z-sample], [sample page][z-page] | Too small to test a map; an emulated board has to model the pin or drop it |

## 4. Vendor documents

| Document | What it does | Consequence (**Synthesis**) |
|---|---|---|
| [PZEM-004T v3 energy meter][pzem] | Ships at 9600 baud, 8N1. Adds function codes `0x41` (calibration) and `0x42` (reset energy, a request of four bytes with no data). Stores 32-bit values low word first. Makes the unit address a writable register. | A profile needs declared functions and a word order. Some writes cannot be undone or change the link |
| [Eastron SDM630 meter][sdm] | Ships at 9600 baud, no parity. Every value is a float32, with a configurable word order. States a request limit of 30 parameters in one place and 40 in another. Names exception 05 "Slave Device Failure". Makes address, baud rate and parity writable registers. | Request size is a property of the device. **Differs** from the standard's name for 05, and from itself on the limit |
| [Danfoss FC drives, Modbus RTU][danfoss] | Ships at 9600 baud, even parity. The wire address is the parameter number times 10, minus 1. Its own example prints "register 2809 (D51 Hex)", and `0xD51` is 3409. | An address notation needs a recorded conversion rule that is checked on the device |
| [SunSpec Device Information Model][sunspec] | A value's scale factor is another register. Fixed values mean "not implemented". The map is found by a marker and a chain of blocks. | Decoding can depend on a second register, and addresses can be discovered, not fixed |

A vendor-neutral note agrees on the first risk: "The most common Modbus addressing error is a one-register offset"
([Chipkin][chipkin]).

## 5. Existing tools

- [Telegraf's Modbus plugin][telegraf] gives each field a table, an address, a data type, one of four byte orders
  (`ABCD`, `DCBA`, `BADC`, `CDAB`) and a scale, with per-device workaround switches and transmission modes that include
  RTU over TCP and ASCII over TCP.
- [ESP-Modbus][espmb] calls the same per-device table a data dictionary.
- An existing [Modbus MCP server][modbus-mcp] offers `read_register`, `write_register` and four similar tools that take
  a raw address and a unit, and holds no knowledge of any device.

**Synthesis:** the field has converged on a protocol stack plus a per-device dictionary. ADR 0017 adopts that cut, and
puts the kit's effort where these tools stop: a dictionary written from evidence, whose meanings a verdict can speak to.

## 6. Links and test equipment

| Finding | Source | Consequence (**Synthesis**) |
|---|---|---|
| RS-485 direction control by RTS works on "a limited set of hardware" under Linux and partly under Windows; toggling it from software "may work unreliably", with delays no finer than tens of milliseconds. | [pySerial API][pyserial] | Prefer adapters that switch direction themselves; RTS control is a fallback |
| Some adapters return the host's own transmission as a local echo. | [MinimalModbus][minimalmodbus], [pymodbus client][pymodbus-client] (`handle_local_echo`) | The transport needs an option to discard the echo |
| pymodbus retries a request three times by default. | [pymodbus client][pymodbus-client] | Hosts expect lost frames on this bus; the kit repeats nothing today |
| With its error recovery switched on, libmodbus waits for the response timeout and then discards input, after a timeout (in its POSIX build) and after a reply that does not match its request. The recovery is off by default. | [libmodbus][libmodbus] (`_sleep_response_timeout`, `modbus_flush`) | A late reply is expected on this bus; the profile listens through a second deadline after a failed try |
| pymodbus serves RTU frames over a TCP socket. | **Measured** in section 1 | A simulated device fits the kit's TCP binding |
| Renode's socket terminal defaults to telnet mode: it doubles `0xFF` on write and treats `0xFF` as a command on read. | [ServerSocketTerminal.cs][renode-term], [SocketServerProvider.cs][renode-sock] | Binary frames are corrupted unless the terminal is created with telnet mode off. **Unverified:** read in source, not run |
| Renode's UART queues bytes with no baud pacing. | [UARTBase.cs][renode-uart] | Emulation cannot test the silence rule; only a physical device can |

## 7. What it means for the kit

**Synthesis**, in the order of [ADR 0017][adr17]'s decisions.

1. Put the standard in the runtime once, as a profile, and let an operation state a request. This removes all three
   measured failures.
2. Read the effect from the function code. Today only a USB control transfer's direction is checked against a `read`
   label (`docs/support.md`).
3. Take the unit address and serial settings from the binding. All three product manuals make the unit address a
   setting.
4. Measure each device against the standard. Two manuals already depart from it in a name or a limit.
5. Give decoders a word order and a 64-bit float.
6. Inventory the register map: from a document with its notation and conversion rule recorded, and from firmware with
   the library's address bias applied.
7. Let acquire identify, scan and sweep a register-map device, read-only and opt-in.
8. Record how each output's meaning was confirmed. In the experiment the word-swapped float passed the frame check, the
   CRC and the reply prefix while decoding to 2.36e-41.
9. Let a graded run start from documents, since a manual without firmware is the usual starting point for these devices.
   **Unverified:** that share is our judgement, not a measurement.

Three generalisations would be unsound. A protocol-description language built now would be fitted to a sample of one.
Modbus exception codes are not generic error classes. The standard's defaults are not device facts.

## 8. Development material

Every device, document and library named here shaped the design: the PZEM-004T, SDM630, Danfoss FC and SunSpec
documents, FreeMODBUS, the NuttX Modbus example and the Zephyr RTU server sample. Under ADR 0013 decision 4 none of them
may sit in a test set, and no ticket may cite a test device's detail.

## 9. Not checked

- No firmware image was analysed, emulated or run: the Ghidra, Renode and Zephyr statements are read from source.
- No physical RS-485 device was used. The need for an idle gap, and the behaviour of direction control and local echo,
  are read from the standard and library documents.
- No run with workers was made, so nothing here measures a model's ability.
- Sources on a branch were read as they stood on 2026-12-10; only the NuttX apps tree is pinned to a commit.
- CANopen's object dictionary, Dynamixel's control table and PMBus's command codes look like the same family (a standard
  access protocol plus a per-device dictionary). None was researched.

[adr17]: ../adr/0017-a-standard-protocol-is-a-runtime-profile.md
[app]: https://millenia.cars.aps.anl.gov/software/epics/Modbus_Application_Protocol_V1_1b.pdf
[serial]: https://millenia.cars.aps.anl.gov/software/epics/Modbus_over_serial_line_V1_02.pdf
[fm-mb]: https://github.com/apache/nuttx-apps/blob/d27d6e635fca59c4a89c94e830b2e06d62bd6b77/modbus/mb.c
[fm-holding]: https://github.com/apache/nuttx-apps/blob/d27d6e635fca59c4a89c94e830b2e06d62bd6b77/modbus/functions/mbfuncholding.c
[fm-utils]: https://github.com/apache/nuttx-apps/blob/d27d6e635fca59c4a89c94e830b2e06d62bd6b77/modbus/functions/mbutils.c
[fm-crc]: https://github.com/apache/nuttx-apps/blob/d27d6e635fca59c4a89c94e830b2e06d62bd6b77/modbus/rtu/mbcrc.c
[fm-rtu]: https://github.com/apache/nuttx-apps/blob/d27d6e635fca59c4a89c94e830b2e06d62bd6b77/modbus/rtu/mbrtu.c
[nuttx-example]: https://github.com/apache/nuttx-apps/blob/master/examples/modbus/modbus_main.c
[z-sample]: https://github.com/zephyrproject-rtos/zephyr/blob/main/samples/subsys/modbus/rtu_server/src/main.c
[z-page]: https://docs.zephyrproject.org/latest/samples/subsys/modbus/rtu_server/README.html
[z-serial]: https://github.com/zephyrproject-rtos/zephyr/blob/main/subsys/modbus/modbus_serial.c
[libmodbus]: https://github.com/stephane/libmodbus/blob/master/src/modbus.c
[pymodbus]: https://github.com/pymodbus-dev/pymodbus
[pymodbus-client]: https://pymodbus.readthedocs.io/en/v3.7.4/source/client.html
[minimalmodbus]: https://minimalmodbus.readthedocs.io/en/stable/serialcommunication.html
[pyserial]: https://pyserial.readthedocs.io/en/latest/_sources/pyserial_api.rst.txt
[pzem]: https://narodmon.com/img/sens/PZEM-004Tv3.pdf
[sdm]: https://communityarchive.victronenergy.com/storage/attachments/sdm630mct-2t-protocol-v12-21-11-08-cx-0100.pdf
[danfoss]: https://files.danfoss.com/test/Drives/MG92B102.pdf
[sunspec]: https://sunspec.org/wp-content/uploads/2009/03/SunSpec-Device-Information-Model-Specificiation-V1-4.pdf
[chipkin]: https://docs.chipkin.com/articles/modbus-register-addressing-modicon-pdu-and-page-based-conventions/
[telegraf]: https://docs.influxdata.com/telegraf/v1/input-plugins/modbus/
[espmb]: https://docs.espressif.com/projects/esp-modbus/en/v1/esp32/master_api_overview.html
[modbus-mcp]: https://github.com/kukapay/modbus-mcp
[renode-term]: https://github.com/renode/renode-infrastructure/blob/master/src/Emulator/Main/Backends/Terminals/ServerSocketTerminal.cs
[renode-sock]: https://github.com/renode/renode-infrastructure/blob/master/src/Emulator/Main/Utilities/SocketServerProvider.cs
[renode-uart]: https://github.com/renode/renode-infrastructure/blob/master/src/Emulator/Main/Peripherals/UART/UARTBase.cs
