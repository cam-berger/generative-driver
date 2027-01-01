# Executable interface model

One model, `model.json`, states one driver: how the bytes travel on one channel of one device, and what each operation, parameter and output means. Its tag is `interface-model/9`. The tools still read `interface-model/8` and `interface-model/7`, the same language without the parts this document marks with a later tag, *(9)* or *(8)*: a model that names an earlier tag and uses one of them is refused by that part's name. A model with any other tag is refused. Write both parts from supplied evidence. The host supplies physical bindings. Validation checks structure, not firmware fidelity or physical safety.

A model is a JSON object with exactly `schema`, `device`, `channel`, `identity`, `operations` and `provenance`. The sections on the wire come first. "Meanings" says what a model states beside its wire steps, and the worked example shows both.

## Transport and engine

`interface_runtime.transports`:

```python
class TransportError(OSError):
    code: str

def capabilities() -> dict: ...
def validate_channel(channel: dict) -> None: ...
def open_transport(channel: dict, binding: dict): ...

# Returned transport owns its handle and deadline-bounded I/O.
transport.exchange(tx: bytes, rx: dict, timeout_ms: int) -> bytes
transport.control(setup: dict, tx: bytes, rx: dict, timeout_ms: int) -> bytes
transport.close() -> None
```

`interface_runtime.engine`:

```python
def validate_model(model: dict) -> dict:  # ok, defects[{where,what}], checks_run
    ...
def execute(model: dict, operation: str, parameters=None, *, binding=None,
            allow_effects=(), transport_factory=None, delay_fn=None) -> dict:
    ...
```

`transport_factory` lazily defaults to `open_transport(channel, binding)`; replay uses the same engine. Each execution opens one transport, verifies identity, runs the requested operation and closes it. Remaining buffered bytes are discarded at close. Unsupported mode/method pairs fail before sending. Adapters enforce bounds independently of validation and close after uncertain transaction failure.

| Channel | Protocol settings | Host binding / modes |
|---|---|---|
| I2C | `address_7bit`, `speed_hz` | `{"url":"ftdi://..."}`; `exact` |
| SPI | `cs`, `clock_hz`, `mode`, `bit_order` (`msb_first` only) | FTDI URL; `exact` |
| UART | `baudrate`; optional `bytesize`, `parity`, `stopbits` | `{"port":"..."}`; `exact`, `until`, `up_to`, `lines`, `frame`, `frames` *(9)* |
| TCP | `type:"tcp"` | `{"host":"...","port":1234}`; `exact`, `until`, `up_to`, `lines`, `frame`, `frames` *(9)* |
| USB | `interface`, `in_endpoint`, `out_endpoint`, `transfer` (`bulk`/`interrupt`) | Integer vendor/product IDs, optional serial; `exact`, `up_to`, `frame` |

USB endpoints must match descriptor types/directions; exactly one device must match the binding. No implicit configuration change/kernel-driver detach: explicit binding grants are required. USB-CDC uses UART and an OS serial binding. Only USB supports `control`.

Results use `interface-result/1`: `ok`, operation, outputs, units, `identity_verified` and ordered transcript (operation/step, TX/RX hex, USB setup; `echo_bytes` and `frame` *(9)* where a step read an echo or one of several frames; `end_alone` where an operation failed on a reply that held nothing but its end). Failure adds `error:{code,message}` and empty outputs/units. A decoded output outside the `value` its model states fails with `output_schema_violation`, and the reading is kept under `invalid_outputs`. `attempted` does not prove bytes reached the device; `completed` means response shape passed, not expectations/decoding. Replay cannot imply hardware verification. Model errors are `validation_error`, post-open expectation/decoder errors `execution_error`; transport errors retain their own codes.

`validate_model` returns `ok`, `defects:[{where,what}]`, and `checks_run`, which names the format the model was read as. A model with a tag other than the three read is refused, and the defect names the tag. Unknown fields are rejected, not ignored.

## Operations and bounds

Each operation contains `effect`, `parameters`, `steps`, `outputs` and has provenance. Beside them it may say what it means; see "Meanings". Effects are `read`, `write` or `actuate`; non-read effects require grants. Identity names a read operation with no parameters and a nonempty response expectation. Every output references a valid unique capture; captures cannot be overwritten.

| Limit | Value |
|---|---|
| Names | ASCII letter, then letters/digits/underscore; at most 64 characters |
| Model | At most 64 operations; JSON ≤1 MiB; no NaN/Infinity |
| Operation | At most 128 steps, 32 parameters; timeouts + delays ≤120000 ms |
| Timeout / delay | Integer 1–60000 ms / 0–1000 ms |
| Encoded TX | ≤65536 bytes; USB control ≤65535 |
| `exact` receive | `length` 0–65536; zero requests no response |
| `until` / `up_to` | `max_bytes` 1–65536 |
| `lines` | `max_bytes` 2–65536 |
| `frames` *(9)* | 1–8 frames; `max_bytes` 1–65536 |
| `echo` *(9)* | `then_hex` 0–8 bytes; echo and receive bound together ≤65536 bytes |

Parameters are bounded finite `integer`/`number`, string enums without control characters, or bounded `bytes` (see "Byte payloads and decoders"). Arguments must match exactly; booleans are not numbers. No free command passthrough. TX parts are `{"hex":"..."}`, UTF-8 `{"text":"..."}`, or `{"arg":"name","format":"..."}`. Formats: `ascii`, `u8`, `u16le`, `u16be`, `u32le`, `u32be`, `i16le`, `i16be`, `i32le`, `i32be`, `f32le`, `f32be`. Bounds must fit the encoding; literal text may contain protocol delimiters.

Steps are `exchange`, `usb_control`, or `{"op":"delay","ms":N}`. Control adds `setup:{request_type,request,value,index}` to TX/RX/capture/expect. First two fields are unsigned 8-bit, last two unsigned 16-bit; each is an integer or `{"arg":"integer_parameter"}`. Direction, data and receive lengths must agree. Control supports neither `until` nor `lines`. An `exchange` on a UART or TCP channel may state the `echo` of its request *(9)*; see "An echo of the request".

```json
{"mode":"exact","length":2}
{"mode":"until","delimiter_hex":"0a","max_bytes":4096}
{"mode":"up_to","max_bytes":64}
```

Streams handle partial reads/writes and retain bytes beyond delimiters. Short exact replies, excess data, expired deadlines and disconnects fail. `up_to` may return the first available fragment; it is not a multi-line completion rule.

A receive rule states every reply the device can send for the request, and each reply ends where its own bytes say it does: at a count, a delimiter, a completion line, a prompt, or the length of the frame its first bytes name. No rule waits for silence to learn that a reply is over, and no step chooses its successor from what it read. A request whose replies differ in length is one exchange whose `rx` lists them all (see "One of several frames"). Two reads, of the shorter reply and then of the rest, verify no check that covers both.

