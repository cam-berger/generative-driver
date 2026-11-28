"""Behaviour table format and offline verification for interface models.

Tracks each operation's firmware answers (`accepts`, `rejects`, `silent`) row by row under
`interface-behaviour/1` (`.scratch/pilot-20261127/spec.md`, ticket 02). Pure and offline: needs no
device and reads no truth.
"""
import copy
import itertools
import math
import struct

from . import checks, meanings
from .engine import (
    _FORMATS,
    _LENGTH_FORMATS,
    ModelError,
    _arguments,
    _encode,
    execute,
    validate_model,
)
from .qualify import (
    STREAM_CHANNELS,
    ScriptedStream,
    _exchange_steps,
    _receive_bound,
    default_parameters,
)
from .transports import TransportError

SCHEMA = 'interface-behaviour/1'
ANSWERS = ('accepts', 'rejects', 'silent')
STATE_OPS = ('eq', 'ne')
INPUT_OPS = ('lt', 'le', 'gt', 'ge', 'eq', 'ne')
ROW_FIELDS = frozenset({'id', 'when', 'answer', 'effect', 'replies', 'evidence_refs', 'description'})
MAX_ROWS_PER_OP = 64
MAX_TESTS = 32
MAX_EFFECTS = 32
MAX_EVIDENCE_REFS = 128


def _is_nonblank_str(value, limit=8192):
    return type(value) is str and bool(value.strip()) and len(value) <= limit


def _is_row_id(value):
    return (type(value) is str and 1 <= len(value) <= 128 and value.isascii()
            and all(33 <= ord(c) < 127 for c in value))


def _is_finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _is_even_hex(value):
    return (type(value) is str and len(value) % 2 == 0
            and all(c in '0123456789abcdefABCDEF' for c in value))


def _is_silent_step(entry):
    return entry is None or (type(entry) is dict and entry == {'silent': True})


def _check_observation(model, obs, where, defects):
    """Validate an observation `{operation, parameters, output}` and return its output decoder or None."""
    if type(obs) is not dict or set(obs) != {'operation', 'parameters', 'output'}:
        defects.append({'where': where, 'what': 'observation must have exact keys operation, parameters, output'})
        return None
    op_name = obs['operation']
    op = model['operations'].get(op_name) if type(op_name) is str else None
    if op is None:
        defects.append({'where': where + '.operation', 'what': f'unknown observation operation: {op_name!r}'})
        return None
    if op['effect'] != 'read' or op.get('preconditions'):
        defects.append({'where': where + '.operation',
                        'what': f'observation operation must be a read without preconditions: {op_name}'})
        return None
    params = obs['parameters']
    if type(params) is not dict:
        defects.append({'where': where + '.parameters', 'what': 'observation parameters must be an object'})
        return None
    try:
        _arguments(op['parameters'], params)
    except ModelError as exc:
        defects.append({'where': where + '.parameters', 'what': f'invalid observation parameters: {exc}'})
        return None
    output = obs['output']
    if type(output) is not str or output not in op['outputs']:
        defects.append({'where': where + '.output',
                        'what': f'unknown observation output for {op_name}: {output!r}'})
        return None
    return op['outputs'][output]


def _check_step_reply(entry, step, usb, where, defects):
    """Validate one non-silent reply entry in `row['replies']['steps']`."""
    if usb:
        if type(entry) is not dict or set(entry) != {'hex'} or not _is_even_hex(entry['hex']):
            defects.append({'where': where, 'what': 'USB reply must be {"hex": "<even hex>"}'})
            return
        bound = _receive_bound(step['rx'])
        if bool(entry['hex']) != (bound > 0):
            defects.append({'where': where, 'what': 'USB reply hex must be nonempty iff receive bound > 0'})
            return
        if len(entry['hex']) // 2 > bound:
            defects.append({'where': where, 'what': f'USB reply exceeds receive bound {bound}'})
        return
    if type(entry) is dict and set(entry) == {'hex'}:
        if not entry['hex'] or not _is_even_hex(entry['hex']):
            defects.append({'where': where, 'what': 'hex reply must be nonempty even hexadecimal'})
        return
    if step['rx']['mode'] == 'frame':
        defects.append({'where': where, 'what': 'frame receive step requires a {"hex": ...} reply'})
        return
    lines = entry['lines'] if type(entry) is dict and set(entry) == {'lines'} else entry
    if type(lines) is not list or not 1 <= len(lines) <= 4096:
        defects.append({'where': where, 'what': 'reply must be {"lines": [...]}, a line list, or {"hex": ...}'})
        return
    for line in lines:
        if type(line) is not str or not line.isascii() or '\n' in line or '\r' in line:
            defects.append({'where': where, 'what': 'reply lines must be ASCII text without terminators'})
            return


