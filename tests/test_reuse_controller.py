"""Scripted controller contracts, without model inference or evaluator qualification."""
import json
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

from generative_driver.configurator import Controller
from test_package_data import FILES, emitted, files_of
from worker_script import write_scripted_worker


SIX_STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')


def a_package(root):
    """A package the tool emits from an invented model with replayed evidence, under `root`."""
    return Path(emitted(Path(root).resolve() / 'emitted')[0]['package_dir'])


class FreshReuseControllerTests(unittest.TestCase):
    def wait_stopped(self, controller, run):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = controller.call('result', run)
            if result['status'] in ('completed', 'failed', 'blocked') and not result['stopping']:
                return result
            time.sleep(.01)
        self.fail(controller.call('result', run))

    def run_scripted(self, root, *, failed_reuse=False):
        """Exercise real external workers and durable acceptance through scripted gates.

        The gates validate only fixture artifacts; they make no benchmark claim.
        The real generic reuse preparation supplies the emitted package in isolation.
        """
        command = write_scripted_worker(root)
        source = a_package(root)
        controller = Controller(root / 'home')
        original_prepare = controller._prepare

        def prepare(spec, stage, run_dir, workspace, accepted):
            if stage == 'reuse':
                prepared = original_prepare(spec, stage, run_dir, workspace, accepted)
            else:
                prepared = {'inputs': [], 'allowed_tools': []}
            # Existing fixture's non-JSON prompt writes a model without inference.
            return {**prepared, 'prompt': 'Scripted artifact contract: ' + stage,
                    'report_required': False}

        def check(spec, stage, run_dir, workspace, report, accepted, assignment):
            self.assertTrue((workspace / 'model.json').is_file())
            if stage == 'reuse' and failed_reuse:
                # A stage check in the earlier protocol's terminal-final shape: ok False, fault model, final_evaluation.
                return {'ok': False, 'fault': 'model', 'final_evaluation': True, 'evaluator': {'verdict': 'failed'},
                        'reason': 'Scripted fresh mission failed'}
            if stage == 'emit':
                artifacts = [shutil.copytree(source, workspace / 'package')]
            else:
                artifacts = [str(workspace / 'model.json')]
            return {'ok': True, 'artifacts': artifacts,
                    'checks': [{'name': 'scripted_artifact_exists', 'passed': True}]}

        class Gateway:
            # No service serves this in-process controller, so the reuse gateway could not reach it; this worker never
            # calls it. test_service_smoke starts the real one.
            url, env = 'http://127.0.0.1:9/mcp', {}

            def __init__(self, command, args):
                pass

            def stop(self):
                pass

        with patch.object(controller, '_prepare', side_effect=prepare), patch.object(controller, '_check', side_effect=check), \
                patch('generative_driver.device_mcp.HttpGateway', Gateway):
            run = controller.call('start', {'goal': 'Use the emitted driver for the desired functions',
                                            'executor_config': {'command': command}})
            result = self.wait_stopped(controller, run)
        return controller, run, result

    def test_accepting_fresh_reuse_completes_six_stage_run_with_only_emitted_package(self):
        # Catches dispatch after reuse or leaking discovery artifacts to its worker.
        with tempfile.TemporaryDirectory() as directory:
            controller, run, result = self.run_scripted(Path(directory))
            try:
                assignments = [e['data'] for e in controller.call('events', run)['events']
                               if e['kind'] == 'stage.assigned']
                self.assertEqual(tuple(a['stage'] for a in assignments), SIX_STAGES)
                self.assertEqual(result['status'], 'completed', result)
                # The scripted checks claim no emit_check replay (and reuse ran nothing live): the self-evidence
                # verdict records the package as not equivalent and reports reuse separately in mission, and the run
                # is still complete.
                self.assertTrue(result['reason'].startswith('Final verdict: not equivalent: '), result['reason'])
                self.assertEqual((result['equivalence']['equivalent'], result['equivalence']['basis']), (False, 'self-evidence'))
                self.assertEqual([d['id'] for d in result['equivalence']['diff']], ['emitted_package_replay'])
                self.assertEqual([d['id'] for d in result['equivalence']['mission']['diff']],
                                 ['fresh_reuse_live_operations'])
                self.assertEqual(tuple(h['stage'] for h in result['accepted_handoffs']), SIX_STAGES)
                self.assertIsNone(result['progress']['next_stage'])
                self.assertNotIn('maintenance_cycles', result['progress'])
                self.assertEqual(result['limits'], {'max_model_repairs': 2})
                reuse = assignments[-1]
                self.assertEqual(len(reuse['inputs']), 1)
                package = Path(next(iter(reuse['inputs'])))
                self.assertEqual(json.loads((package / 'manifest.json').read_text())['schema'], 'interface-package/3')
                self.assertEqual(files_of(package), FILES)
                self.assertNotEqual(assignments[-2]['workspace'], reuse['workspace'])
            finally:
                controller.close()

    def test_a_stage_check_in_the_gated_final_shape_is_no_verdict_and_never_dispatches_another_stage(self):
        # Catches a stage observation that grades: an adapter's failed final (ok False, fault model, final_evaluation)
        # stopping the run, routing it to repair, or recording a stage verdict. Fresh reuse hands off as any stage does and
        # the run ends with its one final verdict, after which no stage is dispatched.
        with tempfile.TemporaryDirectory() as directory:
            controller, run, result = self.run_scripted(Path(directory), failed_reuse=True)
            try:
                self.assertEqual((result['status'], result['outcome_category']), ('completed', 'completed'), result)
                self.assertTrue(result['reason'].startswith('Final verdict: '), result['reason'])
                self.assertEqual(tuple(h['stage'] for h in result['accepted_handoffs']), SIX_STAGES)
                self.assertNotIn('terminal_final_failure', result['progress'])
                self.assertEqual(result['evaluator_verdicts'], [])
                assigned = [e['data']['stage'] for e in controller.call('events', run)['events'] if e['kind'] == 'stage.assigned']
                self.assertEqual(tuple(assigned), SIX_STAGES)
                with self.assertRaisesRegex(ValueError, 'Only a stopped incomplete run can resume'):
                    controller.call('resume', run)
            finally:
                controller.close()

    def test_unsupported_saved_progress_refuses_resume_before_worker_dispatch(self):
        # Catches allowing obsolete saved workflows to dispatch or report completion.
        for progress in ({'revision': 0, 'next_stage': 'maintain', 'repairs': 0,
                          'maintenance_cycles': 0, 'feedback': None},
                         {'revision': 0, 'next_stage': None, 'repairs': 0,
                          'maintenance_cycles': 1, 'feedback': None}):
            with self.subTest(progress=progress), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                controller = Controller(root)
                run = controller.call('start', {'goal': 'Saved-state contract',
                    'executor_config': {'command': ['missing-scripted-runtime']}})
                self.wait_stopped(controller, run)
                before = controller.call('events', run)['events']
                with controller.store.db() as db:
                    db.execute('UPDATE progress SET payload=? WHERE run_id=?',
                               (json.dumps(progress), run['run_id']))
                controller.close()
                reopened = Controller(root)
                try:
                    with self.assertRaisesRegex(ValueError, 'Unsupported saved workflow'):
                        reopened.call('resume', run)
                    self.assertEqual(reopened.call('events', run)['events'], before)
                    self.assertEqual(reopened.call('status', run)['status'], 'blocked')
                finally:
                    reopened.close()

    def test_reuse_requires_emitted_package_and_excludes_other_emission_evidence(self):
        # Catches fallback to discovery inputs or exposing emit's extra evidence.
        from generative_driver.configurator import digest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            controller = Controller(root / 'home')
            try:
                image = root / 'discovery.bin'; image.write_bytes(b'PRIVATE DISCOVERY')
                spec = {'goal': 'Manipulate desired functions', 'inputs': {'image': str(image)}}
                # Without a package fresh reuse is skipped with a note; discovery inputs never stand in.
                prepared = controller._prepare(spec, 'reuse', root, root / 'fresh', [])
                self.assertIn('emitted package', prepared['skip'])
                self.assertNotIn('inputs', prepared)
                self.assertNotIn('PRIVATE', json.dumps(prepared))
                package = a_package(root)
                evidence = root / 'private-evidence.json'; evidence.write_text('{}')
                accepted = [{'stage': 'emit', 'artifacts': [
                    {'path': str(p), 'sha256': digest(p)} for p in (package, evidence)]}]
                prepared = controller._prepare(spec, 'reuse', root, root / 'fresh', accepted)
                self.assertEqual(len(prepared['inputs']), 1)
                self.assertTrue((Path(prepared['inputs'][0]) / 'manifest.json').is_file())
                self.assertTrue(prepared['objective'].startswith('Manipulate desired functions '), prepared)
                self.assertNotIn('private-evidence', json.dumps(prepared))
            finally:
                controller.close()

    def test_recovering_obsolete_active_progress_explains_incompatibility_without_dispatch(self):
        # Catches reporting generic restart recovery for an unsupported stage queue.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            controller = Controller(root)
            run = controller.call('start', {'goal': 'Historical recovery contract',
                'executor_config': {'command': ['missing-scripted-runtime']}})
            self.wait_stopped(controller, run)
            with controller.store.db() as db:
                db.execute('UPDATE progress SET payload=? WHERE run_id=?',
                    (json.dumps({'revision': 0, 'next_stage': 'maintain', 'repairs': 0,
                                 'maintenance_cycles': 0, 'feedback': None}), run['run_id']))
                db.execute("UPDATE runs SET status='queued',stage='maintain' WHERE id=?", (run['run_id'],))
            before = [e for e in controller.call('events', run)['events'] if e['kind'] == 'stage.assigned']
            controller.close()
            reopened = Controller(root)
            try:
                status = reopened.call('status', run)
                self.assertEqual(status['status'], 'blocked')
                self.assertIn('Unsupported saved workflow', status['reason'])
                after = [e for e in reopened.call('events', run)['events'] if e['kind'] == 'stage.assigned']
                self.assertEqual(after, before)
                with self.assertRaisesRegex(ValueError, 'Unsupported saved workflow'):
                    reopened.call('resume', run)
            finally:
                reopened.close()