### An echo of the request

*(9)* A console that echoes what it receives sends the request back before its reply. This invented bench shell answers `level 7<CR>` with `level 7<CR><LF>OK<CR><LF>> `. An `exchange` on a UART or TCP channel states that with `echo`:

```json
{"op":"exchange","tx":[{"text":"level "},{"arg":"level","format":"ascii"},{"text":"\r"}],
 "echo":{"over_parts":[0,2],"then_hex":"0d0a"},
 "rx":{"mode":"lines","max_bytes":256,"end":{"prompt":"> "},"max_lines":1},
 "timeout_ms":2000,"capture":"done",
 "expect":{"final_line_equals":"OK","reject_line_prefix":["ERR"]}}
```

| Field | Rule |
|---|---|
| `over_parts` | `[first,end)` of this step's `tx` parts, at least one, counted as a check part counts them. Their encoded bytes, arguments included, are the echo. |
| Optional `then_hex` | 0–8 literal bytes the device sends after them: here the shell's own line end, in place of the carriage return it received. |

The read takes exactly the echo's bytes first, within the step's deadline, and compares each with the request as it arrives. The first that differs fails `echo_mismatch` and names its position; the transcript keeps the bytes received. `rx`, `expect`, `match`, the capture and every decoder then see the reply without the echo, so `max_bytes` and `max_lines` bound the reply alone. The transcript's `rx_hex` holds the echo and then the reply, and `echo_bytes` says how many of its bytes are the echo. A probe record keeps the echo as `echo_hex`, and replay compares it with the request again. Like `timeout`, `echo_mismatch` is the model's fault once the identity verified in the same execution, and the host's before.

The echo is verified, never skipped. State it where the firmware's code sends the request's bytes back unchanged before every reply, a refusal included, and only there, and state every byte of it: an echo that the firmware edits is in "Unsupported". A console sends the echo and the end of its reply for a request it ignores too, so neither confirms anything. An echo and then nothing before the deadline, or then only the end of the reply, is the device's silence, as no byte at all is, and a `silent` row predicts it. Without `echo`, the bytes of an echo are read as the first bytes of the reply, and a check that they meet passes for an ignored request.

## Expectations and decoding

All supplied positive forms must hold. Byte forms: `equals_hex` (whole reply), `prefix_hex`, `contains_text` (substring anywhere, including errors). Line forms, only with `lines`/`until`: `contains_line`, `line_prefix_present`, `first_line_prefix`, `final_line_equals`, `final_line_token` (first whitespace token of last line). Literals are nonempty, within receive bounds; line literals are printable ASCII and token forms a single token. JSON keys cannot repeat; choose different forms to pin different identity fields.

`reject_line_prefix` names 1–16 distinct nonempty printable ASCII prefixes. Any matching error line fails even when positives hold. Every `lines` step needs this rejection list and at least one positive guard.

| Decoder | Fields / result |
|---|---|
| `hex` | Capture bytes as hex |
| `utf8` | Text; optional `strip` |
| `ascii_number` | Number following literal `prefix` |
| `integer` | `offset`, `size` 1/2/4/8, `byteorder` little/big, `signed`; optional finite `scale`, `offset_value` |
| `float32` | `offset`, `byteorder`; optional finite `scale`, `offset_value` |

Decoders use `from` for the capture and optional `unit`. Validate source and bounds; numeric outputs must be finite. No model-provided regex, eval, imports, code or filesystem references.

Text-field decoders read UTF-8 with invalid bytes replaced by U+FFFD:

| Decoder | Rule |
|---|---|
| `kv_number` | First whitespace token starting with `key`; parse the following run of `+-0123456789.eE` containing a digit, then scale (default 1) and offset (default 0). `T:33.58/0.00` gives 33.58. Missing key/nonfinite value fails. |
| `kv_text` | Same token search; nonempty remainder after `key` |
| `line_text` | First line starting with `line_prefix`; return remainder, stripped unless `strip:false`. With `line` *(8)* in place of `line_prefix`: the whole line at that index, 0–4095 counted from 0, for a line no key starts. |
| `line_number` *(8)* | The text `line_text` finds, by `line_prefix` or `line`; parse the number at its start, after spaces or tabs, as `kv_number` does, with its `scale` and `offset_value` |

Keys are nonempty printable ASCII without whitespace; line prefixes are nonempty printable ASCII.

**A value after a blank** *(8)*. `kv_number` and `kv_text` need key and value in one token. With `"skip_blank":true`, a key that is its whole token takes the next token of the same line as its value: key `+CSQ:` reads 20 from `+CSQ: 20,99`. Spaces and tabs are passed over, never a line end.

**One field of a list** *(8)*. Each of the four decoders may name one field of a delimited list with `delimiter`, 1–8 printable ASCII characters, and `index`, 0–4095 counted from 0. The value the decoder found is parted at every delimiter, and the field at `index` is decoded in its place: `{"kind":"line_number","line_prefix":"+CSQ:","delimiter":",","index":1}` reads 99 from `+CSQ: 20,99`. A reply whose list is shorter fails `execution_error`. Optional `quote` is one printable ASCII character, no blank and no part of the delimiter. A delimiter between a pair of quotes does not part, and a field that one pair holds whole is returned without the pair, blanks inside it kept: with `"quote":"\""`, index 2 of `+COPS: 0,0,"RADIOLINJA"` is `RADIOLINJA`, and `"94/05/06,22:10:00+08"` is one field. A quote that does not close fails. The value of a `kv_` decoder ends at the next whitespace, so a list with blanks inside needs a `line_` decoder.

## Complete line replies

UART/TCP only. Read through the first completion line, retaining later bytes for the next exchange:

```json
{"mode":"lines","max_bytes":1024,"end":{"line_equals":"ok"}}
{"mode":"lines","max_bytes":256,"end":{"line_token":"ok"},"newline":"crlf","max_lines":8}
```

`end` has exactly one nonempty printable ASCII form: `line_equals`, `line_token` (single first word), `line_prefix`, or `prompt` *(9)* (see "A reply that ends at a prompt"). `newline` is `auto` (default), `lf` or `crlf`; `max_lines` is 1–4096, default 4096. Split on LF and remove one trailing CR. Auto accepts LF/CRLF per line; mismatched explicit policy fails `framing`. Optional `skip_blank_lines` and `end_on_reject` *(8)* are booleans; see "Blank lines" and "A rejection that ends the reply".

The complete reply, including final newline, must fit byte/line bounds. Missing completion at a bound fails `limit`; expired deadline `timeout`; early TCP close `disconnect`. The engine repeats shape checks for replay/injected transports: final LF, bounds, newline policy, and last line being the first completion match, or a rejection line with no completion match; with `end_on_reject`, last line being the first completion or rejection line; with a `prompt`, whole lines of which none starts with the prompt, and then the prompt.

