"""One whole run on each stand-in device of `tests/reply_shape_devices.py`, through the service path that
`generative-driver smoke` checks: a service of its own, a scripted worker in place of Codex, the six stages and the
final verdict (.scratch/reply-shapes/spec.md, ticket 10).

The pump's model reads one of several frames and a frame of a fixed length; the shell's reads the echo of each
request and ends each reply at a prompt. So each run takes what `interface-model/9` added through the configurator's
own checks, the device calls of probe and ground, the package and its replay, on the engine and through the
Streamable HTTP server a package is served by, and fresh reuse over that transport. It shows that the kit's machinery
carries such a model; it shows nothing about a model, a firmware image or a real device. A temporary home only; no
Codex and no hardware.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from package_env import PACKAGE_ROOT, package_env
import reply_shape_devices as devices

STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')


def worker_command(device):
    """What stands in for the smoke's worker command: the worker of `tests/reply_shape_worker.py` for `device`, with
    the folders that hold the package and these tests, as the smoke's own worker command names its package."""
    tests = str(Path(__file__).resolve().parent)

    def command(seams):
        return [sys.executable, '-c', 'import sys; sys.path[:0] = [' + repr(PACKAGE_ROOT) + ', ' + repr(tests) + ']; '
                'import reply_shape_worker; reply_shape_worker.main(' + repr(device) + ')', *seams]
    return command


class StandInDeviceRunTests(unittest.TestCase):
    def whole_run(self, name, device):
        """Run the service on `device` with the worker for `name`: `(requests the device saw, the run's folder, the
        model the run handed on)`, after the smoke's own conditions for a passing run held."""
        from generative_driver import smoke
        home = Path(tempfile.mkdtemp(prefix='gd-' + name + '-')).resolve()
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        firmware = home / 'inputs' / 'firmware.bin'
        firmware.parent.mkdir()
        firmware.write_bytes(b'stand-in ' + name.encode('ascii') + b': firmware stand-in, not a firmware image\n')
        service = {'pid': None, 'stopped': False}
        observed = {'run_id': None, 'status': None, 'events': [], 'cursor': 0, 'attempts': [], 'verdict': None,
                    'error': None, 'broke': None, 'gone': False, 'late': None}
        seen = []
        with devices.serving(device, seen=seen) as binding, \
                patch.object(smoke, '_worker_command', worker_command(name)), patch.dict(os.environ, package_env()):
            try:
                smoke._observe(home, binding, firmware, {}, service, observed)
            finally:
                service['stopped'] = smoke._stop(home, service['pid'], smoke.STOP_SECONDS, 'shutdown')
        # What `generative-driver smoke` asks of a passing run: it completed, every stage ran once and was accepted
        # with its configurator checks passed, no device difference caused a repair, and the final verdict is the
        # configurator's own and equivalent.
        stage, reason, attempt = smoke._failure(observed, {**service, 'window': smoke.STOP_SECONDS})
        self.assertIsNone(reason, (stage, reason, smoke._logs(home, attempt), [a.shown for a in observed['attempts']]))
        self.assertEqual([attempt.stage for attempt in observed['attempts']], list(STAGES))
        self.assertEqual(observed['verdict'], {'equivalent': True, 'basis': 'self-evidence', 'failed_checks': []})
        # What ships beside the driver earned the same evidence (.scratch/serve-over-http/verified-serving.md): emit
        # replayed the probe record through the served tools, and fresh reuse called its tool at the gateway's URL.
        run = home / 'runs' / observed['run_id']
        checks = [json.loads(line) for record in sorted(run.glob('checks/*/events.jsonl'))
                  for line in record.read_text(encoding='utf-8').splitlines()]
        served = [check['result']['served_replay'] for check in checks if check.get('tool') == 'emit_check']
        self.assertEqual(served, [{'status': 'passed', 'reason': None, 'samples': 1}])
        [launch] = [json.loads(record.read_text(encoding='utf-8'))
                    for record in run.glob('work/reuse/*/_scripted_worker.json')]
        self.assertRegex(launch['gateway']['url'], r'^http://127\.0\.0\.1:\d+/mcp$')
        self.assertTrue(launch['called_tools'], launch)
        [model] = [json.loads(path.read_text(encoding='utf-8'))
                   for path in run.glob('accepted/*/interpret/*/*/model.json')]
        return seen, run, model

    def test_10_R1_a_whole_run_on_the_stand_in_pump_ends_equivalent_by_the_smokes_own_conditions(self):
        seen, _, model = self.whole_run('pump', devices.pump())
        self.assertEqual(model['schema'], 'interface-model/9')
        self.assertEqual(model['operations']['read_level']['steps'][0]['rx']['mode'], 'frames')
        self.assertLessEqual({devices.framed('c1100000'), devices.framed('c1100010')}, set(seen))

    def test_10_R1_a_whole_run_on_the_stand_in_shell_ends_equivalent_by_the_smokes_own_conditions(self):
        seen, run, model = self.whole_run('shell', devices.shell())
        self.assertEqual(model['schema'], 'interface-model/9')
        self.assertEqual(model['operations']['read_level']['steps'][0]['rx']['end'], {'prompt': '> '})
        self.assertLessEqual({b'id\r', b'level\r'}, set(seen))
        # The probe record the package ships keeps the echo each exchange read, which replay compared.
        [shipped] = [json.loads(record.read_text(encoding='utf-8'))
                     for record in run.glob('accepted/*/emit/*/*/evidence/*.probe.json')]
        self.assertEqual([entry['echo_hex'] for entry in shipped['transactions']],
                         [b'id\r\n'.hex(), b'level\r\n'.hex()])


if __name__ == '__main__':
    unittest.main()
