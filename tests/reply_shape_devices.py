"""Two invented devices for the reply-shapes tests (.scratch/reply-shapes/spec.md), each on a localhost TCP socket,
with the models, predicted replies and behaviour tables that state them. No hardware is involved, and neither device
is a real product or follows a published protocol.

**The dosing pump** speaks frames. A request is `c1`, an opcode, its fields and a CRC-16/CCITT-FALSE, high byte first.

| Request | Accepted | Refused |
|---|---|---|
| Read `c1 10 <register:2>` | `c1 10 <count:1> <data>`, 5 bytes and the data | `c1 90 <code>`, 5 bytes |
| Write `c1 20 <register:2> <value:2>` | The request again, 8 bytes | `c1 a0 <code>`, 5 bytes |

Register 0 holds the pump's kind, `2a51`. Register `0010` holds its level and takes 0 to 1000. Code 2 is a register
the pump does not have, and code 3 a value out of range. A request whose CRC is wrong gets no reply.

**The bench shell** is a console. A command ends with a carriage return. The shell sends the command back as it was
typed, then a carriage return and a line feed, then its reply lines, then the prompt `> ` with no line end.

| Command | Reply lines |
|---|---|
| `id` | `bench-shell 2`, `OK` |
| `level` | `level=<n>`, `OK` |
| `level <n>` | `OK`, or `ERR range` above 100 |
| `help` | `usage: level [n] > sets the level`, `OK` |
| anything else | `ERR unknown` |
"""
import binascii
import contextlib
import socket
import threading
import time


@contextlib.contextmanager
def serving(device, piece=None, seen=None):
    """Serve `device` on 127.0.0.1 until the block ends, and yield its TCP binding. `device(buffer)` returns
    `(count, reply)`: how many bytes its first whole request takes, 0 while it is incomplete, and the reply, None for
    silence. Each request is appended to `seen` when given. With `piece`, a reply is sent that many bytes at a
    time."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(('127.0.0.1', 0))
    listener.listen(8)
    listener.settimeout(0.1)
    stop = threading.Event()

    def send(connection, reply):
        if not piece:
            connection.sendall(reply)
            return
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for start in range(0, len(reply), piece):
            connection.sendall(reply[start:start + piece])
            time.sleep(0.002)

    def handle(connection):
        connection.settimeout(5)
        buffer = b''
        with connection:
            while not stop.is_set():
                try:
                    data = connection.recv(256)
                except OSError:
                    return
                if not data:
                    return
                buffer += data
                while True:
                    count, reply = device(buffer)
                    if not count:
                        break
                    if seen is not None:
                        seen.append(buffer[:count])
                    buffer = buffer[count:]
                    if reply is not None:
                        try:
                            send(connection, reply)
                        except OSError:
                            # The reader stopped at the byte that failed its read and hung up.
                            return

    def serve():
        while not stop.is_set():
            try:
                connection, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=handle, args=(connection,), daemon=True).start()

    server = threading.Thread(target=serve, daemon=True)
    server.start()
    try:
        yield {'host': '127.0.0.1', 'port': listener.getsockname()[1]}
    finally:
        stop.set()
        server.join(2)
        listener.close()


def framed(body):
    """`body`, hex text, with the pump's CRC after it, as bytes."""
    raw = bytes.fromhex(body)
    return raw + binascii.crc_hqx(raw, 0xFFFF).to_bytes(2, 'big')


def pump(registers=None, replies=None):
    """The dosing pump. `registers` stands in for its two registers; `replies` maps a whole request to the bytes sent
    for it in place of the pump's own reply, so a test can make it answer wrongly."""
    registers = {0x0000: 0x2A51, 0x0010: 40} if registers is None else registers
    replies = {} if replies is None else replies

    def device(buffer):
        if len(buffer) < 2:
            return 0, None
        if buffer[0] != 0xC1 or buffer[1] not in (0x10, 0x20):
            return len(buffer), None
        size = 6 if buffer[1] == 0x10 else 8
        if len(buffer) < size:
            return 0, None
        request = bytes(buffer[:size])
        if request in replies:
            return size, replies[request]
        if framed(request[:-2].hex()) != request:
            return size, None
        register = int.from_bytes(request[2:4], 'big')
        if request[1] == 0x10:
            if register not in registers:
                return size, framed('c19002')
            return size, framed('c11002' + registers[register].to_bytes(2, 'big').hex())
        value = int.from_bytes(request[4:6], 'big')
        if register != 0x0010:
            return size, framed('c1a002')
        if value > 1000:
            return size, framed('c1a003')
        registers[register] = value
        return size, request
    return device


