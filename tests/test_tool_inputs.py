"""Run-faults ticket 01: a tool input that does not exist is refused by its argument's name. No hardware."""
import json
import tempfile
import unittest
from pathlib import Path

from reply_shape_devices import pump_model

# Path arguments that name where a tool writes, not something it reads.
OUTPUTS = {'run_dir', 'workspace', 'workspace_root', 'export_dir'}


class AbsentInputTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.model = self.root / 'model'
        self.model.mkdir()
        model = pump_model()
        (self.model / 'model.json').write_text(json.dumps(model), encoding='utf-8')
        self.operation = model['identity']['operation']
        self.record = self.root / 'record.json'
        self.record.write_text('{}', encoding='utf-8')
        self.run = self.root / 'run'

    def call(self, tool, arguments):
        from generative_driver.toolkit import call_tool
        return call_tool(tool, {'run_dir': str(self.run), **arguments})

    def absent(self, argument):
        return str(self.root / ('absent-' + argument))

    def test_01_I1_an_absent_input_is_refused_by_the_argument_as_named_before_the_tool_runs(self):
        model, record = str(self.model), str(self.record)
        cases = (('interface_describe', 'model_dir', {}, 'model.json'),
                 ('interface_execute', 'replay', {'model_dir': model, 'operation': self.operation}, 'replay'),
                 ('probe_run', 'replay', {'model_dir': model, 'operation': self.operation}, 'replay'),
                 ('model_qualify', 'model_dir', {'replies': record}, 'model.json'),
                 ('model_qualify', 'replies', {'model_dir': model}, 'interpretation'),
                 ('probe_diff', 'model_dir', {'probe_json': record}, 'model.json'),
                 ('probe_diff', 'probe_json', {'model_dir': model}, 'probe_run'),
                 ('probe_diff', 'probe', {'model_dir': model}, 'probe_run'),
                 ('emit_package', 'model_dir', {'probe_json': record}, 'model.json'),
                 ('emit_package', 'probe_json', {'model_dir': model}, 'probe_run'),
                 ('emit_package', 'probe', {'model_dir': model}, 'probe_run'))
        for name, argument, others, says in cases:
            with self.subTest(tool=name, argument=argument):
                result = self.call(name, {**others, argument: self.absent(argument)})
                self.assertEqual({key: result.get(key) for key in ('ok', '_exit', 'transport_open_attempted')},
                                 {'ok': False, '_exit': 1, 'transport_open_attempted': False}, result)
                self.assertEqual([defect['where'] for defect in result['defects']], [argument], result)
                self.assertIn(says, result['defects'][0]['what'])
                self.assertNotIn('Errno', json.dumps(result))
                # The tool never ran: it recorded no event and made no run directory.
                self.assertNotIn('_event', result)
                self.assertFalse(self.run.exists())

    def test_01_I2_no_tool_answers_an_absent_input_with_the_text_of_an_os_error(self):
        from generative_driver.toolkit import _PATH_ARGUMENTS, _TOOL_PATH_ARGUMENTS, list_tools
        image = self.root / 'image.bin'
        image.write_bytes(bytes(256))
        folder = self.root / 'folder'
        folder.mkdir()
        present = {'model_dir': str(self.model), 'image': str(image), 'source_path': str(image),
                   'workspace': str(folder), 'inputs_dir': str(folder), 'ghidra_path': str(folder),
                   'java_home': str(folder), 'export_dir': str(folder / 'export'), 'replies': str(self.record),
                   'probe_json': str(self.record), 'package_dir': str(folder)}
        other = {'operation': self.operation, 'base_address': '0x0', 'processor': 'ARM:LE:32:Cortex',
                 'origin': 'provided_binary', 'expected_sha256': '0' * 64, 'name': 'sheet.pdf',
                 'front_end': 'interpret-interface', 'inputs': {}}
        checked = 0
        for tool in list_tools():
            name, schema = tool['name'], tool['inputSchema']
            paths = (set(schema['properties']) & (_PATH_ARGUMENTS | _TOOL_PATH_ARGUMENTS.get(name, set()))) - OUTPUTS
            for argument in sorted(paths):
                with self.subTest(tool=name, argument=argument):
                    arguments = {key: present.get(key, other.get(key, 'x')) for key in schema.get('required', [])
                                 if key != 'run_dir'}
                    result = self.call(name, {**arguments, argument: self.absent(argument)})
                    text = json.dumps(result)
                    self.assertTrue(result.get('ok') is False or result.get('available') is False, text)
                    for raw in ('Errno', 'FileNotFoundError', 'NotADirectoryError', 'OSError'):
                        self.assertNotIn(raw, text)
                    checked += 1
        self.assertGreaterEqual(checked, 20)

    def test_01_I3_the_service_log_gets_no_traceback_for_an_absent_input(self):
        from generative_driver import service_log
        path = self.root / 'daemon.log'
        with service_log.running(service_log.ServiceLog(path), 'run-1'):
            result = self.call('emit_package', {'model_dir': str(self.model),
                                                 'probe_json': self.absent('probe_json')})
        self.assertIs(result['ok'], False)
        self.assertFalse(path.exists() and 'Traceback' in path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
