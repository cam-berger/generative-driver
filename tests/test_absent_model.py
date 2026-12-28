"""An interpretation that leaves no model starts a repair (run-faults ticket 06), and what that repair starts from
(ticket 08).

A worker that ran and left no `model.json` behind an intact seal is a difference the configurator found in the
model, as a model it cannot validate is: the run goes back to interpretation while repairs remain, and no probe
worker is launched before it. A `model.json` that names no operation is no model either. Both paths are run here: a
run on a device a client supplies, and a generic run on the binding an operator names, which is the path a physical
device takes, with a firmware and without one.

In-process runs with scripted workers, on the hand-written gauge and on a canned line device. No model, no Codex,
no emulator and no hardware.
"""
import functools
import json
import tempfile
import unittest
from pathlib import Path

from generative_driver import unfinished_round
from generative_driver.integrity import IntegrityError
from input_path_fixtures import RunCase, sha256
from interface_runtime.package import the_driver, verify_package
from line_device import line_device
from test_input_paths import FIRMWARE, emit, hand_on, model, probe_each
from test_supplied_runs import CATALOG, WORKERS, ScriptedCase, gauge_model

MISSING = {'source': 'model_contract', 'model': {'name': 'model.json', 'sha256': None},
           'defects': [{'where': 'model.json', 'what': 'missing'}]}
NO_OPERATION = {**MISSING, 'defects': [{'where': 'model.json', 'what': 'names no operation'}]}
STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')


def from_attempt(first, write, seen):
    """An interpret worker that leaves nothing before its `first` launch and from then on does `write`. Each launch's
    feedback, the JSON of the first file named like a list of defects in its workspace, is kept in `seen`."""
    def work(worker):
        given = [path for path in sorted(worker.workspace.rglob('*')) if path.name.lower() == 'defects.json']
        seen.append(json.loads(given[0].read_text(encoding='utf-8')) if given else None)
        if len(seen) >= first:
            write(worker)
    return work


def one_wrong(right, asked='Z\n'):
    """The model `right` with its last operation sending `asked`, which the device answers with an error."""
    wrong = json.loads(json.dumps(right))
    [step] = wrong['operations'][list(wrong['operations'])[-1]]['steps']
    step['tx'] = [{'text': asked}]
    return wrong


