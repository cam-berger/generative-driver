"""Replies of several frames, replies after an echo and replies that end at a prompt, read through the runtime's
public seams (docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md; reply-shapes tickets 03,
04, 06 and 08).

The devices are the invented dosing pump and bench shell of `tests/reply_shape_devices.py`, each on a localhost TCP
socket. No hardware is involved.
"""
import copy
import time
import unittest

from interface_runtime.behaviour import answer_of
from interface_runtime.engine import execute, validate_model
from interface_runtime.evidence import run_samples
from interface_runtime.meanings import advice
import reply_shape_devices as devices
from reply_shape_devices import framed
import v250_modem


def defect(candidate):
    """What validation says of a model it refuses."""
    checked = validate_model(candidate)
    return None if checked['ok'] else checked['defects'][0]['where'] + ': ' + checked['defects'][0]['what']


def call(model, operation, parameters=None, *, device, piece=None, seen=None):
    """One execution of `operation` on `device`, with the write grant, and how long it took in seconds."""
    with devices.serving(device, piece, seen) as binding:
        started = time.monotonic()
        result = execute(model, operation, parameters, binding=binding, allow_effects=('write',))
        return result, time.monotonic() - started


def last(result, *keys):
    """The named fields of the last transcript entry of `result`, None for one it does not hold."""
    return tuple(result['transcript'][-1].get(key) for key in keys)


def failure(result):
    return result['ok'], result['error']['code'], result['error']['fault']


def changed(model, operation, **fields):
    """`model` with `fields` of the first step of `operation` replaced; a field given as None is removed."""
    candidate = copy.deepcopy(model)
    step = candidate['operations'][operation]['steps'][0]
    for key, value in fields.items():
        if value is None:
            step.pop(key, None)
        else:
            step[key] = value
    return candidate


def quiet():
    """The bench shell with its echo left off: what it sends for each command, and its model without `echo`. The
    prompt is then the one addition a test of these reads."""
    said = lambda *lines: b''.join(line.encode('ascii') + b'\r\n' for line in lines) + b'> '
    replies = {b'id': said('bench-shell 2', 'OK'), b'level': said('level=40', 'OK'), b'level 7': said('OK'),
               b'level 101': said('ERR range'), b'help': said('usage: level [n] > sets the level', 'OK')}
    model = devices.shell_model()
    for operation in model['operations'].values():
        del operation['steps'][0]['echo']
    return replies, model


def with_help(model):
    """`model` of the bench shell with a read of its usage line, which holds the prompt's bytes."""
    candidate = copy.deepcopy(model)
    step = devices.command([{'text': 'help'}], 'help', 2, first_line_prefix='usage:')
    if 'echo' not in model['operations']['identify']['steps'][0]:
        del step['echo']
    candidate['operations']['read_help'] = {
        'effect': 'read', 'parameters': {}, 'steps': [step],
        'outputs': {'usage': {'from': 'help', 'kind': 'line_text', 'line': 0}}}
    candidate['provenance'].append({'item': 'operations.read_help', 'source': 'invented for this test'})
    return candidate


SET_7 = framed('c12000100007')
SET_1001 = framed('c120001003e9')
READ_LEVEL = framed('c1100010')


def earlier_model():
    """A model that uses nothing a later tag added."""
    return {'schema': 'interface-model/7', 'device': {'name': 'Invented gauge'}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'identify'},
            'operations': {'identify': {'effect': 'read', 'parameters': {}, 'outputs': {}, 'steps': [
                {'op': 'exchange', 'tx': [{'text': 'ID?\n'}], 'timeout_ms': 500,
                 'rx': {'mode': 'until', 'delimiter_hex': '0a', 'max_bytes': 32},
                 'expect': {'equals_hex': b'GAUGE\n'.hex()}}]}},
            'provenance': [{'item': 'operations.identify', 'source': 'invented for this test'}]}