def shell(state=None, replies=None):
    """The bench shell. `state` stands in for its level; `replies` maps a command, without its carriage return, to the
    bytes sent for it in place of the shell's own echo, reply and prompt."""
    state = {'level': 40} if state is None else state
    replies = {} if replies is None else replies

    def answer(words):
        if words == ['id']:
            return ['bench-shell 2', 'OK']
        if words == ['level']:
            return ['level=' + str(state['level']), 'OK']
        if len(words) == 2 and words[0] == 'level' and words[1].isdigit():
            if int(words[1]) > 100:
                return ['ERR range']
            state['level'] = int(words[1])
            return ['OK']
        if words == ['help']:
            return ['usage: level [n] > sets the level', 'OK']
        return ['ERR unknown']

    def device(buffer):
        end = buffer.find(b'\r')
        if end < 0:
            return 0, None
        command = bytes(buffer[:end])
        if command in replies:
            return end + 1, replies[command]
        lines = answer(command.decode('ascii', 'replace').split())
        return end + 1, command + b'\r\n' + b''.join(line.encode('ascii') + b'\r\n' for line in lines) + b'> '
    return device


CHECK = {'algorithm': 'crc16_ccitt_false', 'from': 0, 'byteorder': 'big'}
REFUSED = {'sync_hex': 'c190', 'length': 5, 'check': CHECK}


def _model(name, operations):
    return {'schema': 'interface-model/9', 'device': {'name': name}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'identify'}, 'operations': operations,
            'provenance': [{'item': 'operations.' + key, 'source': 'tests/reply_shape_devices.py, an invented device'}
                           for key in operations]}


def pump_model(write=True):
    """The pump's model: its identity as one frame of a fixed length, a read as one of two frames, and, with `write`,
    a write whose acceptance repeats the request."""
    def read(register, rx, capture, pinned, **expect):
        return {'op': 'exchange', 'timeout_ms': 1000, 'capture': capture, 'rx': rx,
                'tx': [{'hex': 'c110' + register}, {'check': 'crc16_ccitt_false', 'over_parts': [0, 1],
                                                    'byteorder': 'big'}],
                'expect': {'prefix_hex': pinned, **expect}}
    word = lambda capture, **more: {'from': capture, 'kind': 'integer', 'offset': 3, 'size': 2, 'byteorder': 'big',
                                    'signed': False, **more}
    operations = {
        'identify': {
            'effect': 'read', 'parameters': {}, 'description': 'Check that the device is the dosing pump.',
            'steps': [read('0000', {'mode': 'frame', 'sync_hex': 'c110', 'length': 7, 'max_bytes': 7, 'check': CHECK},
                           'kind', 'c110022a51')],
            'outputs': {'kind': word('kind', unit='1', description='The kind code the pump reports.')}},
        'read_level': {
            'effect': 'read', 'parameters': {}, 'description': 'Read the level the pump holds.',
            'steps': [read('0010', {'mode': 'frames', 'max_bytes': 16, 'frames': [
                {'sync_hex': 'c110', 'length': {'offset': 2, 'size': 1, 'byteorder': 'big', 'add': 5},
                 'check': CHECK}, REFUSED]}, 'level', 'c11002', reject_prefix_hex=['c190'])],
            'outputs': {'level': word('level', unit='1', description='The level, 0 to 1000.')}}}
    if write:
        operations['set_level'] = {
            'effect': 'write', 'description': 'Set the level the pump holds.',
            'parameters': {'level': {'type': 'integer', 'minimum': 0, 'maximum': 65535, 'unit': '1',
                                     'description': 'The level to set; the pump refuses one above 1000.'}},
            'steps': [{'op': 'exchange', 'timeout_ms': 1000,
                       'tx': [{'hex': 'c1200010'}, {'arg': 'level', 'format': 'u16be'},
                              {'check': 'crc16_ccitt_false', 'over_parts': [0, 2], 'byteorder': 'big'}],
                       'rx': {'mode': 'frames', 'max_bytes': 8, 'frames': [
                           {'sync_hex': 'c120', 'length': 8, 'check': CHECK},
                           {'sync_hex': 'c1a0', 'length': 5, 'check': CHECK}]},
                       'expect': {'prefix_hex': 'c120', 'reject_prefix_hex': ['c1a0']},
                       'match': [{'tx_offset': 2, 'rx_offset': 2, 'size': 4}]}],
            'outputs': {}}
    return _model('Invented dosing pump', operations)


def pump_replies(write=True):
    """What the pump answers, as `replies.json` states it."""
    operations = {'identify': {'steps': [{'hex': framed('c110022a51').hex()}]},
                  'read_level': {'steps': [{'hex': framed('c110020028').hex()}]}}
    if write:
        operations['set_level'] = {'steps': [{'hex': framed('c12000100007').hex()}], 'parameters': {'level': 7}}
    return {'schema': 'interface-replies/2', 'operations': operations}


def _row(identifier, answer, steps, description, when=None, parameters=None):
    return {'id': identifier, 'when': when or {}, 'answer': answer, 'effect': [],
            'replies': {'steps': steps, **({} if parameters is None else {'parameters': parameters})},
            'evidence_refs': ['tests/reply_shape_devices.py'], 'description': description}