def validate_behaviour(model, table):
    """Check `table` against `interface-behaviour/1` and `model`; return `(defects, valid_rows)`."""
    checked = validate_model(model)
    if not checked['ok']:
        return list(checked['defects']), []
    defects = []
    if type(table) is not dict or set(table) != {'schema', 'operations'}:
        return [{'where': 'behaviour', 'what': f'table must be an object with schema and operations only'}], []
    if table['schema'] != SCHEMA:
        return [{'where': 'behaviour.schema', 'what': f'expected {SCHEMA}, got: {table["schema"]!r}'}], []
    operations = table['operations']
    if type(operations) is not dict:
        return [{'where': 'behaviour.operations', 'what': 'operations must be an object'}], []

    model_ops = model['operations']
    usb = model['channel']['type'] == 'usb'
    for name in model_ops:
        if name not in operations:
            defects.append({'where': f'operations.{name}', 'what': f'operation missing from behaviour table: {name}'})
    for name in operations:
        if name not in model_ops:
            defects.append({'where': f'operations.{name}', 'what': f'unknown operation in behaviour table: {name}'})

    seen_ids = set()
    valid_rows = []
    identity = model['identity']['operation']
    identity_has_accepts = False

    for op_name in model_ops:
        if op_name not in operations:
            continue
        op = model_ops[op_name]
        entry = operations[op_name]
        op_where = f'operations.{op_name}'
        if type(entry) is not dict or set(entry) != {'rows'}:
            defects.append({'where': op_where, 'what': 'operation entry must hold only rows'})
            continue
        rows = entry['rows']
        if type(rows) is not list or not 1 <= len(rows) <= MAX_ROWS_PER_OP:
            defects.append({'where': op_where + '.rows',
                            'what': f'operation must declare 1..{MAX_ROWS_PER_OP} rows'})
            continue
        exchanges = _exchange_steps(op)
        for index, row in enumerate(rows):
            rwhere = f'{op_where}.rows.{index}'
            before = len(defects)
            if type(row) is not dict or set(row) != ROW_FIELDS:
                defects.append({'where': rwhere, 'what': 'row must hold id, when, answer, effect, replies, evidence_refs, description'})
                continue
            row_id = row['id']
            if not _is_row_id(row_id):
                defects.append({'where': rwhere + '.id', 'what': f'invalid row id: {row_id!r}'})
            elif row_id in seen_ids:
                defects.append({'where': rwhere + '.id', 'what': f'duplicate row id: {row_id}'})
            else:
                seen_ids.add(row_id)
                rwhere = f'{op_where}.behaviour.{row_id}'
            answer = row['answer']
            if answer not in ANSWERS:
                defects.append({'where': rwhere + '.answer', 'what': f'answer must be accepts, rejects or silent: {answer!r}'})
            if not _is_nonblank_str(row['description']):
                defects.append({'where': rwhere + '.description', 'what': 'description must be non-blank text'})
            refs = row['evidence_refs']
            if (type(refs) is not list or not 1 <= len(refs) <= MAX_EVIDENCE_REFS
                    or not all(_is_nonblank_str(r, 2048) for r in refs)):
                defects.append({'where': rwhere + '.evidence_refs',
                                'what': 'evidence_refs must be a nonempty list of non-blank strings'})
            # Validate `when`.
            when = row['when']
            if type(when) is not dict or set(when) - {'state', 'input', 'unobservable'}:
                defects.append({'where': rwhere + '.when', 'what': 'when allows only state, input, unobservable'})
            else:
                if 'state' in when:
                    tests = when['state']
                    if type(tests) is not list or len(tests) > MAX_TESTS:
                        defects.append({'where': rwhere + '.when.state', 'what': f'state must be a list of at most {MAX_TESTS} tests'})
                    else:
                        for t_idx, test in enumerate(tests):
                            twhere = f'{rwhere}.when.state.{t_idx}'
                            if type(test) is not dict or set(test) != {'observation', 'operator', 'expected'}:
                                defects.append({'where': twhere, 'what': 'state test needs observation, operator, expected'})
                                continue
                            if test['operator'] not in STATE_OPS:
                                defects.append({'where': twhere + '.operator', 'what': f'invalid state operator: {test["operator"]!r}'})
                            decoder = _check_observation(model, test['observation'], twhere + '.observation', defects)
                            if decoder is not None:
                                try:
                                    meanings.check_value(test['expected'],
                                                         decoder.get('value', meanings.default_value(decoder['kind'])),
                                                         'expected')
                                except ValueError as exc:
                                    defects.append({'where': twhere + '.expected', 'what': str(exc)})
                if 'input' in when:
                    tests = when['input']
                    if type(tests) is not list or len(tests) > MAX_TESTS:
                        defects.append({'where': rwhere + '.when.input', 'what': f'input must be a list of at most {MAX_TESTS} tests'})
                    else:
                        for t_idx, test in enumerate(tests):
                            twhere = f'{rwhere}.when.input.{t_idx}'
                            if type(test) is not dict or set(test) != {'parameter', 'operator', 'value'}:
                                defects.append({'where': twhere, 'what': 'input test needs parameter, operator, value'})
                                continue
                            pname = test['parameter']
                            if type(pname) is not str or pname not in op['parameters']:
                                defects.append({'where': twhere + '.parameter', 'what': f'unknown parameter: {pname!r}'})
                                continue
                            pspec = op['parameters'][pname]
                            op_code = test['operator']
                            if op_code not in INPUT_OPS:
                                defects.append({'where': twhere + '.operator', 'what': f'invalid input operator: {op_code!r}'})
                            elif pspec['type'] in ('integer', 'number'):
                                if not _is_finite_number(test['value']):
                                    defects.append({'where': twhere + '.value', 'what': 'numeric parameter test requires finite number'})
                            else:
                                if op_code not in ('eq', 'ne'):
                                    defects.append({'where': twhere + '.operator', 'what': f'operator requires numeric parameter: {op_code}'})
                                if type(test['value']) is not str:
                                    defects.append({'where': twhere + '.value', 'what': 'string/bytes parameter test requires string'})
                if 'unobservable' in when and not _is_nonblank_str(when['unobservable'], 2048):
                    defects.append({'where': rwhere + '.when.unobservable', 'what': 'unobservable must be non-blank text'})
            # Validate `effect`.
            effects = row['effect']
            if type(effects) is not list or len(effects) > MAX_EFFECTS:
                defects.append({'where': rwhere + '.effect', 'what': f'effect must be a list of at most {MAX_EFFECTS} items'})
            else:
                for e_idx, eff in enumerate(effects):
                    ewhere = f'{rwhere}.effect.{e_idx}'
                    if type(eff) is not dict or set(eff) != {'observation', 'becomes'}:
                        defects.append({'where': ewhere, 'what': 'effect entry needs observation and becomes'})
                        continue
                    decoder = _check_observation(model, eff['observation'], ewhere + '.observation', defects)
                    becomes = eff['becomes']
                    if type(becomes) is not dict or set(becomes) not in ({'value'}, {'parameter'}):
                        defects.append({'where': ewhere + '.becomes', 'what': 'becomes must be {"value": ...} or {"parameter": ...}'})
                    elif 'parameter' in becomes:
                        pname = becomes['parameter']
                        if type(pname) is not str or pname not in op['parameters']:
                            defects.append({'where': ewhere + '.becomes.parameter', 'what': f'unknown parameter: {pname!r}'})
                    elif decoder is not None:
                        try:
                            meanings.check_value(becomes['value'],
                                                 decoder.get('value', meanings.default_value(decoder['kind'])),
                                                 'value')
                        except ValueError as exc:
                            defects.append({'where': ewhere + '.becomes.value', 'what': str(exc)})
            # Validate `replies`.
            replies = row['replies']
            if type(replies) is not dict or 'steps' not in replies or set(replies) - {'steps', 'parameters'}:
                defects.append({'where': rwhere + '.replies', 'what': 'replies must hold steps and optional parameters'})
            else:
                if 'parameters' in replies:
                    if type(replies['parameters']) is not dict:
                        defects.append({'where': rwhere + '.replies.parameters', 'what': 'parameters must be an object'})
                    else:
                        try:
                            _arguments(op['parameters'], replies['parameters'])
                        except ModelError as exc:
                            defects.append({'where': rwhere + '.replies.parameters', 'what': str(exc)})
                steps = replies['steps']
                if type(steps) is not list:
                    defects.append({'where': rwhere + '.replies.steps', 'what': 'steps must be a list'})
                elif not exchanges:
                    defects.append({'where': rwhere + '.replies.steps', 'what': 'operation has no transfer steps'})
                elif answer == 'accepts':
                    if len(steps) != len(exchanges):
                        defects.append({'where': rwhere + '.replies.steps',
                                        'what': f'accepts row needs {len(exchanges)} step replies, got: {len(steps)}'})
                    else:
                        for s_idx, (step, rep) in enumerate(zip(exchanges, steps)):
                            _check_step_reply(rep, step, usb, f'{rwhere}.replies.steps.{s_idx}', defects)
                elif answer == 'rejects':
                    if not 1 <= len(steps) <= len(exchanges):
                        defects.append({'where': rwhere + '.replies.steps',
                                        'what': f'rejects row needs 1..{len(exchanges)} step replies, got: {len(steps)}'})
                    else:
                        for s_idx, (step, rep) in enumerate(zip(exchanges, steps)):
                            _check_step_reply(rep, step, usb, f'{rwhere}.replies.steps.{s_idx}', defects)
                elif answer == 'silent':
                    if len(steps) > len(exchanges):
                        defects.append({'where': rwhere + '.replies.steps',
                                        'what': f'silent row has too many step replies: {len(steps)}'})
                    elif len(steps) == len(exchanges) and not _is_silent_step(steps[-1]):
                        defects.append({'where': rwhere + '.replies.steps',
                                        'what': 'silent row must omit or mark silent the requested command reply'})
                    else:
                        for s_idx, rep in enumerate(steps):
                            if _is_silent_step(rep):
                                if s_idx != len(steps) - 1:
                                    defects.append({'where': f'{rwhere}.replies.steps.{s_idx}',
                                                    'what': 'silent step must be the last supplied step'})
                                break
                            _check_step_reply(rep, exchanges[s_idx], usb, f'{rwhere}.replies.steps.{s_idx}', defects)
            if len(defects) == before:
                valid_rows.append((op_name, row))
                if op_name == identity and answer == 'accepts':
                    identity_has_accepts = True

    if identity in operations and not identity_has_accepts:
        defects.append({'where': f'operations.{identity}', 'what': 'identity operation needs at least one valid accepts row'})
    return defects, valid_rows


