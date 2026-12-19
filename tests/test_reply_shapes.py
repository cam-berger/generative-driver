"""Replies of several frames, replies after an echo and replies that end at a prompt, read through the runtime's
public seams (docs/adr/0018-a-receive-rule-denotes-a-self-delimiting-reply-language.md, .scratch/reply-shapes/spec.md).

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
        cases = (('set_level', {'level': 7}), ('set_level', {'level': 1001}), ('read_level', None), ('identify', None))
        for operation, parameters in cases:
            with self.subTest(operation=operation, parameters=parameters):
                whole, _ = call(devices.pump_model(), operation, parameters, device=devices.pump())
                pieces, _ = call(devices.pump_model(), operation, parameters, device=devices.pump(), piece=1)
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


if __name__ == '__main__':
    unittest.main()
