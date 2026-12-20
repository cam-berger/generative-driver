"""The behaviour table of an interface model and its offline check, through the runtime's public function.

Decision of the user, 2026-11-28 (pilot-20261127, in `.scratch/resolved.md`): the firmware's behaviour is tracked
formally, row by row. The device here is made up: a dimmer with a mode and a level, over text lines."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def exchange(tx, end, *, lines=4, expect, capture='reply'):
    return {'op': 'exchange', 'tx': tx, 'timeout_ms': 1000, 'capture': capture,
            'rx': {'mode': 'lines', 'max_bytes': 128, 'end': end, 'max_lines': lines},
            'expect': {'reject_line_prefix': ['ERR'], **expect}}


def query(command, key):
    return {'effect': 'read', 'parameters': {},
            'outputs': {key.lower().rstrip('='): {'from': 'reply', 'kind': 'kv_number', 'key': key}},
            'steps': [exchange([{'text': command + '\n'}], {'line_equals': 'OK'},
                               expect={'line_prefix_present': key, 'final_line_equals': 'OK'})]}


def command(word, *, parameters=None, effect='write'):
    """One line out, one line back: `<word> DONE`, or `<word> FAIL` in place of it."""
    tx = [{'text': word + ('' if parameters is None else ' ')},
          *([{'arg': name, 'format': 'ascii'} for name in parameters or {}]), {'text': '\n'}]
    return {'effect': effect, 'parameters': parameters or {}, 'outputs': {},
            'steps': [exchange(tx, {'line_token': word}, lines=1,
                               expect={'final_line_equals': word + ' DONE', 'reject_line_prefix': [word + ' FAIL']})]}


def dimmer(**operations):
    level = {'level': {'type': 'integer', 'minimum': 0, 'maximum': 100}}
    operations = {
        'identify': {'effect': 'read', 'parameters': {},
                     'outputs': {'identity': {'from': 'reply', 'kind': 'utf8', 'strip': True}},
                     'steps': [exchange([{'text': 'ID\n'}], {'line_equals': 'OK'},
                                        expect={'contains_line': 'DIMMER 1', 'final_line_equals': 'OK'})]},
        'read_mode': query('MODE?', 'MODE='), 'read_level': query('LEVEL?', 'LEVEL='),
        'set_level': command('SET', parameters=level), 'sleep': command('SLEEP'), **operations}
    return {'schema': 'interface-model/7', 'device': {'name': 'Made-up dimmer'}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'identify'}, 'operations': operations,
            'provenance': [{'item': 'operations.' + name, 'source': 'made-up protocol fixture'} for name in operations]}


def observe(operation, output):
    return {'operation': operation, 'parameters': {}, 'output': output}


def row(identifier, answer, steps, *, when=None, parameters=None, effect=()):
    return {'id': identifier, 'when': copy.deepcopy(when or {}), 'answer': answer, 'effect': list(effect),
            'replies': {'steps': steps, **({} if parameters is None else {'parameters': parameters})},
            'evidence_refs': ['handler at 0x0800'], 'description': 'Made-up row ' + identifier + '.'}


RUNNING = {'state': [{'observation': observe('read_mode', 'mode'), 'operator': 'eq', 'expected': 3}]}


def behaviour(**operations):
    return {'schema': 'interface-behaviour/1', 'operations': {
        'identify': {'rows': [row('identify.ok', 'accepts', [['DIMMER 1', 'OK']])]},
        'read_mode': {'rows': [row('read_mode.ok', 'accepts', [['MODE=0', 'OK']])]},
        'read_level': {'rows': [row('read_level.ok', 'accepts', [['LEVEL=40', 'OK']])]},
        'set_level': {'rows': [
            row('set_level.running', 'rejects', [['SET FAIL']], when=RUNNING, parameters={'level': 40}),
            row('set_level.low', 'rejects', [['SET FAIL']], parameters={'level': 9},
                when={'input': [{'parameter': 'level', 'operator': 'lt', 'value': 10}]}),
            row('set_level.ok', 'accepts', [['SET DONE']], parameters={'level': 40},
                effect=[{'observation': observe('read_level', 'level'), 'becomes': {'parameter': 'level'}}])]},
        'sleep': {'rows': [row('sleep.running', 'silent', [], when=RUNNING),
                           row('sleep.ok', 'accepts', [['SLEEP DONE']])]},
        **operations}}


def check(model, table):
    from interface_runtime.behaviour import behaviour_check
    return behaviour_check(model, table)


class ListedTests(unittest.TestCase):
    def test_pilot02_C1_a_table_with_a_row_for_every_answer_of_every_operation_passes(self):
        result = check(dimmer(), behaviour())
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertEqual([entry['id'] for entry in result['rows']],
                         ['identify.ok', 'read_mode.ok', 'read_level.ok', 'set_level.running', 'set_level.low',
                          'set_level.ok', 'sleep.running', 'sleep.ok'])

    def test_pilot02_C2_an_operation_without_a_row_is_a_defect(self):
        table = behaviour()
        del table['operations']['read_level']
        result = check(dimmer(), table)
        self.assertFalse(result['ok'])
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.read_level'])

    def test_pilot02_C3_a_condition_on_an_output_the_model_does_not_declare_is_a_defect(self):
        table = behaviour()
        table['operations']['set_level']['rows'][0]['when']['state'][0]['observation']['output'] = 'speed'
        result = check(dimmer(), table)
        self.assertFalse(result['ok'])
        self.assertEqual([(defect['row'], defect['where']) for defect in result['defects']],
                         [('set_level.running', 'operations.set_level.rows.0.when.state.0.observation')])

    def test_pilot02_C4_a_row_id_used_twice_is_a_defect(self):
        table = behaviour()
        table['operations']['sleep']['rows'][1]['id'] = 'set_level.ok'
        result = check(dimmer(), table)
        self.assertFalse(result['ok'])
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.sleep.rows.1.id'])

    def test_pilot02_C5_a_condition_on_a_write_or_a_guarded_read_is_a_defect(self):
        guarded = {**query('SPEED?', 'SPEED='),
                   'preconditions': [{'id': 'idle', 'description': 'Only when idle.', 'operator': 'eq',
                                      'observation': observe('read_mode', 'mode'), 'expected': 0}]}
        # `bump` writes and reports the level it set, so only its effect keeps it from being an observation.
        bump = {**query('BUMP', 'LEVEL='), 'effect': 'write'}
        for name, observation in (('a write', observe('bump', 'level')),
                                  ('a guarded read', observe('read_speed', 'speed'))):
            with self.subTest(observation=name):
                model = dimmer(read_speed=guarded, bump=bump)
                table = behaviour(read_speed={'rows': [row('read_speed.ok', 'accepts', [['SPEED=2', 'OK']])]},
                                  bump={'rows': [row('bump.ok', 'accepts', [['LEVEL=41', 'OK']])]})
                table['operations']['set_level']['rows'][0]['when']['state'][0]['observation'] = observation
                result = check(model, table)
                self.assertEqual([defect['where'] for defect in result['defects']],
                                 ['operations.set_level.rows.0.when.state.0.observation'], result)

    def test_pilot02_C6_an_input_test_or_an_effect_on_a_parameter_the_operation_lacks_is_a_defect(self):
        table = behaviour()
        rows = table['operations']['set_level']['rows']
        rows[1]['when']['input'][0]['parameter'] = 'speed'
        rows[2]['effect'][0]['becomes'] = {'parameter': 'speed'}
        result = check(dimmer(), table)
        self.assertEqual([defect['where'] for defect in result['defects']],
                         ['operations.set_level.rows.1.when.input.0', 'operations.set_level.rows.2.effect.0.becomes'])

    def test_pilot02_C18_a_silent_row_that_replies_to_every_exchange_is_a_defect(self):
        table = behaviour()
        table['operations']['sleep']['rows'][0]['replies']['steps'] = [['SLEEP DONE']]
        result = check(dimmer(), table)
        self.assertEqual([(defect['row'], defect['where']) for defect in result['defects']],
                         [('sleep.running', 'operations.sleep.rows.0.replies.steps')], result)

    def test_pilot02_C19_replies_whose_parameters_miss_the_rows_own_input_tests_are_a_defect(self):
        table = behaviour()
        table['operations']['set_level']['rows'][1]['replies']['parameters'] = {'level': 40}
        result = check(dimmer(), table)
        self.assertEqual([(defect['row'], defect['where']) for defect in result['defects']],
                         [('set_level.low', 'operations.set_level.rows.1.replies.parameters')], result)

    def test_pilot02_C21_a_field_of_the_wrong_type_is_a_defect_of_its_row_and_the_check_goes_on(self):
        def operator(key):
            def change(rows):
                rows[0 if key == 'state' else 1]['when'][key][0]['operator'] = []
            return change
        def answer(rows):
            rows[0]['answer'] = []
        def value(rows):
            rows[1]['replies']['parameters'] = {'level': '9'}
        rows = 'operations.set_level.rows.'
        for name, change, where in (('a state operator', operator('state'), rows + '0.when.state.0'),
                                    ('an input operator', operator('input'), rows + '1.when.input.0'),
                                    ('an answer', answer, rows + '0.answer'),
                                    ('a text for a number', value, rows + '1.replies.parameters')):
            with self.subTest(field=name):
                table = behaviour()
                change(table['operations']['set_level']['rows'])
                result = check(dimmer(), table)
                self.assertIn(where, [defect['where'] for defect in result['defects']], result)
                self.assertIn('sleep.ok', [entry['id'] for entry in result['rows']])

    def test_pilot02_C22_a_row_that_an_earlier_row_always_takes_first_is_a_defect(self):
        # The firmware stops at the first row that holds. A row whose every test an earlier row shares never applies.
        again = row('set_level.again', 'accepts', [['SET DONE']], when=RUNNING, parameters={'level': 40})
        for name, change, never in (
                ('the same condition twice', lambda rows: rows.insert(1, again), ['set_level.again']),
                ('rows after one without a condition', lambda rows: rows.insert(0, rows.pop()),
                 ['set_level.running', 'set_level.low'])):
            with self.subTest(table=name):
                table = behaviour()
                change(table['operations']['set_level']['rows'])
                result = check(dimmer(), table)
                self.assertEqual([defect['row'] for defect in result['defects']], never, result)
                self.assertIn('never applies', result['defects'][0]['what'])

    def test_pilot02_C30_a_row_that_a_differently_written_earlier_test_always_takes_first_is_a_defect(self):
        # `mode != 4` holds whenever `mode == 3` does, and `level < 50` whenever `level < 10` does. The later row never
        # applies, though no test is written twice. A test that only overlaps the later one leaves it reachable.
        mode = lambda operator, expected: {'state': [{'observation': observe('read_mode', 'mode'),
                                                      'operator': operator, 'expected': expected}]}
        level = lambda operator, value: {'input': [{'parameter': 'level', 'operator': operator, 'value': value}]}
        for name, earlier, sent, never in (
                ('a state the earlier test includes', mode('ne', 4), 40, ['set_level.running']),
                ('an input range the earlier test includes', level('lt', 50), 40, ['set_level.low']),
                ('a state the earlier test excludes', mode('ne', 3), 40, []),
                ('an input range the earlier test only overlaps', level('lt', 5), 4, [])):
            with self.subTest(table=name):
                table = behaviour()
                table['operations']['set_level']['rows'].insert(
                    0, row('set_level.first', 'rejects', [['SET FAIL']], when=earlier, parameters={'level': sent}))
                result = check(dimmer(), table)
                self.assertEqual([defect['row'] for defect in result['defects']], never, result)
                for defect in result['defects']:
                    self.assertIn("row 'set_level.first' before it", defect['what'])

    def test_pilot02_C7_a_table_that_is_not_the_schema_is_one_defect_and_lists_no_row(self):
        for table in (None, [], {'schema': 'interface-behaviour/0', 'operations': {}},
                      {'schema': 'interface-behaviour/1', 'operations': []}):
            with self.subTest(table=table):
                result = check(dimmer(), table)
                self.assertEqual((result['ok'], len(result['defects']), result['rows']), (False, 1, []), result)


class ImplementedTests(unittest.TestCase):
    def test_pilot02_C8_an_accepting_a_rejecting_and_a_silent_row_each_replay_to_their_answer(self):
        rows = {entry['id']: entry for entry in check(dimmer(), behaviour())['rows']}
        self.assertEqual(rows['set_level.ok'],
                         {'id': 'set_level.ok', 'operation': 'set_level', 'answer': 'accepts', 'implemented': True})
        self.assertEqual(rows['set_level.running'], {'id': 'set_level.running', 'operation': 'set_level',
                                                     'answer': 'rejects', 'implemented': True})
        self.assertEqual(rows['sleep.running'],
                         {'id': 'sleep.running', 'operation': 'sleep', 'answer': 'silent', 'implemented': True})

    def test_ledger01_H2_a_row_with_an_unobservable_condition_says_so_and_the_others_do_not(self):
        table = behaviour()
        table['operations']['set_level']['rows'][0]['when'] = {'unobservable': 'the armed latch'}
        rows = {entry['id']: entry for entry in check(dimmer(), table)['rows']}
        self.assertEqual(rows['set_level.running'].get('unobservable'), 'the armed latch')
        self.assertEqual([identifier for identifier, entry in rows.items() if 'unobservable' in entry],
                         ['set_level.running'])

    def test_pilot02_C9_a_rejection_the_models_reject_list_does_not_name_is_not_implemented(self):
        table = behaviour()
        table['operations']['set_level']['rows'][0]['replies']['steps'] = [['SET BUSY']]
        result = check(dimmer(), table)
        self.assertFalse(result['ok'])
        self.assertEqual([(defect['row'], defect['where']) for defect in result['defects']],
                         [('set_level.running', 'operations.set_level.rows.0')])
        self.assertIn('rejects', result['defects'][0]['what'])
        entry = next(entry for entry in result['rows'] if entry['id'] == 'set_level.running')
        self.assertIs(entry['implemented'], False)

    def test_pilot02_C10_a_row_whose_reply_the_driver_answers_otherwise_is_not_implemented(self):
        for identifier, steps, given in (('set_level.ok', [['SET FAIL']], 'rejects'),
                                         ('set_level.running', [['SET DONE']], 'accepts')):
            with self.subTest(row=identifier):
                table = behaviour()
                operation = identifier.split('.')[0]
                index = [entry['id'] for entry in table['operations'][operation]['rows']].index(identifier)
                table['operations'][operation]['rows'][index]['replies']['steps'] = steps
                result = check(dimmer(), table)
                self.assertEqual([defect['row'] for defect in result['defects']], [identifier], result)
                self.assertIn('the driver ' + given, result['defects'][0]['what'])

    def test_pilot01_B10_a_row_whose_reply_the_model_leaves_partly_unread_is_not_implemented(self):
        # The model reads one line; the row says the firmware follows its refusal with a completion line. The line
        # left behind would be read as the next request's reply.
        table = behaviour()
        table['operations']['set_level']['rows'][0]['replies']['steps'] = [['SET FAIL', 'SET DONE']]
        result = check(dimmer(), table)
        self.assertEqual([defect['row'] for defect in result['defects']], ['set_level.running'], result)
        self.assertIn('unread', result['defects'][0]['what'])
        entry = next(entry for entry in result['rows'] if entry['id'] == 'set_level.running')
        self.assertIs(entry['implemented'], False)

    def test_pilot02_C23_a_row_with_a_reply_the_driver_never_asks_for_is_not_implemented(self):
        # The row says the second command is the one refused, but the driver stops at the first: the row's second
        # reply was never used, so the replay did not test what the row says.
        value = {'value': {'type': 'integer', 'minimum': 0, 'maximum': 9}}
        store = {'effect': 'write', 'parameters': value, 'outputs': {}, 'steps': [
            {**command('ARM')['steps'][0], 'capture': 'armed'},
            {**command('LOAD', parameters=value)['steps'][0], 'capture': 'loaded'},
            command('COMMIT')['steps'][0]]}
        rows = [row('store.busy', 'rejects', [['ARM FAIL'], ['LOAD DONE']], when=RUNNING, parameters={'value': 4}),
                row('store.ok', 'accepts', [['ARM DONE'], ['LOAD DONE'], ['COMMIT DONE']], parameters={'value': 4})]
        result = check(dimmer(store=store), behaviour(store={'rows': rows}))
        self.assertEqual([defect['row'] for defect in result['defects']], ['store.busy'], result)
        self.assertIn('unread', result['defects'][0]['what'])
        self.assertEqual([entry['implemented'] for entry in result['rows'] if entry['operation'] == 'store'],
                         [False, True])

    def test_pilot02_C32_a_reply_given_as_lines_is_scripted_with_the_newline_its_step_declares(self):
        # A row's lines carry no terminators. A step that declares CRLF is answered with CRLF.
        model = dimmer()
        for operation in model['operations'].values():
            for step in operation['steps']:
                step['rx']['newline'] = 'crlf'
        result = check(model, behaviour())
        self.assertEqual((result['ok'], result['defects']), (True, []), result)

    def test_pilot02_C26_a_model_whose_channel_resets_when_opened_is_checked_like_any_other(self):
        # The scripted device is no device: nothing is reset, so the check needs no reset grant.
        model = dimmer()
        model['channel'] = {'type': 'uart', 'baudrate': 115200, 'resets_on_open': True}
        result = check(model, behaviour())
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertTrue(all(entry['implemented'] for entry in result['rows']), result['rows'])

    def test_pilot02_C29_a_model_whose_channel_waits_for_a_boot_line_is_checked_like_any_other(self):
        # The scripted device prints the boot line the model declares, as a device does when its port opens.
        model = dimmer()
        model['channel'] = {'type': 'uart', 'baudrate': 115200, 'boot': {'line_prefix': 'READY', 'timeout_ms': 3000}}
        result = check(model, behaviour())
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertTrue(all(entry['implemented'] for entry in result['rows']), result['rows'])

    def test_pilot02_C11_a_refusal_row_for_a_value_the_model_does_not_take_is_listed_without_a_defect(self):
        # The model declares the range it sends. A value outside it is refused before contact, so no reply can be
        # replayed: the row is listed, not implemented, and says why. Whether to send it is the model's choice.
        model = dimmer()
        model['operations']['set_level']['parameters']['level']['minimum'] = 10
        result = check(model, behaviour())
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        entry = next(entry for entry in result['rows'] if entry['id'] == 'set_level.low')
        self.assertIs(entry['implemented'], False)
        self.assertIn('before the device is contacted', entry['reason'])

    def test_pilot02_C12_an_accepting_row_for_a_value_the_model_does_not_take_is_a_defect(self):
        table = behaviour()
        table['operations']['set_level']['rows'][2]['replies']['parameters'] = {'level': 140}
        result = check(dimmer(), table)
        self.assertEqual([defect['row'] for defect in result['defects']], ['set_level.ok'], result)

    def test_pilot02_C13_a_binary_rejection_replays_to_its_answer(self):
        reply = {'op': 'exchange', 'tx': [{'hex': 'a501'}], 'timeout_ms': 1000, 'capture': 'reply',
                 'rx': {'mode': 'exact', 'length': 2}, 'expect': {'prefix_hex': '06', 'reject_prefix_hex': ['15']}}
        model = dimmer(arm={'effect': 'write', 'parameters': {}, 'outputs': {}, 'steps': [reply]})
        table = behaviour(arm={'rows': [row('arm.running', 'rejects', [{'hex': '1500'}], when=RUNNING),
                                        row('arm.ok', 'accepts', [{'hex': '0600'}])]})
        result = check(model, table)
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertEqual([entry['implemented'] for entry in result['rows'] if entry['operation'] == 'arm'],
                         [True, True])


class OtherTaskTests(unittest.TestCase):
    """An operation's steps before its last must not send what another operation's last step can send."""

    def forced(self, first):
        """`set_level` with another request put in front of it."""
        model = dimmer(set_mode=command('MODE', parameters={'mode': {'type': 'integer', 'minimum': 0, 'maximum': 3}}))
        step = copy.deepcopy(model['operations']['set_level']['steps'][0])
        step.update(tx=first, capture='first')
        word = first[0]['text'].split()[0]
        step['rx']['end'] = {'line_token': word}
        step['expect'] = {'final_line_equals': word + ' DONE', 'reject_line_prefix': [word + ' FAIL']}
        model['operations']['set_level']['steps'].insert(0, step)
        table = behaviour(set_mode={'rows': [row('set_mode.ok', 'accepts', [['MODE DONE']], parameters={'mode': 0})]})
        for entry in table['operations']['set_level']['rows']:
            entry['replies']['steps'].insert(0, [word + ' DONE'])
        return model, table

    def test_pilot02_C14_a_first_step_that_is_another_operations_literal_command_is_a_defect(self):
        result = check(*self.forced([{'text': 'SLEEP\n'}]))
        self.assertFalse(result['ok'])
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.set_level.steps.0'])
        self.assertIn("'sleep'", result['defects'][0]['what'])

    def test_pilot02_C15_a_literal_first_step_that_another_operations_request_can_produce_is_a_defect(self):
        result = check(*self.forced([{'text': 'MODE 0\n'}]))
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.set_level.steps.0'], result)
        self.assertIn("'set_mode'", result['defects'][0]['what'])

    def test_pilot02_C16_a_literal_first_step_outside_what_the_other_parameter_allows_is_no_defect(self):
        result = check(*self.forced([{'text': 'MODE 9\n'}]))
        self.assertEqual((result['ok'], result['defects']), (True, []), result)

    def test_pilot02_C24_a_first_step_whose_argument_range_meets_another_operations_is_a_defect(self):
        # The step sends `MODE 0` to `MODE 100`; `set_mode` takes 30 to 50. Neither end of the step's range is a
        # request of `set_mode`, but `MODE 40` is.
        model, table = self.forced([{'text': 'MODE '}, {'arg': 'level', 'format': 'ascii'}, {'text': '\n'}])
        model['operations']['set_mode']['parameters']['mode'].update(minimum=30, maximum=50)
        table['operations']['set_mode']['rows'][0]['replies']['parameters'] = {'mode': 30}
        result = check(model, table)
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.set_level.steps.0'], result)
        self.assertIn("'set_mode'", result['defects'][0]['what'])

    def test_pilot02_C25_adjacent_number_fields_are_matched_within_their_ranges(self):
        # Eight digits side by side, each 0 to 9, cannot send 32 digits. Trying every way to cut the digits into
        # eight numbers of any size took minutes; a field holds only a value its parameter allows.
        import time
        digits = {f'd{index}': {'type': 'integer', 'minimum': 0, 'maximum': 9} for index in range(8)}
        burst = command('X', parameters=digits)
        burst['steps'][0]['tx'] = [*({'arg': name, 'format': 'ascii'} for name in digits), {'text': '\n'}]
        model, table = self.forced([{'text': '1' * 32 + '\n'}])
        model['operations']['burst'] = burst
        model['provenance'].append({'item': 'operations.burst', 'source': 'made-up protocol fixture'})
        table['operations']['burst'] = {'rows': [row('burst.ok', 'accepts', [['X DONE']])]}
        started = time.monotonic()
        result = check(model, table)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual((result['ok'], result['defects']), (True, []), result)

    def spaced(self, word, names):
        """The request `<word> <a> <b> ...`, one number for each of `names`."""
        tx = [{'text': word}]
        for name in names:
            tx += [{'text': ' '}, {'arg': name, 'format': 'ascii'}]
        return [*tx, {'text': '\n'}]

    def test_pilot02_C27_a_first_step_that_meets_another_operation_in_two_fields_at_once_is_a_defect(self):
        # The step sends `MODE a b` with both 0 to 100; `set_mode` takes both 30 to 50. They share `MODE 30 30`, which
        # no change of one argument alone reaches.
        model, table = self.forced(self.spaced('MODE', ['level', 'gain']))
        model['operations']['set_level']['parameters']['gain'] = {'type': 'integer', 'minimum': 0, 'maximum': 100}
        for entry in table['operations']['set_level']['rows']:
            entry['replies']['parameters']['gain'] = 0
        within = {'type': 'integer', 'minimum': 30, 'maximum': 50}
        model['operations']['set_mode']['parameters'] = {'mode': dict(within), 'depth': dict(within)}
        model['operations']['set_mode']['steps'][0]['tx'] = self.spaced('MODE', ['mode', 'depth'])
        table['operations']['set_mode']['rows'][0]['replies']['parameters'] = {'mode': 30, 'depth': 30}
        result = check(model, table)
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.set_level.steps.0'], result)
        self.assertIn("'set_mode'", result['defects'][0]['what'])
        self.assertNotIn('inconclusive', result)

    def test_pilot02_C28_a_step_with_more_argument_combinations_than_the_check_tries_is_named_inconclusive(self):
        names = [f'p{index}' for index in range(9)]
        digit = {'type': 'integer', 'minimum': 0, 'maximum': 9}
        first = {**command('MIX')['steps'][0], 'tx': self.spaced('MIX', names), 'capture': 'mixed'}
        mix = {'effect': 'write', 'parameters': {name: dict(digit) for name in names}, 'outputs': {},
               'steps': [first, command('GO')['steps'][0]]}
        table = behaviour(mix={'rows': [row('mix.ok', 'accepts', [['MIX DONE'], ['GO DONE']])]})
        result = check(dimmer(mix=mix), table)
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertEqual([entry['where'] for entry in result['inconclusive']], ['operations.mix.steps.0'])
        self.assertIn('512', result['inconclusive'][0]['what'])

    def test_pilot02_C31_every_combination_is_tried_when_there_are_exactly_as_many_as_the_check_tries(self):
        # Eight arguments of 0 or 1 make 256 combinations, the number the check tries. `MIX 1 1 1 1 1 1 1 0`, the last
        # but one, is the request of `burst`: trying a combination twice would leave it out and report nothing.
        names = [f'p{index}' for index in range(8)]
        first = {**command('MIX')['steps'][0], 'tx': self.spaced('MIX', names), 'capture': 'mixed'}
        mix = {'effect': 'write', 'parameters': {name: {'type': 'integer', 'minimum': 0, 'maximum': 1}
                                                 for name in names}, 'outputs': {},
               'steps': [first, command('GO')['steps'][0]]}
        burst = command('MIX')
        burst['steps'][0]['tx'] = [{'text': 'MIX 1 1 1 1 1 1 1 0\n'}]
        table = behaviour(mix={'rows': [row('mix.ok', 'accepts', [['MIX DONE'], ['GO DONE']])]},
                          burst={'rows': [row('burst.ok', 'accepts', [['MIX DONE']])]})
        result = check(dimmer(mix=mix, burst=burst), table)
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.mix.steps.0'], result)
        self.assertIn("'burst'", result['defects'][0]['what'])
        self.assertNotIn('inconclusive', result)

    def test_pilot02_C33_a_request_another_operation_sends_through_a_long_bytes_field_is_a_defect(self):
        # `load` sends `W ` and 1 to 100 bytes. The step put in front of `set_level` sends `W ` and 70 bytes.
        model, table = self.forced([{'text': 'W ' + 'a' * 70 + '\n'}])
        load = command('W', parameters={'data': {'type': 'bytes', 'min_length': 1, 'max_length': 100}})
        load['steps'][0]['tx'][1]['format'] = 'raw'
        model['operations']['load'] = load
        model['provenance'].append({'item': 'operations.load', 'source': 'made-up protocol fixture'})
        table['operations']['load'] = {'rows': [row('load.ok', 'accepts', [['W DONE']], parameters={'data': '00'})]}
        result = check(model, table)
        self.assertEqual([defect['where'] for defect in result['defects']], ['operations.set_level.steps.0'], result)
        self.assertIn("'load'", result['defects'][0]['what'])

    def test_pilot02_C17_a_task_the_firmware_splits_into_commands_is_no_defect(self):
        value = {'value': {'type': 'integer', 'minimum': 0, 'maximum': 9}}
        store = {'effect': 'write', 'parameters': value, 'outputs': {}, 'steps': [
            {**command('ARM')['steps'][0], 'capture': 'armed'},
            {**command('LOAD', parameters=value)['steps'][0], 'capture': 'loaded'},
            command('COMMIT')['steps'][0]]}
        table = behaviour(store={'rows': [row('store.ok', 'accepts', [['ARM DONE'], ['LOAD DONE'], ['COMMIT DONE']],
                                              parameters={'value': 4}),
                                          row('store.busy', 'rejects', [['ARM DONE'], ['LOAD FAIL']], when=RUNNING,
                                              parameters={'value': 4})]})
        table['operations']['store']['rows'].reverse()
        result = check(dimmer(store=store), table)
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertEqual([entry['implemented'] for entry in result['rows'] if entry['operation'] == 'store'],
                         [True, True])


class ShippedCheckTests(unittest.TestCase):
    """The check as an interpret worker runs it and as the configurator calls it."""

    def folder(self, root, table=None):
        folder = root / 'model'
        folder.mkdir()
        (folder / 'model.json').write_text(json.dumps(dimmer()), encoding='utf-8')
        if table is not None:
            (folder / 'behaviour.json').write_text(json.dumps(table), encoding='utf-8')
        return folder

    def test_pilot02_B1_an_interpret_workspace_ships_the_check_and_it_reports_the_table_beside_the_model(self):
        from generative_driver.toolkit import call_tool
        defective = behaviour()
        defective['operations']['set_level']['rows'][0]['replies']['steps'] = [['SET DONE']]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            prepared = call_tool('interpret_run', {'run_dir': str(root / 'gd-run-0'), 'inputs': {},
                                                   'front_end': 'interpret-interface',
                                                   'workspace_root': str(root / 'neutral')})
            workspace = Path(prepared['workspace'])
            self.assertIn('behaviour_check.py', prepared['sealed_inputs'])
            (workspace / 'model.json').write_text(json.dumps(dimmer()), encoding='utf-8')
            for name, table, code in (('no table', None, 1), ('a defective table', defective, 1),
                                      ('a table that passes', behaviour(), 0)):
                with self.subTest(table=name):
                    if table is not None:
                        (workspace / 'behaviour.json').write_text(json.dumps(table), encoding='utf-8')
                    ran = subprocess.run([sys.executable, '-I', '-S', 'behaviour_check.py', '.'], cwd=workspace,
                                         capture_output=True, text=True, timeout=60)
                    self.assertEqual(ran.returncode, code, ran.stdout + ran.stderr)
                    result = json.loads(ran.stdout)
                    self.assertEqual(result, json.loads((workspace / 'behaviour_check/result.json').read_text()))
                    named = {'no table': ['behaviour.json'], 'a defective table': ['set_level.running'],
                             'a table that passes': []}[name]
                    self.assertEqual([defect.get('row', defect['where']) for defect in result['defects']], named)
                    self.assertIs(result['ok'], code == 0)

    def test_pilot02_B14_a_table_nested_too_deep_to_read_is_one_defect_at_its_file(self):
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            folder = self.folder(root)
            (folder / 'behaviour.json').write_text('[' * 100000 + ']' * 100000, encoding='utf-8')
            checked = call_tool('behaviour_check', {'run_dir': str(root / 'run'), 'model_dir': str(folder)})
            self.assertEqual((checked['ok'], [defect['where'] for defect in checked['defects']], checked['rows']),
                             (False, ['behaviour.json'], []), checked)

    def test_pilot02_B2_the_kit_tool_checks_the_table_in_a_model_folder_and_names_what_it_read(self):
        import hashlib
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            folder = self.folder(root, behaviour())
            checked = call_tool('behaviour_check', {'run_dir': str(root / 'run'), 'model_dir': str(folder)})
            self.assertEqual((checked['ok'], checked['defects'], checked['_exit'], len(checked['rows'])),
                             (True, [], 0, 8), checked)
            digests = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                       for name in ('model.json', 'behaviour.json')}
            self.assertEqual((checked['table'], checked['model_sha256']),
                             ({'name': 'behaviour.json', 'sha256': digests['behaviour.json']}, digests['model.json']))
            self.assertEqual(sorted(path.name for path in folder.iterdir()), ['behaviour.json', 'model.json'])

    def test_pilot02_B3_the_kit_tool_reports_a_missing_or_unreadable_table_as_one_defect(self):
        from generative_driver.toolkit import call_tool
        for name, text in (('missing', None), ('not JSON', '{')):
            with self.subTest(table=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                folder = self.folder(root)
                if text is not None:
                    (folder / 'behaviour.json').write_text(text, encoding='utf-8')
                checked = call_tool('behaviour_check', {'run_dir': str(root / 'run'), 'model_dir': str(folder)})
                self.assertEqual((checked['ok'], checked['_exit'], checked['rows'], checked.get('missing', False)),
                                 (False, 1, [], name == 'missing'), checked)
                self.assertEqual([defect['where'] for defect in checked['defects']], ['behaviour.json'])

    def test_pilot02_B7_every_text_that_asks_for_a_model_asks_for_its_table_and_names_the_check(self):
        from generative_driver.toolkit import call_tool, resources_root
        texts = {'toolchain/skills/interpret-interface/SKILL.md': ('`behaviour.json`', 'python3 behaviour_check.py .'),
                 'toolchain/skills/interpret-selfdescribing/SKILL.md': ('`behaviour.json`',
                                                                        'python3 behaviour_check.py .'),
                 'docs/INTERFACE_MODEL.md': ('## Behaviour table', 'interface-behaviour/1', 'behaviour_check.py'),
                 'interpret_tasks/HANDLER.md': ('`rows`', '`unobservable`', 'python3 behaviour_check.py check'),
                 'interpret_tasks/CROSS_CHECK.md': ('`behaviour.json`', 'python3 behaviour_check.py .'),
                 'device_first/DEVICE_FIRST.md': ('`behaviour.json`', 'python3 behaviour_check.py .')}
        for name, phrases in texts.items():
            text = ' '.join((resources_root() / name).read_text(encoding='utf-8').split())
            for phrase in phrases:
                with self.subTest(text=name, phrase=phrase):
                    self.assertIn(phrase, text)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            prepared = call_tool('interpret_run', {'run_dir': str(root / 'gd-run-0'), 'inputs': {},
                                                   'front_end': 'interpret-interface',
                                                   'workspace_root': str(root / 'neutral')})
        self.assertIn('behaviour_check.py .', prepared['prompt_for_agent'])

    def test_pilot02_B8_the_table_the_model_document_shows_passes_the_check_for_the_model_it_describes(self):
        # The document's example is what workers copy, so it is checked like any table.
        from generative_driver.toolkit import resources_root
        text = (resources_root() / 'docs/INTERFACE_MODEL.md').read_text(encoding='utf-8')
        section = text[text.index('## Behaviour table'):]
        table = json.loads(section[section.index('```json') + 7:section.index('```', section.index('```json') + 7)])
        model = dimmer()
        table['operations'].update({name: entry for name, entry in behaviour()['operations'].items()
                                    if name not in table['operations']})
        result = check(model, table)
        self.assertEqual((result['ok'], result['defects']), (True, []), result)
        self.assertEqual({entry['answer'] for entry in result['rows'] if entry['operation'] == 'set_level'},
                         {'accepts', 'rejects'})


class Firmware:
    """The made-up dimmer's firmware, as far as its lines show it: it refuses a level while running or below 10,
    answers a level query with an error while running, and ignores `SLEEP` while running. `faults` name what a
    faulty build does otherwise."""

    def __init__(self, mode=0, level=20, faults=()):
        self.mode, self.level, self.faults = mode, level, faults

    def get(self, line):
        text = line.decode('ascii')
        if text == 'ID':
            return b'DIMMER 1\nOK\n'
        if text == 'MODE?':
            return f'MODE={self.mode}\nOK\n'.encode()
        if text == 'LEVEL?':
            busy = (self.mode == 3 and 'answers while running' not in self.faults) or 'level query fails' in self.faults
            return b'ERR busy\nOK\n' if busy else f'LEVEL={self.level}\nOK\n'.encode()
        if text.startswith('SET '):
            if self.mode == 3 or int(text[4:]) < 10 or 'locked' in self.faults:
                return b'SET FAIL\n'
            self.level = int(text[4:]) + ('stores one more' in self.faults)
            return b'SET DONE\n'
        return None if text != 'SLEEP' or self.mode == 3 else b'SLEEP DONE\n'


def live_behaviour():
    """The table with the level query's answer while running, as the firmware above gives it."""
    table = behaviour()
    table['operations']['read_level']['rows'].insert(0, row('read_level.running', 'rejects', [['ERR busy', 'OK']],
                                                            when=RUNNING))
    return table


