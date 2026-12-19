"""An interpretation that leaves no model starts a repair (run-faults ticket 06).

A worker that ran and left no `model.json` behind an intact seal is a difference the configurator found in the
model, as a model it cannot validate is: the run goes back to interpretation while repairs remain, and no probe
worker is launched before it. Both paths are run here: a run on a device a client supplies, and a generic run on
the binding an operator names, which is the path a physical device takes.

In-process runs with scripted workers, on the hand-written gauge and on a canned line device. No model, no Codex,
no emulator and no hardware.
"""
import json
import unittest
from pathlib import Path

from input_path_fixtures import RunCase, sha256
from line_device import line_device
from test_input_paths import FIRMWARE, hand_on, model
from test_supplied_runs import CATALOG, WORKERS, ScriptedCase

MISSING = {'source': 'model_contract', 'model': {'name': 'model.json', 'sha256': None},
           'defects': [{'where': 'model.json', 'what': 'missing'}]}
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


class AbsentModelCase:
    """What both paths share: `absent(first, **params)` runs the path's run with interpret workers that write a model
    from their `first` launch on, and gives the run's result. `launched` and `fed` are then that run's alone."""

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

    def absent(self, first, **params):
        self.fed, self.launched = [], []
        gauge = self.device('gauge-' + str(len(self.homes)), units={'gauge': 'percent'}, values={'gauge': 42},
                            conditions=CATALOG)
        workers = {**WORKERS, 'interpret': from_attempt(first, WORKERS['interpret'], self.fed)}
        return self.run_with(workers, **self.supplied(gauge, effects=['read', 'write'], **params))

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

    def absent(self, first, **params):
        self.fed, self.probes, self.launched = [], [], []

        def probe(worker):
            self.probe(worker)
            self.probes.append(worker)
        (self.root / 'firmware.bin').write_bytes(FIRMWARE)
        workers = {'acquire': self.acquire, 'probe': probe,
                   'interpret': from_attempt(first, lambda worker: hand_on(worker, model()), self.fed)}
        with line_device({b'ID?': b'DEMO-42\n', b'T': b'T:21.5\n'}) as binding:
            return self.run_with(workers, binding=binding, inputs={'firmware.bin': str(self.root / 'firmware.bin')},
                                 **params)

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