class TagTests(unittest.TestCase):
    """The additions belong to `interface-model/9`; models tagged 8 and 7 are read as before."""

    def test_03_T1_models_tagged_9_8_and_7_validate_and_name_the_tag_they_were_read_as(self):
        for tag, candidate in (('interface-model/9', v250_modem.model()), ('interface-model/8', v250_modem.model()),
                               ('interface-model/9', earlier_model()), ('interface-model/8', earlier_model()),
                               ('interface-model/7', earlier_model())):
            with self.subTest(tag=tag):
                self.assertEqual(validate_model(dict(candidate, schema=tag)),
                                 {'ok': True, 'defects': [], 'checks_run': [tag]})

    def test_03_T1_another_tag_is_refused_with_the_three_tags_read(self):
        for tag in ('interface-model/6', 'interface-model/10', None):
            with self.subTest(tag=tag):
                self.assertEqual(defect(dict(earlier_model(), schema=tag)),
                                 'schema: model format is not one this kit knows: ' + repr(tag)
                                 + '; it reads interface-model/9, interface-model/8 and interface-model/7')

    def test_03_T1_an_addition_of_8_is_still_refused_under_7_by_its_own_tag(self):
        self.assertEqual(defect(dict(v250_modem.model(), schema='interface-model/7')),
                         'operations.identify.steps.0.rx: skip_blank_lines needs interface-model/8; this model names '
                         'interface-model/7')

    def test_03_T1_frames_and_an_integer_length_are_refused_by_name_under_8_and_7(self):
        for tag in ('interface-model/8', 'interface-model/7'):
            with self.subTest(tag=tag):
                candidate = dict(devices.pump_model(), schema=tag)
                self.assertEqual(defect(candidate), 'operations.identify.steps.0.rx: an integer frame length needs '
                                                    'interface-model/9; this model names ' + tag)
                del candidate['operations']['identify']
                candidate['identity']['operation'] = 'read_level'
                candidate['provenance'] = candidate['provenance'][1:]
                self.assertEqual(defect(candidate), 'operations.read_level.steps.0.rx: frames needs '
                                                    'interface-model/9; this model names ' + tag)


