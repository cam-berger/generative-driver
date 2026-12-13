"""One whole run on the stand-in modem of `tests/v250_modem.py`, through the service path that `generative-driver
smoke` checks: a service of its own, a scripted worker in place of Codex, the six stages and the final verdict.

The model the worker hands on reads its values with the decoders and the line framing that `interface-model/8` added,
so the run takes them through the configurator's own checks, the device calls of probe and ground, the package and its
replay, on the engine and through the Streamable HTTP server a package is served by, and fresh reuse over that
transport. It shows that the kit's machinery carries such a model; it shows nothing about a model, a firmware image or
a real modem. A temporary home only; no Codex and no hardware.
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
import v250_modem

STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')


def worker_command(seams):
    """The command a run launches as its Codex: the worker of `tests/v250_worker.py`, with the folders that hold the
    package and these tests, as the smoke's own worker command names its package."""
    tests = str(Path(__file__).resolve().parent)
    return [sys.executable, '-c', 'import sys; sys.path[:0] = [' + repr(PACKAGE_ROOT) + ', ' + repr(tests) + ']; '
            'import v250_worker; v250_worker.main()', *seams]


class StandInModemRunTests(unittest.TestCase):
    def test_a_whole_run_on_the_stand_in_modem_ends_equivalent_by_the_smokes_own_conditions(self):
        from generative_driver import smoke
        home = Path(tempfile.mkdtemp(prefix='gd-modem-')).resolve()
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        firmware = home / 'inputs' / 'firmware.bin'
        firmware.parent.mkdir()
        firmware.write_bytes(b'stand-in modem: firmware stand-in, not a firmware image\n')
        service = {'pid': None, 'stopped': False}
        observed = {'run_id': None, 'status': None, 'events': [], 'cursor': 0, 'attempts': [], 'verdict': None,
                    'error': None, 'broke': None, 'gone': False, 'late': None}
        seen = []
        with v250_modem.serving(seen=seen) as binding, patch.object(smoke, '_worker_command', worker_command), \
                patch.dict(os.environ, package_env()):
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
        # The device was asked every command of the model, each in V.250 framing.
        self.assertLessEqual({b'AT+CGMM', b'AT+CPAS', b'AT+CSQ', b'AT+COPS?'}, set(seen))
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


if __name__ == '__main__':
    unittest.main()