MODE, LEVEL = observe('read_mode', 'mode'), observe('read_level', 'level')
LATCH = 'the armed latch at 0x20000014'


class LatchFirmware(Firmware):
    """The dimmer with a latch that no query reports: `ARM` sets it, and the next accepted `SET` also enters mode 1
    and clears it."""

    def __init__(self, armed=False, **more):
        super().__init__(**more)
        self.armed = armed

    def get(self, line):
        if line == b'ARM':
            self.armed = True
            return b'ARM DONE\n'
        reply = super().get(line)
        if line.startswith(b'SET ') and reply == b'SET DONE\n' and self.armed:
            self.mode, self.armed = 1, False
        return reply


def latch_model():
    return dimmer(arm=command('ARM'))


def latch_behaviour(*, armed_first=False, plain_mode=None):
    """The latch dimmer's table: `set_level.armed` holds a condition the device cannot show. `armed_first` puts that
    row in front of the others; `plain_mode` makes `set_level.ok` say which mode a plain `SET` leaves."""
    table = live_behaviour()
    table['operations']['arm'] = {'rows': [row('arm.ok', 'accepts', [['ARM DONE']])]}
    rows = table['operations']['set_level']['rows']
    stored = {'observation': LEVEL, 'becomes': {'parameter': 'level'}}
    armed = row('set_level.armed', 'accepts', [['SET DONE']], when={'unobservable': LATCH}, parameters={'level': 40},
                effect=[stored, {'observation': MODE, 'becomes': {'value': 1}}])
    rows.insert(0 if armed_first else len(rows) - 1, armed)
    if plain_mode is not None:
        rows[-1]['effect'].append({'observation': MODE, 'becomes': {'value': plain_mode}})
    return table