class AbsentModelCase:
    """What the paths share: `run_path(script, **params)` runs the path's run with the workers of `script` in place of
    its own, and `right(worker)` is the interpret worker that writes the model of the path's device, `written`."""

    def absent(self, first, **params):
        """The result of a run whose interpret workers write a model from their `first` launch on. `launched` and
        `fed` are then that run's alone."""
        self.fed = []
        return self.run_path({'interpret': from_attempt(first, self.right, self.fed)}, **params)

    def rounds(self, *writes, **params):
        """The result of a run whose interpret workers do `writes` in turn, the last of them for each later one, and
        whose probe runs each operation. `found` then holds what each interpret worker got: the text of each file in
        its workspace by name, and its prompt."""
        self.found = []

        def interpret(worker):
            self.found.append(({path.relative_to(worker.workspace).as_posix(): path.read_text(encoding='utf-8')
                                for path in worker.workspace.rglob('*') if path.suffix in ('.json', '.md')},
                               worker.request.prompt))
            writes[min(len(self.found), len(writes)) - 1](worker)
        return self.run_path({'interpret': interpret, 'probe': self.probe_all}, **params)

    def one_wrong(self, worker, **asked):
        self.right(worker)
        worker.write('model.json', one_wrong(self.written(), **asked))

    def no_model(self, worker):
        worker.write('NOTES.md', 'Stopped in round %d.\n' % len(self.found))

    def no_operation(self, worker):
        worker.write('model.json', {**self.written(), 'operations': {}, 'provenance': []})
        self.no_model(worker)

    def context(self, number):
        return json.loads(self.found[number][0]['REPAIR_CONTEXT.json'])

    def feedback(self, number):
        return json.loads(self.found[number][0][self.context(number)['feedback']])

    def models(self, number):
        """The folder and the operations of each earlier model in the workspace of the interpret worker `number`."""
        return {name.removesuffix('model.json'): json.loads(text)['operations']
                for name, text in self.found[number][0].items() if name.split('/')[-1] == 'model.json'}

    def test_08_A8_a_round_whose_model_names_no_operation_starts_a_repair_before_any_probe_worker(self):
        result = self.rounds(self.no_operation, self.right)
        self.assertEqual(self.stages_launched()[:4], ['acquire', 'interpret', 'interpret', 'probe'], result['reason'])
        first, second = self.handoffs(result, 'interpret')
        noted, went_on = (handoff['notes']['inline'] for handoff in (first, second))
        self.assertEqual(noted['configurator']['device_diff'], [NO_OPERATION])
        self.assertEqual(noted['outcome'], {'kind': 'revise', 'reason': 'Interpretation left no model'})
        self.assertEqual(went_on['outcome']['kind'], 'advance')
        # The file is not handed on, and the notes say why.
        self.assertEqual(first['artifacts'], [])
        [dropped] = noted['configurator']['dropped_artifacts']
        self.assertEqual((Path(dropped['path']).name, dropped['reason']), ('model.json', 'names no operation'))
        self.assertIn('model.json names no operation', [check.get('reason') for check in
                                                        noted['configurator']['checks']])

    def test_08_A9_without_an_earlier_model_the_next_round_is_given_none_and_told_where_to_start_instead(self):
        for name, unfinished in (('no operation', self.no_operation), ('no file', self.no_model)):
            with self.subTest(left=name):
                self.rounds(unfinished, self.right)
                files, prompt = self.found[1]
                self.assertEqual((self.models(1), self.context(1)['start']), ({}, None))
                self.assertIn('The previous round ended without a usable model. Start from the ' + self.source + '.',
                              files['REPAIR_CONTEXT.json'])
                for where, text in (('context', files['REPAIR_CONTEXT.json']), ('prompt', prompt),
                                    ('brief', files['BRIEF.md'])):
                    self.assertNotIn('latest candidate', text, where)
                self.assertNotIn('previous-model/', files['REPAIR_CONTEXT.json'])

    def test_08_A10_after_a_model_with_operations_that_model_is_the_start_and_what_the_device_showed_stays(self):
        self.rounds(self.one_wrong, self.no_operation, self.right)
        second, third = self.context(1), self.context(2)
        self.assertEqual(self.models(2)[third['start']], one_wrong(self.written())['operations'])
        self.assertEqual(third['start'], second['start'])
        self.assertIn('Start from ' + third['start'], self.found[2][0]['REPAIR_CONTEXT.json'])
        self.assertIn('The previous round ended without a usable model.', self.found[2][0]['REPAIR_CONTEXT.json'])
        self.assertNotIn('without a usable model', self.found[1][0]['REPAIR_CONTEXT.json'])
        self.assertEqual({entry['source'] for entry in self.feedback(1)}, {'probe_run'})
        self.assertEqual(self.feedback(2), [NO_OPERATION, *self.feedback(1)])

    def test_08_A10_of_two_models_with_operations_the_newer_is_the_start(self):
        self.rounds(self.one_wrong, functools.partial(self.one_wrong, asked='Y\n'), self.right)
        self.assertEqual(self.models(2)[self.context(2)['start']], one_wrong(self.written(), 'Y\n')['operations'])

    def test_08_A11_rounds_without_operations_until_the_budget_is_spent_cost_the_run_no_earlier_model(self):
        result = self.rounds(self.one_wrong, self.no_operation)
        self.assertEqual(self.stages_launched(), ['acquire', 'interpret', 'probe', 'interpret', 'interpret', 'probe',
                                                  'ground', 'emit', 'reuse'], result['reason'])
        [package] = [artifact for handoff in self.handoffs(result, 'emit') for artifact in handoff['artifacts']]
        self.assertEqual(the_driver(verify_package(package['path']))[1]['operations'],
                         one_wrong(self.written())['operations'])

    def test_08_A12_the_notes_of_the_unfinished_round_go_on_as_its_claims_and_hide_no_older_model(self):
        result = self.rounds(self.one_wrong, self.no_operation, self.right)
        context = self.context(2)
        self.assertEqual(self.found[2][0][context['unfinished_notes']], 'Stopped in round 2.\n')
        self.assertIn('claims', context['unfinished_notes_meaning'])
        self.assertIn(context['start'], self.models(2))
        self.assertEqual(self.handoffs(result, 'interpret')[1]['artifacts'], [])
        # A round that left a model has its notes beside it.
        self.assertNotIn('unfinished_notes', self.context(1))

    def stages_launched(self):
        return [request.stage for request, _ in self.launched]

    def notes(self, result, stage):
        return [handoff['notes']['inline'] for handoff in result['accepted_handoffs'] if handoff['stage'] == stage]

    def assert_repaired_once_before_any_probe(self, result):
        # A1, A2: the difference is recorded with the interpretation, and the next worker is interpretation's.
        self.assertEqual(self.stages_launched()[:4], ['acquire', 'interpret', 'interpret', 'probe'], result['reason'])
        self.assertEqual([handoff['stage'] for handoff in result['accepted_handoffs']][:3],
                         ['acquire', 'interpret', 'interpret'])
        first, second = self.notes(result, 'interpret')
        self.assertEqual(first['configurator']['device_diff'], [MISSING])
        self.assertEqual(first['outcome'], {'kind': 'revise', 'reason': 'Interpretation left no model'})
        self.assertEqual(second['outcome']['kind'], 'advance')
        self.assertEqual((result['progress']['repairs'], result['progress']['revision']), (1, 1))
        # The first worker is told of no defect, and the repairing one of the missing model.
        self.assertEqual(self.fed, [None, [MISSING]])

    def assert_spent_like_a_run_that_repairs_nothing(self, spent, none):
        # A4, A5: with the budget spent the run goes on as a run with no budget does from its one interpretation.
        (spent, spent_stages), (none, none_stages) = spent, none
        self.assertEqual(spent_stages[:4], ['acquire', 'interpret', 'interpret', 'interpret'])
        self.assertEqual(none_stages[:2], ['acquire', 'interpret'])
        self.assertNotIn('interpret', none_stages[2:])
        self.assertEqual(spent_stages[4:], none_stages[2:])
        self.assertEqual([note['outcome']['kind'] for note in self.notes(spent, 'interpret')],
                         ['revise', 'revise', 'advance'])
        self.assertEqual(self.notes(spent, 'interpret')[-1]['outcome']['reason'],
                         'Repair budget exhausted; continuing with best revision')
        self.assertEqual([note['outcome'] for note in self.notes(none, 'interpret')],
                         [{'kind': 'advance', 'reason': 'Repair budget exhausted; continuing with best revision'}])
        self.assertEqual((spent['progress']['repairs'], none['progress']['repairs']), (2, 0))
        tail = lambda result: [(handoff['stage'], handoff['notes']['inline']['outcome'])
                               for handoff in result['accepted_handoffs'] if handoff['stage'] != 'interpret'][1:]
        self.assertEqual(tail(spent), tail(none))
        self.assertEqual((spent['status'], spent['outcome_category']), (none['status'], none['outcome_category']))