class FramesTests(unittest.TestCase):
    """A reply that is one of several frames, each with its own sync bytes and length (ADR 0018, decisions 2, 3)."""

    def test_04_F1_a_write_reads_its_acceptance_and_its_shorter_rejection(self):
        self.assertIsNone(defect(devices.pump_model()))
        seen = []
        accepted, _ = call(devices.pump_model(), 'set_level', {'level': 7}, device=devices.pump(), seen=seen)
        self.assertTrue(accepted['ok'], accepted)
        self.assertEqual(last(accepted, 'rx_hex', 'frame', 'status'), (SET_7.hex(), 0, 'completed'))
        self.assertEqual(seen, [framed('c1100000'), SET_7])
        del seen[:]
        refused, took = call(devices.pump_model(), 'set_level', {'level': 1001}, device=devices.pump(), seen=seen)
        self.assertEqual((refused['ok'], refused['error']['message']), (False, 'response expectation mismatch'))
        self.assertEqual(last(refused, 'rx_hex', 'frame', 'status', 'device_rejected'),
                         (framed('c1a003').hex(), 1, 'completed', True))
        self.assertEqual(answer_of(refused), 'rejects')
        # The step's deadline is one second: the refusal is read when it arrives, and nothing is sent after it.
        self.assertLess(took, 0.8)
        self.assertEqual(seen, [framed('c1100000'), SET_1001])

    def test_04_F1_a_read_is_one_of_two_frames_and_its_identity_one_frame_of_a_fixed_length(self):
        read, _ = call(devices.pump_model(), 'read_level', device=devices.pump())
        self.assertEqual((read['ok'], read['outputs'], read['identity_verified']), (True, {'level': 40}, True), read)
        self.assertEqual(last(read, 'frame'), (0,))
        self.assertNotIn('frame', read['transcript'][0])
        identity, _ = call(devices.pump_model(), 'identify', device=devices.pump())
        self.assertEqual(identity['outputs'], {'kind': 0x2A51}, identity)
        refused, _ = call(devices.pump_model(), 'read_level', device=devices.pump({0x0000: 0x2A51}))
        self.assertEqual(last(refused, 'rx_hex', 'frame', 'device_rejected'), (framed('c19002').hex(), 1, True))
        self.assertEqual(answer_of(refused), 'rejects')

    def test_04_F2_a_reply_that_starts_with_no_declared_sync_fails_framing_before_the_deadline(self):
        for reply in ('c15503', '9920001000070000'):
            with self.subTest(reply=reply):
                result, took = call(devices.pump_model(), 'set_level', {'level': 7},
                                    device=devices.pump(replies={SET_7: bytes.fromhex(reply)}))
                self.assertEqual(failure(result), (False, 'framing', 'model'), result)
                self.assertEqual(last(result, 'status', 'frame'), ('attempted', None))
                self.assertLess(took, 0.8)

    def test_04_F2_a_reply_that_stops_inside_the_sync_bytes_is_a_timeout(self):
        result, _ = call(devices.pump_model(), 'set_level', {'level': 7}, device=devices.pump(replies={SET_7: b'\xc1'}))
        self.assertEqual(failure(result), (False, 'timeout', 'model'), result)
        self.assertEqual(last(result, 'rx_hex'), ('c1',))

    def test_04_F3_a_wrong_check_fails_integrity_and_a_length_beyond_the_bound_fails_limit(self):
        wrong = {'accepted': (SET_7, SET_7[:-1] + b'\x00', 'set_level', {'level': 7}, 'integrity'),
                 'rejection': (SET_1001, bytes.fromhex('c1a0030000'), 'set_level', {'level': 1001}, 'integrity'),
                 'length': (READ_LEVEL, bytes.fromhex('c110ff'), 'read_level', None, 'limit')}
        for name, (request, reply, operation, parameters, code) in wrong.items():
            with self.subTest(reply=name):
                result, took = call(devices.pump_model(), operation, parameters,
                                    device=devices.pump(replies={request: reply}))
                self.assertEqual((result['ok'], result['error']['code']), (False, code), result)
                self.assertLess(took, 0.8)

    def test_04_F3_a_recorded_frame_is_checked_again_on_replay(self):
        with devices.serving(devices.pump()) as binding:
            live = run_samples(devices.pump_model(), 'read_level', binding=binding)
        self.assertTrue(live['ok'], live)
        replay = lambda transactions: run_samples(devices.pump_model(), 'read_level', replay={
            'schema': 'interface-replay/1', 'transactions': transactions})
        again = replay(live['transactions'])
        self.assertEqual((again['ok'], again['results']), (True, live['results']))
        spoiled = copy.deepcopy(live['transactions'])
        spoiled[-1]['rx_hex'] = spoiled[-1]['rx_hex'][:-2] + '00'
        refused = replay(spoiled)['results'][0]
        self.assertEqual((refused['ok'], refused['error']['message']),
                         (False, 'frame check value does not match its contents'))

    def test_04_F4_a_reply_delivered_one_byte_at_a_time_gives_the_same_result(self):
        cases = (('set_level', {'level': 7}, 'accepts'), ('set_level', {'level': 1001}, 'rejects'),
                 ('read_level', None, 'accepts'), ('identify', None, 'accepts'))
        for operation, parameters, answer in cases:
            with self.subTest(operation=operation, parameters=parameters):
                whole, _ = call(devices.pump_model(), operation, parameters, device=devices.pump())
                pieces, _ = call(devices.pump_model(), operation, parameters, device=devices.pump(), piece=1)
                self.assertEqual(answer_of(whole), answer, whole)
                self.assertEqual(pieces, whole)

    def test_04_F5_validation_refuses_frames_that_do_not_tell_replies_apart(self):
        check = devices.CHECK
        frames = lambda *listed: {'mode': 'frames', 'max_bytes': 8, 'frames': list(listed)}
        accepted = {'sync_hex': 'c120', 'length': 8, 'check': check}
        refusal = {'sync_hex': 'c1a0', 'length': 5, 'check': check}
        where = 'operations.set_level.steps.0'
        cases = {
            'one sync starts another': (
                {'rx': frames({'sync_hex': 'c1', 'length': 8, 'check': check}, refusal)},
                where + ".rx: no frame's sync_hex may start another's: c1 of frame 0 starts c1a0 of frame 1"),
            'the same sync twice': (
                {'rx': frames(accepted, accepted)},
                where + ".rx: no frame's sync_hex may start another's: c120 of frame 0 starts c120 of frame 1"),
            'no frame': ({'rx': frames()}, where + '.rx: frames must list 1 to 8 frames'),
            'nine frames': (
                {'rx': frames(*({'sync_hex': '%02x' % sync, 'length': 4} for sync in range(9)))},
                where + '.rx: frames must list 1 to 8 frames'),
            'a fixed length shorter than its parts': (
                {'rx': frames(accepted, {**refusal, 'length': 3})},
                where + '.rx: frame 1: a fixed length must cover the sync, check and end bytes'),
            'a fixed length beyond the bound': (
                {'rx': frames(accepted, {**refusal, 'length': 9})},
                where + '.rx: frame 1: a fixed length exceeds max_bytes'),
            'an unknown field': (
                {'rx': frames(accepted, {**refusal, 'max_reads': 2})},
                where + '.rx: frame 1 needs sync_hex and length, and allows check and end_hex'),
            'no expectation': (
                {'expect': None, 'match': None},
                where + ': frames receive mode requires an expectation that says which frame is accepted'),
            'no frame pinned': (
                {'expect': {'prefix_hex': 'c1', 'reject_prefix_hex': ['c1a0']}},
                where + '.expect: frames receive requires equals_hex or prefix_hex that starts with the sync bytes '
                        'of exactly one frame'),
            'a frame neither accepted nor a rejection': (
                {'expect': {'prefix_hex': 'c120'}},
                where + '.expect: frame 1 (sync c1a0) is neither the accepted frame nor named by a '
                        'reject_prefix_hex entry'),
            'a rejection that names no frame': (
                {'expect': {'prefix_hex': 'c120', 'reject_prefix_hex': ['c1a0', 'c1b0']}},
                where + ".expect: reject_prefix_hex c1b0 starts with no frame's sync bytes, so that rejection "
                        'could never be read'),
            'one frame pinned by its sync alone': (
                {'rx': frames(accepted), 'expect': {'prefix_hex': 'c120'}},
                where + '.expect: a frames receive of one frame requires equals_hex or prefix_hex that pins at '
                        'least one byte beyond its sync bytes'),
            'a line expectation': (
                {'expect': {'prefix_hex': 'c120', 'reject_prefix_hex': ['c1a0'], 'contains_line': 'OK'}},
                where + '.expect: line expectations require a lines or until receive mode'),
        }
        for name, (fields, refused) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(defect(changed(devices.pump_model(), 'set_level', **fields)), refused)
        usb = dict(devices.pump_model(), channel={'type': 'usb', 'in_endpoint': 0x81, 'out_endpoint': 0x01})
        usb['operations']['identify']['steps'][0]['rx']['max_reads'] = 1
        self.assertEqual(defect(usb), 'operations.identify.steps.0.rx: a fixed frame length applies to UART and TCP')
        usb['operations'] = {'read_level': usb['operations']['read_level']}
        usb['identity']['operation'], usb['provenance'] = 'read_level', usb['provenance'][1:2]
        self.assertEqual(defect(usb), 'operations.read_level.steps.0.rx: unsupported receive mode for channel')

    def test_04_F5_one_frame_alone_validates_when_a_byte_beyond_its_sync_is_pinned(self):
        single = changed(devices.pump_model(), 'set_level', match=None, expect={'prefix_hex': 'c12000'}, rx={
            'mode': 'frames', 'max_bytes': 8, 'frames': [{'sync_hex': 'c120', 'length': 8, 'check': devices.CHECK}]})
        self.assertIsNone(defect(single))

    def test_04_F6_an_acceptance_that_repeats_another_request_fails_the_match(self):
        other = framed('c12000100008')
        result, _ = call(devices.pump_model(), 'set_level', {'level': 7}, device=devices.pump(replies={SET_7: other}))
        self.assertEqual((result['ok'], result['error']['code'], result['error']['message']),
                         (False, 'execution_error', 'request/reply match failed'), result)
        self.assertEqual(last(result, 'rx_hex', 'frame', 'device_rejected'), (other.hex(), 0, None))
        # Without the rule the same reply is taken for the acceptance of this request.
        unmatched = changed(devices.pump_model(), 'set_level', match=None)
        result, _ = call(unmatched, 'set_level', {'level': 7}, device=devices.pump(replies={SET_7: other}))
        self.assertTrue(result['ok'], result)

    def test_04_F6_a_declared_rejection_with_the_accepted_frames_sync_is_not_compared(self):
        # The pump here refuses in the acceptance's own shape: `c1 20 ff` and three more bytes.
        model = devices.pump_model()
        model['operations']['set_level']['steps'][0]['expect']['reject_prefix_hex'] = ['c1a0', 'c120ff']
        self.assertIsNone(defect(model))
        refusal = framed('c120ff100007')
        result, _ = call(model, 'set_level', {'level': 7}, device=devices.pump(replies={SET_7: refusal}))
        self.assertEqual((result['ok'], result['error']['code'], result['error']['message']),
                         (False, 'execution_error', 'response expectation mismatch'), result)
        self.assertEqual(last(result, 'rx_hex', 'frame', 'status', 'device_rejected'),
                         (refusal.hex(), 0, 'completed', True))
        self.assertEqual(answer_of(result), 'rejects')
        # Any other reply with that sync is still compared with the request.
        other = framed('c12000100008')
        result, _ = call(model, 'set_level', {'level': 7}, device=devices.pump(replies={SET_7: other}))
        self.assertEqual(result['error']['message'], 'request/reply match failed')

    def test_04_F6_a_match_range_lies_within_the_accepted_frame_before_its_check(self):
        where = 'operations.set_level.steps.0'
        beyond = changed(devices.pump_model(), 'set_level', match=[{'tx_offset': 2, 'rx_offset': 3, 'size': 4}])
        self.assertEqual(defect(beyond), where + ".match.0: match range exceeds the accepted frame's bytes before "
                                                 'its check')
        on_read = changed(devices.pump_model(), 'read_level', match=[{'tx_offset': 0, 'rx_offset': 0, 'size': 4}])
        self.assertEqual(defect(on_read), "operations.read_level.steps.0.match.0: match range exceeds the accepted "
                                          "frame's bytes before its check")
        self.assertIsNone(defect(changed(devices.pump_model(), 'read_level',
                                         match=[{'tx_offset': 0, 'rx_offset': 0, 'size': 2}])))
        on_frame = changed(devices.pump_model(), 'identify', match=[{'tx_offset': 0, 'rx_offset': 0, 'size': 2}])
        self.assertEqual(defect(on_frame), 'operations.identify.steps.0: request/reply matching requires a USB frame '
                                           'exchange or a frames exchange')

    def test_04_F9_advice_names_a_frame_step_whose_rejection_does_not_start_with_its_sync(self):
        unreadable = changed(devices.pump_model(), 'identify',
                             expect={'prefix_hex': 'c110022a51', 'reject_prefix_hex': ['c190', 'c11000']})
        self.assertIsNone(defect(unreadable))
        self.assertEqual([line for line in advice(unreadable) if 'reject_prefix_hex' in line],
                         ['operations.identify.steps.0.expect: reject_prefix_hex c190 does not start with the sync '
                          'bytes c110, so the frame read fails framing and that rejection is never read; state it '
                          'as a frame of a frames receive'])
        self.assertEqual([line for line in advice(devices.pump_model()) if 'reject_prefix_hex' in line], [])