class RowCallTests(unittest.TestCase):
    """A device call that names a row: the tool reads the row's condition, does not send when another row applies,
    and says whether the device answered as the row predicts (part D)."""

    def call(self, firmware, operation, name, *, tool='interface_execute', table=None, parameters=None, model=None,
             **more):
        from generative_driver.toolkit import call_tool
        from line_device import line_device
        self.seen = []
        with tempfile.TemporaryDirectory() as temporary, line_device(firmware, self.seen) as binding:
            root = Path(temporary).resolve()
            folder = root / 'model'
            folder.mkdir()
            (folder / 'model.json').write_text(json.dumps(model or dimmer()), encoding='utf-8')
            if table is not False:
                (folder / 'behaviour.json').write_text(json.dumps(table or live_behaviour()), encoding='utf-8')
            result = call_tool(tool, {'run_dir': str(root / 'run'), 'model_dir': str(folder), 'operation': operation,
                                      'parameters': parameters or {}, 'binding': binding, 'allow_effects': ['write'],
                                      'row': name, **more})
            self.records = sorted(path.name for path in (root / 'run').rglob('interface-*.json'))
        return result

    def test_pilot02_D1_a_call_naming_the_row_that_applies_is_sent_and_its_effect_is_read_back(self):
        result = self.call(Firmware(), 'set_level', 'set_level.ok', parameters={'level': 40})
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['row'], {
            'id': 'set_level.ok', 'condition': 'met', 'answer': 'accepts', 'mark': 'agreed',
            'readings': [{'observation': MODE, 'value': 0}],
            'effects': [{'observation': LEVEL, 'expected': 40, 'observed': 40, 'agreed': True}]})
        self.assertEqual(self.seen, [b'ID', b'MODE?', b'ID', b'SET 40', b'ID', b'LEVEL?'])

    def test_pilot02_D2_an_effect_that_reads_back_otherwise_marks_the_row_differed(self):
        result = self.call(Firmware(faults=('stores one more',)), 'set_level', 'set_level.ok', parameters={'level': 40})
        self.assertTrue(result['ok'], result)
        self.assertEqual((result['row']['mark'], result['row']['effects']),
                         ('differed', [{'observation': LEVEL, 'expected': 40, 'observed': 41, 'agreed': False}]))

    def test_pilot02_D16_an_effect_that_could_not_be_read_back_leaves_the_row_unmarked(self):
        firmware = Firmware(faults=('level query fails',))
        result = self.call(firmware, 'set_level', 'set_level.ok', parameters={'level': 40})
        self.assertTrue(result['ok'], result)
        self.assertIsNone(result['row']['mark'])
        self.assertEqual([sorted(effect) for effect in result['row']['effects']],
                         [['error', 'expected', 'observation']])

    def test_pilot02_D17_a_row_on_a_channel_that_resets_when_opened_is_tested_on_one_connection(self):
        # Every open restarts such a device, and a restart forgets the level: read the condition, send the request and
        # read the effect on one connection. The request's record still holds the request alone.
        import socket
        from unittest.mock import patch
        from interface_runtime import evidence, transports
        firmware, opened = Firmware(), []
        def restart_and_open(channel, binding):
            opened.append(channel['type'])
            firmware.level = 20
            return transports._Stream(socket.create_connection((binding['host'], binding['port']), timeout=5), 'tcp')
        model = dimmer()
        model['channel'] = {'type': 'uart', 'baudrate': 115200, 'resets_on_open': True}
        for tool in ('interface_execute', 'probe_run'):
            with self.subTest(tool=tool), patch.object(transports, 'open_transport', restart_and_open), \
                    patch.object(evidence, 'open_transport', restart_and_open):
                del opened[:]
                result = self.call(firmware, 'set_level', 'set_level.ok', parameters={'level': 40}, model=model,
                                   allow_effects=['write', 'reset'], tool=tool)
                self.assertTrue(result['ok'], result)
                self.assertEqual((result['row']['mark'], result['row']['effects'][0]['observed'], opened),
                                 ('agreed', 40, ['uart']))
                self.assertEqual(self.seen, [b'ID', b'MODE?', b'ID', b'SET 40', b'ID', b'LEVEL?'])
                if tool == 'interface_execute':
                    self.assertEqual([bytes.fromhex(sent['tx_hex']) for sent in result['transactions']],
                                     [b'ID\n', b'SET 40\n'])

    def test_pilot02_D3_a_row_that_does_not_apply_is_not_sent_and_the_result_names_the_row_that_holds(self):
        from generative_driver import dispatch_outcome
        for name, firmware, level, holds, readings in (
                ('a state test', Firmware(mode=3), 40, 'set_level.running', [{'observation': MODE, 'value': 3}]),
                ('an input test', Firmware(), 5, 'set_level.low', [{'observation': MODE, 'value': 0}])):
            with self.subTest(condition=name):
                result = self.call(firmware, 'set_level', 'set_level.ok', parameters={'level': level})
                self.assertEqual(result['row'], {'id': 'set_level.ok', 'condition': 'not_met', 'holds': holds,
                                                 'readings': readings})
                self.assertEqual((result['ok'], result['error']['code'], result['transport_open_attempted']),
                                 (False, 'condition_not_met', False), result)
                self.assertNotIn(b'SET ' + str(level).encode(), self.seen)
                reading = dispatch_outcome.read('interface_execute', result)
                self.assertEqual((reading.leaves_uncertain, reading.outcome), (False, 'refused'))

    def test_pilot02_D4_a_refusal_row_of_a_write_is_refused_before_the_device_is_contacted(self):
        for name, operation in (('set_level.running', 'set_level'), ('sleep.running', 'sleep')):
            with self.subTest(row=name):
                result = self.call(Firmware(mode=3), operation, name,
                                   parameters={'level': 40} if operation == 'set_level' else {})
                self.assertEqual((result['ok'], result['transport_open_attempted'], self.seen), (False, False, []))
                self.assertEqual(result['row'], {'id': name, 'refused': 'would leave a write uncertain'})

    def test_pilot02_D5_a_row_the_table_does_not_hold_for_the_operation_is_refused_before_contact(self):
        cases = (('no such row', 'set_level', 'set_level.none', None, {}),
                 ('a row of another operation', 'set_level', 'sleep.ok', None, {}),
                 ('no table', 'set_level', 'set_level.ok', False, {}))
        for name, operation, identifier, table, more in cases:
            with self.subTest(case=name):
                result = self.call(Firmware(), operation, identifier, table=table, parameters={'level': 40}, **more)
                self.assertEqual((result['ok'], result['transport_open_attempted'], self.seen), (False, False, []),
                                 result)
                self.assertEqual(result['row']['id'], identifier)
                self.assertIn('refused', result['row'])

    def test_pilot02_D6_a_refusal_row_of_a_read_is_tested_and_the_devices_no_agrees_with_it(self):
        result = self.call(Firmware(mode=3), 'read_level', 'read_level.running')
        self.assertFalse(result['ok'], result)
        self.assertEqual({key: result['row'][key] for key in ('id', 'condition', 'answer', 'mark')},
                         {'id': 'read_level.running', 'condition': 'met', 'answer': 'rejects', 'mark': 'agreed'})
        self.assertTrue(result['transcript'][-1]['device_rejected'])

    def test_pilot02_D7_a_read_that_succeeds_where_its_row_says_rejects_marks_the_row_differed(self):
        result = self.call(Firmware(mode=3, faults=('answers while running',)), 'read_level', 'read_level.running')
        self.assertTrue(result['ok'], result)
        self.assertEqual((result['row']['answer'], result['row']['mark']), ('accepts', 'differed'))

    def test_pilot02_D8_a_row_behind_an_unobservable_one_is_sent_and_the_other_rows_answer_is_not_held_against_it(self):
        table = live_behaviour()
        table['operations']['set_level']['rows'].insert(0, row(
            'set_level.locked', 'rejects', [['SET FAIL']], when={'unobservable': 'the lock flag at 0x20000010'},
            parameters={'level': 40}))
        for name, faults, answer, mark, predicted in (('unlocked', (), 'accepts', 'agreed', None),
                                                      ('locked', ('locked',), 'rejects', None, ['set_level.locked'])):
            with self.subTest(device=name):
                result = self.call(Firmware(faults=faults), 'set_level', 'set_level.ok', table=table,
                                   parameters={'level': 40})
                report = result['row']
                self.assertEqual((report['condition'], report['answer'], report['mark'], report.get('predicted_by')),
                                 ('not_observed', answer, mark, predicted), result)

    def latch(self, firmware, name, *, table=None, **more):
        return self.call(firmware, 'set_level', name, table=table or latch_behaviour(), model=latch_model(),
                         parameters={'level': 40}, **more)['row']

    def test_unobserved01_A1_a_hidden_condition_that_was_not_established_leaves_the_row_unmarked(self):
        # The latch is not set, so the device does what `set_level.ok` says: the call says nothing about `.armed`.
        report = self.latch(LatchFirmware(), 'set_level.armed')
        self.assertEqual((report['condition'], report['answer'], report['mark']), ('not_observed', 'accepts', None))
        self.assertEqual(report['unobserved'], [{'row': 'set_level.armed', 'unobservable': LATCH}])
        self.assertEqual([effect['agreed'] for effect in report['effects']], [True, False])
        # The row that gives the device's answer is named, so the call reads as an answer of the table.
        self.assertEqual(report.get('predicted_by'), ['set_level.ok'])

    def test_unobserved01_A2_a_hidden_condition_that_was_established_marks_the_row_agreed(self):
        report = self.latch(LatchFirmware(armed=True), 'set_level.armed')
        self.assertEqual((report['condition'], report['mark']), ('not_observed', 'agreed'))
        self.assertNotIn('unobserved', report)

    def test_unobserved01_A4_another_answer_that_a_later_row_gives_is_predicted_by_it(self):
        # While running the firmware rejects the request, as `set_level.running`, behind the named row, says.
        report = self.latch(LatchFirmware(mode=3), 'set_level.armed', table=latch_behaviour(armed_first=True))
        self.assertEqual((report['condition'], report['answer'], report['mark']), ('not_observed', 'rejects', None))
        self.assertEqual(report['predicted_by'], ['set_level.running'])
        self.assertEqual(report['unobserved'], [{'row': 'set_level.armed', 'unobservable': LATCH}])

    def test_unobserved01_A5_an_answer_that_no_row_which_may_apply_gives_still_marks_the_row_differed(self):
        # Neither `set_level.armed` nor `set_level.ok` says the firmware rejects level 40 outside running.
        report = self.latch(LatchFirmware(faults=('locked',)), 'set_level.armed')
        self.assertEqual((report['condition'], report['answer'], report['mark']), ('not_observed', 'rejects', 'differed'))
        self.assertNotIn('unobserved', report)

    def test_unobserved01_A6_an_effect_that_a_row_passed_as_hidden_explains_leaves_the_named_row_unmarked(self):
        # The latch is set, so the device does what `set_level.armed`, in front of the named row, says.
        report = self.latch(LatchFirmware(armed=True), 'set_level.ok', table=latch_behaviour(plain_mode=0))
        self.assertEqual((report['condition'], report['answer'], report['mark']), ('not_observed', 'accepts', None))
        self.assertEqual(report['unobserved'], [{'row': 'set_level.armed', 'unobservable': LATCH}])
        self.assertEqual(report.get('predicted_by'), ['set_level.armed'])

    def test_unobserved01_A7_a_state_read_that_failed_is_named_as_the_condition_not_observed(self):
        table = latch_behaviour()
        rows = table['operations']['set_level']['rows']
        del rows[-2]['when']['unobservable']
        rows[-2]['when']['state'] = [{'observation': LEVEL, 'operator': 'eq', 'expected': 20}]
        report = self.latch(LatchFirmware(faults=('level query fails',)), 'set_level.armed', table=table)
        self.assertEqual((report['condition'], report['mark']), ('not_observed', None))
        (hidden,) = report['unobserved']
        self.assertEqual((hidden['row'], hidden['observation']), ('set_level.armed', LEVEL))
        self.assertTrue(hidden['error'])

    def test_unobserved01_A8_the_rows_that_may_apply_instead_are_read_before_the_request_is_sent(self):
        self.latch(LatchFirmware(mode=3), 'set_level.armed', table=latch_behaviour(armed_first=True))
        self.assertIn(b'MODE?', self.seen)
        self.assertLess(self.seen.index(b'MODE?'), self.seen.index(b'SET 40'), self.seen)

    def test_unobserved01_A9_the_hidden_condition_of_a_later_row_that_may_apply_is_listed_too(self):
        # The named row and the row behind it both hold a condition the device cannot show; the device rejects, as
        # the second says.
        lock = 'the lock flag at 0x20000010'
        table = latch_behaviour(armed_first=True)
        table['operations']['set_level']['rows'].insert(1, row(
            'set_level.locked', 'rejects', [['SET FAIL']], when={'unobservable': lock}, parameters={'level': 40}))
        report = self.latch(LatchFirmware(faults=('locked',)), 'set_level.armed', table=table)
        self.assertEqual((report['condition'], report['mark'], report.get('predicted_by')),
                         ('not_observed', None, ['set_level.locked']))
        self.assertEqual(report['unobserved'], [{'row': 'set_level.armed', 'unobservable': LATCH},
                                                {'row': 'set_level.locked', 'unobservable': lock}])

    def test_unobserved01_A10_a_row_whose_own_effects_read_back_otherwise_does_not_explain_the_device(self):
        # The faulty build stores one more than the level it was given. Every row that may have applied says the
        # level becomes 40, so none of them explains the 41 read back: the table is wrong whichever applied.
        for name, named, table in (('the named row is hidden', 'set_level.armed', latch_behaviour()),
                                   ('a row before it is hidden', 'set_level.ok', latch_behaviour(plain_mode=0))):
            with self.subTest(case=name):
                report = self.latch(LatchFirmware(faults=('stores one more',)), named, table=table)
                self.assertEqual((report['condition'], report['answer'], report['mark']),
                                 ('not_observed', 'accepts', 'differed'), report)
                self.assertNotIn('unobserved', report)
                self.assertNotIn('predicted_by', report)

    def test_pilot02_D9_a_probe_run_naming_a_row_runs_one_sample_and_writes_its_record_only_when_sent(self):
        sent = self.call(Firmware(), 'set_level', 'set_level.ok', tool='probe_run', parameters={'level': 40}, n=3)
        self.assertEqual((sent['ok'], len(sent['results']), sent['row']['mark'], self.records),
                         (True, 1, 'agreed', ['interface-1.json']), sent)
        held = self.call(Firmware(mode=3), 'set_level', 'set_level.ok', tool='probe_run', parameters={'level': 40})
        self.assertEqual((held['ok'], held['results'], held['transport_open_attempted'], self.records),
                         (False, [], False, []), held)
        self.assertEqual((held['error_code'], held['row']['holds']), ('condition_not_met', 'set_level.running'))

    def test_pilot02_D19_a_row_behind_one_that_is_not_valid_is_not_sent(self):
        # The firmware stops at the first row that holds. A row that is not valid cannot be tested for that, so a row
        # after it is not sent; rows before it are tested as ever.
        table = live_behaviour()
        del table['operations']['set_level']['rows'][0]['description']    # `set_level.running`, in front of the rest.
        del table['operations']['read_level']['rows'][1]['description']   # `read_level.ok`, behind `.running`.
        result = self.call(Firmware(mode=3), 'set_level', 'set_level.ok', table=table, parameters={'level': 40})
        self.assertEqual(result['row']['id'], 'set_level.ok')
        self.assertIn('operations.set_level.rows.0', result['row']['refused'])
        self.assertEqual(self.seen, [])
        before = self.call(Firmware(mode=3), 'read_level', 'read_level.running', table=table)
        self.assertEqual((before['row']['condition'], before['row']['mark']), ('met', 'agreed'), before)

    def test_pilot02_D10_a_row_is_tested_on_a_live_call_never_on_a_replay(self):
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            folder = root / 'model'
            folder.mkdir()
            (folder / 'model.json').write_text(json.dumps(dimmer()), encoding='utf-8')
            (folder / 'behaviour.json').write_text(json.dumps(live_behaviour()), encoding='utf-8')
            (root / 'replay.json').write_text('{}', encoding='utf-8')
            result = call_tool('interface_execute', {'run_dir': str(root / 'run'), 'model_dir': str(folder),
                                                     'operation': 'read_level', 'row': 'read_level.ok',
                                                     'replay': str(root / 'replay.json')})
        self.assertEqual((result['ok'], result['transport_open_attempted']), (False, False), result)
        self.assertIn('replay', result['row']['refused'])

    def test_pilot02_D11_the_device_tools_advertise_the_row_argument(self):
        from generative_driver.toolkit import list_tools
        tools = {tool['name']: tool for tool in list_tools()}
        for name in ('interface_execute', 'probe_run'):
            with self.subTest(tool=name):
                self.assertIn('row', tools[name]['inputSchema']['properties'])
                self.assertIn('behaviour.json', tools[name]['description'])