def read_answer(operation, result):
    """Classify a runtime result for `operation` as `accepts`, `rejects`, `silent`, or None."""
    if type(result) is not dict:
        return None
    if result.get('ok') is True:
        return 'accepts'
    transcript = result.get('transcript')
    if not isinstance(transcript, list):
        return None
    entries = [e for e in transcript if isinstance(e, dict) and e.get('operation') == operation and e.get('op') != 'delay']
    if not entries:
        return None
    last = entries[-1]
    if last.get('status') == 'completed' and last.get('device_rejected') is True:
        return 'rejects'
    error = result.get('error') if isinstance(result.get('error'), dict) else {}
    if error.get('code') == 'timeout' and last.get('status') == 'attempted' and last.get('rx_hex') == '':
        return 'silent'
    return None


def _step_bytes(entry, step):
    if type(entry) is dict and 'hex' in entry:
        return bytes.fromhex(entry['hex'])
    lines = entry['lines'] if type(entry) is dict else entry
    newline = b'\r\n' if step['rx'].get('newline') == 'crlf' else b'\n'
    return newline.join(line.encode('ascii') for line in lines) + newline


class _ExactScriptedTransport:
    """Minimal scripted transport for non-stream exact channels (i2c, spi)."""

    def __init__(self, script):
        self.script = list(script)
        self.cursor = 0

    def __call__(self, channel, binding):
        return self

    def exchange(self, tx, rx, timeout_ms, reject_line_prefix=()):
        if self.cursor >= len(self.script):
            raise TransportError('unscripted_request', 'request beyond scripted replies')
        raw, fault = self.script[self.cursor]
        self.cursor += 1
        if fault == 'timeout':
            raise TransportError('timeout', 'simulated exact-channel timeout')
        return raw

    def close(self):
        return None

    def state(self):
        return {'script_exhausted': self.cursor == len(self.script)}