Use completion-aware `lines`, never `up_to` or newline-only `until`, for multi-line replies: either can leave a tail that contaminates the next exchange. Pin acknowledgments with `final_line_equals`/`final_line_token` plus error prefixes; substring `ok` also matches `not ok` and `token`. Pin identity family/version/type separately, including token boundaries (trailing space or whole-line `contains_line`). Status must pin its own line shape.

A rejection line is a reply, with or without a completion line. `max_lines` is the most lines the firmware sends for the request. Once a line starting with a `reject_line_prefix` has arrived, the read ends at the completion line, at `max_lines` lines or at the deadline, whichever comes first; the operation fails `execution_error` with `device_rejected`, and the transcript holds the lines read. Where the firmware answers a refused command with one line in place of the completion line, as `ERR busy` for `SET DONE`, name that line under `reject_line_prefix` and keep `end` on the success line; `max_lines` 1 returns the rejection at once. Where it follows the error line with the completion line, allow both lines, or the completion line is left for the next request to read. Without a rejection line, a missing completion line waits out its deadline and fails `timeout`, and the transcript keeps the bytes received.

### A rejection that ends the reply

*(8)* Where the accepted reply has several lines and the rejection is one line that nothing follows, `max_lines` cannot be 1, and the read above waits out its deadline before it returns the rejection. `"end_on_reject":true` on the `lines` receive says that the firmware sends nothing after its rejection line: the first line starting with a `reject_line_prefix` then ends the reply, as the completion line does, and the rejection returns at once. Set it only where the code shows that nothing follows; a completion line that does follow is left for the next request to read. Qualification sends such a step its rejection line alone, and a `rejects` row replies with it alone: the behaviour check reports a row whose `replies` continue after it as left unread.

### A reply that ends at a prompt

*(9)* An interactive console prints its prompt after every reply and ends no line after it. The bench shell answers `id<CR>` with its echo and then `bench-shell 2<CR><LF>OK<CR><LF>> `: the last bytes it sends are `> `, so a read that ends at the line `OK` leaves the prompt for the next exchange to read. `"end":{"prompt":"> "}` says that the reply is whole lines and then the prompt, 1–64 printable ASCII characters, with no line end:

```json
{"op":"exchange","tx":[{"text":"id"},{"text":"\r"}],"echo":{"over_parts":[0,1],"then_hex":"0d0a"},
 "rx":{"mode":"lines","max_bytes":256,"end":{"prompt":"> "},"max_lines":2},
 "timeout_ms":2000,"capture":"banner",
 "expect":{"contains_line":"bench-shell 2","final_line_equals":"OK","reject_line_prefix":["ERR"]}}
```

The read ends at the first line start that the prompt's bytes follow, and takes the prompt with it, so nothing is left behind. The prompt's text inside a line ends nothing. Expectations and decoders get the lines without the prompt: `final_line_equals` meets the last line before it, and `max_lines` counts the lines, not the prompt. The prompt follows a rejection too. Once a line starting with a `reject_line_prefix` has arrived, the read ends at the prompt or at the deadline, never at `max_lines`, and `end_on_reject` is refused beside a `prompt`. A reply of more than `max_lines` lines fails `limit`.

In `replies.json` and in a row's `replies`, the last entry of such a reply is the prompt, and it is sent with no line end: `["bench-shell 2","OK","> "]`. Two replies stay out of reach; see "Unsupported": a reply line that itself starts with the prompt's text ends the read there, and an accepted reply that is the prompt alone holds no line for a positive guard to meet.

### Blank lines

*(8)* Some firmware puts an empty line before each line of a reply. A device that follows ITU-T V.250, as cellular, Wi-Fi and Bluetooth modules with AT commands do, answers `AT+CSQ` with `<CR><LF>+CSQ: 20,99<CR><LF><CR><LF>OK<CR><LF>`, and a refused command with `<CR><LF>ERROR<CR><LF>` alone. `"skip_blank_lines":true` on a `lines` or `until` receive reads such lines and passes over them. A blank line is a line end alone, `0a` or `0d0a`. It is not counted against `max_lines`, and expectations and decoders get the reply without it, so `first_line_prefix` meets the first line that holds text. Its bytes count against `max_bytes`, the declared `newline` holds for it, and the transcript keeps every byte read. An `until` receive then ends at the delimiter of the first line that is not blank, and needs `delimiter_hex` `0a` or `0d0a`; without the option it returns the blank line alone. In `replies.json` and in a row's `replies`, write a blank line as the empty text `""`.

```json
{"op":"exchange","tx":[{"text":"AT+CSQ\r"}],
 "rx":{"mode":"lines","max_bytes":256,"end":{"line_equals":"OK"},"max_lines":2,"skip_blank_lines":true,"end_on_reject":true},
 "timeout_ms":2000,"capture":"csq",
 "expect":{"first_line_prefix":"+CSQ: ","final_line_equals":"OK","reject_line_prefix":["ERROR","+CME ERROR:"]}}
```

With the outputs `{"from":"csq","kind":"line_number","line_prefix":"+CSQ:","delimiter":",","index":0}` and the same at `index` 1, the reply above gives 20 and 99, and its `replies.json` entry is `["", "+CSQ: 20,99", "", "OK"]`. A line the device sends unasked between a request and its reply is read as a line of that reply; see "Unsupported".

## Binary frames and integrity

Frames begin with known sync bytes and contain a byte-count length, or have one fixed length *(9)*. They are read from a UART or TCP stream, and from USB (see "Framed USB replies").

TX check part:

```json
{"check":"crc16_modbus","over_parts":[1,3],"byteorder":"little"}
```

Compute over encoded parts `[first,end)`, all before the check. Arguments count when inside that range. Compute left-to-right; later checks may cover earlier checks.

Algorithms: `crc8`, `crc8_maxim`, `crc16_ccitt_false`, `crc16_xmodem`, `crc16_kermit`, `crc16_modbus`, `crc16_arc`, `crc32`, `crc32_mpeg2`, `sum8`, `sum16`, `xor8`, `twos_complement_sum8`. Catalogue CRCs are pinned by their `123456789` check values. Explicit CRC: `{width,poly,init,refin,refout,xorout}`, width 8/16/32, integers within width and boolean reflection flags. Derive polynomial, initialization, shift direction, final complement and covered bytes from evidence, not protocol familiarity.

```json
{"mode":"frame","sync_hex":"3cc3",
 "length":{"offset":2,"size":2,"byteorder":"little","add":7},
 "max_bytes":64,"check":{"algorithm":"crc16_modbus","from":2,"byteorder":"little"}}
```