class SuppliedPathTests(AbsentModelCase, ScriptedCase):
    """A run on a device its client supplies: the hand-written gauge."""
    written, right, probe_all = staticmethod(gauge_model), staticmethod(WORKERS['interpret']), staticmethod(
        WORKERS['probe'])
    source = 'firmware'

    def run_path(self, script, **params):
        self.launched = []
        gauge = self.device('gauge-' + str(len(self.homes)), units={'gauge': 'percent'}, values={'gauge': 42},
                            conditions=CATALOG)
        return self.run_with({**WORKERS, **script}, **self.supplied(gauge, effects=['read', 'write'], **params))

    def test_06_A1_an_interpretation_that_leaves_no_model_is_repaired_before_any_probe(self):
        self.assert_repaired_once_before_any_probe(self.absent(2))

    def test_06_A3_the_model_of_the_second_attempt_goes_on_to_the_device_and_the_run_ends_as_any_other(self):
        result = self.absent(2)
        self.assertEqual(self.stages_launched(), ['acquire', 'interpret', 'interpret', 'probe', 'ground', 'emit',
                                                  'reuse'])
        [probe] = self.workers('probe')
        self.assertEqual([ran.get('ok') for ran in probe.probed], [True, True])
        self.assertEqual((result['status'], result['progress'].get('equivalence')), ('completed', 'pending'))

    def test_06_A4_A5_no_model_on_any_attempt_spends_the_budget_and_the_run_goes_on_as_before(self):
        spent = self.absent(99), self.stages_launched()
        self.assertEqual(self.fed, [None, [MISSING], [MISSING]])
        none = self.absent(99, max_revisions=0), self.stages_launched()
        self.assert_spent_like_a_run_that_repairs_nothing(spent, none)
        # As before: probe prepares nothing without a model, and no worker of it is launched.
        self.assertNotIn('probe', none[1])
        [skipped] = self.notes(none[0], 'probe')
        self.assertEqual(skipped['outcome'], {'kind': 'advance',
                                              'reason': 'Probe skipped: no interpreted model available'})


