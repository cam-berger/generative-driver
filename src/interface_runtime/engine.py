"""Bounded declarative validation and transaction execution of the interface model.

A driver is stated once, as an interface model tagged `interface-model/9`. The earlier tags, `interface-model/8` and
`interface-model/7`, are still read: each is the same language without the additions of the tags after it
(`_newer`), and a model that names one and uses a later addition is refused by the addition's name. A model that
names any other tag is refused by that name (docs/adr/0010-a-package-is-data-in-one-format.md, decision 3).
The additions of 9 are the reply shapes of docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md.
Only the trusted binding selects a host resource. Effects are caller grants to
model declarations, not a proof that a byte sequence is physically harmless.
"""
import json
import math
import struct
import time

from . import checks, meanings
from .faults import Fault, classify_failure


class ModelError(ValueError):
    def __init__(self, where, what, fault=Fault.MODEL, code=None):
        super().__init__(what)
        self.where = where
        if code is not None:
            self.code = code
        self.fault = fault.value


def _require(condition, where, what, fault=Fault.MODEL, code=None):
    if not condition:
        raise ModelError(where, what, fault, code=code)


def _fields(value, required, optional, where):
    _require(type(value) is dict, where, "must be an object")
    _require(set(required) <= value.keys(), where, "missing required fields")
    _require(value.keys() <= set(required) | set(optional), where, "unknown fields")


def _name(value):
    return (type(value) is str and 1 <= len(value) <= 64 and value.isascii()
            and value[0].isalpha() and all(c.isalnum() or c == "_" for c in value))


def _integer(value, lo, hi, where):
    _require(type(value) is int and lo <= value <= hi, where, f"must be integer in [{lo}, {hi}]")


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _hex(value, where, nonempty=False):
    _require(type(value) is str and len(value) % 2 == 0
             and all(c in "0123456789abcdefABCDEF" for c in value), where, "invalid hex literal")
    _require(not nonempty or bool(value), where, "hex literal must be nonempty")
    return bytes.fromhex(value)


def _json_model(model):
    def walk(value):
        if type(value) is dict:
            _require(all(type(k) is str for k in value), "model", "object keys must be strings")
            for item in value.values():
                walk(item)
        elif type(value) is list:
            for item in value:
                walk(item)
        else:
            _require(value is None or type(value) in (str, int, float, bool), "model", "must contain only JSON values")
    walk(model)
    raw = json.dumps(model, allow_nan=False, separators=(",", ":"))
    _require(len(raw.encode("utf-8")) <= 1048576, "model", "serialized model exceeds 1 MiB")
    return raw


SCHEMA = "interface-model/9"
# The tag that added the line-reply decoders and options, still read.
LINE_REPLIES = "interface-model/8"
# Every format this runtime reads, newest first: each is the language of the one before it without that one's
# additions (`_newer`).
FORMATS = (SCHEMA, LINE_REPLIES, "interface-model/7")
# The formats this runtime reads, as a refusal names them.
READS = ", ".join(FORMATS[:-1]) + " and " + FORMATS[-1]
GRANTS = ("read", "write", "actuate", "reset")

_FORMATS = {
    "u8": ("B", 0, 255), "u16le": ("<H", 0, 65535), "u16be": (">H", 0, 65535),
    "u32le": ("<I", 0, 4294967295), "u32be": (">I", 0, 4294967295),
    "i16le": ("<h", -32768, 32767), "i16be": (">h", -32768, 32767),
    "i32le": ("<i", -2147483648, 2147483647), "i32be": (">i", -2147483648, 2147483647),
    "f32le": ("<f", -3.4028234663852886e38, 3.4028234663852886e38),
    "f32be": (">f", -3.4028234663852886e38, 3.4028234663852886e38),
}
# A bytes argument inserted verbatim, or its byte count as a fixed-width field.
_LENGTH_FORMATS = {"length_u8": ("B", 255), "length_u16le": ("<H", 65535), "length_u16be": (">H", 65535)}
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def format_refusal(model):
    """Why this runtime refuses `model` for its format, or None for a model that names a format it reads. The reason
    names the tag found and the tags read."""
    found = model.get("schema") if type(model) is dict else None
    return None if type(found) is str and found in FORMATS else (
        "model format is not one this kit knows: " + repr(found)[:120] + "; it reads " + READS)


def _newer(tag, where, addition, since=SCHEMA):
    """Refuse `addition`, a part of the language that the tag `since` added, in a model that names a tag before it:
    the tag says which language a model is written in, so a runtime that reads only an earlier one refuses it by its
    tag."""
    _require(FORMATS.index(tag) <= FORMATS.index(since), where,
             addition + " needs " + since + "; this model names " + str(tag))


# What an operation, a parameter and an output may say of their meaning; a parameter may also state its unit.
_MEANINGS = ("description", "uncertainties")


def _checked(where, check, *arguments):
    """Apply a rule of `meanings`, giving its refusal as a defect at `where`."""
    try:
        check(*arguments)
    except ValueError as exc:
        raise ModelError(where, str(exc)) from None


def _meaning(value, where):
    """Check the description and the uncertainties an operation, a parameter or an output states; each is optional."""
    if "description" in value:
        _checked(where + ".description", meanings.check_description, value["description"])
    if "uncertainties" in value:
        _checked(where + ".uncertainties", meanings.check_uncertainties, value["uncertainties"])


def _parameter(spec, where):
    meant = _MEANINGS + ("unit",)
    _fields(spec, ("type",), ("minimum", "maximum", "enum", "min_length", "max_length") + meant, where)
    _meaning(spec, where)
    if "unit" in spec:
        _require(type(spec["unit"]) is str, where + ".unit", "unit must be string")
    kind = spec["type"]
    if kind in ("integer", "number"):
        _fields(spec, ("type", "minimum", "maximum"), meant, where)
        lo, hi = spec["minimum"], spec["maximum"]
        _require(_finite(lo) and _finite(hi) and lo <= hi, where, "finite ordered numeric bounds required")
        if kind == "integer":
            _require(type(lo) is int and type(hi) is int, where, "integer bounds required")
    elif kind == "string":
        _fields(spec, ("type", "enum"), meant, where)
        values = spec["enum"]
        _require(type(values) is list and bool(values), where, "nonempty string enum required")
        _require(all(type(v) is str and all(ord(c) >= 32 and not 127 <= ord(c) <= 159 for c in v) for v in values), where, "enum strings cannot contain control characters")
        _require(len(set(values)) == len(values), where, "duplicate enum value")
    elif kind == "bytes":
        # A bounded byte string the caller supplies as hex, for payloads whose content and length vary.
        _fields(spec, ("type", "min_length", "max_length"), meant, where)
        _integer(spec["min_length"], 0, 4096, where)
        _integer(spec["max_length"], 1, 4096, where)
        _require(spec["min_length"] <= spec["max_length"], where, "min_length exceeds max_length")
    else:
        raise ModelError(where, "unsupported parameter type")