def _build_phase_script(op, row, parameters, usb):
    """Return scripted replies for one operation phase `(raw, fault[, receives, framed])`."""
    exchanges = _exchange_steps(op)
    supplied = row['replies']['steps']
    script = []
    answer = row['answer']
    for index, step in enumerate(exchanges):
        if usb:
            tx = _encode(step['tx'], parameters)
            receives = _receive_bound(step['rx']) > 0
            if step['op'] == 'exchange' and not tx and not receives:
                continue
        if index < len(supplied) and not _is_silent_step(supplied[index]):
            raw = _step_bytes(supplied[index], step)
            script.append((raw, None, receives, step['rx']['mode'] == 'frame') if usb else (raw, None))
            continue
        if answer == 'silent':
            script.append((b'', 'timeout', receives, step['rx']['mode'] == 'frame') if usb else (b'', 'timeout'))
            break
        break
    return script


class _BehaviourStream(ScriptedStream):
    """Scripted stream with a transport-local monotonic clock and optional UART boot line."""

    def __call__(self, channel, binding):
        handle = super().__call__(channel, binding)
        handle.monotonic = lambda: 0.0
        boot = channel.get('boot') if channel.get('type') == 'uart' else None
        if isinstance(boot, dict) and isinstance(boot.get('line_prefix'), str):
            handle.buffer.extend((boot['line_prefix'] + '\n').encode('utf-8'))
        return handle