class UnnamedCallTests(unittest.TestCase):
    """A device call that names no row: when the device rejects the request or stays silent, the tool says which rows
    of the table predict that answer for the call's parameters (part F)."""

    call = RowCallTests.call

    def test_pilot02_F1_a_rejection_or_silence_a_row_behind_a_state_test_predicts_is_named_with_its_rows(self):
        for tool in ('interface_execute', 'probe_run'):
            for operation, parameters, predicted in (
                    ('set_level', {'level': 40}, {'answer': 'rejects', 'rows': ['set_level.running']}),
                    ('sleep', {}, {'answer': 'silent', 'rows': ['sleep.running']})):
                with self.subTest(tool=tool, operation=operation):
                    result = self.call(Firmware(mode=3), operation, None, tool=tool, parameters=parameters)
                    self.assertFalse(result['ok'], result)
                    self.assertEqual(result.get('predicted'), predicted, result)
                    self.assertNotIn(b'MODE?', self.seen)    # No row was named, so no condition is read.

    def test_pilot02_F2_a_rejection_no_row_gives_for_the_calls_parameters_is_not_predicted(self):
        table = live_behaviour()
        del table['operations']['set_level']['rows'][0]    # Only a level below 10 is refused now.
        result = self.call(Firmware(faults=('locked',)), 'set_level', None, table=table, parameters={'level': 40})
        self.assertFalse(result['ok'], result)
        self.assertNotIn('predicted', result)
        low = self.call(Firmware(), 'set_level', None, table=table, parameters={'level': 5})
        self.assertEqual(low.get('predicted'), {'answer': 'rejects', 'rows': ['set_level.low']}, low)

    def test_pilot02_F3_a_row_that_surely_holds_ends_the_search_as_the_firmware_would_stop_there(self):
        table = live_behaviour()
        rows = table['operations']['set_level']['rows']
        rows[1] = row('set_level.small', 'accepts', [['SET DONE']], parameters={'level': 9},
                      when={'input': [{'parameter': 'level', 'operator': 'lt', 'value': 10}]})
        rows.insert(2, row('set_level.locked', 'rejects', [['SET FAIL']], parameters={'level': 40},
                           when={'unobservable': 'the lock flag at 0x20000010'}))
        del rows[0]
        small = self.call(Firmware(), 'set_level', None, table=table, parameters={'level': 5})
        self.assertFalse(small['ok'], small)
        self.assertNotIn('predicted', small)    # The table says a small level is accepted before the lock is tested.
        locked = self.call(Firmware(faults=('locked',)), 'set_level', None, table=table, parameters={'level': 40})
        self.assertEqual(locked.get('predicted'), {'answer': 'rejects', 'rows': ['set_level.locked']}, locked)

    def test_pilot02_F13_a_rejection_only_a_row_that_never_applies_gives_is_not_predicted(self):
        # The table accepts any mode but 4 before it tests for mode 3, so the row that rejects in mode 3 never applies:
        # the device's rejection is not an answer the table gives.
        table = live_behaviour()
        table['operations']['set_level']['rows'].insert(0, row(
            'set_level.first', 'accepts', [['SET DONE']], parameters={'level': 40},
            when={'state': [{'observation': MODE, 'operator': 'ne', 'expected': 4}]}))
        result = self.call(Firmware(mode=3), 'set_level', None, table=table, parameters={'level': 40})
        self.assertFalse(result['ok'], result)
        self.assertNotIn('predicted', result)

    def test_pilot02_F14_a_rejection_a_row_gives_only_for_other_parameters_is_not_predicted(self):
        # At level 40 the table accepts in mode 3 before it reaches the row that rejects in mode 3, so that row cannot
        # be the one that answered this call. At another level it can.
        table = live_behaviour()
        table['operations']['set_level']['rows'].insert(0, row(
            'set_level.held', 'accepts', [['SET DONE']], parameters={'level': 40},
            when={'input': [{'parameter': 'level', 'operator': 'eq', 'value': 40}],
                  'state': [{'observation': MODE, 'operator': 'eq', 'expected': 3}]}))
        held = self.call(Firmware(mode=3), 'set_level', None, table=table, parameters={'level': 40})
        self.assertFalse(held['ok'], held)
        self.assertNotIn('predicted', held)
        other = self.call(Firmware(mode=3), 'set_level', None, table=table, parameters={'level': 50})
        self.assertEqual(other.get('predicted'), {'answer': 'rejects', 'rows': ['set_level.running']}, other)

    def test_pilot02_F4_a_call_without_a_table_or_one_the_device_accepts_predicts_nothing(self):
        refused = self.call(Firmware(mode=3), 'set_level', None, table=False, parameters={'level': 40})
        self.assertFalse(refused['ok'], refused)
        self.assertNotIn('predicted', refused)
        accepted = self.call(Firmware(), 'set_level', None, parameters={'level': 40})
        self.assertTrue(accepted['ok'], accepted)
        self.assertNotIn('predicted', accepted)


if __name__ == '__main__':
    unittest.main()