def _tx_bound(parts, parameters, where, sizes=None):
    """Validate a tx list and return its largest encoded length. The largest length of each part is appended to
    `sizes` when given."""
    _require(type(parts) is list, where, "tx must be a list")
    total = 0
    check_input = 0
    part_sizes = []
    for i, part in enumerate(parts):
        loc = f"{where}.{i}"
        _fields(part, (), ("hex", "text", "arg", "format", "check", "over_parts", "byteorder"), loc)
        if "check" in part:
            # A checksum over the encoded bytes of earlier parts of this same tx list.
            _fields(part, ("check", "over_parts", "byteorder"), (), loc)
            span = part["over_parts"]
            _require(type(span) is list and len(span) == 2 and all(type(v) is int for v in span)
                     and 0 <= span[0] < span[1] <= i, loc, "over_parts must be [first, end) of earlier parts")
            _require(part["byteorder"] in ("big", "little"), loc, "check byteorder must be big or little")
            try:
                _, _, size = checks.resolve(part["check"])
            except checks.CheckError as exc:
                raise ModelError(loc, str(exc)) from exc
            check_input += sum(part_sizes[span[0]:span[1]])
            part_size = size
        elif set(part) == {"hex"}:
            part_size = len(_hex(part["hex"], loc))
        elif set(part) == {"text"}:
            _require(type(part["text"]) is str, loc, "text must be a string")
            part_size = len(part["text"].encode("utf-8"))
        elif set(part) == {"arg", "format"}:
            _require(type(part["arg"]) is str and part["arg"] in parameters, loc, "unknown parameter")
            p, fmt = parameters[part["arg"]], part["format"]
            _require(type(fmt) is str and (fmt in ("ascii", "raw") or fmt in _FORMATS or fmt in _LENGTH_FORMATS),
                     loc, "unknown argument format")
            if fmt == "raw" or fmt in _LENGTH_FORMATS:
                _require(p["type"] == "bytes", loc, "raw and length formats require a bytes parameter")
                if fmt == "raw":
                    part_size = p["max_length"]
                else:
                    _require(p["max_length"] <= _LENGTH_FORMATS[fmt][1], loc, "max_length exceeds the length field")
                    part_size = struct.calcsize(_LENGTH_FORMATS[fmt][0])
            elif fmt == "ascii":
                _require(p["type"] != "bytes", loc, "bytes parameters encode only as raw or a length format")
                if p["type"] == "string":
                    _require(all(v.isascii() for v in p["enum"]), loc, "ascii arguments require ASCII enum values")
                    part_size = max(len(v) for v in p["enum"])
                else:
                    # Number domains also admit Python integers: 10**307 renders
                    # as 308 digits, even when its bound is written as 1e308.
                    part_size = max(len(str(p["minimum"])), len(str(p["maximum"])),
                                    len(str(int(p["minimum"]))), len(str(int(p["maximum"]))),
                                    24 if p["type"] == "number" else 1)
            else:
                fmt_spec, lo, hi = _FORMATS[fmt]
                required_types = ("integer", "number") if fmt.startswith("f") else ("integer",)
                _require(p["type"] in required_types, loc, "parameter type incompatible with format")
                _require(lo <= p["minimum"] <= p["maximum"] <= hi, loc, "parameter bounds exceed encoding")
                part_size = struct.calcsize(fmt_spec)
        else:
            raise ModelError(loc, "tx part must be hex, text, arg/format, or check")
        part_sizes.append(part_size)
        total += part_size
    _require(total <= 65536, where, "encoded tx exceeds 65536 bytes")
    _require(check_input <= 65536, where, "tx checksum input exceeds 65536 bytes")
    if sizes is not None:
        sizes.extend(part_sizes)
    return total


def _echo_bound(step, parameters, where, rx_bound=0):
    """Validate the `echo` of an exchange step and return its largest length: the encoded `tx` parts of `over_parts`
    and then the bytes of `then_hex`, which the device sends back before its reply (ADR 0018, decision 4)."""
    echo, sizes = step["echo"], []
    _tx_bound(step["tx"], parameters, where, sizes)
    _fields(echo, ("over_parts",), ("then_hex",), where)
    span = echo["over_parts"]
    _require(type(span) is list and len(span) == 2 and all(type(v) is int for v in span)
             and 0 <= span[0] < span[1] <= len(sizes), where, "over_parts must be [first, end) of this step's tx parts")
    _require(len(_hex(echo.get("then_hex", ""), where)) <= 8, where, "then_hex must be 0 to 8 bytes")
    bound = sum(sizes[span[0]:span[1]]) + len(echo.get("then_hex", "")) // 2
    _require(bound + rx_bound <= 65536, where, "echo and receive bound exceed 65536 bytes")
    return bound


def _text(value, where, what="must be nonempty printable ASCII text"):
    _require(type(value) is str and bool(value) and value.isascii()
             and all(32 <= ord(c) < 127 for c in value), where, what)
    return value


def _end(end, where, tag=SCHEMA):
    _fields(end, (), ("line_equals", "line_token", "line_prefix", "prompt"), where)
    _require(len(end) == 1, where, "exactly one completion-line form required")
    key, value = next(iter(end.items()))
    if key == "prompt":
        # Text the device sends at a line start with no line end, after its last line (ADR 0018, decision 5).
        _newer(tag, where, "a prompt completion")
        _require(len(_text(value, where, "prompt must be 1-64 characters of printable ASCII text")) <= 64, where,
                 "prompt must be 1-64 characters of printable ASCII text")
        return
    _text(value, where)
    if key == "line_token":
        _require(value.split() == [value], where, "line_token must be a single token")


# Receive options that `LINE_REPLIES` added, for line replies: `skip_blank_lines` (`lines`, `until`) reads blank lines
# without counting or showing them, and `end_on_reject` (`lines`) ends the reply at a rejection line.
_LINE_OPTIONS = ("skip_blank_lines", "end_on_reject")


def _line_options(rx, where, tag):
    for option in _LINE_OPTIONS:
        if option in rx:
            _newer(tag, where, option, LINE_REPLIES)
            _require(type(rx[option]) is bool, where, option + " must be boolean")


def _rx(rx, channel_type, control, where, tag=SCHEMA):
    _fields(rx, ("mode",), ("length", "max_bytes", "delimiter_hex", "end", "newline", "max_lines",
                            "sync_hex", "check", "end_hex", "max_reads", "frames") + _LINE_OPTIONS, where)
    mode = rx["mode"]
    from .transports import capabilities
    allowed = ("exact", "up_to") if control else capabilities()[channel_type]["exchange_modes"]
    _require(mode in allowed, where, "unsupported receive mode for channel")
    if mode == "frame":
        # Binary frame: sync bytes, a length field or a fixed length, optional check and end bytes.
        try:
            spec = checks.frame_spec(rx)
        except checks.CheckError as exc:
            raise ModelError(where, str(exc)) from exc
        _require(channel_type == "usb" or "max_reads" not in rx, where,
                 "max_reads applies only to USB frames")
        _require(channel_type != "usb" or "max_reads" in rx, where,
                 "USB frame receive requires max_reads")
        if type(rx["length"]) is int:
            _newer(tag, where, "an integer frame length")
            _require(channel_type != "usb", where, "a fixed frame length applies to UART and TCP")
        return spec["max"]
    if mode == "frames":
        # One of several frames, told apart by their sync bytes (ADR 0018, decision 2).
        _newer(tag, where, "frames")
        try:
            checks.frames_spec(rx)
        except checks.CheckError as exc:
            raise ModelError(where, str(exc)) from exc
        return rx["max_bytes"]
    if mode == "lines":
        # Completion-aware line protocol: read whole lines until one satisfies `end`, consume
        # exactly through that line, and leave later bytes for the next exchange.
        _fields(rx, ("mode", "max_bytes", "end"), ("newline", "max_lines") + _LINE_OPTIONS, where)
        _line_options(rx, where, tag)
        _integer(rx["max_bytes"], 2, 65536, where)
        _end(rx["end"], where, tag)
        _require("prompt" not in rx["end"] or not rx.get("end_on_reject"), where,
                 "end_on_reject does not apply to a prompt completion: the prompt follows a rejection too")
        _require(rx.get("newline", "auto") in ("auto", "lf", "crlf"), where, "newline must be auto, lf or crlf")
        _integer(rx.get("max_lines", 4096), 1, 4096, where)
        return rx["max_bytes"]
    if mode == "exact":
        _fields(rx, ("mode", "length"), (), where)
        _integer(rx["length"], 0, 65536, where)
        return rx["length"]
    _fields(rx, ("mode", "max_bytes") + (("delimiter_hex",) if mode == "until" else ()),
            ("skip_blank_lines",) if mode == "until" else (), where)
    _line_options(rx, where, tag)
    _integer(rx["max_bytes"], 1, 65536, where)
    if mode == "until":
        delimiter = _hex(rx["delimiter_hex"], where, True)
        _require(len(delimiter) <= rx["max_bytes"], where, "delimiter exceeds receive bound")
        # A blank line is a line end alone, so only a read that ends at a line end can pass over one.
        _require(not rx.get("skip_blank_lines") or delimiter in (b"\n", b"\r\n"), where,
                 "skip_blank_lines needs delimiter_hex 0a or 0d0a")
    return rx["max_bytes"]


_BYTE_FORMS = ("equals_hex", "prefix_hex", "contains_text")
_REJECT_FORMS = ("reject_line_prefix", "reject_prefix_hex")
_LINE_FORMS = ("contains_line", "line_prefix_present", "first_line_prefix", "final_line_equals", "final_line_token")