| Field | Rule |
|---|---|
| `sync_hex` | 1–8 bytes at reply start; no searching past noise |
| `length` | Field after sync; size 1/2/4, little/big endian; total = field + `add` (may be negative). Or, on UART/TCP, an integer *(9)*: the whole frame's length in bytes, for a frame that holds no length field. It covers sync, check and end bytes and fits `max_bytes`. |
| `max_bytes` | Total bound; excessive length fails `limit`, shorter than fixed parts fails `framing` |
| Optional `check` | Algorithm value immediately before end bytes; covers `from` through byte before check; mismatch fails `integrity` |
| Optional `end_hex` | Required final 1–8 bytes |

Read only through declared frame end once known; buffer later bytes. The engine repeats sync/length/end/integrity checks for every transport, including replay. `expect.equals_hex` or `prefix_hex` must start with sync and pin beyond it. Pin the response code, not merely sync/length. `reject_prefix_hex` lists 1–16 distinct nonempty error prefixes, including applicable length bytes; any match fails. Line forms cannot guard frames. Decoder offsets start at the first sync byte.

### One of several frames

*(9)* Firmware often answers one request with a frame of one of several shapes: its acceptance, or a shorter refusal. This invented dosing pump repeats an accepted write, 8 bytes, and refuses one with 5 bytes, `c1 a0`, a reason and the check. No single length reads both: `exact` 8 waits out its deadline on the refusal and reports `timeout`, where the device answered. A `frames` receive (UART/TCP) lists every frame the request can be answered with:

```json
{"op":"exchange","timeout_ms":1000,
 "tx":[{"hex":"c1200010"},{"arg":"level","format":"u16be"},{"check":"crc16_ccitt_false","over_parts":[0,2],"byteorder":"big"}],
 "rx":{"mode":"frames","max_bytes":8,"frames":[
   {"sync_hex":"c120","length":8,"check":{"algorithm":"crc16_ccitt_false","from":0,"byteorder":"big"}},
   {"sync_hex":"c1a0","length":5,"check":{"algorithm":"crc16_ccitt_false","from":0,"byteorder":"big"}}]},
 "expect":{"prefix_hex":"c120","reject_prefix_hex":["c1a0"]},
 "match":[{"tx_offset":2,"rx_offset":2,"size":4}]}
```

| Field | Rule |
|---|---|
| `frames` | 1–8 frames. Each has `sync_hex` and `length`, an integer or a length field, and optional `check` and `end_hex`, as a `frame` receive has them. `max_bytes` bounds every one. |
| `sync_hex` | No frame's sync bytes may start another's, nor equal them. The reply's first bytes then name at most one frame, the order of the list means nothing, and the read never waits for a byte the device will not send. Where two replies differ in one bit of a code byte, as a function code and the same code with its top bit set, that byte belongs in each `sync_hex`. |
| `expect` | Says which frame is the accepted one: `equals_hex` or `prefix_hex` starts with the sync bytes of exactly one frame, and with one frame alone pins a byte beyond them. Every other frame is a rejection: a `reject_prefix_hex` entry starts with its sync bytes, and every entry starts with the sync bytes of some frame. |
| Optional `match` | Ranges of the accepted frame that must equal ranges of the request, as in "Framed USB replies". They lie before the check of a frame of fixed length, or within the header of one with a length field. A declared rejection is not compared: a rejection frame, or a reply with the accepted frame's sync bytes that starts with a `reject_prefix_hex` entry. |

A reply that starts with the sync bytes of no listed frame fails `framing`, a wrong check `integrity`, a length field beyond `max_bytes` `limit`. A rejection frame is read whole and checked like any other; the operation then fails `execution_error` with `device_rejected`, and nothing of it is left for the next exchange. The transcript entry's `frame` is the index of the frame that arrived. Decoders read the accepted frame, from its first sync byte.

Where the acceptance repeats the request, as here, only `match` tells the reply to this request from the reply to another, and qualification's `unrelated` case fails without it. List each rejection frame from the code that sends it: the behaviour check asks for a `rejects` row that replies with it (see "Behaviour table"), and a frame no code sends is a defect there.

A `frame` step whose `reject_prefix_hex` entry does not start with its `sync_hex` can never read that rejection: the reply fails `framing` before the entry is looked at. `validate.py` says so under `advice`; write the step as `frames`.

## Byte payloads and decoders

Bytes parameters use `{"type":"bytes","min_length":m,"max_length":n}`: `0 ≤ m ≤ n`, `1 ≤ n ≤ 4096`. Arguments are even-length hex strings with no whitespace/`0x`, holding m–n bytes. Invalid arguments fail before transmission. Keep command bytes literal; this is a bounded payload, not whole-command passthrough.

TX `format:"raw"` inserts bytes; its bound counts `max_length`. `length_u8` inserts byte count and requires max length ≤255; `length_u16le`/`length_u16be` insert a two-byte count. Raw and length parts may share an argument and participate in integrity checks. Bytes cannot use ascii/numeric formats or USB setup fields.

| Decoder | Rule |
|---|---|
| `cstring` | `from`, `offset`, optional `max_length`, `encoding`, `unit`. Require NUL within capture and within max_length+1 bytes when bounded; omit NUL and ignore later padding. Offset must be inside receive bound. |
| `lpstring` | `from`, `length_offset`, `length_size` 1/2, `byteorder`, `offset`, `includes_terminator`, optional `encoding`/`unit`. Unsigned count must fit captured data. If terminator included, require/remove final NUL; zero count gives empty string. Length field must fit receive bound; text offset may equal it. |
| Integer bit fields | Optional `shift` 0..8×size−1, `mask` 1..2^64−1. Decode, shift right, AND mask, then scale/offset. Signed right shift preserves sign; narrower signed fields cannot be sign-extended. |

String encoding is strict `ascii` (default) or `utf-8`; invalid bytes fail `execution_error`. No UTF-16 decoder: return USB string descriptors as hex or pin bytes.

## USB channels

Take settings from descriptors. `interface` is 0–255 (default 0), alternate setting 0 only. Endpoint addresses are JSON integers (IN bit 7 set; e.g. 0x82 → 130). `transfer` defaults to `bulk`, or `interrupt`; both endpoints must match descriptors and have nonzero packet size. A model needs OUT for any possibly nonempty exchange TX and IN for any exchange receive; validation refuses a model without them. Control-only models need neither.

Binding: integer `vendor_id`/`product_id` 0–65535, optional `serial_number`, boolean `allow_set_configuration` and `allow_detach_kernel_driver` (both false). Exactly one device must match. Configuration permission selects the first configuration only if none is active; detach permission applies to the selected interface, with reattach on close. Channel/descriptor defects are `channel`; malformed/ambiguous/missing-device bindings or ungranted permissions are `binding`.

Exchange sends all TX in one OUT transfer (empty TX skips it); short write fails `length`. `exact`/`up_to` use one IN transfer. `until`/`lines` are invalid. Control uses the default endpoint. An unframed exchange with buffered frame bytes fails before TX.

