"""A run records the version of the worker runtime it launched (run-faults ticket 05).

The service asks the run's configured command for `--version` beside the run's first worker, as `doctor` asks it,
and again when the run is resumed. What the command answered is an event of the run, part of `result.agent` and
the `runtime_version` of every worker the run launched since.

Temporary homes and scripted commands only; no model, no hardware.
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_client_calls import ServiceCase

ANSWERS = '''import sys
if sys.argv[1:] == ['--version']:
    print('codex-cli 9.9.9-scripted')
    raise SystemExit(0)
sys.stdin.read()
raise SystemExit(3)
'''
SILENT = '''import sys
sys.stdin.read()
raise SystemExit(3)
'''


class ObservedVersionTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        from generative_driver.configurator import Controller
        self.controller = Controller(self.root / 'home')
        self.addCleanup(self.controller.close)

    def command(self, source):
        script = self.root / 'runtime.py'
        script.write_text(source, encoding='utf-8')
        return [sys.executable, str(script)]

    def stopped(self, run):
        """The run's result once it has stopped and its thread has ended: only then does the service resume it."""
        until = time.monotonic() + 60
        while True:
            status = self.controller.call('status', run)
            if status['status'] not in ('queued', 'running') and not status['stopping']:
                return self.controller.call('result', run)
            self.assertLess(time.monotonic(), until)
            time.sleep(.02)

    def ran(self, source, **config):
        """The run id and the result of a run whose every worker exits with an error, once it has stopped."""
        run = self.controller.call('start', {'goal': 'Read the gauge',
                                             'executor_config': {'command': self.command(source), **config}})
        return run, self.stopped(run)

    def observations(self, run):
        return [event['data'] for event in self.controller.call('events', run)['events']
                if event['kind'] == 'runtime.observed']

    def test_05_V1_the_version_the_command_reports_is_the_runs_and_each_workers(self):
        run, result = self.ran(ANSWERS)
        self.assertEqual((result['agent']['version_observed'], result['agent']['version_reason']),
                         ('9.9.9-scripted', None))
        workers = result['worker_reports']
        self.assertTrue(workers, result)
        self.assertEqual({worker['runtime_version'] for worker in workers}, {'9.9.9-scripted'})
        self.assertEqual(self.observations(run), [{'runtime': 'codex', 'version': '9.9.9-scripted', 'reason': None}])

    def test_05_V2_a_command_that_reports_no_version_leaves_none_with_the_reason_and_the_run_goes_on(self):
        run, result = self.ran(SILENT)
        self.assertIsNone(result['agent']['version_observed'])
        self.assertIn('did not answer `--version` as the Codex CLI', result['agent']['version_reason'])
        # The run went on to its first worker, which is recorded with no version.
        [worker] = result['worker_reports']
        self.assertEqual((worker['stage'], worker['cause'], worker['runtime_version']), ('acquire', 'exit_error', None))
        self.assertEqual(self.observations(run), [{'runtime': 'codex', 'version': None,
                                                    'reason': result['agent']['version_reason']}])

    def test_05_V3_a_version_the_client_states_stays_beside_the_one_observed(self):
        _, result = self.ran(ANSWERS, version='stated by the client')
        self.assertEqual((result['agent']['version'], result['agent']['version_observed']),
                         ('stated by the client', '9.9.9-scripted'))
        self.assertEqual({worker['runtime_version'] for worker in result['worker_reports']}, {'9.9.9-scripted'})

    def test_05_V4_a_run_that_has_launched_nothing_has_asked_nothing(self):
        with patch.object(self.controller, '_spawn'):
            held = self.controller.call('start', {'goal': 'Read the gauge',
                                                  'executor_config': {'command': self.command(ANSWERS)}})
        agent = self.controller.call('result', held)['agent']
        self.assertEqual((agent['version_observed'], agent['version_reason']), (None, None))
        self.assertEqual(self.observations(held), [])

    def test_05_V5_a_resumed_run_asks_again_and_its_later_workers_carry_the_later_answer(self):
        run, _ = self.ran(ANSWERS)
        self.command(ANSWERS.replace('9.9.9-scripted', '10.0.0-scripted'))
        self.controller.call('resume', run)
        result = self.stopped(run)
        self.assertEqual([seen['version'] for seen in self.observations(run)], ['9.9.9-scripted', '10.0.0-scripted'])
        self.assertEqual(result['agent']['version_observed'], '10.0.0-scripted')
        self.assertEqual([worker['runtime_version'] for worker in result['worker_reports']],
                         ['9.9.9-scripted', '10.0.0-scripted'])

    def waits(self):
        """A command that never answers `--version`, counting in `beat` while it is asked, and as a worker touches
        `ready` and then waits or, with `quick` there, exits with an error."""
        beat, ready, quick = self.root / 'beat', self.root / 'ready', self.root / 'quick'
        return beat, ready, quick, f'''import pathlib, sys, time
if sys.argv[1:] == ['--version']:
    for count in range(1200):
        pathlib.Path({str(beat)!r}).write_text(str(count))
        time.sleep(.05)
pathlib.Path({str(ready)!r}).touch()
if pathlib.Path({str(quick)!r}).exists():
    raise SystemExit(3)
time.sleep(60)
'''

    def test_05_V6_no_worker_is_held_back_for_the_answer_and_a_cancelled_run_stops_the_asking(self):
        beat, ready, _, source = self.waits()
        run = self.controller.call('start', {'goal': 'Read the gauge',
                                             'executor_config': {'command': self.command(source)}})
        until = time.monotonic() + 5
        while not (ready.exists() and beat.exists()) and time.monotonic() < until:
            time.sleep(.02)
        self.assertTrue(ready.exists() and beat.exists(), 'The worker was held back while its command was asked')
        self.controller.call('cancel', run)
        until = time.monotonic() + 5
        while time.monotonic() < until and (self.controller.call('status', run)['status'] != 'cancelled'
                                             or self.controller.call('status', run)['stopping']):
            time.sleep(.02)
        result = self.controller.call('result', run)
        self.assertEqual((result['status'], result['stopping']), ('cancelled', False), result)
        self.assertEqual([worker['runtime_version'] for worker in result['worker_reports']], [None])
        self.assertEqual(self.observations(run), [])
        self.assertEqual((result['agent']['version_observed'], result['agent']['version_reason']), (None, None))
        counted = beat.read_text()
        time.sleep(.3)
        self.assertEqual(beat.read_text(), counted, 'The command asked for its version is still running')

    def test_05_V7_a_command_that_never_answers_costs_a_worker_that_ended_no_more_than_the_askings_bound(self):
        beat, _, quick, source = self.waits()
        quick.touch()
        with patch('generative_driver.agents.VERSION_ANSWER_SECONDS', .5):
            run, result = self.ran(source)
        [worker] = result['worker_reports']
        self.assertEqual((worker['cause'], worker['runtime_version']), ('exit_error', None))
        [seen] = self.observations(run)
        self.assertEqual(seen['version'], None)
        self.assertIn('gave no answer to `--version` in time', seen['reason'])
        counted = beat.read_text()
        time.sleep(.3)
        self.assertEqual(beat.read_text(), counted, 'The command asked for its version is still running')

    def test_05_V8_a_cancel_ends_the_wait_of_a_worker_that_ended_before_the_answer(self):
        beat, ready, quick, source = self.waits()
        quick.touch()
        with patch('generative_driver.agents.VERSION_ANSWER_SECONDS', 30):
            run = self.controller.call('start', {'goal': 'Read the gauge',
                                                 'executor_config': {'command': self.command(source)}})
            until = time.monotonic() + 5
            while not (ready.exists() and beat.exists()) and time.monotonic() < until:
                time.sleep(.02)
            self.assertTrue(ready.exists() and beat.exists())
            time.sleep(.5)  # The worker has ended by now and its result waits for the answer.
            self.assertEqual(self.controller.call('status', run)['status'], 'running')
            self.controller.call('cancel', run)
            until = time.monotonic() + 5
            while time.monotonic() < until and (self.controller.call('status', run)['status'] == 'running'
                                                 or self.controller.call('status', run)['stopping']):
                time.sleep(.02)
            result = self.controller.call('result', run)
        self.assertEqual((result['status'], result['stopping']), ('cancelled', False), result)
        self.assertEqual([(worker['cause'], worker['runtime_version']) for worker in result['worker_reports']],
                         [('exit_error', None)])
        self.assertEqual(self.observations(run), [])
        counted = beat.read_text()
        time.sleep(.3)
        self.assertEqual(beat.read_text(), counted, 'The command asked for its version is still running')


class OtherRuntimeTests(ServiceCase):

    def test_05_V4_a_run_on_the_replay_runtime_launches_its_workers_and_asks_nothing(self):
        candidate = self.root / 'candidate'
        candidate.mkdir()
        (candidate / 'replay.json').write_text(json.dumps({'schema': 'replay-candidate/1', 'stages': {}}),
                                               encoding='utf-8')
        with patch('generative_driver.configurator.reported_version', side_effect=AssertionError('asked')) as asked:
            run = self.call('start', **{**self.supplied(), 'executor': 'replay',
                                        'executor_config': {'candidate': str(candidate)}})
            until = time.monotonic() + 60
            while self.call('status', **run)['status'] in ('queued', 'running'):
                self.assertLess(time.monotonic(), until)
                time.sleep(.02)
        result = self.call('result', **run)
        asked.assert_not_called()
        self.assertTrue(result['worker_reports'], result)
        self.assertEqual({worker['runtime_version'] for worker in result['worker_reports']}, {None})
        self.assertEqual((result['agent']['version_observed'], result['agent']['version_reason']), (None, None))
        self.assertEqual([event for event in self.call('events', **run)['events']
                          if event['kind'] == 'runtime.observed'], [])


if __name__ == '__main__':
    unittest.main()