def pump_behaviour(write=True):
    """The pump's behaviour table. Its read is refused while its register map is not loaded, which no read operation
    of the model reports; its write is refused above 1000."""
    replies = pump_replies(write)['operations']
    table = {'identify': {'rows': [_row('identify.ok', 'accepts', replies['identify']['steps'], 'The pump answers.')]},
             'read_level': {'rows': [
                 _row('read_level.unloaded', 'rejects', [{'hex': framed('c19002').hex()}],
                      'Refused while the register map is not loaded.',
                      {'unobservable': 'The register map is not loaded.'}),
                 _row('read_level.ok', 'accepts', replies['read_level']['steps'], 'The pump answers.')]}}
    if write:
        above = {'input': [{'parameter': 'level', 'operator': 'gt', 'value': 1000}]}
        table['set_level'] = {'rows': [
            _row('set_level.range', 'rejects', [{'hex': framed('c1a003').hex()}], 'Refused above 1000.', above,
                 {'level': 1001}),
            _row('set_level.ok', 'accepts', replies['set_level']['steps'], 'The pump repeats the request.', None,
                 {'level': 7})]}
    return {'schema': 'interface-behaviour/1', 'operations': table}


def command(parts, capture, most, **expect):
    """An exchange with the bench shell: the command `parts` and a carriage return, the echo of the command with the
    shell's line end, and at most `most` reply lines ended by the prompt."""
    return {'op': 'exchange', 'tx': parts + [{'text': '\r'}], 'timeout_ms': 2000, 'capture': capture,
            'echo': {'over_parts': [0, len(parts)], 'then_hex': '0d0a'},
            'rx': {'mode': 'lines', 'max_bytes': 256, 'end': {'prompt': '> '}, 'max_lines': most},
            'expect': {'final_line_equals': 'OK', 'reject_line_prefix': ['ERR'], **expect}}


def shell_model(write=True):
    """The shell's model: every exchange reads the echo of its command and ends at the prompt."""
    operations = {
        'identify': {
            'effect': 'read', 'parameters': {}, 'description': 'Check that the device is the bench shell.',
            'steps': [command([{'text': 'id'}], 'banner', 2, contains_line='bench-shell 2')],
            'outputs': {'banner': {'from': 'banner', 'kind': 'line_text', 'line': 0,
                                   'description': 'The name and version the shell reports.'}}},
        'read_level': {
            'effect': 'read', 'parameters': {}, 'description': 'Read the level the shell holds.',
            'steps': [command([{'text': 'level'}], 'level', 2, first_line_prefix='level=')],
            'outputs': {'level': {'from': 'level', 'kind': 'kv_number', 'key': 'level=', 'unit': '1',
                                  'description': 'The level, 0 to 100.'}}}}
    if write:
        operations['set_level'] = {
            'effect': 'write', 'description': 'Set the level the shell holds.',
            'parameters': {'level': {'type': 'integer', 'minimum': 0, 'maximum': 999, 'unit': '1',
                                     'description': 'The level to set; the shell refuses one above 100.'}},
            'steps': [command([{'text': 'level '}, {'arg': 'level', 'format': 'ascii'}], 'done', 1)],
            'outputs': {}}
    return _model('Invented bench shell', operations)


def said(text, *lines):
    """A reply of the shell as `replies.json` states it: the echo of the command `text`, the reply `lines` and the
    prompt, which is sent with no line end."""
    return {'echo_hex': (text.encode('ascii') + b'\r\n').hex(), 'lines': [*lines, '> ']}


def shell_replies(write=True):
    operations = {'identify': {'steps': [said('id', 'bench-shell 2', 'OK')]},
                  'read_level': {'steps': [said('level', 'level=40', 'OK')]}}
    if write:
        operations['set_level'] = {'steps': [said('level 7', 'OK')], 'parameters': {'level': 7}}
    return {'schema': 'interface-replies/3', 'operations': operations}


def shell_behaviour(write=True):
    """The shell's behaviour table: it answers its reads, and refuses a level above 100."""
    replies = shell_replies(write)['operations']
    table = {name: {'rows': [_row(name + '.ok', 'accepts', replies[name]['steps'], 'The shell answers.')]}
             for name in ('identify', 'read_level')}
    if write:
        above = {'input': [{'parameter': 'level', 'operator': 'gt', 'value': 100}]}
        table['set_level'] = {'rows': [
            _row('set_level.range', 'rejects', [said('level 101', 'ERR range')], 'Refused above 100.', above,
                 {'level': 101}),
            _row('set_level.ok', 'accepts', replies['set_level']['steps'], 'The shell sets the level.', None,
                 {'level': 7})]}
    return {'schema': 'interface-behaviour/1', 'operations': table}