def _expect(expect, bound, where, mode, rx):
    _fields(expect, (), _BYTE_FORMS + _LINE_FORMS + _REJECT_FORMS, where)
    positives = [k for k in expect if k not in _REJECT_FORMS]
    _require(positives, where, "at least one positive expectation form required")
    _require(mode in ("lines", "until") or not any(k in _LINE_FORMS for k in positives), where,
             "line expectations require a lines or until receive mode")
    for key in positives:
        value = expect[key]
        if key in ("equals_hex", "prefix_hex"):
            literal = _hex(value, where, True)
        elif key == "contains_text":
            _require(type(value) is str and bool(value), where, "nonempty expectation required")
            literal = value.encode("utf-8")
        else:
            literal = _text(value, where).encode("ascii")
            if key == "final_line_token":
                _require(value.split() == [value], where, "final_line_token must be a single token")
        _require(len(literal) <= bound, where, "expectation exceeds receive bound")
    if "reject_line_prefix" in expect:
        rejects = expect["reject_line_prefix"]
        _require(type(rejects) is list and 1 <= len(rejects) <= 16, where, "reject_line_prefix needs 1-16 entries")
        for item in rejects:
            _text(item, where)
        _require(len(set(rejects)) == len(rejects), where, "duplicate reject_line_prefix entry")
    if mode == "lines":
        _require(expect.get("reject_line_prefix"), where,
                 "lines receive mode requires reject_line_prefix naming the device's error lines")
    if "reject_prefix_hex" in expect:
        rejects = expect["reject_prefix_hex"]
        _require(type(rejects) is list and 1 <= len(rejects) <= 16, where, "reject_prefix_hex needs 1-16 entries")
        literals = [_hex(item, where, True) for item in rejects]
        _require(len(set(literals)) == len(literals), where, "duplicate reject_prefix_hex entry")
    if mode == "frame":
        # A frame's sync bytes say nothing about which reply arrived; the positive guard must pin a
        # byte beyond them, such as a response code, so that an error frame cannot pass as success.
        _require(not any(k in _LINE_FORMS for k in positives), where, "line expectations do not apply to frames")
        sync = bytes.fromhex(rx["sync_hex"])
        pinned = [bytes.fromhex(expect[k]) for k in ("equals_hex", "prefix_hex") if k in expect]
        _require(any(len(p) > len(sync) and p.startswith(sync) for p in pinned), where,
                 "frame receive requires equals_hex or prefix_hex that starts with the sync bytes and pins at least one more byte")
    if mode == "frames":
        # The sync bytes say which frame arrived, and `expect` says what each means: one frame is the acceptance and
        # every other is a rejection the step names, so no declared rejection is one the receive cannot read.
        specs = checks.frames_spec(rx)
        accepted = _accepted_frames(specs, expect)
        _require(len(accepted) == 1, where, "frames receive requires equals_hex or prefix_hex that starts with the "
                                            "sync bytes of exactly one frame")
        sync = specs[accepted[0]]["sync"]
        pinned = [bytes.fromhex(expect[k]) for k in ("equals_hex", "prefix_hex") if k in expect]
        _require(len(specs) > 1 or any(len(p) > len(sync) and p.startswith(sync) for p in pinned), where,
                 "a frames receive of one frame requires equals_hex or prefix_hex that pins at least one byte beyond "
                 "its sync bytes")
        rejects = [bytes.fromhex(item) for item in expect.get("reject_prefix_hex", ())]
        for index, spec in enumerate(specs):
            _require(index == accepted[0] or any(reject.startswith(spec["sync"]) for reject in rejects), where,
                     f"frame {index} (sync {spec['sync'].hex()}) is neither the accepted frame nor named by a "
                     "reject_prefix_hex entry")
        for reject in rejects:
            _require(any(reject.startswith(spec["sync"]) for spec in specs), where,
                     f"reject_prefix_hex {reject.hex()} starts with no frame's sync bytes, so that rejection could "
                     "never be read")


def _accepted_frames(specs, expect):
    """The indexes of the frames of a `frames` receive whose sync bytes start the positive `equals_hex` or
    `prefix_hex` of `expect`. A model that validates has exactly one, its accepted frame."""
    pinned = [bytes.fromhex(expect[key]) for key in ("equals_hex", "prefix_hex") if key in expect]
    return [index for index, spec in enumerate(specs) if any(pin.startswith(spec["sync"]) for pin in pinned)]


def _frame_read(data, rx):
    """`(index, spec)` of the frame that the reply `data` of a `frame` or `frames` receive is. The index is None for
    a `frame` receive. Raises `checks.FrameError` for a reply that is no declared frame."""
    if rx["mode"] == "frame":
        return None, checks.frame_spec(rx)
    index, spec = checks.select_frame(data, checks.frames_spec(rx))
    if spec is None:
        raise checks.FrameError("framing", "reply is shorter than the sync bytes of every declared frame")
    return index, spec


# Standard requests that change the device's address, configuration or alternate setting: the host owns them.
_HOST_OWNED_REQUESTS = frozenset({5, 9, 11})


def _setup(setup, parameters, tx_bound, rx_bound, where, effect="read"):
    _require(tx_bound <= 65535 and rx_bound <= 65535, where, "USB control length exceeds uint16 wLength")
    _fields(setup, ("request_type", "request", "value", "index"), (), where)
    bounds = {}
    for key, value in setup.items():
        maximum = 255 if key in ("request_type", "request") else 65535
        if type(value) is dict:
            _fields(value, ("arg",), (), where)
            _require(type(value["arg"]) is str and value["arg"] in parameters, where, "unknown setup parameter")
            p = parameters[value["arg"]]
            _require(p["type"] == "integer", where, "setup parameter must be integer")
            _require(0 <= p["minimum"] <= p["maximum"] <= maximum, where, "setup parameter exceeds field bounds")
            bounds[key] = (p["minimum"], p["maximum"])
        else:
            _integer(value, 0, maximum, where)
            bounds[key] = (value, value)
    low, high = bounds["request_type"]
    _require((low >= 128 and tx_bound == 0) or (high < 128 and rx_bound == 0), where, "control direction conflicts with tx/rx bounds")
    # A host-to-device request changes device state, and a read runs with no grant (the identity always does).
    _require(effect != "read" or low >= 128, where, "a control request that can be host-to-device needs a write or actuate effect")
    standard = any((kind & 0x60) == 0 for kind in range(low, high + 1))
    requests = range(bounds["request"][0], bounds["request"][1] + 1)
    _require(not (standard and _HOST_OWNED_REQUESTS.intersection(requests)), where,
             "SET_ADDRESS, SET_CONFIGURATION and SET_INTERFACE belong to the host and cannot be modelled")


# The decoders that read a value out of text: after a key (`kv_`) or on a line (`line_`), as a number or as text.
_TEXT_FIELD_DECODERS = ("kv_number", "kv_text", "line_text", "line_number")
# What names one field of a delimited list in the value such a decoder found.
_LIST_FIELD = ("delimiter", "index", "quote")
# What `LINE_REPLIES` added to those decoders, in the order a refusal names them.
_DECODER_ADDITIONS = ("skip_blank",) + _LIST_FIELD + ("line",)


