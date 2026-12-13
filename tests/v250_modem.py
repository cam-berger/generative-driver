"""A stand-in modem for contract tests: a fictional device on a localhost TCP socket that frames its replies as ITU-T
V.250 says and answers with the example replies of 3GPP TS 27.007. No hardware is involved, and its exchanges are not
physical evidence.

V.250 (5.7.1, verbose responses) puts a carriage return and a line feed before and after an information text, and
again before and after the final result code. TS 27.007 (4.2) shows the result on the wire:
`<CR><LF>+CMD: ...<CR><LF><CR><LF>OK<CR><LF>`. A command the device refuses is answered with a final result code alone,
`ERROR` or `+CME ERROR: <err>` (TS 27.007, 9.2). A command line ends with a carriage return.

Where the replies come from:

| Command | Reply | Source |
|---|---|---|
| `AT+CGMM` | `GSM Phone 1234` | TS 27.007, 5.12, informative examples |
| `AT+CPAS` | `+CPAS: 5` | TS 27.007, 8.83, informative examples |
| `AT+COPS?` | `+COPS: 0,0,"RADIOLINJA"` | TS 27.007, 8.83 |
| `AT+CDIS?;+CIND?` | `+CDIS: "",""," 12345","Menu","Memory"` and `+CIND: 1,0,0,0,0,1,0,0,0,3,1,0,0,0,5` | TS 27.007, 8.83 |
| `AT+CPBR=1,99` | three `+CPBR:` entries | TS 27.007, 8.83 |
| `AT+CFUN=1` | `+CME ERROR: SIM PIN required` | TS 27.007, 8.83 |
| `AT+CSQ` | `+CSQ: 20,99` | An instance of the syntax `+CSQ: <rssi>,<ber>` of TS 27.007, 8.5; the specification prints no example of it |
| `AT` | `OK` | V.250, 5.2.1: a command line that holds no command |
"""
import contextlib
import copy

from line_device import line_device

REJECTIONS = ['ERROR', '+CME ERROR:']
PIN_REQUIRED = '+CME ERROR: SIM PIN required'


def information(*lines, result='OK'):
    """The bytes of a reply: the information text `lines`, when there is one, and the final `result` code."""
    text = b'\r\n' + b''.join(line.encode('ascii') + b'\r\n' for line in lines) if lines else b''
    return text + b'\r\n' + result.encode('ascii') + b'\r\n'


REPLIES = {
    b'AT': information(),
    b'AT+CGMM': information('GSM Phone 1234'),
    b'AT+CPAS': information('+CPAS: 5'),
    b'AT+CSQ': information('+CSQ: 20,99'),
    b'AT+COPS?': information('+COPS: 0,0,"RADIOLINJA"'),
    b'AT+CDIS?;+CIND?': information('+CDIS: "",""," 12345","Menu","Memory"', '+CIND: 1,0,0,0,0,1,0,0,0,3,1,0,0,0,5'),
    b'AT+CPBR=1,99': information('+CPBR: 1,"931123456",129,"Ilkka"', '+CPBR: 2,"9501234567",129,""',
                                 '+CPBR: 4,"901234567",129,"Hesari"'),
    b'AT+CFUN=1': information(result=PIN_REQUIRED),
}


@contextlib.contextmanager
def serving(replies=None, seen=None):
    """Serve the stand-in modem on 127.0.0.1 until the block ends, and yield its TCP binding. `replies` stands in for
    `REPLIES`; it is looked up at each command, so a test may change it between calls. Each command line is appended
    to `seen` when given."""
    with line_device(dict(REPLIES) if replies is None else replies, seen, terminator=b'\r') as binding:
        yield binding


def lines(command, capture, most, expect, **rx):
    """An exchange that sends `command` and reads the whole reply: at most `most` lines that are not blank, ended by
    `OK` or by a rejection."""
    return {'op': 'exchange', 'tx': [{'text': command + '\r'}],
            'rx': {'mode': 'lines', 'max_bytes': 256, 'end': {'line_equals': 'OK'}, 'max_lines': most,
                   'skip_blank_lines': True, 'end_on_reject': True, **rx},
            'timeout_ms': 2000, 'capture': capture,
            'expect': {'final_line_equals': 'OK', 'reject_line_prefix': list(REJECTIONS), **expect}}


def operation(step, outputs, description, effect='read'):
    return {'effect': effect, 'parameters': {}, 'description': description, 'steps': [step], 'outputs': outputs}