class PromptTests(unittest.TestCase):
    """A line reply that ends at a prompt with no line end (ADR 0018, decision 5)."""

    def test_08_P1_a_reply_ends_at_its_prompt_and_nothing_is_left_for_the_next_exchange(self):
        replies, model = quiet()
        self.assertIsNone(defect(model))
        # Identity and the read run on one connection: a prompt left unread would start the second reply.
        result, _ = call(model, 'read_level', device=devices.shell(replies=replies))
        self.assertEqual((result['ok'], result['outputs']), (True, {'level': 40}), result)
        self.assertEqual([bytes.fromhex(entry['rx_hex']) for entry in result['transcript']],
                         [replies[b'id'], replies[b'level']])

    def test_08_P1_the_prompts_bytes_inside_a_line_do_not_end_the_reply(self):
        replies, model = quiet()
        result, _ = call(with_help(model), 'read_help', device=devices.shell(replies=replies))
        self.assertEqual(result['outputs'], {'usage': 'usage: level [n] > sets the level'}, result)
        # A line that starts as the prompt does and goes on otherwise is a line of the reply.
        replies[b'help'] = b'usage: level\r\n>x\r\nOK\r\n> '
        candidate = with_help(model)
        candidate['operations']['read_help']['steps'][0]['rx']['max_lines'] = 3
        result, _ = call(candidate, 'read_help', device=devices.shell(replies=replies))
        self.assertEqual((result['ok'], result['outputs']), (True, {'usage': 'usage: level'}), result)

    def test_08_P1_a_reply_delivered_one_byte_at_a_time_gives_the_same_result(self):
        replies, model = quiet()
        cases = (('read_level', None, 'accepts'), ('set_level', {'level': 7}, 'accepts'),
                 ('set_level', {'level': 101}, 'rejects'))
        for operation, parameters, answer in cases:
            with self.subTest(operation=operation, parameters=parameters):
                whole, _ = call(model, operation, parameters, device=devices.shell(replies=replies))
                pieces, _ = call(model, operation, parameters, device=devices.shell(replies=replies), piece=1)
                self.assertEqual(answer_of(whole), answer, whole)
                self.assertEqual(pieces, whole)

    def test_08_P1_a_rejection_is_read_through_its_prompt(self):
        replies, model = quiet()
        refused, took = call(model, 'set_level', {'level': 101}, device=devices.shell(replies=replies))
        self.assertEqual((refused['ok'], refused['error']['message']), (False, 'response expectation mismatch'))
        self.assertEqual(last(refused, 'rx_hex', 'status', 'device_rejected'),
                         (b'ERR range\r\n> '.hex(), 'completed', True))
        self.assertEqual(answer_of(refused), 'rejects')
        self.assertLess(took, 1.5)

    def test_08_P1_a_reply_with_no_prompt_or_with_too_many_lines_fails(self):
        replies, model = quiet()
        model['operations']['read_level']['steps'][0]['timeout_ms'] = 300
        for reply, code in ((b'level=40\r\nOK\r\n', 'timeout'), (b'level=40\r\nmore\r\nOK\r\n> ', 'limit')):
            with self.subTest(reply=reply):
                replies[b'level'] = reply
                result, _ = call(model, 'read_level', device=devices.shell(replies=replies))
                self.assertEqual(failure(result), (False, code, 'model'), result)

    def test_08_P2_expectations_and_decoders_read_the_lines_without_the_prompt(self):
        replies, model = quiet()
        model['operations']['read_level']['outputs'] = {
            'all': {'from': 'level', 'kind': 'utf8'}, 'lines': {'from': 'level', 'kind': 'hex'}}
        result, _ = call(model, 'read_level', device=devices.shell(replies=replies))
        # `final_line_equals` met `OK`, the last whole line; the capture holds the lines alone.
        self.assertEqual(result['outputs'], {'all': 'level=40\r\nOK\r\n', 'lines': b'level=40\r\nOK\r\n'.hex()}, result)
        # A reply of the prompt alone has no line, so no line expectation holds for it.
        replies[b'level'] = b'> '
        alone, _ = call(model, 'read_level', device=devices.shell(replies=replies))
        self.assertEqual((alone['error']['message'], last(alone, 'status', 'rx_hex')),
                         ('response expectation mismatch', ('completed', b'> '.hex())))

    def test_08_P2_blank_lines_before_a_prompt_are_skipped_when_the_step_says_so(self):
        replies, model = quiet()
        replies[b'level'] = b'\r\nlevel=40\r\n\r\nOK\r\n> '
        model['operations']['read_level']['steps'][0]['rx']['skip_blank_lines'] = True
        result, _ = call(model, 'read_level', device=devices.shell(replies=replies))
        self.assertEqual((result['ok'], result['outputs']), (True, {'level': 40}), result)

    def test_08_P1_validation_refuses_a_prompt_it_cannot_read(self):
        _, model = quiet()
        where = 'operations.read_level.steps.0.rx: '
        def rx(**fields):
            candidate = copy.deepcopy(model)
            candidate['operations']['read_level']['steps'][0]['rx'].update(fields)
            return candidate
        self.assertEqual(defect(rx(end_on_reject=True)), where + 'end_on_reject does not apply to a prompt '
                         'completion: the prompt follows a rejection too')
        for prompt in ('', 'x' * 65, '>\t', 7):
            with self.subTest(prompt=prompt):
                self.assertEqual(defect(rx(end={'prompt': prompt})),
                                 where + 'prompt must be 1-64 characters of printable ASCII text')
        self.assertEqual(defect(rx(end={'prompt': '> ', 'line_equals': 'OK'})),
                         where + 'exactly one completion-line form required')
        for tag in ('interface-model/8', 'interface-model/7'):
            with self.subTest(tag=tag):
                candidate = dict(model, schema=tag)
                candidate['operations'] = {'identify': copy.deepcopy(model['operations']['identify'])}
                candidate['operations']['identify']['outputs'] = {'banner': {'from': 'banner', 'kind': 'utf8'}}
                candidate['provenance'] = candidate['provenance'][:1]
                self.assertEqual(defect(candidate), 'operations.identify.steps.0.rx: a prompt completion needs '
                                                    'interface-model/9; this model names ' + tag)