def _decoder(decoder, captures, where, tag=SCHEMA):
    meant = _MEANINGS + ("value",)
    _fields(decoder, ("from", "kind"),
            ("unit", "strip", "prefix", "offset", "size", "byteorder", "signed", "scale", "offset_value", "key",
             "line_prefix", "mask", "shift", "max_length", "encoding", "length_offset", "length_size",
             "includes_terminator") + _DECODER_ADDITIONS + meant, where)
    _require(type(decoder["from"]) is str and decoder["from"] in captures, where, "unknown source capture")
    kind = decoder["kind"]
    options = {"hex": (), "utf8": ("strip",), "ascii_number": ("prefix",),
               "integer": ("offset", "size", "byteorder", "signed", "scale", "offset_value", "mask", "shift"),
               "float32": ("offset", "byteorder", "scale", "offset_value"),
               "kv_number": ("scale", "offset_value", "skip_blank") + _LIST_FIELD,
               "kv_text": ("skip_blank",) + _LIST_FIELD,
               "line_text": ("strip", "line_prefix", "line") + _LIST_FIELD,
               "line_number": ("scale", "offset_value", "line_prefix", "line") + _LIST_FIELD,
               "cstring": ("max_length", "encoding"), "lpstring": ("encoding",)}
    _require(type(kind) is str and kind in options, where, "unknown decoder")
    if kind == "line_number":
        _newer(tag, where, "decoder line_number", LINE_REPLIES)
    for addition in _DECODER_ADDITIONS:
        if addition in decoder and addition in options[kind]:
            _newer(tag, where, addition, LINE_REPLIES)
    required = {"integer": ("offset", "size", "byteorder", "signed"), "float32": ("offset", "byteorder"),
                "kv_number": ("key",), "kv_text": ("key",), "cstring": ("offset",),
                "lpstring": ("length_offset", "length_size", "byteorder", "offset", "includes_terminator")}.get(kind, ())
    _fields(decoder, ("from", "kind") + required, ("unit",) + options[kind] + meant, where)
    _meaning(decoder, where)
    if "value" in decoder:
        _checked(where + ".value", meanings.check_value_rule, decoder["value"], kind)
    if "key" in decoder:
        _text(decoder["key"], where)
        _require(decoder["key"].split() == [decoder["key"]], where, "key must not contain whitespace")
    if "skip_blank" in decoder:
        _require(type(decoder["skip_blank"]) is bool, where, "skip_blank must be boolean")
    if kind in ("line_text", "line_number"):
        _require(("line_prefix" in decoder) != ("line" in decoder), where,
                 "a line decoder requires exactly one of line_prefix or line")
    if "line" in decoder:
        _integer(decoder["line"], 0, 4095, where)
    if "delimiter" in decoder or "index" in decoder:
        _require("delimiter" in decoder and "index" in decoder, where, "delimiter and index name a field together")
        delimiter = _text(decoder["delimiter"], where, "delimiter must be 1-8 characters of printable ASCII text")
        _require(len(delimiter) <= 8, where, "delimiter must be 1-8 characters of printable ASCII text")
        _integer(decoder["index"], 0, 4095, where)
    if "quote" in decoder:
        quote = decoder["quote"]
        _require("delimiter" in decoder and type(quote) is str and len(quote) == 1 and 32 < ord(quote) < 127
                 and quote not in decoder["delimiter"], where,
                 "quote is one printable ASCII character, no blank and no part of the delimiter, beside delimiter and index")
    if "line_prefix" in decoder:
        _text(decoder["line_prefix"], where)
    if "unit" in decoder:
        _require(type(decoder["unit"]) is str, where, "unit must be string")
    if "strip" in decoder:
        _require(type(decoder["strip"]) is bool, where, "strip must be boolean")
    if "prefix" in decoder:
        _require(type(decoder["prefix"]) is str and decoder["prefix"].isascii(), where, "prefix must be literal ASCII text")
    if kind in ("integer", "float32"):
        _integer(decoder["offset"], 0, 65536, where)
        size = decoder["size"] if kind == "integer" else 4
        _require(type(size) is int and size in (1, 2, 4, 8), where, "invalid decoder size")
        _require(decoder["byteorder"] in ("little", "big"), where, "invalid byteorder")
        _require(decoder["offset"] + size <= captures[decoder["from"]], where, "decoder exceeds source bounds")
        if kind == "integer":
            _require(type(decoder["signed"]) is bool, where, "signed must be boolean")
            if "mask" in decoder:
                _integer(decoder["mask"], 1, (1 << 64) - 1, where)
            if "shift" in decoder:
                _integer(decoder["shift"], 0, 8 * size - 1, where)
    # Every decoder that scales its number, those that read it from text included.
    for key in ("scale", "offset_value"):
        if key in decoder:
            _require(_finite(decoder[key]), where, "numeric transform must be finite")
    bound = captures[decoder["from"]]
    if kind == "cstring":
        _integer(decoder["offset"], 0, 65535, where)
        _require(decoder["offset"] < bound, where, "decoder exceeds source bounds")
        if "max_length" in decoder:
            _integer(decoder["max_length"], 0, 65535, where)
    if kind == "lpstring":
        _integer(decoder["length_offset"], 0, 65535, where)
        _require(type(decoder["length_size"]) is int and decoder["length_size"] in (1, 2), where, "length_size must be 1 or 2")
        _require(decoder["byteorder"] in ("little", "big"), where, "invalid byteorder")
        _require(decoder["length_offset"] + decoder["length_size"] <= bound, where, "decoder exceeds source bounds")
        _integer(decoder["offset"], 0, 65536, where)
        _require(decoder["offset"] <= bound, where, "decoder exceeds source bounds")
        _require(type(decoder["includes_terminator"]) is bool, where, "includes_terminator must be boolean")
    if "encoding" in decoder:
        _require(decoder["encoding"] in ("ascii", "utf-8"), where, "encoding must be ascii or utf-8")


def _preconditions(operations, name, where):
    """Check the preconditions of operation `name` against the validated `operations` of its model."""
    conditions = operations[name]["preconditions"]
    _require(type(conditions) is list and len(conditions) <= 16, where,
             "preconditions must be a list of at most 16 entries")
    seen = set()
    for index, condition in enumerate(conditions):
        loc = where + "." + str(index)
        _fields(condition, ("id", "description", "observation", "operator", "expected"), (), loc)
        _require(type(condition["id"]) is str and bool(condition["id"]) and condition["id"] not in seen, loc,
                 "precondition id must be nonempty text, unique in the operation")
        seen.add(condition["id"])
        _require(type(condition["description"]) is str and bool(condition["description"].strip()), loc,
                 "precondition description must be text that is not blank")
        _require(condition["operator"] == "eq", loc, "unsupported precondition operator")
        source = condition["observation"]
        _fields(source, ("operation", "parameters", "output"), (), loc + ".observation")
        observed = operations.get(source["operation"]) if type(source["operation"]) is str else None
        _require(observed is not None and observed["effect"] == "read" and not observed.get("preconditions")
                 and type(source["output"]) is str and source["output"] in observed["outputs"], loc + ".observation",
                 "preconditions require a declared unguarded read observation")
        try:
            _arguments(observed["parameters"], source["parameters"])
        except ModelError as exc:
            raise ModelError(loc + ".observation",
                             "observation parameters are not arguments its operation accepts: " + str(exc)) from None
        decoder = observed["outputs"][source["output"]]
        _checked(loc + ".expected", meanings.check_value, condition["expected"],
                 decoder.get("value", meanings.default_value(decoder["kind"])), "expected")