For IN, `up_to.max_bytes` must be a positive endpoint-packet multiple or fails `invalid` before sending. Default to one packet unless evidence establishes multi-packet replies ending with a short packet/ZLP. A larger buffer can otherwise wait until timeout after one full packet. `exact` allocates rounded-up whole packets (≤65536), but returned bytes must equal the requested length. Use `up_to` for full-packet padded replies; offline qualification cannot verify actual packet size.

Opening drains up to eight IN packets with 10 ms timeout each, stopping at first timeout. This cannot be disabled; continuously unsolicited streams may lose eight packets per open. Actual discards add `transport_notes:{"drained_bytes":n}`; otherwise the key is absent. Execution close releases the interface and reattaches any detached driver.

Errors: `timeout` for expiry; `io` for stall/overflow/disconnect; `length` for wrong/excess response length; `dependency` for missing PyUSB/libusb.

### USB control

Direction bit 7 set means device read with empty TX; clear means host write with `exact` zero receive and optional TX data. Type is bits 5–6 (standard/class/vendor); recipient bits 0–4 (device/interface/endpoint), with interface/endpoint index in `index`.

Identity can GET_DESCRIPTOR: request_type 128, request 6, value 256, index 0, exact 18. Pin `1201` and descriptor fields through VID/PID at bytes 8–11 (little-endian). Configuration uses value 512, `up_to` wTotalLength; string uses value 768+string index, language in index (1033 for US English), `up_to` 255. String content after its two-byte header is UTF-16LE, unsupported by text decoders.

A `read` operation may never allow request_type bit 7 clear, including parameter ranges. Host-to-device controls need write/actuate effects. Standard requests SET_ADDRESS (5), SET_CONFIGURATION (9), SET_INTERFACE (11) are forbidden under every effect; validator and adapter enforce this because the host owns configuration.

### Framed USB replies

Use `frame` with `max_reads` 1–4096, `max_bytes` and timeout. Read whole IN packets until one complete frame; zero-length packets consume a read and do not finish it. Retain surplus for the next framed exchange. Bad sync/length/check/trailer fails without searching for another frame.

```json
{"mode":"frame","sync_hex":"1234",
 "length":{"offset":8,"size":4,"byteorder":"big","add":12,
   "body_mask":16777215,"padding":{"shift":24,"mask":255,"max_bytes":255}},
 "max_bytes":8192,"max_reads":32}
```

Optional `body_mask` selects contiguous low length bits. Optional padding `{shift,mask,max_bytes}` selects nonoverlapping bits. Total is `(field & body_mask) + padding_count + add`. Undeclared bits, excessive padding or length mismatch fail. Padding stays in transcript/hex; other decoders see the header/body prefix before padding/check/end bytes. Required padding contents need expectations/integrity. Every bound/bit layout needs evidence.

Exchange `match:[{tx_offset,rx_offset,size}]` compares actual encoded request bytes with fixed reply-header ranges before decoding. Ranges must fit; `expect` still pins success. A client parsing a sequence is not proof firmware echoes it; evidence and a probe must establish that claim. One exchange receives one frame, not a data-dependent sequence of complete messages.

### USB qualification

Use `interface-replies/2`, one hex reply per exchange/control in order, excluding delays; `{"hex":""}` for no receive. USB rejects line arrays. Run the real engine/USB adapter over a scripted device: complete unframed transfers or bounded frame fragments, including declared match/padding mutations. Actual endpoint packet sizes still require live descriptors.

Fault the first identity transfer and first requested-operation transfer: changed first byte, truncation before required guard/decoder bytes (exact loses last byte), over-bound reply, declared error prefix padded with zeros, changed positive literal and timeout. Inapplicable faults are marked so. Every applicable fault must fail at that step before later TX.

The padding diagnostic zero-pads `up_to` replies and compares outputs; differing outputs expose length-sensitive decoding but do not affect verdict. Qualification checks predicted bytes/guards, never device truth.

## Meanings

A fresh agent that uses the emitted driver reads nothing of your evidence. It gets the generated tools, and each tool shows what the model says an operation, a parameter and an output mean. So say it in the model, beside the wire steps. Every field of this section is optional. Where one is missing the driver says so wherever it is shown: a missing `description` reads `Meaning not documented.` and adds a warning to every result.

| Where | Field | Rule |
|---|---|---|
| operation, parameter, output | `description` | Text that is not blank, at most 8192 characters. What the device does or reports, in a user's words. |
| operation, parameter, output | `uncertainties` | A list of at most 64 entries. Each is exactly `code`, `message` and `evidence_refs`: code and message are non-blank text of at most 8192 characters, and `evidence_refs` is a list of at most 128 non-blank texts of at most 2048 characters. |
| parameter, output | `unit` | Text. An output's `unit` stands in its decoder. |
| output | `value` | What the decoded value may be; see "Narrowed values". |
| operation | `preconditions` | A list of at most 16 entries; see "Preconditions". |

An operation's fields stand beside its `effect`, a parameter's beside its `type`, and an output's in its decoder, beside `from` and `kind`. A field this document does not name is refused as an unknown field. A meaning that breaks a rule, such as a blank description, makes the model invalid, as a wrong wire step does.

### Descriptions

Describe each operation, parameter and output by its observable meaning: what the device does or reports, in the words a user of the device would use, not the bytes it sends. Keep a description to what the evidence supports.

### Uncertainties

`uncertainties` holds the caveats a reader should know. Write one where the evidence leaves a meaning open. Its `message` says what is uncertain and why, its `code` is a short name of your choice, and `evidence_refs` cites the evidence: a file, a function or address, a string, a probe record. The driver shows each uncertainty as a warning in the tool and in every result of the operation. Keep longer reasoning in `NOTES.md`.

Two codes have a meaning to the tools:

- `unit_not_stated`, on a number without a `unit`, says that the evidence states none. The tool then reads `Unit: not stated by the device.` and not `Unit: unknown.`
- `not_exercised`, on an operation, says that interpretation did not run it on the device. Use it when your instructions ask for it.

### Units

Write units as UCUM codes: `Cel` for degrees Celsius, `hPa`, `%`, `V`, and `1` for a count or a ratio. Write the `unit` of each number.

When the evidence states no unit for a number, leave `unit` out and add an uncertainty with the code `unit_not_stated`. Its message and `evidence_refs` say where you searched the evidence for a unit: the reply format, the handler, the strings, any document. Never guess a unit, however likely one seems.

### Narrowed values

An output's `value` says what the decoded value may be. `type` is required: `integer` or `number` for a decoder that gives a number (`integer`, `float32`, `ascii_number`, `kv_number`, `line_number`), `string` for every other. With a number, `minimum`, `maximum` and `enum` may follow; with a string, `enum`, `minLength` and `maxLength`. Bounds are finite and ordered, an `enum` is a list that is not empty, and lengths are integers from 0 to 65536. No other keyword is allowed.