def _replay_row(model, op_name, row, identity_row, earlier_rows=()):
    """Run `row`'s predicted replies through the real engine over qualification's scripted transport."""
    identity = model['identity']['operation']
    usb = model['channel']['type'] == 'usb'
    op = model['operations'][op_name]
    parameters = row['replies'].get('parameters')
    if parameters is None:
        parameters = {} if not op['parameters'] else default_parameters(op['parameters'])
    if not input_holds(row, parameters):
        return False, f'row {row["id"]} replay parameters do not satisfy its own input condition'
    for earlier in earlier_rows:
        ewhen = earlier.get('when') or {}
        if not ewhen.get('state') and not ewhen.get('unobservable') and input_holds(earlier, parameters):
            return False, f'row {row["id"]} replay parameters are shadowed by earlier row {earlier["id"]}'
    script = []
    if op_name != identity:
        script.extend(_build_phase_script(model['operations'][identity], identity_row, {}, usb))
    script.extend(_build_phase_script(op, row, parameters, usb))
    if model['channel']['type'] in STREAM_CHANNELS or usb:
        source = _BehaviourStream(script, 0)
    else:
        source = _ExactScriptedTransport(script)
    result = execute(model, op_name, parameters, transport_factory=source, delay_fn=lambda _: None,
                     allow_effects=('write', 'actuate', 'reset'))
    actual = read_answer(op_name, result)
    id_ok = True if op_name == identity else result.get('identity_verified') is True
    expected = row['answer']
    if expected == 'accepts':
        ok = bool(actual == 'accepts' and id_ok and source.state()['script_exhausted'])
    else:
        ok = bool(actual == expected and id_ok)
    if ok:
        return True, None
    err = result.get('error') if isinstance(result.get('error'), dict) else {}
    got = actual or err.get('code') or 'error'
    detail = f' ({err["message"]})' if err.get('message') and actual is None else ''
    return False, f'row {row["id"]} expected {expected}, replay gave {got}{detail}'


def _matches_tx_template(raw, parts, params):
    """True when concrete bytes `raw` can be encoded by `parts` for some valid values of `params`."""
    budget = [10000]

    def walk(idx, pos, slices, bindings):
        budget[0] -= 1
        if budget[0] <= 0:
            return False
        if idx == len(parts):
            return pos == len(raw)
        part = parts[idx]
        if 'hex' in part:
            lit = bytes.fromhex(part['hex'])
            if raw[pos:pos + len(lit)] != lit:
                return False
            return walk(idx + 1, pos + len(lit), [*slices, lit], bindings)
        if 'text' in part:
            lit = part['text'].encode('utf-8')
            if raw[pos:pos + len(lit)] != lit:
                return False
            return walk(idx + 1, pos + len(lit), [*slices, lit], bindings)
        if 'check' in part:
            first, end = part['over_parts']
            body = b''.join(slices[first:end])
            expected = checks.encode(part['check'], body, part['byteorder'])
            if raw[pos:pos + len(expected)] != expected:
                return False
            return walk(idx + 1, pos + len(expected), [*slices, expected], bindings)
        pname, fmt = part['arg'], part['format']
        pspec = params[pname]
        if fmt in _FORMATS:
            fmt_spec, _, _ = _FORMATS[fmt]
            size = struct.calcsize(fmt_spec)
            if pos + size > len(raw):
                return False
            chunk = raw[pos:pos + size]
            val = struct.unpack(fmt_spec, chunk)[0]
            if not _is_finite_number(val) or not pspec['minimum'] <= val <= pspec['maximum']:
                return False
            if pname in bindings and bindings[pname] != val:
                return False
            return walk(idx + 1, pos + size, [*slices, chunk], {**bindings, pname: val})
        if fmt in _LENGTH_FORMATS:
            fmt_spec, _ = _LENGTH_FORMATS[fmt]
            size = struct.calcsize(fmt_spec)
            if pos + size > len(raw):
                return False
            chunk = raw[pos:pos + size]
            count = struct.unpack(fmt_spec, chunk)[0]
            if not pspec['min_length'] <= count <= pspec['max_length']:
                return False
            if pname in bindings and len(bindings[pname]) != count:
                return False
            len_key = ('_len', pname)
            if len_key in bindings and bindings[len_key] != count:
                return False
            return walk(idx + 1, pos + size, [*slices, chunk], {**bindings, len_key: count})
        if fmt == 'raw':
            if pname in bindings:
                expected = bindings[pname]
                if raw[pos:pos + len(expected)] != expected:
                    return False
                return walk(idx + 1, pos + len(expected), [*slices, expected], bindings)
            len_key = ('_len', pname)
            if len_key in bindings:
                count = bindings[len_key]
                if pos + count > len(raw):
                    return False
                chunk = raw[pos:pos + count]
                return walk(idx + 1, pos + count, [*slices, chunk], {**bindings, pname: chunk})
            hi = min(pspec['max_length'], len(raw) - pos)
            for count in range(pspec['min_length'], hi + 1):
                chunk = raw[pos:pos + count]
                if walk(idx + 1, pos + count, [*slices, chunk], {**bindings, pname: chunk}):
                    return True
            return False
        # ASCII format
        if pspec['type'] == 'string':
            for choice in pspec['enum']:
                enc = choice.encode('ascii')
                if raw[pos:pos + len(enc)] == enc and (pname not in bindings or bindings[pname] == choice):
                    if walk(idx + 1, pos + len(enc), [*slices, enc], {**bindings, pname: choice}):
                        return True
            return False
        if pspec['type'] == 'integer':
            end = pos
            if end < len(raw) and raw[end:end + 1] == b'-':
                end += 1
            while end < len(raw) and 48 <= raw[end] <= 57:
                end += 1
            for stop in range(end, pos, -1):
                chunk = raw[pos:stop]
                try:
                    text = chunk.decode('ascii')
                    val = int(text)
                except ValueError:
                    continue
                if str(val) != text or not pspec['minimum'] <= val <= pspec['maximum']:
                    continue
                if pname in bindings and bindings[pname] != val:
                    continue
                if walk(idx + 1, stop, [*slices, chunk], {**bindings, pname: val}):
                    return True
            return False
        # ASCII number (float)
        allowed = b'+-0123456789.eE'
        end = pos
        while end < len(raw) and raw[end] in allowed:
            end += 1
        for stop in range(end, pos, -1):
            chunk = raw[pos:stop]
            try:
                text = chunk.decode('ascii')
                val = float(text)
            except ValueError:
                continue
            if not math.isfinite(val) or not pspec['minimum'] <= val <= pspec['maximum']:
                continue
            if pname in bindings and bindings[pname] != val:
                continue
            if walk(idx + 1, stop, [*slices, chunk], {**bindings, pname: val}):
                return True
        return False

    return walk(0, 0, [], {})