def _validate(model):
    _json_model(model)
    # The tag is looked at first, so a model of another format is refused by its name whatever else it holds.
    _require(type(model) is not dict or "schema" not in model or format_refusal(model) is None,
             "schema", format_refusal(model))
    _fields(model, ("schema", "device", "channel", "identity", "operations", "provenance"), (), "model")
    _fields(model["device"], ("name",), (), "device")
    _require(model["device"]["name"] is None or type(model["device"]["name"]) is str, "device.name", "must be string or null")
    from .transports import validate_channel
    try:
        validate_channel(model["channel"])
    except (ValueError, OSError, TypeError) as exc:
        raise ModelError("channel", str(exc)) from exc
    _fields(model["identity"], ("operation",), (), "identity")
    operations = model["operations"]
    _require(type(operations) is dict and 1 <= len(operations) <= 64, "operations", "requires 1–64 operations")
    for name, operation in operations.items():
        loc = "operations." + name
        _require(_name(name), loc, "invalid operation name")
        _fields(operation, ("effect", "parameters", "steps", "outputs"), _MEANINGS + ("preconditions",), loc)
        _require(operation["effect"] in ("read", "write", "actuate"), loc, "unknown effect")
        _meaning(operation, loc)
        parameters = operation["parameters"]
        _require(type(parameters) is dict and len(parameters) <= 32, loc, "at most 32 parameters")
        for pname, spec in parameters.items():
            _require(_name(pname), loc, "invalid parameter name")
            _parameter(spec, loc + ".parameters." + pname)
        steps, captures, duration = operation["steps"], {}, 0
        _require(type(steps) is list and 1 <= len(steps) <= 128, loc, "requires 1–128 steps")
        for i, step in enumerate(steps):
            sloc = loc + f".steps.{i}"
            _fields(step, ("op",), ("ms", "tx", "rx", "timeout_ms", "capture", "expect", "setup", "match", "echo"),
                    sloc)
            if step["op"] == "delay":
                _fields(step, ("op", "ms"), (), sloc)
                _integer(step["ms"], 0, 1000, sloc)
                duration += step["ms"]
                continue
            _require(step["op"] in ("exchange", "usb_control"), sloc, "unknown step")
            control = step["op"] == "usb_control"
            _fields(step, ("op", "tx", "rx", "timeout_ms") + (("setup",) if control else ()),
                    ("capture", "expect", "match", "echo"), sloc)
            _require(not control or model["channel"]["type"] == "usb", sloc, "control requires USB channel")
            _integer(step["timeout_ms"], 1, 60000, sloc)
            duration += step["timeout_ms"]
            if "echo" in step:
                _newer(model["schema"], sloc, "echo")
            tx_bound = _tx_bound(step["tx"], parameters, sloc + ".tx")
            rx_bound = _rx(step["rx"], model["channel"]["type"], control, sloc + ".rx", model["schema"])
            if "echo" in step:
                _require(not control and model["channel"]["type"] in ("uart", "tcp"), sloc,
                         "echo applies to an exchange on a UART or TCP channel")
                _echo_bound(step, parameters, sloc + ".echo", rx_bound)
            if "match" in step:
                usb_frame = model["channel"]["type"] == "usb" and step["rx"]["mode"] == "frame"
                _require(not control and (usb_frame or step["rx"]["mode"] == "frames"), sloc,
                         "request/reply matching requires a USB frame exchange or a frames exchange")
                rules = step["match"]
                _require(type(rules) is list and 1 <= len(rules) <= 8, sloc + ".match",
                         "match requires 1–8 byte ranges")
                # The ranges of a `frames` exchange lie in its accepted frame, which `expect` names: checked below.
                fixed_header = checks.frame_spec(step["rx"])["header"] if usb_frame else 65535 + 64
                for rule_index, rule in enumerate(rules):
                    rloc = sloc + f".match.{rule_index}"
                    _fields(rule, ("tx_offset", "rx_offset", "size"), (), rloc)
                    _integer(rule["tx_offset"], 0, 65535, rloc)
                    _integer(rule["rx_offset"], 0, 65535, rloc)
                    _integer(rule["size"], 1, 64, rloc)
                    _require(rule["tx_offset"] + rule["size"] <= tx_bound
                             and rule["rx_offset"] + rule["size"] <= fixed_header, rloc,
                             "match range exceeds the request or fixed response header")
            if model["channel"]["type"] == "usb" and not control:
                # Refused here rather than by the transport, which could only refuse once opened.
                _require(tx_bound == 0 or "out_endpoint" in model["channel"], sloc, "a USB exchange that transmits requires channel out_endpoint")
                _require(rx_bound == 0 or "in_endpoint" in model["channel"], sloc, "a USB exchange that receives requires channel in_endpoint")
            if control:
                _setup(step["setup"], parameters, tx_bound, rx_bound, sloc + ".setup", operation["effect"])
            _require(step["rx"]["mode"] != "lines" or "expect" in step, sloc,
                     "lines receive mode requires an expectation with reject_line_prefix")
            _require(step["rx"]["mode"] != "frame" or "expect" in step, sloc,
                     "frame receive mode requires an expectation pinning the reply beyond its sync bytes")
            _require(step["rx"]["mode"] != "frames" or "expect" in step, sloc,
                     "frames receive mode requires an expectation that says which frame is accepted")
            if "expect" in step:
                _expect(step["expect"], rx_bound, sloc + ".expect", step["rx"]["mode"], step["rx"])
            if "match" in step and step["rx"]["mode"] == "frames":
                specs = checks.frames_spec(step["rx"])
                spec = specs[_accepted_frames(specs, step["expect"])[0]]
                # Bytes every accepted frame holds: all before the check of a fixed length, else the header.
                fixed = spec["add"] - spec["check_size"] - len(spec["end"]) if spec["size"] == 0 else spec["header"]
                for rule_index, rule in enumerate(step["match"]):
                    _require(rule["rx_offset"] + rule["size"] <= fixed, sloc + f".match.{rule_index}",
                             "match range exceeds the accepted frame's bytes before its check")
            if "capture" in step:
                capture = step["capture"]
                _require(_name(capture) and capture not in captures, sloc, "invalid or overwritten capture")
                captures[capture] = rx_bound
        _require(duration <= 120000, loc, "operation duration exceeds 120000 ms")
        outputs = operation["outputs"]
        _require(type(outputs) is dict, loc, "outputs must be object")
        for oname, decoder in outputs.items():
            _require(_name(oname), loc, "invalid output name")
            _decoder(decoder, captures, loc + ".outputs." + oname, model["schema"])
    # A precondition observes another operation, so it is checked once every operation is.
    for name, operation in operations.items():
        if "preconditions" in operation:
            _preconditions(operations, name, "operations." + name + ".preconditions")
    identity = model["identity"]["operation"]
    _require(type(identity) is str and identity in operations, "identity", "identity references unknown operation")
    identity_op = operations[identity]
    _require(identity_op["effect"] == "read" and not identity_op["parameters"], "identity", "identity must be read-only and parameterless")
    _require(any("expect" in step for step in identity_op["steps"]), "identity", "identity requires nonempty response expectation")
    provenance = model["provenance"]
    _require(type(provenance) is list, "provenance", "must be a list")
    covered = set()
    for entry in provenance:
        _fields(entry, ("item", "source"), (), "provenance")
        _require(type(entry["item"]) is str and type(entry["source"]) is str and bool(entry["source"].strip()), "provenance", "item and nonempty source required")
        covered.add(entry["item"])
    _require(all("operations." + name in covered for name in operations), "provenance", "every operation needs provenance")


def validate_model(model):
    """Return a serializable validation report; never opens a transport. `checks_run` names the format the model
    was read as: the tag it names when that is one this runtime reads, else `SCHEMA`."""
    read = model["schema"] if format_refusal(model) is None else SCHEMA
    try:
        _validate(model)
    except (ModelError, ValueError, TypeError, KeyError, OverflowError, RecursionError, UnicodeError) as exc:
        return {"ok": False, "defects": [{"where": getattr(exc, "where", "model"), "what": str(exc)}],
                "checks_run": [read]}
    return {"ok": True, "defects": [], "checks_run": [read]}