class GenericPathTests(AbsentModelCase, RunCase):
    """A generic run on the binding an operator names, the path a physical device takes: a canned line device."""
    written, probe_all, source = staticmethod(model), staticmethod(probe_each), 'firmware'

    @staticmethod
    def right(worker):
        hand_on(worker, model())

    @staticmethod
    def acquire(worker):
        for path in worker.task['inputs']:
            worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                        expected_sha256=sha256(Path(path).read_bytes()))

    @staticmethod
    def probe(worker):
        given = [Path(path) for path in worker.task['inputs'] if (Path(path) / 'model.json').is_file()]
        worker.probed = [worker.tool('probe_run', model_dir=str(folder), operation='identify', n=1)
                         for folder in given]

    def run_path(self, script, **params):
        self.probes, self.launched = [], []

        def probe(worker):
            self.probe(worker)
            self.probes.append(worker)
        with line_device({b'ID?': b'DEMO-42\n', b'T': b'T:21.5\n', b'Z': b'ERR\n', b'Y': b'ERR\n'}) as binding:
            return self.run_with({'acquire': self.acquire, 'probe': probe, 'emit': emit, **script}, binding=binding,
                                 inputs=self.inputs(), **params)

    def inputs(self):
        (self.root / 'firmware.bin').write_bytes(FIRMWARE)
        return {'firmware.bin': str(self.root / 'firmware.bin')}

    def test_06_A2_an_interpretation_that_leaves_no_model_is_repaired_before_any_probe_worker(self):
        self.assert_repaired_once_before_any_probe(self.absent(2))

    def test_06_A3_the_model_of_the_second_attempt_is_the_one_the_probe_worker_runs_on_the_device(self):
        result = self.absent(2)
        self.assertEqual([stage for stage in self.stages_launched() if stage in ('interpret', 'probe')],
                         ['interpret', 'interpret', 'probe'])
        [probe] = self.probes
        self.assertEqual([ran.get('ok') for ran in probe.probed], [True], probe.probed)
        self.assertEqual(self.handoffs(result, 'probe')[0]['revision'], 1)

    def test_06_A4_A5_no_model_on_any_attempt_spends_the_budget_and_the_run_goes_on_as_before(self):
        spent = self.absent(99), self.stages_launched()
        self.assertEqual(self.fed, [None, [MISSING], [MISSING]])
        none = self.absent(99, max_revisions=0), self.stages_launched()
        self.assert_spent_like_a_run_that_repairs_nothing(spent, none)
        # As before: a probe worker is launched with the note that it has no model.
        self.assertEqual(none[1][2], 'probe')
        self.assertIn('No interpreted model available', self.notes(none[0], 'probe')[0]['open_questions'])

    def test_06_A6_an_interpretation_that_was_skipped_is_not_repaired(self):
        # Nothing is acquired and no device is bound, so no interpret worker runs: no worker could change why.
        result = self.run_with({})
        self.assertNotIn('interpret', self.stages_launched())
        [skipped] = self.notes(result, 'interpret')
        self.assertEqual((skipped['worker']['runtime_status'], skipped['outcome']['kind']), ('skipped', 'advance'))
        self.assertIsNone(skipped['configurator']['device_diff'])
        self.assertEqual((result['progress']['repairs'], result['progress']['revision']), (0, 0))


class DeviceFirstPathTests(AbsentModelCase, RunCase):
    """A generic run with no firmware, whose interpret worker writes the model from the operator's device."""
    written, probe_all, source = staticmethod(model), staticmethod(probe_each), 'device'
    right, run_path = staticmethod(GenericPathTests.right), GenericPathTests.run_path
    acquire = probe = staticmethod(lambda worker: None)

    def inputs(self):
        return {}

    def test_08_A13_a_device_first_repair_is_told_to_start_from_the_device(self):
        self.rounds(self.no_operation, self.right)
        files, prompt = self.found[1]
        self.assertIn('there is no firmware image', prompt)
        self.assertIn('Start from the device.', files['REPAIR_CONTEXT.json'])
        self.assertNotIn('Start from the firmware', files['REPAIR_CONTEXT.json'])
        self.assertIn('read `REPAIR_CONTEXT.json` first and start where it says', files['DEVICE_FIRST.md'])


