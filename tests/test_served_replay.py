"""The emit check replays a package's probe record through the server a package is served by: its tools on a
Streamable HTTP server, called over HTTP, each call run in the child runtime with that sample's recorded transactions
(serve-over-http, verified serving, interface 1, in `.scratch/resolved.md`).

Packages are emitted from invented models with replayed evidence; no device, model run or physical evidence."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_package_data import emitted, samp1
from test_package_tools import three_operations


class ServedReplayTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def package(self, model, label='emitted'):
        return emitted(self.root / label, model)[0]['package_dir']

    def check(self, package):
        from generative_driver._toolchain.interface import emit_check
        return emit_check(package)

    def test_V1_the_probe_replays_through_the_http_server_and_the_check_says_so(self):
        for label, model in (('samp1', samp1()), ('three', three_operations())):
            with self.subTest(label):
                checked = self.check(self.package(model, label))
                self.assertTrue(checked['ok'], checked)
                self.assertEqual(checked['served_replay'], {'status': 'passed', 'reason': None, 'samples': 1})

    def test_V1_the_calls_go_over_http_through_the_adapter_to_the_child_runtime_with_the_samples_transactions(self):
        from generative_driver._toolchain import interface
        from generative_driver import device_mcp
        package = self.package(samp1())
        children, servers = [], []
        real_child, real_serve = interface.run_child, device_mcp.serve_tools

        def child(*arguments, **given):
            children.append((arguments, given))
            return real_child(*arguments, **given)

        def serve(name, tools, invoke=None, *, http=None):
            servers.append((name, http and {key: http[key] for key in ('host', 'port')}))
            return real_serve(name, tools, invoke, http=http)
        with mock.patch.object(interface, 'run_child', child), mock.patch.object(device_mcp, 'serve_tools', serve):
            checked = self.check(package)
        self.assertTrue(checked['ok'], checked)
        self.assertEqual(servers, [('samp1', {'host': '127.0.0.1', 'port': 0})])
        [(arguments, given)] = children
        self.assertEqual(arguments[1:4], ('measure', {}, None))
        self.assertEqual(given['replay']['schema'], 'interface-replay/1')
        self.assertTrue(given['replay']['transactions'])

    def test_V1_a_served_result_that_differs_from_the_probe_fails_the_check(self):
        from generative_driver._toolchain import interface
        package = self.package(samp1())
        real_child = interface.run_child

        def altered(*arguments, **given):
            done = real_child(*arguments, **given)
            done['stdout_json']['outputs'] = {'temperature': 99.0}
            return done
        with mock.patch.object(interface, 'run_child', altered):
            checked = self.check(package)
        self.assertFalse(checked['ok'])
        self.assertEqual(checked['replay_status'], 'passed')
        self.assertEqual(checked['served_replay']['status'], 'failed')
        self.assertIn('differs from the probe in outputs', checked['served_replay']['reason'])
        self.assertEqual(checked['defects'][0]['where'], 'served_replay')

    def test_V1_a_probe_the_served_path_cannot_reproduce_is_not_run_with_its_reason(self):
        from generative_driver._toolchain.served_replay import served_replay
        from interface_runtime.package import verify_package
        package = Path(self.package(samp1()))
        checked = verify_package(package)
        from interface_runtime.package import the_driver
        entry, model = the_driver(checked)
        probe = json.loads((package / entry['evidence']).read_text(encoding='utf-8'))
        resetting = {**checked, 'drivers': {name: {**each, 'channel': {**each['channel'], 'resets_on_open': True}}
                                            for name, each in checked['drivers'].items()}}
        with mock.patch('interface_runtime.package.the_driver',
                        lambda given: (entry, resetting['drivers'][entry['name']])):
            result = served_replay(package, resetting, probe)
        self.assertEqual(result['status'], 'not_run')
        self.assertIn('resets the device when it opens', result['reason'])
        guarded = {**model, 'operations': {**model['operations'], 'measure': {
            **model['operations']['measure'], 'preconditions': [{'id': 'p'}]}}}
        with mock.patch('interface_runtime.package.the_driver', lambda given: (entry, guarded)):
            result = served_replay(package, checked, probe)
        self.assertEqual(result['status'], 'not_run')
        self.assertIn('has preconditions', result['reason'])


if __name__ == '__main__':
    unittest.main()
