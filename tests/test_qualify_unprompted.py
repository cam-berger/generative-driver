"""The scripted device of the qualifier and the behaviour check answers a step that sends nothing
(.scratch/reply-shapes/spec.md, ticket 01).

A device sends the parts of one reply without being asked again. A driver may read them in two steps, the second with
an empty `tx`: a made-up valve answers a move with three bytes, then a status byte, or with a three-byte refusal alone.
"""
import copy
import unittest

from interface_runtime.behaviour import behaviour_check
from interface_runtime.qualify import qualify


def valve():
    move = [{'op': 'exchange', 'tx': [{'hex': 'a510'}, {'arg': 'position', 'format': 'u8'}],
             'rx': {'mode': 'exact', 'length': 3}, 'timeout_ms': 500, 'capture': 'head',
             'expect': {'prefix_hex': '5a10', 'reject_prefix_hex': ['5a90']}},
            {'op': 'exchange', 'tx': [], 'rx': {'mode': 'exact', 'length': 1}, 'timeout_ms': 500,
             'expect': {'equals_hex': '00'}}]
    log = [{'op': 'exchange', 'tx': [{'text': 'LOG\n'}], 'timeout_ms': 500, 'capture': 'first',
            'rx': {'mode': 'lines', 'max_bytes': 64, 'end': {'line_equals': 'MORE'}, 'max_lines': 3},
            'expect': {'first_line_prefix': 'count=', 'final_line_equals': 'MORE', 'reject_line_prefix': ['ERR']}},
           {'op': 'exchange', 'tx': [], 'timeout_ms': 500, 'capture': 'second',
            'rx': {'mode': 'lines', 'max_bytes': 64, 'end': {'line_equals': 'END'}, 'max_lines': 3},
            'expect': {'final_line_equals': 'END', 'reject_line_prefix': ['ERR']}}]
    return {'schema': 'interface-model/7', 'device': {'name': 'Made-up valve'}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'who'},
            'operations': {
                'who': {'effect': 'read', 'parameters': {}, 'outputs': {'kind': {'from': 'id', 'kind': 'hex'}},
                        'steps': [{'op': 'exchange', 'tx': [{'hex': 'a501'}], 'rx': {'mode': 'exact', 'length': 3},
                                   'timeout_ms': 500, 'capture': 'id', 'expect': {'equals_hex': '5a012a'}}]},
                'move': {'effect': 'write', 'outputs': {}, 'steps': move,
                         'parameters': {'position': {'type': 'integer', 'minimum': 0, 'maximum': 255}}},
                'read_log': {'effect': 'read', 'parameters': {}, 'steps': log,
                             'outputs': {'entry': {'from': 'second', 'kind': 'line_text', 'line_prefix': 'last='}}}},
            'provenance': [{'item': 'operations.' + name, 'source': 'invented for this test'}
                           for name in ('who', 'move', 'read_log')]}


REPLIES = {'schema': 'interface-replies/2', 'operations': {
    'who': {'steps': [{'hex': '5a012a'}]},
    'move': {'steps': [{'hex': '5a1007'}, {'hex': '00'}], 'parameters': {'position': 7}},
    'read_log': {'steps': [['count=1', 'MORE'], ['last=opened', 'END']]}}}


def row(identifier, answer, steps, when, parameters=None):
    replies = {'steps': steps, **({} if parameters is None else {'parameters': parameters})}
    return {'id': identifier, 'when': when, 'answer': answer, 'replies': replies,
            'evidence_refs': ['invented handler'], 'description': 'invented for this test'}


def table():
    within = {'input': [{'parameter': 'position', 'operator': 'le', 'value': 100}]}
    return {'schema': 'interface-behaviour/1', 'operations': {
        'who': {'rows': [row('who.ok', 'accepts', [{'hex': '5a012a'}], {})]},
        'move': {'rows': [
            row('move.jammed', 'silent', [{'hex': '5a1007'}], {**within, 'unobservable': 'the valve is jammed'},
                {'position': 7}),
            row('move.ok', 'accepts', [{'hex': '5a1007'}, {'hex': '00'}], within, {'position': 7}),
            row('move.high', 'rejects', [{'hex': '5a9002'}],
                {'input': [{'parameter': 'position', 'operator': 'gt', 'value': 100}]}, {'position': 200})]},
        'read_log': {'rows': [row('log.ok', 'accepts', [['count=1', 'MORE'], ['last=opened', 'END']], {})]}}}


class UnpromptedReplyTests(unittest.TestCase):
    def test_01_Q1_an_operation_whose_second_step_sends_nothing_qualifies(self):
        report = qualify(valve(), REPLIES)
        self.assertEqual((report['qualified'], report['not_qualified']), (['move', 'read_log', 'who'], []), report)
        for name in ('move', 'read_log'):
            for framing, variant in report['operations'][name]['variants'].items():
                with self.subTest(operation=name, framing=framing):
                    self.assertEqual([case['positive_pass'] for case in variant['positives']], [True] * 7)
                    self.assertEqual(variant['guard_gaps'], [])
        outputs = report['operations']['read_log']['variants']['LF']['positives'][0]['outputs']
        self.assertEqual(outputs, {'entry': 'opened'})

    def test_01_Q1_only_the_requests_that_are_written_are_expected(self):
        whole = qualify(valve(), REPLIES)['operations']['move']['variants']['BINARY']['positives'][0]
        self.assertEqual(whole['state']['attempted_tx'], ['a501', 'a51007'])
        self.assertTrue(whole['sequence_ok'] and whole['consumed'], whole)

    def test_01_Q1_a_fault_on_the_first_step_still_stops_the_run_there(self):
        variant = qualify(valve(), REPLIES)['operations']['move']['variants']['BINARY']
        faulted = {case['fault']: case for case in variant['negatives']
                   if case['fault_phase'] == 'operation' and case['applicable']}
        self.assertEqual(sorted(faulted), ['disconnect', 'timeout', 'truncated', 'unrelated'])
        for fault, case in faulted.items():
            with self.subTest(fault=fault):
                self.assertTrue(case['negative_pass'], case)
                self.assertEqual(case['state']['attempted_tx'], ['a501', 'a51007'])

    def test_01_Q1_a_wrong_second_reply_does_not_qualify(self):
        replies = copy.deepcopy(REPLIES)
        replies['operations']['move']['steps'][1] = {'hex': '01'}
        report = qualify(valve(), replies)
        self.assertEqual(report['not_qualified'], ['move'])

    def test_01_Q1_rows_of_an_operation_with_such_a_step_are_implemented(self):
        checked = behaviour_check(valve(), table())
        self.assertEqual(checked['defects'], [])
        self.assertEqual([(entry['id'], entry['implemented']) for entry in checked['rows']],
                         [('who.ok', True), ('move.jammed', True), ('move.ok', True), ('move.high', True),
                          ('log.ok', True)])

    def test_01_Q1_a_row_whose_second_reply_the_driver_does_not_read_is_reported(self):
        unread = table()
        unread['operations']['move']['rows'][2]['replies']['steps'].append({'hex': '00'})
        checked = behaviour_check(valve(), unread)
        self.assertEqual([defect['row'] for defect in checked['defects']], ['move.high'])
        self.assertIn('leaves part of the row\'s replies unread', checked['defects'][0]['what'])


if __name__ == '__main__':
    unittest.main()
