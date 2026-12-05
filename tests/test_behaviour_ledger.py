"""The behaviour ledger the configurator computes from its own records (pilot ticket 02, part E): which rows of a
model's behaviour table are listed, implemented and checked on the device. Made-up rows only."""
import copy
import unittest


def checked(**more):
    """A `behaviour_check` result of the kit tool for a made-up dimmer: two rows of a write and one of a read."""
    return {'ok': True, 'defects': [], 'table': {'name': 'behaviour.json', 'sha256': 'table-1'},
            'model_sha256': 'model-1', 'rows': [
                {'id': 'set_level.running', 'operation': 'set_level', 'answer': 'rejects', 'implemented': True},
                {'id': 'set_level.ok', 'operation': 'set_level', 'answer': 'accepts', 'implemented': True},
                {'id': 'read_level.busy', 'operation': 'read_level', 'answer': 'rejects', 'implemented': False,
                 'reason': 'with the row\'s replies the driver accepts'}], **more}


def sent(identifier, mark, condition='met'):
    return {'id': identifier, 'condition': condition, 'answer': 'accepts', 'mark': mark, 'readings': [], 'effects': []}


def marks(ledger):
    return {row['id']: row['checked'] for row in ledger['rows']}


class LedgerTests(unittest.TestCase):
    def start(self, *args, **kwargs):
        from generative_driver import behaviour_ledger
        return behaviour_ledger.start(*args, **kwargs)

    def mark(self, ledger, dispatch, report):
        from generative_driver import behaviour_ledger
        behaviour_ledger.mark(ledger, dispatch, report)

    def test_pilot02_E1_a_ledger_starts_with_every_listed_row_untested_and_names_what_it_was_checked_against(self):
        ledger = self.start(checked(), writes={'set_level'})
        self.assertEqual((ledger['table'], ledger['model_sha256']),
                         ({'name': 'behaviour.json', 'sha256': 'table-1'}, 'model-1'))
        self.assertEqual(ledger['rows'], [
            {'id': 'set_level.running', 'operation': 'set_level', 'answer': 'rejects', 'implemented': True,
             'checked': 'not_tested', 'reason': 'would leave a write uncertain'},
            {'id': 'set_level.ok', 'operation': 'set_level', 'answer': 'accepts', 'implemented': True,
             'checked': 'not_tested'},
            {'id': 'read_level.busy', 'operation': 'read_level', 'answer': 'rejects', 'implemented': False,
             'checked': 'not_tested'}])
        self.assertEqual(ledger['counts'], {'listed': 3, 'implemented': 2, 'agreed': 0, 'differed': 0, 'not_tested': 3, 'condition_not_met': 0, 'condition_not_observed': 0, 'unobservable_listed': 0})

    def test_pilot02_E2_a_model_without_a_table_has_no_ledger(self):
        missing = {'ok': False, 'defects': [{'where': 'behaviour.json', 'what': 'missing'}], 'rows': [],
                   'missing': True, 'model_sha256': 'model-1'}
        self.assertIsNone(self.start(missing))
        self.assertIsNone(self.start({'ok': False, 'error': 'behaviour_check was stopped', 'unfinished': 'timeout'}))

    def test_pilot02_E3_a_call_that_named_a_row_marks_it_with_its_dispatch(self):
        ledger = self.start(checked(), writes={'set_level'})
        self.mark(ledger, '41', sent('set_level.ok', 'agreed'))
        self.mark(ledger, '43', sent('set_level.ok', 'agreed', condition='not_observed'))
        self.assertEqual(ledger['rows'][1], {
            'id': 'set_level.ok', 'operation': 'set_level', 'answer': 'accepts', 'implemented': True,
            'checked': 'agreed', 'condition': 'not_observed', 'evidence_kind': 'live', 'dispatches': ['41', '43']})
        self.assertEqual(ledger['counts'], {'listed': 3, 'implemented': 2, 'agreed': 1, 'differed': 0, 'not_tested': 2, 'condition_not_met': 0, 'condition_not_observed': 0, 'unobservable_listed': 0})

    def test_pilot02_E4_a_row_that_differed_stays_differed_whatever_a_later_call_shows(self):
        ledger = self.start(checked(), writes={'set_level'})
        for dispatch, mark in (('41', 'agreed'), ('42', 'differed'), ('43', 'agreed')):
            self.mark(ledger, dispatch, sent('set_level.ok', mark))
        self.assertEqual((marks(ledger)['set_level.ok'], ledger['rows'][1]['dispatches']),
                         ('differed', ['41', '42', '43']))
        self.assertEqual(ledger['counts']['differed'], 1)

    def test_pilot02_E5_a_condition_that_was_not_met_is_recorded_and_never_replaces_a_mark_the_device_gave(self):
        ledger = self.start(checked(), writes={'set_level'})
        unmet = {'id': 'read_level.busy', 'condition': 'not_met', 'holds': 'read_level.ok', 'readings': []}
        self.mark(ledger, '44', unmet)
        busy = ledger['rows'][2]
        self.assertEqual((busy['checked'], busy['condition'], busy['dispatches']),
                         ('condition_not_met', 'not_met', ['44']))
        self.assertEqual(ledger['counts']['not_tested'], 3)    # Neither agreed nor differed: still not tested.
        self.mark(ledger, '45', sent('read_level.busy', 'agreed'))
        self.mark(ledger, '46', unmet)
        self.assertEqual((marks(ledger)['read_level.busy'], ledger['rows'][2]['condition']), ('agreed', 'met'))

    def unconfirmed(self, identifier='set_level.ok'):
        """The report of a call the device could not confirm (`interface_runtime.behaviour.row_call`)."""
        return {**sent(identifier, None, condition='not_observed'),
                'unobserved': [{'row': identifier, 'unobservable': 'the armed latch'}]}

    def test_unobserved01_B1_a_call_the_device_could_not_confirm_is_recorded_and_the_row_stays_untested(self):
        from generative_driver import behaviour_ledger
        ledger = self.start(checked(), writes={'set_level'})
        self.mark(ledger, '51', self.unconfirmed())
        row = ledger['rows'][1]
        self.assertEqual((row['checked'], row.get('condition'), row.get('dispatches')),
                         ('condition_not_observed', 'not_observed', ['51']))
        self.assertEqual(ledger['counts'], {'listed': 3, 'implemented': 2, 'agreed': 0, 'differed': 0, 'not_tested': 3,
                                            'condition_not_met': 0, 'condition_not_observed': 1,
                                            'unobservable_listed': 0})
        self.assertIn('condition could not be observed: set_level.ok', behaviour_ledger.untested(ledger))

    def test_unobserved01_B2_a_call_the_device_could_not_confirm_never_replaces_a_mark_the_device_gave(self):
        for mark in ('agreed', 'differed'):
            with self.subTest(mark=mark):
                ledger = self.start(checked(), writes={'set_level'})
                self.mark(ledger, '41', sent('set_level.ok', mark))
                self.mark(ledger, '51', self.unconfirmed())
                self.assertEqual((marks(ledger)['set_level.ok'], ledger['rows'][1]['condition']), (mark, 'met'))

    def test_unobserved01_B3_the_newer_of_not_met_and_not_observed_is_the_one_recorded(self):
        ledger = self.start(checked(), writes={'set_level'})
        unmet = {'id': 'set_level.ok', 'condition': 'not_met', 'holds': 'set_level.running', 'readings': []}
        self.mark(ledger, '51', self.unconfirmed())
        self.mark(ledger, '52', unmet)
        self.assertEqual(marks(ledger)['set_level.ok'], 'condition_not_met')
        self.mark(ledger, '53', self.unconfirmed())
        self.assertEqual((marks(ledger)['set_level.ok'], ledger['rows'][1]['dispatches']),
                         ('condition_not_observed', ['51', '52', '53']))

    def test_pilot02_E6_a_refused_row_and_a_call_that_showed_no_answer_leave_the_row_untested(self):
        ledger = self.start(checked(), writes={'set_level'})
        before = copy.deepcopy(ledger)
        self.mark(ledger, '47', {'id': 'set_level.running', 'refused': 'would leave a write uncertain'})
        self.mark(ledger, '48', {**sent('set_level.ok', None), 'predicted_by': ['set_level.running']})
        self.mark(ledger, '49', sent('no.such.row', 'agreed'))
        self.mark(ledger, '50', 'not a report')
        self.assertEqual(ledger, before)

    def test_pilot02_E7_marks_carry_to_a_stage_with_the_same_model_and_table_and_reset_for_any_other(self):
        probe = self.start(checked(), writes={'set_level'})
        self.mark(probe, '41', sent('set_level.ok', 'agreed'))
        ground = self.start(checked(), writes={'set_level'}, previous=probe)
        self.assertEqual(ground, probe)
        self.assertIsNot(ground['rows'][1]['dispatches'], probe['rows'][1]['dispatches'])
        for change in ({'model_sha256': 'model-2'}, {'table': {'name': 'behaviour.json', 'sha256': 'table-2'}}):
            with self.subTest(change=change):
                repaired = self.start(checked(**change), writes={'set_level'}, previous=probe)
                self.assertEqual(set(marks(repaired).values()), {'not_tested'})
                self.assertNotIn('dispatches', repaired['rows'][1])

    def test_pilot02_E8_the_rows_left_untested_are_one_question_naming_each_with_its_reason(self):
        from generative_driver import behaviour_ledger
        ledger = self.start(checked(), writes={'set_level'})
        self.mark(ledger, '41', sent('set_level.ok', 'agreed'))
        self.mark(ledger, '44', {'id': 'read_level.busy', 'condition': 'not_met', 'holds': None, 'readings': []})
        question = behaviour_ledger.untested(ledger)
        self.assertIn('no call tested: set_level.running (would leave a write uncertain)', question)
        self.assertIn('condition was not met: read_level.busy', question)
        self.assertNotIn('set_level.ok', question)
        self.mark(ledger, '45', sent('set_level.running', 'agreed'))
        self.mark(ledger, '46', sent('read_level.busy', 'agreed'))
        self.assertIsNone(behaviour_ledger.untested(ledger))
        self.assertIsNone(behaviour_ledger.untested(None))


    def test_ledger01_H1_each_hidden_kind_is_counted_once_and_not_tested_keeps_its_sum(self):
        rows = [{'id': 'x.' + value, 'operation': 'x', 'answer': 'accepts', 'implemented': True, 'checked': value}
                for value in ('agreed', 'differed', 'condition_not_met', 'condition_not_observed', 'not_tested')]
        from generative_driver import behaviour_ledger
        self.assertEqual(behaviour_ledger.counts(rows), {
            'listed': 5, 'implemented': 5, 'agreed': 1, 'differed': 1, 'not_tested': 3,
            'condition_not_met': 1, 'condition_not_observed': 1, 'unobservable_listed': 0})

    def hidden(self):
        """A check whose `set_level.ok` row has a condition no read operation reports."""
        result = checked()
        result['rows'][1] = {**result['rows'][1], 'unobservable': 'the armed latch'}
        return result

    def test_ledger01_H2_a_row_with_an_unobservable_condition_counts_whatever_its_mark(self):
        ledger = self.start(self.hidden(), writes={'set_level'})
        self.assertIs(ledger['rows'][1]['unobservable'], True)    # The marker, not the table's text.
        self.assertEqual(ledger['counts']['unobservable_listed'], 1)
        for dispatch, report in (('51', self.unconfirmed()), ('52', sent('set_level.ok', 'agreed')),
                                 ('53', sent('set_level.ok', 'differed'))):
            self.mark(ledger, dispatch, report)
            self.assertEqual(ledger['counts']['unobservable_listed'], 1, marks(ledger)['set_level.ok'])
        repaired = self.start(self.hidden(), writes={'set_level'}, previous=ledger)
        self.assertEqual((repaired['counts']['unobservable_listed'], repaired['counts']['differed']), (1, 1))

    def test_ledger01_H3_the_question_names_rows_not_observed_apart_from_rows_no_call_named(self):
        from generative_driver import behaviour_ledger
        ledger = self.start(self.hidden(), writes={'set_level'})
        self.mark(ledger, '51', self.unconfirmed())
        self.mark(ledger, '52', {'id': 'read_level.busy', 'condition': 'not_met', 'holds': None, 'readings': []})
        self.assertEqual(behaviour_ledger.untested(ledger),
                         'Behaviour rows not tested on the device: no call tested: set_level.running (would leave a '
                         'write uncertain); condition was not met: read_level.busy; condition could not be observed: '
                         'set_level.ok. Of these, rows whose condition no read operation reports (unobservable): '
                         'set_level.ok')