```json
{"from":"st","kind":"integer","offset":2,"size":2,"byteorder":"little","signed":false,"mask":7,
 "unit":"1","description":"Operating mode, a number from 0 to 7.","value":{"type":"integer","minimum":0,"maximum":7}}
```

Without `value`, any number or any text the decoder gives is accepted. Narrow a `value` only where the evidence fixes it: the width of a bit field, a table of every code the firmware sends. A `value` is checked wherever the model runs, in a probe as in the emitted driver. A reading outside it fails the operation with `output_schema_violation`, and at probe that drives a repair. A range you only expect is no `value`; write it in the description.

### Preconditions

A precondition says that the device must report a given value before an operation may be sent.

```json
"preconditions":[{"id":"idle_mode",
  "description":"The logger stores a label only in mode 0.",
  "observation":{"operation":"read_status","parameters":{},"output":"mode"},
  "operator":"eq","expected":0}]
```

Each entry is exactly `id`, `description`, `observation`, `operator` and `expected`. The `id` is unique in the operation, the description is not blank, and the operator is `eq`. The `observation` is exactly `operation`, `parameters` and `output`: a read operation of the same model that has no precondition of its own, arguments that operation accepts, and one of its outputs. `expected` is a value that output may have. All preconditions of an operation must hold.

Only the emitted driver applies preconditions. Before each call it runs the observation afresh. When the observed value differs it refuses the call with `precondition_failed` and sends nothing more; when the observation itself fails, the code is `precondition_unavailable`. Validation checks a precondition, but a probe of the model does not observe it, so a wrong one is first noticed when the driver runs. Write a precondition only where the evidence shows that the device refuses the operation unless a read operation reports a given value.

## Behaviour table

`behaviour.json` (`interface-behaviour/1`), delivered beside `model.json`, lists for each operation every answer the firmware's code can give: one row for each condition, with the reply, the effect on state and the code it was read from. The model says how a request is sent; the table says what the firmware answers, and when.

An answer is one of three:

- `accepts`: a reply that meets the step's `expect`.
- `rejects`: a reply that the step's `reject_line_prefix` or `reject_prefix_hex` names.
- `silent`: the firmware gives no answer. Nothing comes back before the deadline, or only the echo and the end of the reply. The step still requires the confirmation. Where the firmware answers a request it ignored exactly as one it carried out, the row is `accepts` without an effect.

The end of a reply is the prompt, the delimiter or the completion line that the step's `rx` names. The operation sends its request in every row: a condition under which the firmware rejects or ignores the request is a row, never a command put in front of the request.

```json
{"schema":"interface-behaviour/1","operations":{
 "set_level":{"rows":[
  {"id":"set_level.running",
   "when":{"state":[{"observation":{"operation":"read_mode","parameters":{},"output":"mode"},"operator":"eq","expected":3}]},
   "answer":"rejects","effect":[],
   "replies":{"parameters":{"level":40},"steps":[["SET FAIL"]]},
   "evidence_refs":["mode compare at 0x080003e0"],"description":"Refused while running."},
  {"id":"set_level.low",
   "when":{"input":[{"parameter":"level","operator":"lt","value":10}]},
   "answer":"rejects","effect":[],
   "replies":{"parameters":{"level":9},"steps":[["SET FAIL"]]},
   "evidence_refs":["bound check at 0x080003f4"],"description":"Below the lower bound."},
  {"id":"set_level.ok","when":{},
   "answer":"accepts",
   "effect":[{"observation":{"operation":"read_level","parameters":{},"output":"level"},"becomes":{"parameter":"level"}}],
   "replies":{"parameters":{"level":40},"steps":[["SET DONE"]]},
   "evidence_refs":["store at 0x08000410"],"description":"Stores the level."}]}}}
```

| Field | Rule |
|---|---|
| `operations` | Every operation of the model, each with `rows`: 1–64 rows in the order the handler checks its conditions. The first row whose `when` holds applies, so a row is a defect when a row before it holds whenever it does: it never applies. Tests are compared one with one on the same observation or parameter, so `mode != 4` before `mode == 3` is found. |
| `id` | Text, unique in the table. Keep it across repairs while the row means the same. |
| `when` | Any of `state`, `input` and `unobservable`. All listed tests must hold; an empty `when` always holds. `state` is 1–16 tests `{observation, operator, expected}`: the observation of a precondition (a read operation without preconditions, its arguments, one output), with `eq` or `ne`. `input` is 1–16 tests `{parameter, operator, value}` on the operation's own parameters, with `lt`, `le`, `gt`, `ge`, `eq` or `ne`. `unobservable` is text naming a condition no read operation reports, such as a pending flag. |
| `answer` | `accepts`, `rejects` or `silent`. |
| `effect` | What a read shows afterwards, also where that state held already: entries `{observation, becomes}`, where `becomes` is `{"value": v}` or `{"parameter": name}`. Empty or absent when the request sets nothing that a read shows; an effect no read shows goes in `description`. |
| `replies` | The firmware's reply in this row, as one operation's entry of `replies.json`: the `parameters` that reach the row, and `steps`. An `accepts` row replies to every exchange step, a `rejects` row to the steps up to the one rejected, a `silent` row to the steps before the one left unanswered, often none: an echo and an end that come back for that one are not stated. |
| `evidence_refs` | 1–32 texts citing the code the row was read from. |
| `description` | Text that is not blank. |

`python3 behaviour_check.py .` checks the table against the model, without a device:

- **Listed.** The table is valid and every operation has a row. Every rejection frame of a `frames` receive *(9)* is the reply of a `rejects` row that ends at that step; one that no row replies with is a defect that names the frame.
- **Implemented.** Each row's replies, run through the model's own engine over the scripted device that qualification uses, give the row's answer, and the driver reads every reply whole. A reply given as lines is sent with the newline its step declares, after the echo its entry states, and a prompt with no line end (see "Qualification"). A `rejects` row needs its reply among the step's rejections and a read that completes on it (see "Complete line replies"). A `rejects` or `silent` row whose parameters the model does not take is reported as not implemented, without a defect: the driver refuses that call before the device is contacted.
- **Told apart.** What a console sends for a request it ignores must not pass for an acceptance. Each of these is a defect:
  - The driver accepts the end of a reply alone where a row says `silent`, and no `accepts` row states that reply.
  - A step declares no `echo` *(9)*, and the replies stated for it all begin with the request sent back, an accepted one with more than its end behind that.
  - One request can meet two `accepts` rows of a write or an actuation, the device answers them differently, the driver reports the same for both, and one row does not show what the request does in the other. A row shows the effects it lists or, where it lists none, the state its `when` names. Where neither row lists an effect, the end alone shows less than any other reply. Replies and effects that differ only by the arguments for which their rows are stated count as the same. Where the device's words follow the arguments in another way, such as `OFF` for `0`, state both rows for the same ones.

  There are three ways out: let `expect` require the confirmation and list the row as `silent` or `rejects`; list the state that the reply confirms as the row's `effect`; or hand the device's words on as an output.