def model(**operations):
    """The stand-in modem's model: its identity and three reads, and any `operations` a test adds or replaces."""
    listed = {
        'identify': operation(
            lines('AT+CGMM', 'model', 2, {'contains_line': 'GSM Phone 1234'}),
            {'model': {'from': 'model', 'kind': 'line_text', 'line': 0, 'description': 'Model name the modem reports.'}},
            'Check that the device is the stand-in modem and report its model name.'),
        'read_activity': operation(
            lines('AT+CPAS', 'activity', 2, {'first_line_prefix': '+CPAS: '}),
            {'status': {'from': 'activity', 'kind': 'kv_number', 'key': '+CPAS:', 'skip_blank': True, 'unit': '1',
                        'value': {'type': 'integer', 'minimum': 0, 'maximum': 5},
                        'description': 'Activity status: 0 ready, 1 unavailable, 2 unknown, 3 ringing, 4 call in '
                                       'progress, 5 asleep.'}},
            'Read what the phone is doing.'),
        'read_signal': operation(
            lines('AT+CSQ', 'signal', 2, {'first_line_prefix': '+CSQ: '}),
            {'rssi': {'from': 'signal', 'kind': 'line_number', 'line_prefix': '+CSQ:', 'delimiter': ',', 'index': 0,
                      'unit': '1', 'value': {'type': 'integer', 'minimum': 0, 'maximum': 99},
                      'description': 'Received signal strength indication, 0 to 31, or 99 when not known.'},
             'ber': {'from': 'signal', 'kind': 'line_number', 'line_prefix': '+CSQ:', 'delimiter': ',', 'index': 1,
                     'unit': '1', 'value': {'type': 'integer', 'minimum': 0, 'maximum': 99},
                     'description': 'Channel bit error rate, 0 to 7, or 99 when not known.'}},
            'Read the signal quality.'),
        'read_operator': operation(
            lines('AT+COPS?', 'operator', 2, {'first_line_prefix': '+COPS: '}),
            {'mode': {'from': 'operator', 'kind': 'line_number', 'line_prefix': '+COPS:', 'delimiter': ',', 'index': 0,
                      'unit': '1', 'description': 'Operator selection mode; 0 is automatic.'},
             'name': {'from': 'operator', 'kind': 'line_text', 'line_prefix': '+COPS:', 'delimiter': ',', 'index': 2,
                      'quote': '"', 'description': 'Name of the selected operator.'}},
            'Read the selected network operator.'),
    }
    listed.update(operations)
    return {'schema': 'interface-model/8', 'device': {'name': 'V.250 stand-in modem'}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'identify'}, 'operations': copy.deepcopy(listed),
            'provenance': [{'item': 'operations.' + name, 'source': 'tests/v250_modem.py, example replies of 3GPP TS 27.007'}
                           for name in listed]}


def predicted_replies():
    """What the stand-in modem answers, as `replies.json` states it: a blank line is the empty text."""
    return {'schema': 'interface-replies/1', 'operations': {
        'identify': {'steps': [['', 'GSM Phone 1234', '', 'OK']]},
        'read_activity': {'steps': [['', '+CPAS: 5', '', 'OK']]},
        'read_signal': {'steps': [['', '+CSQ: 20,99', '', 'OK']]},
        'read_operator': {'steps': [['', '+COPS: 0,0,"RADIOLINJA"', '', 'OK']]}}}


def behaviour():
    """The stand-in modem's behaviour table: it answers every read, and refuses to name an operator while its SIM
    waits for a PIN, which no read operation of the model reports."""
    def row(identifier, answer, reply, description, when=None):
        return {'id': identifier, 'when': when or {}, 'answer': answer, 'effect': [], 'replies': {'steps': [reply]},
                'evidence_refs': ['tests/v250_modem.py'], 'description': description}
    replies = predicted_replies()['operations']
    table = {name: {'rows': [row(name + '.ok', 'accepts', entry['steps'][0], 'The modem answers.')]}
             for name, entry in replies.items()}
    table['read_operator']['rows'].insert(0, row(
        'read_operator.pin', 'rejects', ['', PIN_REQUIRED], 'Refused until the PIN is entered.',
        {'unobservable': 'The SIM waits for its PIN.'}))
    return {'schema': 'interface-behaviour/1', 'operations': table}