def _setup_compatible(setup_a, params_a, setup_b, params_b):
    """True when two USB control setups can produce identical fields."""
    for key in ('request_type', 'request', 'value', 'index'):
        def span(val, params):
            if type(val) is dict:
                p = params[val['arg']]
                return p['minimum'], p['maximum']
            return val, val
        lo_a, hi_a = span(setup_a[key], params_a)
        lo_b, hi_b = span(setup_b[key], params_b)
        if max(lo_a, lo_b) > min(hi_a, hi_b):
            return False
    return True


def _sample_arg_sets(params, limit=128):
    """Valid parameter assignments (bounds, all enum values up to `limit`, and interior numbers) for overlap checks."""
    if not params:
        return [{}]
    choices = {}
    for name, spec in params.items():
        if spec['type'] == 'bytes':
            vals = ['00' * spec['min_length']]
            if spec['max_length'] != spec['min_length']:
                vals.append('00' * spec['max_length'])
        elif spec['type'] == 'string':
            vals = list(spec['enum'][:limit])
        elif spec['type'] == 'integer':
            lo, hi = spec['minimum'], spec['maximum']
            vals = [lo]
            for cand in (lo + 1, 0, (lo + hi) // 2, hi - 1, hi):
                if lo <= cand <= hi and cand not in vals:
                    vals.append(cand)
        else:
            lo, hi = spec['minimum'], spec['maximum']
            vals = [lo]
            for cand in (0.0, (lo + hi) / 2.0, hi):
                if lo <= cand <= hi and cand not in vals:
                    vals.append(cand)
        choices[name] = vals
    low = {name: vals[0] for name, vals in choices.items()}
    high = {name: vals[-1] for name, vals in choices.items()}
    out = [low]
    if high != low:
        out.append(high)
    # Single-parameter sweeps across both base assignments catch every interior enum/number choice.
    for base in (low, high):
        for name, vals in choices.items():
            for val in vals:
                if len(out) >= limit:
                    return out
                cand = {**base, name: val}
                if cand not in out:
                    out.append(cand)
    # Bounded Cartesian product covers multi-parameter combinations of interior choices.
    if len(choices) > 1 and len(out) < limit:
        names = list(choices)
        for combo in itertools.product(*(choices[name] for name in names)):
            if len(out) >= limit:
                break
            cand = dict(zip(names, combo))
            if cand not in out:
                out.append(cand)
    return out


def _leading_literal(parts):
    """Return `(literal_bytes, next_part_index)` for the literal prefix of `parts`."""
    chunks = []
    idx = 0
    while idx < len(parts):
        part = parts[idx]
        if 'hex' in part:
            chunks.append(bytes.fromhex(part['hex']))
        elif 'text' in part:
            chunks.append(part['text'].encode('utf-8'))
        else:
            break
        idx += 1
    return b''.join(chunks), idx


def _guided_prefix_samples(tx_short, params_short, tx_long):
    """Generate samples of `params_short` whose leading argument begins with the extra literal suffix of `tx_long`."""
    lit_short, idx_short = _leading_literal(tx_short)
    lit_long, _ = _leading_literal(tx_long)
    if not lit_long.startswith(lit_short) or len(lit_long) == len(lit_short) or idx_short >= len(tx_short):
        return []
    part = tx_short[idx_short]
    if 'arg' not in part or part.get('format') != 'ascii':
        return []
    suffix = lit_long[len(lit_short):]
    try:
        suffix_text = suffix.decode('ascii')
    except UnicodeDecodeError:
        return []
    pname = part['arg']
    pspec = params_short[pname]
    base = default_parameters(params_short)
    candidates = []
    if pspec['type'] == 'string':
        for choice in pspec['enum']:
            if choice.startswith(suffix_text):
                candidates.append({**base, pname: choice})
    elif pspec['type'] == 'integer':
        lo, hi = pspec['minimum'], pspec['maximum']
        for pad in ('', '0', '1', '00'):
            try:
                val = int(suffix_text + pad)
            except ValueError:
                continue
            if lo <= val <= hi and str(val).startswith(suffix_text):
                candidates.append({**base, pname: val})
    return candidates[:32]


def _steps_can_send_same_request(step_a, params_a, step_b, params_b):
    """True when `step_a` can send a request that `step_b` can also send."""
    if step_a['op'] != step_b['op']:
        return False
    if step_a['op'] == 'usb_control' and not _setup_compatible(step_a['setup'], params_a, step_b['setup'], params_b):
        return False
    tx_a, tx_b = step_a['tx'], step_b['tx']
    if step_a['op'] == 'exchange' and not tx_a and not tx_b:
        return False
    has_arg_a = any('arg' in p for p in tx_a)
    has_arg_b = any('arg' in p for p in tx_b)
    if not has_arg_a and not has_arg_b:
        return _encode(tx_a, {}) == _encode(tx_b, {})
    if not has_arg_a:
        return _matches_tx_template(_encode(tx_a, {}), tx_b, params_b)
    if not has_arg_b:
        return _matches_tx_template(_encode(tx_b, {}), tx_a, params_a)
    for args in (*_sample_arg_sets(params_a), *_guided_prefix_samples(tx_a, params_a, tx_b)):
        if _matches_tx_template(_encode(tx_a, args), tx_b, params_b):
            return True
    for args in (*_sample_arg_sets(params_b), *_guided_prefix_samples(tx_b, params_b, tx_a)):
        if _matches_tx_template(_encode(tx_b, args), tx_a, params_a):
            return True
    # Structural domain-intersection witness when both steps have aligned parts.
    if len(tx_a) == len(tx_b):
        args_a, args_b = {}, {}
        for pa, pb in zip(tx_a, tx_b):
            if ('hex' in pa or 'text' in pa) and ('hex' in pb or 'text' in pb):
                ba = bytes.fromhex(pa['hex']) if 'hex' in pa else pa['text'].encode('utf-8')
                bb = bytes.fromhex(pb['hex']) if 'hex' in pb else pb['text'].encode('utf-8')
                if ba != bb:
                    return False
            elif 'arg' in pa and 'arg' in pb and pa['format'] == pb['format']:
                na, nb = pa['arg'], pb['arg']
                sa, sb = params_a[na], params_b[nb]
                if sa['type'] != sb['type']:
                    return False
                if sa['type'] == 'string':
                    common = [v for v in sa['enum'] if v in sb['enum']]
                    if not common:
                        return False
                    val = common[0]
                elif sa['type'] == 'bytes':
                    lo, hi = max(sa['min_length'], sb['min_length']), min(sa['max_length'], sb['max_length'])
                    if lo > hi:
                        return False
                    val = '00' * lo
                else:
                    lo, hi = max(sa['minimum'], sb['minimum']), min(sa['maximum'], sb['maximum'])
                    if lo > hi:
                        return False
                    val = lo
                args_a[na] = args_b[nb] = val
            elif 'check' in pa and 'check' in pb:
                if pa != pb:
                    return False
            else:
                return False
        for name, spec in params_a.items():
            args_a.setdefault(name, default_parameters({name: spec})[name])
        for name, spec in params_b.items():
            args_b.setdefault(name, default_parameters({name: spec})[name])
        return _encode(tx_a, args_a) == _encode(tx_b, args_b)
    return False


def _check_no_other_task_command(model):
    """Detect any step before an operation's last transfer step that can send another operation's last step."""
    defects = []
    ops = model['operations']
    last_steps = {}
    for name, op in ops.items():
        exchanges = _exchange_steps(op)
        if exchanges:
            last_steps[name] = (exchanges[-1], op['parameters'])
    for name_a, op_a in ops.items():
        indexed = [(i, step) for i, step in enumerate(op_a['steps']) if step['op'] in ('exchange', 'usb_control')]
        if len(indexed) < 2:
            continue
        for step_index, step_a in indexed[:-1]:
            for name_b, (step_b, params_b) in last_steps.items():
                if name_b == name_a:
                    continue
                if _steps_can_send_same_request(step_a, op_a['parameters'], step_b, params_b):
                    defects.append({
                        'where': f'operations.{name_a}.steps.{step_index}',
                        'what': (f'operation {name_a} step {step_index} sends a request that '
                                 f'operation {name_b} already sends; do not prepend another task\'s command'),
                    })
    return defects


def behaviour_check(model, table):
    """Pure offline check of `table` against `model`: returns `{ok, defects, rows}`."""
    defects, valid_rows = validate_behaviour(model, table)
    checked_model = validate_model(model)
    if not checked_model['ok']:
        return {'ok': False, 'defects': defects, 'rows': []}
    identity = model['identity']['operation']
    identity_row = next((row for op_name, row in valid_rows if op_name == identity and row['answer'] == 'accepts'), None)
    rows_out = []
    seen_by_op = {}
    for op_name, row in valid_rows:
        earlier = seen_by_op.setdefault(op_name, [])
        if op_name != identity and identity_row is None:
            rows_out.append({'id': row['id'], 'operation': op_name, 'answer': row['answer'],
                             'implemented': False, 'reason': 'identity has no valid accepts row'})
            earlier.append(row)
            continue
        implemented, reason = _replay_row(model, op_name, row, identity_row, earlier_rows=earlier)
        earlier.append(row)
        entry = {'id': row['id'], 'operation': op_name, 'answer': row['answer'], 'implemented': implemented}
        if not implemented:
            entry['reason'] = reason
            defects.append({'where': f'operations.{op_name}.behaviour.{row["id"]}', 'what': reason})
        rows_out.append(entry)
    defects.extend(_check_no_other_task_command(model))
    return {'ok': not defects, 'defects': defects, 'rows': rows_out}


def find_row(table, row_id):
    """Return `(operation, row)` for `row_id` in `table`, or `(None, None)`."""
    ops = table.get('operations') if isinstance(table, dict) else None
    if not isinstance(ops, dict):
        return None, None
    for op_name, entry in ops.items():
        rows = entry.get('rows') if isinstance(entry, dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict) and row.get('id') == row_id:
                return op_name, row
    return None, None


def values_equal(actual, expected):
    """Compare two JSON values without conflating booleans with integers."""
    if type(actual) is bool or type(expected) is bool:
        return actual is expected
    return actual == expected


def input_holds(row, parameters):
    """True when all `when.input` tests of `row` hold for `parameters`."""
    params = parameters if isinstance(parameters, dict) else {}
    when = row.get('when') if isinstance(row, dict) else None
    if when is None:
        return True
    if not isinstance(when, dict):
        return False
    tests = when.get('input')
    if tests is None:
        return True
    if not isinstance(tests, list):
        return False
    for test in tests:
        if not isinstance(test, dict) or 'parameter' not in test or 'operator' not in test or 'value' not in test:
            return False
        pname = test['parameter']
        if not isinstance(pname, str) or pname not in params:
            return False
        actual = params[pname]
        expected = test['value']
        op = test['operator']
        if op == 'eq':
            if not values_equal(actual, expected):
                return False
        elif op == 'ne':
            if values_equal(actual, expected):
                return False
        elif op in ('lt', 'le', 'gt', 'ge'):
            if not _is_finite_number(actual) or not _is_finite_number(expected):
                return False
            if op == 'lt' and not (actual < expected):
                return False
            if op == 'le' and not (actual <= expected):
                return False
            if op == 'gt' and not (actual > expected):
                return False
            if op == 'ge' and not (actual >= expected):
                return False
        else:
            return False
    return True


def state_test_holds(operator, actual, expected):
    """Evaluate one `when.state` operator (`eq` or `ne`)."""
    eq = values_equal(actual, expected)
    return eq if operator == 'eq' else not eq


def diff_tables(previous, current):
    """List row ids added, removed and changed between `previous` and `current` behaviour tables."""
    def index(table):
        found = {}
        ops = table.get('operations') if isinstance(table, dict) else None
        if isinstance(ops, dict):
            for op_name, entry in ops.items():
                rows = entry.get('rows') if isinstance(entry, dict) else None
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if isinstance(row, dict) and isinstance(row.get('id'), str):
                        found[row['id']] = (op_name, row)
        return found
    old, new = index(previous), index(current)
    added = sorted(rid for rid in new if rid not in old)
    removed = sorted(rid for rid in old if rid not in new)
    changed = sorted(rid for rid in new if rid in old and new[rid] != old[rid])
    return {'added': added, 'removed': removed, 'changed': changed}