- **No other task's command.** An exchange before an operation's last must not send a request that another operation's last exchange can send. The check tries the ends of the arguments' ranges; an exchange with more combinations than it tries is listed under `inconclusive`.

A write that the device refuses is checked by reading. Every state that the operation's rows list under `effect` is read before the request and again after the refusal. When each reads the same, and an `accepts` row for the request would have changed one of them, the refusal stands and work goes on. Otherwise the write is uncertain, and every later write of the stage is refused. So list each state that an accepted write changes and a read shows, and state a row for each argument that selects where a value goes, such as a channel. The value of an effect must be of the kind that the output gives, a number or text. Hex digits are compared without their case, and a number that is not whole as closely as a 32-bit float holds it. A `silent` row of a write is never sent on the device, and neither is a `rejects` row whose refusal no reading can settle: `behaviour_check` gives the reason under `unsent`, which is no defect.

The configurator runs the same check on what interpretation hands on, and a defect returns to interpretation once. Probe and ground test rows on the device by their `id`. A rejection or silence that a row predicts is the device's answer, not a difference from the model. A row with a condition the device cannot show, an `unobservable` text or a state read that fails, is tested only when the device is in that state. A result whose `row` holds `unobserved` did not count: the device cannot show the condition it names, and did what the rows in `predicted_by` say. It is no difference and starts no repair; the ledger records `condition_not_observed`. Bring the device into that state by a known sequence of the model's operations and name the row again.

## Worked example

Invented protocol; these values describe no real product. Replace every illustrative provenance source with supplied evidence.

```json
{
  "schema":"interface-model/9",
  "device":{"name":"FROSTLINE TL-9 thermal logger (name from the firmware's name reply)"},
  "channel":{"type":"usb","interface":0,"in_endpoint":130,"out_endpoint":1,"transfer":"bulk"},
  "identity":{"operation":"identify"},
  "operations":{
    "identify":{
      "effect":"read", "parameters":{},
      "description":"Check that the device is a FROSTLINE TL-9 logger and report its name and release.",
      "steps":[
        {"op":"usb_control","setup":{"request_type":128,"request":6,"value":256,"index":0},
         "tx":[],"rx":{"mode":"exact","length":18},"timeout_ms":1000,"capture":"device",
         "expect":{"prefix_hex":"120100020000004034127856"}},
        {"op":"exchange","tx":[{"hex":"4e"}],"rx":{"mode":"up_to","max_bytes":64},"timeout_ms":1000,"capture":"name",
         "expect":{"prefix_hex":"4e00","contains_text":"FROSTLINE TL-9","reject_prefix_hex":["4ee2"]}}],
      "outputs":{"model_name":{"from":"name","kind":"cstring","offset":2,"max_length":32,
                               "description":"Product name the firmware reports."},
                 "release_major":{"from":"device","kind":"integer","offset":13,"size":1,"byteorder":"little","signed":false,
                                  "unit":"1","description":"Major number of the device release, from the device descriptor."}}
    },
    "read_serial":{
      "effect":"read", "parameters":{},
      "description":"Read the serial number of the logger.",
      "steps":[{"op":"exchange","tx":[{"hex":"53"}],"rx":{"mode":"up_to","max_bytes":64},"timeout_ms":1000,"capture":"sn",
        "expect":{"prefix_hex":"5300","reject_prefix_hex":["53e2"]}}],
      "outputs":{"serial":{"from":"sn","kind":"lpstring","length_offset":2,"length_size":1,"byteorder":"little",
                           "offset":3,"includes_terminator":false,"description":"Serial number, as text."}}
    },
    "read_status":{
      "effect":"read", "parameters":{},
      "description":"Read the operating mode, the alarm flag, the battery charge, the temperature and the logging interval.",
      "steps":[{"op":"exchange","tx":[{"hex":"54"}],"rx":{"mode":"up_to","max_bytes":64},"timeout_ms":1000,"capture":"st",
        "expect":{"prefix_hex":"5400","reject_prefix_hex":["54e2"]}}],
      "outputs":{"mode":{"from":"st","kind":"integer","offset":2,"size":2,"byteorder":"little","signed":false,"mask":7,
                         "unit":"1","description":"Operating mode, a number from 0 to 7. Mode 0 is idle.",
                         "value":{"type":"integer","minimum":0,"maximum":7},
                         "uncertainties":[{"code":"mode_names_unknown",
                           "message":"PROTOCOL.md names mode 0 as idle and gives no name for modes 1 to 7.",
                           "evidence_refs":["PROTOCOL.md section 3.4, status word bit table"]}]},
                 "alarm":{"from":"st","kind":"integer","offset":2,"size":2,"byteorder":"little","signed":false,"shift":7,"mask":1,
                          "unit":"1","description":"1 while the temperature alarm is raised, 0 otherwise.",
                          "value":{"type":"integer","enum":[0,1]}},
                 "battery":{"from":"st","kind":"integer","offset":2,"size":2,"byteorder":"little","signed":false,"shift":8,"mask":255,
                            "unit":"%","description":"Battery charge."},
                 "temperature":{"from":"st","kind":"integer","offset":4,"size":2,"byteorder":"little","signed":true,"scale":0.01,
                                "unit":"Cel","description":"Temperature at the logger's sensor."},
                 "interval":{"from":"st","kind":"integer","offset":6,"size":2,"byteorder":"little","signed":false,
                             "description":"Logging interval.",
                             "uncertainties":[{"code":"unit_not_stated",
                               "message":"PROTOCOL.md gives the logging interval as a number and states no unit; the firmware strings name none.",
                               "evidence_refs":["PROTOCOL.md section 3.4","strings.tsv"]}]}}
    },
    "write_label":{
      "effect":"write",
      "description":"Store a label of 1 to 32 bytes in the logger.",
      "parameters":{"label":{"type":"bytes","min_length":1,"max_length":32,
                             "description":"The label, as the bytes to store. PROTOCOL.md shows ASCII text."}},
      "preconditions":[{"id":"idle_mode",
        "description":"The logger stores a label only in mode 0; in any other mode it answers the error 4CE1.",
        "observation":{"operation":"read_status","parameters":{},"output":"mode"},
        "operator":"eq","expected":0}],
      "steps":[{"op":"exchange",
        "tx":[{"hex":"4c"},{"arg":"label","format":"length_u8"},{"arg":"label","format":"raw"},
              {"check":"crc8","over_parts":[1,3],"byteorder":"little"}],
        "rx":{"mode":"up_to","max_bytes":64},"timeout_ms":1000,"capture":"ack",
        "expect":{"prefix_hex":"4c00","reject_prefix_hex":["4ce1","4ce2"]}}],
      "outputs":{}
    },
    "clear_alarm":{
      "effect":"write", "parameters":{},
      "description":"Clear the temperature alarm.",
      "uncertainties":[{"code":"alarm_may_return",
        "message":"PROTOCOL.md does not say whether the alarm is raised again while the temperature stays out of range.",
        "evidence_refs":["PROTOCOL.md section 4"]}],
      "steps":[{"op":"usb_control","setup":{"request_type":64,"request":17,"value":0,"index":0},
        "tx":[],"rx":{"mode":"exact","length":0},"timeout_ms":1000}],
      "outputs":{}
    }
  },
  "provenance":[
    {"item":"operations.identify","source":"descriptor.json: device descriptor bytes 0-11; PROTOCOL.md section 3.1, command 4E"},
    {"item":"operations.read_serial","source":"PROTOCOL.md section 3.2, command 53, counted string without terminator"},
    {"item":"operations.read_status","source":"PROTOCOL.md section 3.4, command 54, status word bit table"},
    {"item":"operations.write_label","source":"PROTOCOL.md section 3.6, command 4C, CRC-8 over count and label; error 4CE1 outside mode 0"},
    {"item":"operations.clear_alarm","source":"PROTOCOL.md section 4, vendor request 0x11"}
  ]
}
```