class EchoTests(unittest.TestCase):
    """An exchange that reads the echo of its request before its reply (ADR 0018, decision 4)."""

    def test_06_E1_an_echo_that_follows_an_argument_is_read_at_every_width(self):
        self.assertIsNone(defect(devices.shell_model()))
        for level in (7, 42, 100):
            with self.subTest(level=level):
                state = {'level': 40}
                result, _ = call(devices.shell_model(), 'set_level', {'level': level}, device=devices.shell(state))
                self.assertTrue(result['ok'], result)
                self.assertEqual(state, {'level': level})
                echo = ('level %d\r\n' % level).encode()
                self.assertEqual(last(result, 'rx_hex', 'echo_bytes'), ((echo + b'OK\r\n> ').hex(), len(echo)))

    def test_06_E2_one_changed_echo_byte_fails_at_that_step_and_keeps_the_bytes(self):
        seen = []
        wrong = b'level 8\r\nOK\r\n> '
        result, took = call(devices.shell_model(), 'set_level', {'level': 7}, seen=seen,
                            device=devices.shell(replies={b'level 7': wrong}))
        self.assertEqual(failure(result), (False, 'echo_mismatch', 'model'), result)
        self.assertEqual(result['error']['message'], 'echo differs from the request at byte 6')
        status, kept, echoed = last(result, 'status', 'rx_hex', 'echo_bytes')
        self.assertEqual((status, echoed), ('attempted', None))
        # No byte past the echo's length is read before the comparison.
        self.assertTrue(wrong.startswith(bytes.fromhex(kept)) and 14 <= len(kept) <= 18, kept)
        self.assertIsNone(answer_of(result))
        self.assertEqual(seen, [b'id\r', b'level 7\r'])
        self.assertLess(took, 1.5)
        # One byte at a time, the read stops at the byte that differs.
        pieces, _ = call(devices.shell_model(), 'set_level', {'level': 7}, piece=1,
                         device=devices.shell(replies={b'level 7': wrong}))
        self.assertEqual(failure(pieces), (False, 'echo_mismatch', 'model'))
        kept = last(pieces, 'rx_hex')[0]
        self.assertTrue(wrong.startswith(bytes.fromhex(kept)) and 14 <= len(kept) <= 18, kept)

    def test_06_E2_a_reply_with_no_echo_fails_and_before_the_identity_the_fault_is_the_hosts(self):
        missing, _ = call(devices.shell_model(), 'set_level', {'level': 7},
                          device=devices.shell(replies={b'level 7': b'OK\r\n> '}))
        self.assertEqual(failure(missing), (False, 'echo_mismatch', 'model'), missing)
        self.assertEqual(missing['error']['message'], 'echo differs from the request at byte 0')
        early, _ = call(devices.shell_model(), 'read_level',
                        device=devices.shell(replies={b'id': b'ix\r\nbench-shell 2\r\nOK\r\n> '}))
        self.assertEqual(failure(early), (False, 'echo_mismatch', 'host'), early)
        self.assertIs(early['identity_verified'], False)

    def test_06_E2_an_echo_and_then_silence_is_read_as_silence(self):
        model = devices.shell_model()
        model['operations']['read_level']['steps'][0]['timeout_ms'] = 300
        silent, _ = call(model, 'read_level', device=devices.shell(replies={b'level': b'level\r\n'}))
        self.assertEqual(failure(silent), (False, 'timeout', 'model'), silent)
        self.assertEqual(last(silent, 'status', 'rx_hex', 'echo_bytes'), ('attempted', b'level\r\n'.hex(), 7))
        self.assertEqual(answer_of(silent), 'silent')
        # A reply that began is no silence, and neither is an echo that stopped short.
        for reply in (b'level\r\nlevel=4', b'lev'):
            with self.subTest(reply=reply):
                partial, _ = call(model, 'read_level', device=devices.shell(replies={b'level': reply}))
                self.assertEqual(failure(partial), (False, 'timeout', 'model'), partial)
                self.assertEqual(last(partial, 'rx_hex'), (reply.hex(),))
                self.assertIsNone(answer_of(partial))

    def test_06_E3_a_recorded_exchange_with_an_echo_replays_and_a_changed_echo_does_not(self):
        with devices.serving(devices.shell()) as binding:
            live = run_samples(devices.shell_model(), 'read_level', binding=binding)
        self.assertTrue(live['ok'], live)
        self.assertEqual([entry.get('echo_hex') for entry in live['transactions']],
                         [b'id\r\n'.hex(), b'level\r\n'.hex()])
        self.assertEqual(live['transactions'][1]['rx_hex'], b'level\r\nlevel=40\r\nOK\r\n> '.hex())
        replay = lambda transactions, model=devices.shell_model(): run_samples(model, 'read_level', replay={
            'schema': 'interface-replay/1', 'transactions': transactions})
        again = replay(live['transactions'])
        self.assertEqual((again['ok'], again['results']), (True, live['results']))
        # The bytes of the echo are part of the record: one changed byte is no reply to this request.
        spoiled = copy.deepcopy(live['transactions'])
        spoiled[1]['rx_hex'] = b'lexel\r\nlevel=40\r\nOK\r\n> '.hex()
        refused = replay(spoiled)['results'][0]
        self.assertEqual(failure(refused), (False, 'echo_mismatch', 'model'), refused)
        # A model that asks for another echo does not replay a record made with this one.
        other = devices.shell_model()
        other['operations']['read_level']['steps'][0]['echo'] = {'over_parts': [0, 1]}
        refused = replay(live['transactions'], other)['results'][0]
        self.assertEqual((refused['ok'], refused['error']['code']), (False, 'replay_mismatch'), refused)

    def test_06_E4_expectations_and_decoders_get_the_reply_without_the_echo(self):
        model = devices.shell_model()
        model['operations']['read_level']['outputs']['all'] = {'from': 'level', 'kind': 'utf8'}
        result, _ = call(model, 'read_level', device=devices.shell())
        # `first_line_prefix` is `level=`: with the echo left in, the first line would be the command.
        self.assertEqual(result['outputs'], {'level': 40, 'all': 'level=40\r\nOK\r\n'}, result)
        self.assertEqual([(bytes.fromhex(entry['rx_hex']), entry['echo_bytes']) for entry in result['transcript']],
                         [(b'id\r\nbench-shell 2\r\nOK\r\n> ', 4), (b'level\r\nlevel=40\r\nOK\r\n> ', 7)])
        usage, _ = call(with_help(devices.shell_model()), 'read_help', device=devices.shell())
        self.assertEqual(usage['outputs'], {'usage': 'usage: level [n] > sets the level'}, usage)

    def test_06_E4_a_reply_delivered_one_byte_at_a_time_gives_the_same_result(self):
        cases = (('read_level', None, 'accepts'), ('set_level', {'level': 42}, 'accepts'),
                 ('set_level', {'level': 101}, 'rejects'))
        for operation, parameters, answer in cases:
            with self.subTest(operation=operation, parameters=parameters):
                whole, _ = call(devices.shell_model(), operation, parameters, device=devices.shell())
                pieces, _ = call(devices.shell_model(), operation, parameters, device=devices.shell(), piece=1)
                self.assertEqual(answer_of(whole), answer, whole)
                self.assertEqual(pieces, whole)

    def test_06_E1_validation_refuses_an_echo_it_cannot_compute(self):
        where = 'operations.set_level.steps.0'
        cases = {
            'a range beyond the request': ({'over_parts': [0, 4], 'then_hex': '0d0a'},
                                           where + ".echo: over_parts must be [first, end) of this step's tx parts"),
            'an empty range': ({'over_parts': [1, 1]},
                               where + ".echo: over_parts must be [first, end) of this step's tx parts"),
            'a long literal': ({'over_parts': [0, 2], 'then_hex': '0d' * 9},
                               where + '.echo: then_hex must be 0 to 8 bytes'),
            'an unknown field': ({'over_parts': [0, 2], 'strip': True}, where + '.echo: unknown fields'),
        }
        for name, (echo, refused) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(defect(changed(devices.shell_model(), 'set_level', echo=echo)), refused)
        self.assertIsNone(defect(changed(devices.shell_model(), 'set_level', echo={'over_parts': [0, 2]})))
        large = changed(devices.shell_model(), 'set_level', echo={'over_parts': [0, 2], 'then_hex': '0d0a'})
        large['operations']['set_level']['steps'][0]['rx']['max_bytes'] = 65536
        self.assertEqual(defect(large), where + '.echo: echo and receive bound exceed 65536 bytes')
        usb = dict(devices.shell_model(), channel={'type': 'usb', 'in_endpoint': 0x81, 'out_endpoint': 0x01})
        usb['operations']['identify']['steps'][0]['rx'] = {'mode': 'up_to', 'max_bytes': 64}
        usb['operations']['identify']['steps'][0]['expect'] = {'contains_text': 'bench-shell'}
        self.assertEqual(defect(usb), 'operations.identify.steps.0: echo applies to an exchange on a UART or TCP '
                                      'channel')
        for tag in ('interface-model/8', 'interface-model/7'):
            with self.subTest(tag=tag):
                candidate = dict(devices.shell_model(), schema=tag)
                self.assertEqual(defect(candidate), 'operations.identify.steps.0: echo needs interface-model/9; '
                                                    'this model names ' + tag)


if __name__ == '__main__':
    unittest.main()
