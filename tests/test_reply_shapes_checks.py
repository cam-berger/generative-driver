"""The offline checks of replies of several frames, replies after an echo and replies that end at a prompt: the
qualifier and the behaviour check over their scripted device (.scratch/reply-shapes/spec.md, tickets 05, 07 and 08).

The models and predicted replies are those of the invented dosing pump and bench shell of
`tests/reply_shape_devices.py`. Scripted evidence: no device answers here.
"""
import copy
import unittest

from interface_runtime.behaviour import behaviour_check
from interface_runtime.qualify import qualify
import reply_shape_devices as devices
from reply_shape_devices import framed


def cases(report, operation, framing, phase='operation'):
    """The applicable negative cases of one operation's variant, by fault, for the faults that land on `phase`."""
    variant = report['operations'][operation]['variants'][framing]
    return {case['fault']: case for case in variant['negatives']
            if case['fault_phase'] == phase and case['applicable']}


def gaps(report, operation):
    return {framing: variant['guard_gaps'] for framing, variant in report['operations'][operation]['variants'].items()}


class FramesCheckTests(unittest.TestCase):
    def test_05_F7_a_frames_write_with_a_match_qualifies_and_its_rejection_frame_is_read_whole(self):
        report = qualify(devices.pump_model(), devices.pump_replies())
        self.assertEqual(report['qualified'], ['identify', 'set_level'], gaps(report, 'set_level'))
        write = cases(report, 'set_level', 'BINARY')
        self.assertEqual(sorted(write), ['bad_sync', 'corrupt_check', 'disconnect', 'error:1', 'mutate:c120',
                                         'timeout', 'truncated', 'unrelated'])
        self.assertTrue(all(case['negative_pass'] for case in write.values()), write)
        self.assertEqual({fault: write[fault]['error']['code'] for fault in ('bad_sync', 'corrupt_check', 'error:1')},
                         {'bad_sync': 'framing', 'corrupt_check': 'integrity', 'error:1': 'execution_error'})
        positives = report['operations']['set_level']['variants']['BINARY']['positives']
        self.assertEqual([(case['chunk_bytes'], case['positive_pass']) for case in positives],
                         [(size, True) for size in (0, 1, 2, 7, 16, 32, 64)])

    def test_05_F7_without_the_match_a_write_whose_acceptance_repeats_the_request_is_unguarded(self):
        unmatched = devices.pump_model()
        del unmatched['operations']['set_level']['steps'][0]['match']
        report = qualify(unmatched, devices.pump_replies())
        self.assertEqual(gaps(report, 'set_level'), {'BINARY': ['operation:unrelated']})

    def test_05_F7_a_fixed_length_has_no_length_field_to_spoil(self):
        report = qualify(devices.pump_model(), devices.pump_replies())
        self.assertNotIn('bad_length', cases(report, 'identify', 'BINARY', 'identity'))
        self.assertIn('bad_length', cases(report, 'read_level', 'BINARY'))

    def test_05_F7_a_read_that_is_data_alone_still_shows_the_unrelated_gap(self):
        # Open as `.scratch/modbus-rtu` ticket 03, the owner's choice: no literal can pin a reply that is data alone.
        report = qualify(devices.pump_model(), devices.pump_replies())
        self.assertEqual(report['not_qualified'], ['read_level'])
        self.assertEqual(gaps(report, 'read_level'), {'BINARY': ['operation:unrelated']})

    def test_05_F8_every_row_of_the_pump_is_implemented(self):
        checked = behaviour_check(devices.pump_model(), devices.pump_behaviour())
        self.assertEqual(checked['defects'], [])
        self.assertEqual([(entry['id'], entry['implemented']) for entry in checked['rows']],
                         [('identify.ok', True), ('read_level.unloaded', True), ('read_level.ok', True),
                          ('set_level.range', True), ('set_level.ok', True)])

    def test_05_F8_a_rejection_frame_that_no_rejects_row_replies_with_is_reported(self):
        table = devices.pump_behaviour()
        del table['operations']['set_level']['rows'][0]
        checked = behaviour_check(devices.pump_model(), table)
        self.assertEqual(checked['defects'], [{
            'where': 'operations.set_level.steps.0.rx.frames.1',
            'what': 'no rejects row replies with this rejection frame (sync c1a0). List the condition under which '
                    'the firmware sends it, or remove the frame'}])
        # A rejects row that replies with another frame does not list it.
        other = devices.pump_behaviour()
        other['operations']['read_level']['rows'][0]['replies']['steps'] = [{'hex': framed('c110020000').hex()}]
        wheres = [found['where'] for found in behaviour_check(devices.pump_model(), other)['defects']]
        self.assertIn('operations.read_level.steps.0.rx.frames.1', wheres)


if __name__ == '__main__':
    unittest.main()