class ChangesTests(unittest.TestCase):
    def table(self, **operations):
        row = lambda identifier, answer='accepts': {'id': identifier, 'when': {}, 'answer': answer}
        rows = {'set_level': [row('set_level.running', 'rejects'), row('set_level.ok')], 'sleep': [row('sleep.ok')]}
        rows.update(operations)
        return {'schema': 'interface-behaviour/1',
                'operations': {name: {'rows': listed} for name, listed in rows.items()}}

    def test_pilot02_E9_a_repaired_table_lists_the_rows_added_removed_and_changed(self):
        from generative_driver import behaviour_ledger
        row = lambda identifier, answer='accepts': {'id': identifier, 'when': {}, 'answer': answer}
        repaired = self.table(set_level=[row('set_level.ok')], sleep=[row('sleep.ok', 'silent'), row('sleep.late')])
        self.assertEqual(behaviour_ledger.changes(self.table(), repaired),
                         {'added': ['sleep.late'], 'removed': ['set_level.running'], 'changed': ['sleep.ok'],
                          'moved': []})
        self.assertEqual(behaviour_ledger.changes(self.table(), self.table()),
                         {'added': [], 'removed': [], 'changed': [], 'moved': []})

    def test_pilot02_E14_a_repaired_table_lists_the_rows_it_moved_among_those_it_kept(self):
        # The first row that holds applies, so an order that changed is a change, though no row did. A row added or
        # removed moves no other.
        from generative_driver import behaviour_ledger
        row = lambda identifier, answer='accepts': {'id': identifier, 'when': {}, 'answer': answer}
        kept = [row('set_level.running', 'rejects'), row('set_level.low', 'rejects'), row('set_level.ok')]
        before = self.table(set_level=kept)
        moved = self.table(set_level=[kept[2], kept[0], kept[1]])
        self.assertEqual(behaviour_ledger.changes(before, moved),
                         {'added': [], 'removed': [], 'changed': [], 'moved': ['set_level.ok']})
        grown = self.table(set_level=[row('set_level.first'), kept[0], kept[2]])
        self.assertEqual(behaviour_ledger.changes(before, grown),
                         {'added': ['set_level.first'], 'removed': ['set_level.low'], 'changed': [], 'moved': []})

    def test_pilot02_E10_a_table_that_is_missing_or_unreadable_counts_as_no_rows(self):
        from generative_driver import behaviour_ledger
        self.assertEqual(behaviour_ledger.changes(None, self.table()),
                         {'added': ['set_level.running', 'set_level.ok', 'sleep.ok'], 'removed': [], 'changed': [],
                          'moved': []})
        self.assertEqual(behaviour_ledger.changes(self.table(), {'operations': 'nonsense'})['removed'],
                         ['set_level.running', 'set_level.ok', 'sleep.ok'])


if __name__ == '__main__':
    unittest.main()