The logger has interface 0, OUT 0x01, IN 0x82, 64-byte bulk packets. Success status is 00; E1/E2 are argument/unknown-command errors. Status `540083572efb3c00` yields mode 3, alarm 1, battery 87 %, temperature −12.34 Cel and interval 60. Label ALPHA-3 sends `4c07414c5048412d339c`, including count and CRC-8. Identity pins descriptor VID/PID then the firmware name.

What the example says of meaning: every operation, parameter and output has a description. The mode is narrowed to the three bits its mask leaves, and the alarm to its one bit. The battery is not narrowed, because nothing in the evidence bounds it below the width of its field. The interval has no unit, and its uncertainty says where a unit was searched. The emitted driver reads the status before it stores a label and sends the label only in mode 0.

## Qualification

Run configured Python 3.11+ (full interpreter path on Windows): `python3 validate.py .`, then `python3 qualify.py . replies.json`. Fix defects; submit only when every operation with replies qualifies. Beside `ok` and `defects`, `validate.py` prints `advice` and writes it to `validation/result.json`: each operation, parameter and output without a `description`, and each number with neither a `unit` nor a `unit_not_stated` uncertainty. Advice is no defect and changes neither `ok` nor the exit status; answer each line from the evidence, or with an uncertainty. The result is `qualification/result.json`, exit 0 on success. List uncovered operations in notes.

`interface-replies/1` supplies one array of reply lines per exchange, including completion and blank lines (`""`), excluding delays; include `parameters` when required. Derive replies from supplied evidence, not from model guards. The last entry of a reply to a step that ends at a `prompt` *(9)* is the prompt, sent with no line end.

The real engine/stream adapter receives complete replies and 1, 2, 7, 16, 32, 64-byte fragments under LF/CRLF. Faults cover unrelated replies, changed identity anchors, truncation, missing completion, declared errors, malformed lines, timeout and disconnect. Trailing bytes are a diagnostic. Qualification tests predicted replies and guards, not whether the device behaves that way; probe/ground establish behavior later.

Frame models use `interface-replies/2`; each `frame` or `frames` step needs `{"hex":"whole frame including check"}`. Line replies remain allowed on suitable non-USB steps. Compute checks from independent firmware analysis; an invalid predicted check is refused. Binary qualification uses complete/fragmented delivery under `BINARY`, then unrelated payloads with recomputed checks, truncation, bad checks/sync/length, declared errors, changed guarded prefixes with recomputed checks, timeout/disconnect and trailing-byte diagnostics. For a `frames` step *(9)* the faults are built from the frame the reply is, a bad sync is a byte that starts no listed frame, and each frame that a `reject_prefix_hex` entry names is one declared error (`error:<index>`): a well-formed frame that starts with the first such entry, its other bytes zero, must be read whole as the device's rejection. Where no well-formed frame starts with that entry, the reader could never take a reply for that rejection and the case fails. A reply follows the reply before it unasked where its step sends nothing.

`interface-replies/3` *(9)* adds the echo. A step that declares `echo` needs a reply that states the echo the firmware sends, read from its code and not from the model: `{"echo_hex":"...","lines":[...]}` or `{"echo_hex":"...","hex":"..."}`. The bench shell's replies:

```json
{"identify":{"steps":[{"echo_hex":"69640d0a","lines":["bench-shell 2","OK","> "]}]},
 "set_level":{"steps":[{"echo_hex":"6c6576656c20370d0a","lines":["OK","> "]}],"parameters":{"level":7}}}
```

The scripted device sends `echo_hex` and then the reply, never an echo built from the model's `echo`, so a wrong declaration fails its positive cases with `echo_mismatch`. Two more faults follow: `echo_changed` changes the echo's first byte and `echo_missing` sends the reply alone, and both must fail. A row's `replies` take the same forms.

Predicted replies for the example:

```json
{"schema":"interface-replies/2",
 "operations":{
   "identify":{"steps":[{"hex":"120100020000004034127856000101020301"},{"hex":"4e0046524f53544c494e4520544c2d3900"}]},
   "read_serial":{"steps":[{"hex":"530009544c392d3030343137"}]},
   "read_status":{"steps":[{"hex":"540083572efb3c00"}]},
   "write_label":{"steps":[{"hex":"4c00"}],"parameters":{"label":"414c5048412d33"}},
   "clear_alarm":{"steps":[{"hex":""}]}
 }}
```

## Unsupported

CAN, GPIO, 1-Wire, USB isochronous, automatic reconnect/retry, custom conversion code, SPI full-duplex and custom dummy fill are unsupported. Also unsupported: byte stuffing/escaping (SLIP, COBS, HDLC), non-byte-count lengths and searching noise for sync. Also excluded: nonzero USB alternate settings, data-dependent multi-frame aggregation, host-appended ZLP, UTF-16 text and sign extension of narrow bit fields. A line protocol's unsolicited lines, sent between a request and its reply, are not told apart from the reply: turn them off on the device where it has a command for that. An echo is read only where it is the request's bytes unchanged and then a fixed ending (see "An echo of the request"): an echo with line editing, where the firmware answers a backspace or a tab with other bytes or echoes nothing for some input, is unsupported. So are a reply that only silence ends, with no count, delimiter, completion line, prompt or frame length to end it; a reply line that itself starts with the prompt's text; an accepted console reply that is the prompt alone; and a frame whose sync bytes depend on an argument. Record unsupported behavior; do not approximate it.