def _arguments(specs, parameters):
    _require(type(parameters) is dict and parameters.keys() == specs.keys(), "parameters", "arguments must match parameter names exactly", Fault.OPERATOR)
    for name, spec in specs.items():
        value = parameters[name]
        if spec["type"] == "string":
            valid = type(value) is str and value in spec["enum"]
        elif spec["type"] == "bytes":
            valid = (type(value) is str and len(value) % 2 == 0 and set(value) <= _HEX_DIGITS
                     and spec["min_length"] <= len(value) // 2 <= spec["max_length"])
        else:
            valid = _finite(value) and (spec["type"] != "integer" or type(value) is int) and spec["minimum"] <= value <= spec["maximum"]
        _require(valid, "parameters." + name, "argument violates parameter type or bounds", Fault.OPERATOR)


def _encode(parts, parameters):
    encoded = b"".join(_encoded_parts(parts, parameters))
    _require(len(encoded) <= 65536, "tx", "encoded tx exceeds limit")
    return encoded


def _echo(step, chunks):
    """The bytes a device sends back before its reply to a step that declares `echo`, from the encoded parts `chunks`
    of the step's request; None for a step that declares none."""
    if "echo" not in step:
        return None
    first, end = step["echo"]["over_parts"]
    return b"".join(chunks[first:end]) + bytes.fromhex(step["echo"].get("then_hex", ""))


def _encoded_parts(parts, parameters):
    """The bytes of each part of a tx list, in order."""
    chunks = []
    for part in parts:
        if "check" in part:
            first, end = part["over_parts"]
            chunks.append(checks.encode(part["check"], b"".join(chunks[first:end]), part["byteorder"]))
        elif "hex" in part:
            chunks.append(bytes.fromhex(part["hex"]))
        elif "text" in part:
            chunks.append(part["text"].encode("utf-8"))
        else:
            value, fmt = parameters[part["arg"]], part["format"]
            if fmt == "raw":
                chunks.append(bytes.fromhex(value))
            elif fmt in _LENGTH_FORMATS:
                chunks.append(struct.pack(_LENGTH_FORMATS[fmt][0], len(value) // 2))
            else:
                chunks.append(str(value).encode("ascii") if fmt == "ascii" else struct.pack(_FORMATS[fmt][0], value))
    return chunks


def _lines(data):
    """Decode a captured line reply into lines without terminators. Tolerant decoding: bytes that
    are not UTF-8 become U+FFFD and simply fail to match any expectation."""
    text = data.decode("utf-8", "replace")
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return [part[:-1] if part.endswith("\r") else part for part in parts]


def _token(line):
    words = line.split(None, 1)
    return words[0] if words else ""


def _keep_received(entry, exc, echo=None):
    """Record in `entry` the bytes an exchange had received when it timed out or its echo differed. The entry stays
    `attempted`: the reply is incomplete. When the whole `echo` of the step arrived before a timeout, the entry
    counts it in `echo_bytes`: an echo alone is no answer (`behaviour.answer_of`)."""
    received = getattr(exc, "received", b"")
    code = getattr(exc, "code", None)
    if code in ("timeout", "echo_mismatch") and type(received) is bytes and received:
        entry["rx_hex"] = received.hex()
        if code == "timeout" and echo is not None and received.startswith(echo):
            entry["echo_bytes"] = len(echo)


def _prompt(rx):
    """The bytes of the prompt that ends the replies of a `lines` receive, None for one that ends at a line."""
    end = rx.get("end") if rx.get("mode") == "lines" else None
    return end["prompt"].encode("ascii") if end and "prompt" in end else None


def _visible(data, rx):
    """The reply as expectations and decoders read it: `data` itself, without the prompt that ended it and, for a
    step that skips blank lines, without them. The transcript keeps every byte read."""
    prompt = _prompt(rx)
    if prompt and data.endswith(prompt):
        data = data[:-len(prompt)]
    if not rx.get("skip_blank_lines"):
        return data
    *whole, tail = data.split(b"\n")
    return b"".join(line + b"\n" for line in whole if line not in (b"", b"\r")) + tail


def _end_bytes(rx):
    """The bytes that end every reply of a receive rule, as the rule names them: the delimiter, the prompt or the
    completion line. None for a rule that names none."""
    if rx["mode"] == "until":
        return bytes.fromhex(rx["delimiter_hex"])
    if rx["mode"] != "lines":
        return None
    [(key, value)] = rx["end"].items()
    newline = "" if key == "prompt" else "\r\n" if rx.get("newline") == "crlf" else "\n"
    return (value + newline).encode("ascii")


def _only_end(data, rx):
    """Whether a whole reply to the receive rule `rx` holds nothing but its end, and blank lines before that."""
    end = _end_bytes(rx)
    if end is None:
        return False
    data, end = data.replace(b"\r\n", b"\n"), end.replace(b"\r\n", b"\n")
    return data.endswith(end) and not data[:-len(end)].strip(b"\r\n")


def _accepts(operation, step, data):
    """Whether a reply that `step` read, as `_visible` gives it, meets the step's `expect` and holds the value of every
    output that reads it."""
    try:
        for decoder in operation["outputs"].values():
            if decoder["from"] == step.get("capture"):
                value = _decode(decoder, {decoder["from"]: data})
                if "value" in decoder:
                    meanings.check_value(value, decoder["value"])
    except Exception:
        return False
    return _matches(data, step.get("expect", {}))


def _mark_end_alone(model, result):
    """Set `end_alone` in the last exchange of an operation that failed, when it read a whole reply that holds nothing
    but its end and the model does not accept that reply. Then the device gave no answer (`behaviour.answer_of`). An
    operation that succeeded is never marked, so a record made before the mark still replays."""
    entry = next((entry for entry in reversed(result["transcript"]) if entry["op"] != "delay"), {})
    if entry.get("status") != "completed":
        return
    operation = model["operations"][entry["operation"]]
    step = operation["steps"][entry["step"]]
    data = bytes.fromhex(entry["rx_hex"])[entry.get("echo_bytes", 0):]
    if _only_end(data, step["rx"]) and not _accepts(operation, step, _visible(data, step["rx"])):
        entry["end_alone"] = True


def _rejects(step):
    """The line prefixes a `lines` step declares as the device's rejections. A reply holding such a line may end
    without its completion line: the transport ends the read there (`transports._Stream._line_end`)."""
    return tuple(step.get("expect", {}).get("reject_line_prefix", ())) if step["rx"].get("mode") == "lines" else ()


def _end_matches(line, end):
    key, value = next(iter(end.items()))
    if key == "line_equals":
        return line == value
    if key == "line_token":
        return _token(line) == value
    return line.startswith(value)


def _response(data, rx, rejects=()):
    _require(type(data) is bytes, "rx", "transport response must be bytes")
    if rx["mode"] in ("frame", "frames"):
        try:
            checks.verify_frame(data, _frame_read(data, rx)[1])
        except checks.FrameError as exc:
            raise ModelError("rx", str(exc)) from exc
        return
    if rx["mode"] == "lines":
        prompt = _prompt(rx)
        prompted = bool(prompt) and data.endswith(prompt)
        whole = data[:-len(prompt)] if prompted else data
        if prompted:
            _require((not whole or whole.endswith(b"\n")) and len(data) <= rx["max_bytes"], "rx",
                     "line reply must end at its prompt, at a line start, within bound")
        else:
            _require(data.endswith(b"\n") and len(data) <= rx["max_bytes"], "rx",
                     "line reply must end at a newline within bound")
        newline = rx.get("newline", "auto")
        raw = whole.split(b"\n")[:-1]
        if newline == "crlf":
            _require(all(part.endswith(b"\r") for part in raw), "rx", "reply lines must end with CRLF")
        if newline == "lf":
            _require(not any(part.endswith(b"\r") for part in raw), "rx", "reply lines must end with LF only")
        lines = _lines(_visible(data, rx))
        _require((1 if prompt is None else 0) <= len(lines) <= rx.get("max_lines", 4096), "rx",
                 "line count exceeds max_lines")
        rejections = [any(line.startswith(prefix) for prefix in rejects) for line in lines]
        if prompt is not None:
            # The language of a prompt reply: lines, none starting with the prompt, then the prompt. A reply that
            # holds a rejection may end without it, when the deadline passed first.
            _require(not any(part.startswith(prompt) for part in raw) and (prompted or any(rejections)), "rx",
                     "reply must end at its first prompt")
            return
        matches = [_end_matches(line, rx["end"]) for line in lines]
        if rx.get("end_on_reject"):
            ends = [match or rejected for match, rejected in zip(matches, rejections)]
            _require(not any(ends[:-1]) and ends[-1], "rx",
                     "reply must end at its first completion or rejection line")
            return
        _require(not any(matches[:-1]) and (matches[-1] or any(rejections)), "rx",
                 "reply must end at the first completion line")
        return
    if rx["mode"] == "exact":
        _require(len(data) == rx["length"], "rx", "exact response length mismatch")
    else:
        _require(len(data) <= rx["max_bytes"], "rx", "response exceeds bound")
        if rx["mode"] == "until":
            from .transports import until_end
            _require(until_end(data, bytes.fromhex(rx["delimiter_hex"]), rx.get("skip_blank_lines", False))
                     == len(data), "rx", "response must end at first delimiter")


def _matches(data, expect):
    """Every positive form must hold and no rejected line prefix may appear."""
    lines = None
    for key, value in expect.items():
        if key in _REJECT_FORMS:
            continue
        if key == "equals_hex":
            ok = data == bytes.fromhex(value)
        elif key == "prefix_hex":
            ok = data.startswith(bytes.fromhex(value))
        elif key == "contains_text":
            ok = value.encode("utf-8") in data
        else:
            lines = _lines(data) if lines is None else lines
            if key == "contains_line":
                ok = value in lines
            elif key == "line_prefix_present":
                ok = any(line.startswith(value) for line in lines)
            elif key == "first_line_prefix":
                ok = bool(lines) and lines[0].startswith(value)
            elif key == "final_line_equals":
                ok = bool(lines) and lines[-1] == value
            else:
                ok = bool(lines) and _token(lines[-1]) == value
        if not ok:
            return False
    for prefix in expect.get("reject_line_prefix", ()):
        lines = _lines(data) if lines is None else lines
        if any(line.startswith(prefix) for line in lines):
            return False
    for prefix in expect.get("reject_prefix_hex", ()):
        if data.startswith(bytes.fromhex(prefix)):
            return False
    return True


def _number_prefix(text):
    run = ""
    for c in text:
        if c in "+-0123456789.eE":
            run += c
        else:
            break
    _require(bool(run) and any(ch.isdigit() for ch in run), "output", "invalid ASCII number")
    try:
        return float(run)
    except ValueError:
        raise ModelError("output", "invalid ASCII number")


def _string(raw, decoder):
    encoding = decoder.get("encoding", "ascii")
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError:
        raise ModelError("output", f"string is not valid {encoding}") from None


def _keyed(text, key, skip_blank):
    """The value of `key` in `text`: what follows the key in the first whitespace token that starts with it. With
    `skip_blank`, when that token is the key alone, the value is the next token of the same line: it may follow its
    key after spaces or tabs, never on another line."""
    position = 0
    for token in text.split():
        position = text.index(token, position) + len(token)
        if not token.startswith(key):
            continue
        rest = token[len(key):]
        if skip_blank and not rest:
            after = text[position:].lstrip(" \t")
            if after and not after[0].isspace():
                rest = after.split(None, 1)[0]
        return rest
    raise ModelError("output", "key not present in reply")


def _line(data, decoder):
    """The text a line decoder reads: what follows `line_prefix` on the first line that starts with it, or the whole
    line at index `line`, counted from 0."""
    lines = _lines(data)
    if "line" in decoder:
        _require(decoder["line"] < len(lines), "output", f"reply has no line {decoder['line']}")
        return lines[decoder["line"]]
    prefix = decoder["line_prefix"]
    found = [line for line in lines if line.startswith(prefix)]
    _require(bool(found), "output", "no line with the requested prefix")
    return found[0][len(prefix):]


def _list_field(value, decoder):
    """`(field, quoted)`: the field of the list `value` at the decoder's `index`, counted from 0. Fields are parted
    by `delimiter`, except inside a pair of `quote` characters. A field held whole by one pair comes without it and
    is `quoted`; any other comes as written, blanks around it included."""
    delimiter, index, quote = decoder["delimiter"], decoder["index"], decoder.get("quote")
    fields, start, position, inside = [], 0, 0, False
    while position < len(value):
        if value[position] == quote:
            inside = not inside
            position += 1
        elif not inside and value.startswith(delimiter, position):
            fields.append(value[start:position])
            position += len(delimiter)
            start = position
        else:
            position += 1
    _require(not inside, "output", "a quoted field has no closing quote")
    fields.append(value[start:])
    _require(index < len(fields), "output", f"reply has no field {index}: its list holds {len(fields)}")
    field = fields[index]
    bare = field.strip(" \t")
    # One pair holds the field whole when the quote that opens it closes at its last character.
    if quote and len(bare) >= 2 and bare[0] == quote and bare.find(quote, 1) == len(bare) - 1:
        return bare[1:-1], True
    return field, False


def _decode(decoder, captures):
    data, kind = captures[decoder["from"]], decoder["kind"]
    if kind == "hex":
        return data.hex()
    if kind == "cstring":
        start = decoder["offset"]
        window = data[start:] if "max_length" not in decoder else data[start:start + decoder["max_length"] + 1]
        end = window.find(b"\x00")
        _require(end >= 0, "output", "no NUL terminator within the string bounds")
        return _string(window[:end], decoder)
    if kind == "lpstring":
        at, size, start = decoder["length_offset"], decoder["length_size"], decoder["offset"]
        field = data[at:at + size]
        _require(len(field) == size, "output", "response too short for decoder")
        count = int.from_bytes(field, decoder["byteorder"])
        raw = data[start:start + count]
        _require(start <= len(data) and len(raw) == count, "output", "response too short for counted string")
        if decoder["includes_terminator"] and count:
            _require(raw.endswith(b"\x00"), "output", "counted string does not end with its terminator")
            raw = raw[:-1]
        return _string(raw, decoder)
    if kind == "utf8":
        text = data.decode("utf-8")
        return text.strip() if decoder.get("strip", False) else text
    if kind in _TEXT_FIELD_DECODERS:
        if kind in ("kv_number", "kv_text"):
            value = _keyed(data.decode("utf-8", "replace"), decoder["key"], decoder.get("skip_blank", False))
        else:
            value = _line(data, decoder)
        quoted = False
        if "delimiter" in decoder:
            value, quoted = _list_field(value, decoder)
        if kind == "kv_text":
            _require(bool(value), "output", "key has no value")
            return value
        if kind == "line_text":
            return value.strip() if decoder.get("strip", True) and not quoted else value
        result = (_number_prefix(value.strip(" \t")) * decoder.get("scale", 1)
                  + decoder.get("offset_value", 0))
        _require(_finite(result), "output", "non-finite numeric output")
        return result
    if kind == "ascii_number":
        text = data.decode("ascii")
        prefix = decoder.get("prefix", "")
        _require(text.startswith(prefix), "output", "numeric prefix mismatch")
        number_text = text[len(prefix):].strip()
        _require(bool(number_text) and all(c in "+-0123456789.eE" for c in number_text), "output", "invalid ASCII number")
        try:
            result = float(number_text)
        except ValueError:
            raise ModelError('output', 'invalid ASCII number') from None
    else:
        start = decoder["offset"]
        size = decoder["size"] if kind == "integer" else 4
        raw = data[start:start + size]
        _require(len(raw) == size, "output", "response too short for decoder")
        result = (int.from_bytes(raw, decoder["byteorder"], signed=decoder["signed"]) if kind == "integer"
                  else struct.unpack("<f" if decoder["byteorder"] == "little" else ">f", raw)[0])
        if "shift" in decoder:
            result >>= decoder["shift"]
        if "mask" in decoder:
            result &= decoder["mask"]
        result = result * decoder.get("scale", 1) + decoder.get("offset_value", 0)
    _require(_finite(result), "output", "non-finite numeric output")
    return result


class Session:
    """One open transport for a sequence of operations; identity is verified before each operation.
    The transport opens lazily, after the first operation passes validation, and always closes: with the session, or
    when an operation fails. It stays open after a refusal that the model declares when opening it again would reset
    the device: the reply was read whole, and what the device holds now can still be read."""

    def __init__(self, model, *, binding=None, allow_effects=(), transport_factory=None, delay_fn=None):
        self.model, self.binding, self.allow_effects = model, binding, allow_effects
        self.transport_factory, self.delay_fn = transport_factory, delay_fn
        self.transport = None
        self.pending_drained = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _open(self, model):
        factory = self.transport_factory
        if factory is None:
            from .transports import open_transport
            factory = open_transport
        self.transport = factory(model["channel"], {} if self.binding is None else dict(self.binding))
        boot = model["channel"].get("boot")
        # Bytes discarded on open (adapter drain, boot wait) are reported once, on the first result.
        self.pending_drained += self._count(getattr(self.transport, "drained_bytes", 0))
        if boot and hasattr(self.transport, "wait_boot"):
            self.pending_drained += self._count(self.transport.wait_boot(boot["line_prefix"], boot["timeout_ms"]))

    @staticmethod
    def _count(value):
        return value if type(value) is int and value > 0 else 0

    def close(self):
        transport, self.transport = self.transport, None
        if transport is not None:
            transport.close()

    def execute(self, operation, parameters=None):
        result = {"schema": "interface-result/1", "operation": operation, "ok": False,
                  "outputs": {}, "units": {}, "identity_verified": False, "transcript": []}
        transport = None
        transport_open_attempted = False
        validated = False
        try:
            # Snapshot declarative inputs before validation to avoid model mutation
            # by a caller or injected transport during an active transaction.
            model = json.loads(_json_model(self.model))
            validation = validate_model(model)
            _require(validation["ok"], "model", "; ".join(d["where"] + ": " + d["what"] for d in validation["defects"]))
            _require(type(operation) is str and operation in model["operations"], "operation", "unknown operation", Fault.OPERATOR)
            allow_effects, binding, delay_fn = self.allow_effects, self.binding, self.delay_fn
            _require(type(allow_effects) in (tuple, list, set, frozenset) and all(v in GRANTS for v in allow_effects), "allow_effects", "invalid effect grants", Fault.OPERATOR)
            _require(not model["channel"].get("resets_on_open") or "reset" in allow_effects,
                     "effect", "channel resets the device on open; requires an explicit reset grant", Fault.OPERATOR, code="effect")
            selected = model["operations"][operation]
            _require(selected["effect"] == "read" or selected["effect"] in allow_effects, "effect", "operation requires explicit effect grant", Fault.OPERATOR)
            parameters = {} if parameters is None else parameters
            _arguments(selected["parameters"], parameters)
            parameters = dict(parameters)
            _require(binding is None or type(binding) is dict, "binding", "binding must be object", Fault.OPERATOR)
            _require(delay_fn is None or callable(delay_fn), "delay_fn", "delay_fn must be callable or None", Fault.OPERATOR)
            delay = time.sleep if delay_fn is None else delay_fn
            validated = True
            transport_open_attempted = self.transport is not None
            if self.transport is None:
                transport_open_attempted = True
                self._open(model)
            transport = self.transport
            # Bytes an adapter discarded on open (stale replies to an abandoned transaction) are reported,
            # never silently absorbed; absent means nothing was discarded or the adapter does not drain.
            drained, self.pending_drained = self.pending_drained, 0
            if drained:
                result["transport_notes"] = {"drained_bytes": drained}

            def run(name, arguments):
                op = model["operations"][name]
                captures = {}
                decoder_captures = {}
                for index, step in enumerate(op["steps"]):
                    entry = {"operation": name, "step": index, "op": step["op"], "tx_hex": "", "rx_hex": "", "status": "attempted"}
                    result["transcript"].append(entry)
                    if step["op"] == "delay":
                        entry["ms"] = step["ms"]
                        delay(step["ms"] / 1000)
                        entry["status"] = "completed"
                        continue
                    entry["dispatched"] = False
                    tx = _encode(step["tx"], arguments)
                    echo = _echo(step, _encoded_parts(step["tx"], arguments))
                    entry["tx_hex"] = tx.hex()
                    for rule in step.get("match", ()):
                        _require(len(tx) >= rule["tx_offset"] + rule["size"], "match",
                                 "encoded request is shorter than its match range")
                    rejects = _rejects(step)
                    if step["op"] == "usb_control":
                        setup = {key: arguments[value["arg"]] if type(value) is dict else value for key, value in step["setup"].items()}
                        entry["setup"] = setup
                        entry["dispatched"] = True
                        try:
                            data = transport.control(setup, tx, step["rx"], step["timeout_ms"])
                        except Exception as exc:
                            _keep_received(entry, exc)
                            raise
                    else:
                        entry["dispatched"] = True
                        # A transport is told of rejections and of an echo only by a step that declares them.
                        options = {**({"rejects": rejects} if rejects else {}),
                                   **({} if echo is None else {"echo": echo})}
                        try:
                            data = transport.exchange(tx, step["rx"], step["timeout_ms"], **options)
                        except Exception as exc:
                            _keep_received(entry, exc, echo)
                            raise
                    if type(data) is bytes:
                        entry["rx_hex"] = data.hex()
                    if echo is not None:
                        # The stream reader compared the echo as it arrived; a replayed record is compared here.
                        if type(data) is not bytes or not data.startswith(echo):
                            from .transports import TransportError
                            raise TransportError("echo_mismatch", "reply does not begin with the echo of the request")
                        entry["echo_bytes"] = len(echo)
                        data = data[len(echo):]
                    _response(data, step["rx"], rejects)
                    entry["status"] = "completed"
                    framed = step["rx"]["mode"] in ("frame", "frames")
                    frame, spec = _frame_read(data, step["rx"]) if framed else (None, None)
                    matched = step.get("match", ())
                    if frame is not None:
                        entry["frame"] = frame
                        # A request is compared with its acceptance. A declared rejection holds other fields: a
                        # rejection frame, or a reply with the accepted frame's sync and a `reject_prefix_hex` start.
                        expect = step["expect"]
                        if matched and ([frame] != _accepted_frames(checks.frames_spec(step["rx"]), expect)
                                        or any(data.startswith(bytes.fromhex(prefix))
                                               for prefix in expect.get("reject_prefix_hex", ()))):
                            matched = ()
                    # What the transcript holds is every byte read; expectations and decoders read the reply
                    # without the blank lines its step skips.
                    data = _visible(data, step["rx"])
                    for rule in matched:
                        start, stop = rule["tx_offset"], rule["tx_offset"] + rule["size"]
                        other = rule["rx_offset"]
                        _require(data[other:other + rule["size"]] == tx[start:stop],
                                 "match", "request/reply match failed")
                    if "expect" in step:
                        expect = step["expect"]
                        if (any(line.startswith(prefix) for line in _lines(data)
                                for prefix in expect.get("reject_line_prefix", ()))
                                or any(data.startswith(bytes.fromhex(prefix)) for prefix in expect.get("reject_prefix_hex", ()))):
                            entry["device_rejected"] = True
                        _require(_matches(data, step["expect"]), "expect", "response expectation mismatch")
                    if "capture" in step:
                        captures[step["capture"]] = data
                        if framed:
                            data = data[:checks.frame_data_end(data, spec)]
                        decoder_captures[step["capture"]] = data
                outputs = {name: _decode(decoder, captures if decoder["kind"] == "hex" else decoder_captures)
                           for name, decoder in op["outputs"].items()}
                # A reading outside what the model says the output may be is the model's fault, wherever it runs.
                for name, decoder in op["outputs"].items():
                    if "value" in decoder:
                        try:
                            meanings.check_value(outputs[name], decoder["value"], "outputs." + name)
                        except ValueError as exc:
                            violation = ModelError("outputs." + name, str(exc), code="output_schema_violation")
                            violation.invalid_outputs = outputs
                            raise violation from None
                return outputs

            identity = model["identity"]["operation"]
            identity_outputs = run(identity, {})
            result["identity_verified"] = True
            result["outputs"] = identity_outputs if operation == identity else run(operation, parameters)
            result["units"] = {name: decoder["unit"] for name, decoder in selected["outputs"].items() if "unit" in decoder}
            result["ok"] = True
        except Exception as exc:
            result["error"] = {"code": getattr(exc, "code", "validation_error" if transport is None else "execution_error"), "message": str(exc)}
            declared = getattr(exc, 'fault', None)
            if declared is not None:
                result['error']['fault'] = declared
            elif hasattr(exc, 'code'):
                result['error']['fault'] = classify_failure(result)
            else:
                result['error']['fault'] = Fault.MODEL.value if isinstance(exc, UnicodeError) else Fault.HOST.value
            if hasattr(exc, 'invalid_outputs'):
                result['invalid_outputs'] = exc.invalid_outputs
            if validated:
                _mark_end_alone(model, result)
            if validated and self.transport is not None and not (
                    model["channel"].get("resets_on_open") and result["identity_verified"]
                    and result["transcript"][-1]["status"] == "completed"
                    and result["transcript"][-1].get("device_rejected")):
                try:
                    self.close()
                except Exception:
                    pass
        if not result["ok"]:
            result["transport_open_attempted"] = transport_open_attempted
            result["outputs"] = {}
            result["units"] = {}
        return result


def execute(model, operation, parameters=None, *, binding=None, allow_effects=(), transport_factory=None, delay_fn=None):
    """Validate everything, verify identity, execute once, and always close.

    Failures are returned as ``ok: false`` and ``error: {code, message}``.
    Identity verification means the observed/replayed response matched the model;
    it is not a claim of fresh physical hardware verification.
    A trusted ``delay_fn(seconds)`` may replace sleep for replay; models cannot
    select it, and declared delays remain unchanged in the transcript.
    An adapter exposing a positive ``drained_bytes`` adds the optional key
    ``transport_notes: {drained_bytes}``. Failed results also report whether
    transport opening was attempted; even a failed open can have device effects.
    """
    session = Session(model, binding=binding, allow_effects=allow_effects,
                      transport_factory=transport_factory, delay_fn=delay_fn)
    result = session.execute(operation, parameters)
    try:
        session.close()
    except Exception as exc:
        if result["ok"]:
            result.update(ok=False, outputs={}, units={}, transport_open_attempted=True,
                          error={"code": "close_error", "message": str(exc), "fault": Fault.HOST.value})
    return result