class RuleTests(unittest.TestCase):

    def test_08_A8_a_file_that_names_no_operation_is_no_model_and_any_other_file_is_one(self):
        from generative_driver.device_evidence import absent_model
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.assertEqual(absent_model(folder), [MISSING])
            for text in ('{}', '{"operations": {}}', '{"operations": []}', '{"operations": null}', '[]', 'null',
                         '{"operations": "none"}', '{"operations": true}', '{"operations": [1]}',
                         '{"operations": {"level": null}}'):
                with self.subTest(text):
                    (folder / 'model.json').write_text(text, encoding='utf-8')
                    self.assertEqual(absent_model(folder), [NO_OPERATION])
            # A repair can start from a model that does not validate, from one that lists its operations and from a file
            # with a broken line.
            for text in ('{"operations": {"level": {}}}', '{"operations": [{"name": "level"}]}',
                         '{"operations": {"level": {}},}'):
                with self.subTest(text):
                    (folder / 'model.json').write_text(text, encoding='utf-8')
                    self.assertIsNone(absent_model(folder))

    def test_08_A10_the_repair_gets_the_answers_the_device_gave_to_the_model_it_starts_from(self):
        noted = lambda stage, revision, **notes: {'stage': stage, 'revision': revision, 'artifacts': [], 'notes': {
            'inline': {'configurator': notes}}}
        older, tested = {'dispatch_id': '1'}, {'dispatch_id': '2'}
        # A round without a model before the newest one is no part of the count.
        accepted = [noted('interpret', 0), noted('probe', 0, device_answers=[older]),
                    noted('interpret', 1, device_diff=[MISSING]),
                    noted('interpret', 2), noted('probe', 2, device_answers=[tested])]
        for revision, lost in ((3, []), (4, [3]), (5, [3, 4])):
            with self.subTest(rounds_without_a_model=len(lost)):
                ended = [noted('interpret', number, device_diff=[MISSING]) for number in lost]
                self.assertEqual(unfinished_round.answers([*accepted, *ended], revision), [tested])

    def test_08_A12_notes_that_are_no_longer_what_the_configurator_hashed_are_not_handed_on(self):
        with tempfile.TemporaryDirectory() as directory:
            left, target = Path(directory) / 'NOTES.md', Path(directory) / 'next' / 'NOTES.md'
            left.write_text('Stopped.\n', encoding='utf-8')
            ended = [{'stage': 'interpret', 'artifacts': [],
                      'notes': {'inline': {'configurator': unfinished_round.observed(directory)['notes']
                                           | {'device_diff': [MISSING]}}}}]
            self.assertEqual(unfinished_round.notes(ended, target)['unfinished_notes'], unfinished_round.NOTES)
            self.assertEqual(target.read_bytes(), left.read_bytes())
            for change in (lambda: left.write_text('Go on.\n', encoding='utf-8'), left.unlink):
                change()
                with self.assertRaisesRegex(IntegrityError, 'notes of the unfinished round differ'):
                    unfinished_round.notes(ended, target)


class TaskModeTests(unittest.TestCase):

    def test_06_A7_a_repair_from_a_task_attempt_that_left_no_model_runs_the_single_worker_and_says_why(self):
        from generative_driver.interpret_tasks import choose
        spec, analysis = {'interpretation': 'tasks', '_revision': 1}, {'made': True}
        ran = lambda mode: [{'stage': 'interpret', 'artifacts': [], 'notes': {'inline': {'configurator': {
            'interpretation': {'mode': mode, 'record': '/a/record.json'}}}}}]
        self.assertEqual(choose(spec, analysis, ran('tasks')), ('single', [
            'The attempt this repair starts from left no model, so the single worker interprets.'], None))
        self.assertEqual(choose(spec, analysis, ran('single')), ('single', [
            'The attempt this repair starts from ran the single worker, so the repair does too.'], None))


if __name__ == '__main__':
    unittest.main()
