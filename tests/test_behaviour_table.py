"""Behaviour table schema and offline check through the runtime/package and interpret seams.

Made-up devices and scripted transports only; no model run and no hardware.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def _line_step(command, capture, *, max_lines=2, end='READY', extra_expect=None):
    expect = {'final_line_equals': end, 'reject_line_prefix': ['ERR:']}
    if extra_expect:
        expect.update(extra_expect)
    return {
        'op': 'exchange',
        'tx': command if isinstance(command, list) else [{'text': command + '\n'}],
        'rx': {'mode': 'lines', 'max_bytes': 128, 'end': {'line_equals': end}, 'max_lines': max_lines},
        'timeout_ms': 100,
        'capture': capture,
        'expect': expect,
    }


def toy_behaviour_model():
    """A small made-up line device with identity, mode/level reads, a mode setter, and a level setter."""
    return {
        'schema': 'interface-model/7',
        'device': {'name': 'TOY-BEHAV'},
        'channel': {'type': 'tcp'},
        'identity': {'operation': 'identify'},
        'operations': {
            'identify': {
                'effect': 'read', 'parameters': {},
                'outputs': {'id': {'from': 'id', 'kind': 'utf8', 'strip': True}},
                'steps': [_line_step('ID', 'id', extra_expect={'contains_line': 'TOY-BEHAV'})],
            },
            'read_mode': {
                'effect': 'read', 'parameters': {},
                'outputs': {'mode': {'from': 'reply', 'kind': 'kv_number', 'key': 'MODE:'}},
                'steps': [_line_step('MODE?', 'reply', max_lines=2)],
            },
            'read_level': {
                'effect': 'read', 'parameters': {},
                'outputs': {'level': {'from': 'reply', 'kind': 'kv_number', 'key': 'LEVEL:'}},
                'steps': [_line_step('LEVEL?', 'reply', max_lines=2)],
            },
            'set_mode': {
                'effect': 'write',
                'parameters': {'mode': {'type': 'integer', 'minimum': 0, 'maximum': 3}},
                'outputs': {},
                'steps': [_line_step([{'text': 'MODE '}, {'arg': 'mode', 'format': 'ascii'}, {'text': '\n'}],
                                     'reply', max_lines=1, end='MODE DONE',
                                     extra_expect={'final_line_equals': 'MODE DONE', 'reject_line_prefix': ['MODE FAIL']})],
            },
            'set_level': {
                'effect': 'write',
                'parameters': {'level': {'type': 'integer', 'minimum': 0, 'maximum': 100}},
                'outputs': {},
                'steps': [_line_step([{'text': 'SET '}, {'arg': 'level', 'format': 'ascii'}, {'text': '\n'}],
                                     'reply', max_lines=1, end='SET DONE',
                                     extra_expect={'final_line_equals': 'SET DONE', 'reject_line_prefix': ['SET FAIL']})],
            },
        },
        'provenance': [{'item': 'operations.' + name, 'source': 'made-up toy fixture'}
                       for name in ('identify', 'read_mode', 'read_level', 'set_mode', 'set_level')],
    }


def toy_behaviour_table():
    """A valid interface-behaviour/1 table matching `toy_behaviour_model`."""
    return {
        'schema': 'interface-behaviour/1',
        'operations': {
            'identify': {'rows': [{
                'id': 'identify.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
                'replies': {'steps': [{'lines': ['TOY-BEHAV', 'READY']}]},
                'evidence_refs': ['0x08000100'], 'description': 'Reports device identity.',
            }]},
            'read_mode': {'rows': [{
                'id': 'read_mode.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
                'replies': {'steps': [{'lines': ['MODE:0', 'READY']}]},
                'evidence_refs': ['0x08000200'], 'description': 'Reports current mode.',
            }]},
            'read_level': {'rows': [
                {'id': 'read_level.silent', 'when': {'unobservable': 'sensor busy'},
                 'answer': 'silent', 'effect': [],
                 'replies': {'steps': []},
                 'evidence_refs': ['0x08000280'], 'description': 'Silent while sensor is busy.'},
                {'id': 'read_level.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
                 'replies': {'steps': [{'lines': ['LEVEL:40', 'READY']}]},
                 'evidence_refs': ['0x08000290'], 'description': 'Reports current level.'},
            ]},
            'set_mode': {'rows': [{
                'id': 'set_mode.ok', 'when': {}, 'answer': 'accepts',
                'effect': [{'observation': {'operation': 'read_mode', 'parameters': {}, 'output': 'mode'},
                            'becomes': {'parameter': 'mode'}}],
                'replies': {'parameters': {'mode': 1}, 'steps': [{'lines': ['MODE DONE']}]},
                'evidence_refs': ['0x08000300'], 'description': 'Changes operating mode.',
            }]},
            'set_level': {'rows': [
                {'id': 'set_level.running',
                 'when': {'state': [{'observation': {'operation': 'read_mode', 'parameters': {}, 'output': 'mode'},
                                     'operator': 'eq', 'expected': 3}]},
                 'answer': 'rejects', 'effect': [],
                 'replies': {'parameters': {'level': 40}, 'steps': [{'lines': ['SET FAIL']}]},
                 'evidence_refs': ['0x080003e0'], 'description': 'Refused while running.'},
                {'id': 'set_level.low',
                 'when': {'input': [{'parameter': 'level', 'operator': 'lt', 'value': 10}]},
                 'answer': 'rejects', 'effect': [],
                 'replies': {'parameters': {'level': 9}, 'steps': [{'lines': ['SET FAIL']}]},
                 'evidence_refs': ['0x080003f4'], 'description': 'Below lower bound.'},
                {'id': 'set_level.ok', 'when': {}, 'answer': 'accepts',
                 'effect': [{'observation': {'operation': 'read_level', 'parameters': {}, 'output': 'level'},
                             'becomes': {'parameter': 'level'}}],
                 'replies': {'parameters': {'level': 40}, 'steps': [{'lines': ['SET DONE']}]},
                 'evidence_refs': ['0x08000410'], 'description': 'Stores the level.'},
            ]},
        },
    }


class BehaviourTableTests(unittest.TestCase):
    def test_02_C1_valid_table_passes_and_structural_defects_are_reported(self):
        import copy
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        table = toy_behaviour_table()
        checked = behaviour_check(model, table)
        self.assertTrue(checked['ok'], checked)
        self.assertEqual(checked['defects'], [])
        self.assertEqual([r['id'] for r in checked['rows']],
                         ['identify.ok', 'read_mode.ok', 'read_level.silent', 'read_level.ok',
                          'set_mode.ok', 'set_level.running', 'set_level.low', 'set_level.ok'])
        self.assertTrue(all(r['implemented'] is True for r in checked['rows']))

        # Missing an operation.
        missing = copy.deepcopy(table)
        del missing['operations']['set_mode']
        res = behaviour_check(model, missing)
        self.assertFalse(res['ok'])
        self.assertTrue(any('set_mode' in json.dumps(d) for d in res['defects']), res['defects'])

        # Naming an unknown output.
        bad_output = copy.deepcopy(table)
        bad_output['operations']['set_level']['rows'][0]['when']['state'][0]['observation']['output'] = 'no_such_output'
        res = behaviour_check(model, bad_output)
        self.assertFalse(res['ok'])
        self.assertTrue(any('no_such_output' in json.dumps(d) or 'output' in json.dumps(d) for d in res['defects']),
                        res['defects'])

        # Duplicate row id across operations.
        dup = copy.deepcopy(table)
        dup['operations']['set_level']['rows'][0]['id'] = 'read_mode.ok'
        res = behaviour_check(model, dup)
        self.assertFalse(res['ok'])
        self.assertTrue(any('duplicate' in json.dumps(d).lower() for d in res['defects']), res['defects'])

        # Observation naming a write operation or a read with a precondition.
        bad_obs = copy.deepcopy(table)
        bad_obs['operations']['set_level']['rows'][0]['when']['state'][0]['observation']['operation'] = 'set_mode'
        res = behaviour_check(model, bad_obs)
        self.assertFalse(res['ok'])

        guarded = copy.deepcopy(model)
        guarded['operations']['read_mode']['preconditions'] = [{
            'id': 'need_level', 'description': 'guarded read',
            'observation': {'operation': 'read_level', 'parameters': {}, 'output': 'level'},
            'operator': 'eq', 'expected': 0,
        }]
        res = behaviour_check(guarded, table)
        self.assertFalse(res['ok'])

    def test_02_C2_accepts_rejects_and_silent_replay_and_undeclared_rejection_fails(self):
        import copy
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        table = toy_behaviour_table()
        # A rejects row whose reply is not named by reject_line_prefix is not implemented.
        unlisted = copy.deepcopy(table)
        unlisted['operations']['set_level']['rows'][0]['replies']['steps'] = [{'lines': ['OTHER_ERR']}]
        res = behaviour_check(model, unlisted)
        self.assertFalse(res['ok'], res)
        by_id = {r['id']: r for r in res['rows']}
        self.assertFalse(by_id['set_level.running']['implemented'])
        self.assertTrue(by_id['set_level.low']['implemented'])
        self.assertTrue(by_id['read_level.silent']['implemented'])
        self.assertTrue(by_id['set_level.ok']['implemented'])

        # A rejects row that replies with the success line is not implemented.
        accepts_instead = copy.deepcopy(table)
        accepts_instead['operations']['set_level']['rows'][0]['replies']['steps'] = [{'lines': ['SET DONE']}]
        res2 = behaviour_check(model, accepts_instead)
        self.assertFalse(res2['ok'], res2)
        self.assertFalse({r['id']: r for r in res2['rows']}['set_level.running']['implemented'])

    def test_02_C3_prepended_other_task_command_detected_while_firmware_split_passes(self):
        import copy
        from interface_runtime.behaviour import behaviour_check

        # 1. Two-step operation whose first step is another operation's literal command.
        model = toy_behaviour_model()
        model['operations']['enter_cfg'] = {
            'effect': 'write', 'parameters': {}, 'outputs': {},
            'steps': [_line_step('CFG', 'reply', max_lines=1, end='CFG DONE',
                                 extra_expect={'final_line_equals': 'CFG DONE', 'reject_line_prefix': ['CFG FAIL']})],
        }
        model['provenance'].append({'item': 'operations.enter_cfg', 'source': 'made-up toy fixture'})
        model['operations']['set_level']['steps'] = [
            _line_step('CFG', 'prep', max_lines=1, end='CFG DONE',
                       extra_expect={'final_line_equals': 'CFG DONE', 'reject_line_prefix': ['CFG FAIL']}),
            model['operations']['set_level']['steps'][0],
        ]
        table = toy_behaviour_table()
        table['operations']['enter_cfg'] = {'rows': [{
            'id': 'enter_cfg.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
            'replies': {'steps': [{'lines': ['CFG DONE']}]},
            'evidence_refs': ['0x08000500'], 'description': 'Enters config mode.',
        }]}
        for row in table['operations']['set_level']['rows']:
            row['replies']['steps'] = [{'lines': ['CFG DONE']}, *row['replies']['steps']]
        res = behaviour_check(model, table)
        self.assertFalse(res['ok'], res)
        self.assertTrue(any('set_level' in json.dumps(d) and 'enter_cfg' in json.dumps(d) for d in res['defects']),
                        res['defects'])

        # 2. Literal first step that another operation's request with an argument can produce (`MODE 1\n`).
        arg_model = toy_behaviour_model()
        arg_model['operations']['set_level']['steps'] = [
            _line_step('MODE 1', 'prep', max_lines=1, end='MODE DONE',
                       extra_expect={'final_line_equals': 'MODE DONE', 'reject_line_prefix': ['MODE FAIL']}),
            arg_model['operations']['set_level']['steps'][0],
        ]
        arg_table = toy_behaviour_table()
        for row in arg_table['operations']['set_level']['rows']:
            row['replies']['steps'] = [{'lines': ['MODE DONE']}, *row['replies']['steps']]
        res_arg = behaviour_check(arg_model, arg_table)
        self.assertFalse(res_arg['ok'], res_arg)
        self.assertTrue(any('set_level' in json.dumps(d) and 'set_mode' in json.dumps(d) for d in res_arg['defects']),
                        res_arg['defects'])

        # 3. Firmware-split arm, load, commit has no defect.
        split_model = toy_behaviour_model()
        split_model['operations']['store'] = {
            'effect': 'write',
            'parameters': {'value': {'type': 'integer', 'minimum': 0, 'maximum': 10}},
            'outputs': {},
            'steps': [
                _line_step('ARM', 's0', max_lines=1, end='ARMED',
                           extra_expect={'final_line_equals': 'ARMED', 'reject_line_prefix': ['ERR:']}),
                _line_step([{'text': 'LOAD '}, {'arg': 'value', 'format': 'ascii'}, {'text': '\n'}],
                           's1', max_lines=1, end='LOADED',
                           extra_expect={'final_line_equals': 'LOADED', 'reject_line_prefix': ['ERR:']}),
                _line_step('COMMIT', 's2', max_lines=1, end='SAVED',
                           extra_expect={'final_line_equals': 'SAVED', 'reject_line_prefix': ['ERR:']}),
            ],
        }
        split_model['provenance'].append({'item': 'operations.store', 'source': 'made-up toy fixture'})
        split_table = toy_behaviour_table()
        split_table['operations']['store'] = {'rows': [{
            'id': 'store.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
            'replies': {'parameters': {'value': 5},
                        'steps': [{'lines': ['ARMED']}, {'lines': ['LOADED']}, {'lines': ['SAVED']}]},
            'evidence_refs': ['0x08000600'], 'description': 'Arms, loads and commits a value.',
        }]}
        res_split = behaviour_check(split_model, split_table)
        self.assertTrue(res_split['ok'], res_split)

    def test_02_B_interpret_workspace_ships_behaviour_check_and_hands_on_table(self):
        from test_supplied_stage_files import observe_stage, prepare_stage
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prepared = prepare_stage('interpret', root / 'run', root / 'worker')
            self.addCleanup(__import__('shutil').rmtree, Path(prepared['work_dir']).parent, True)
            ws = Path(prepared['work_dir'])
            self.assertTrue((ws / 'behaviour_check.py').is_file())
            self.assertIn('behaviour_check.py', json.loads((ws / 'INPUT_HASHES.json').read_text(encoding='utf-8')))
            (ws / 'model.json').write_text(json.dumps(toy_behaviour_model()), encoding='utf-8')
            (ws / 'behaviour.json').write_text(json.dumps(toy_behaviour_table()), encoding='utf-8')
            ran = subprocess.run([sys.executable, str(ws / 'behaviour_check.py'), str(ws), str(ws / 'behaviour.json')],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            checked = observe_stage('interpret', root / 'run', ws, {'status': 'completed'})
            names = sorted(Path(a).name for a in checked['artifacts'])
            self.assertIn('behaviour.json', names)
            self.assertIn('model.json', names)
            bound = checked['notes'].get('behaviour_table')
            self.assertIsInstance(bound, dict, checked)
            self.assertEqual(bound['name'], 'behaviour.json')
            self.assertTrue(bound.get('sha256'))
            self.assertTrue(bound.get('model_sha256'))

    def test_02_B_task_mode_assembly_joins_handler_behaviour_rows(self):
        from generative_driver.interpret_tasks import _Attempt, _replaced
        model = toy_behaviour_model()
        table = toy_behaviour_table()
        inventory = {
            'device': model['device'], 'channel': model['channel'], 'framing': 'lines',
            'identity': 'identify',
            'commands': [{'name': name, 'handlers': [], 'evidence': []} for name in ('identify', 'read_mode')],
        }
        fragments = {
            'identify': {
                'schema': 'interpret-fragment/1', 'operation': 'identify',
                'model': model['operations']['identify'],
                'provenance': [{'item': 'operations.identify', 'source': 'test'}],
                'replies': {'steps': [['TOY-BEHAV', 'READY']]},
                'behaviour': table['operations']['identify']['rows'],
            },
            'read_mode': {
                'schema': 'interpret-fragment/1', 'operation': 'read_mode',
                'model': model['operations']['read_mode'],
                'provenance': [{'item': 'operations.read_mode', 'source': 'test'}],
                'replies': {'steps': [['MODE:0', 'READY']]},
                'behaviour': table['operations']['read_mode']['rows'],
            },
        }
        attempt = _Attempt.__new__(_Attempt)
        attempt.notes = []
        attempt.kept = {'inventory': None, 'fragments': {}, 'assembled': {}}
        assembled, validation = attempt.assemble(inventory, fragments)
        self.assertTrue(validation['ok'], validation)
        self.assertIn('behaviour.json', assembled)
        self.assertEqual(assembled['behaviour.json']['schema'], 'interface-behaviour/1')
        self.assertEqual(list(assembled['behaviour.json']['operations']), ['identify', 'read_mode'])
        updated_row = [{**table['operations']['read_mode']['rows'][0], 'description': 'Updated description.'}]
        repaired = _replaced(assembled, {'read_mode': {**fragments['read_mode'], 'behaviour': updated_row}})
        self.assertEqual(repaired['behaviour.json']['operations']['read_mode']['rows'], updated_row)

    def test_02_C_huge_integer_in_input_test_returns_defect_without_overflow(self):
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        table = toy_behaviour_table()
        table['operations']['set_level']['rows'][1]['when']['input'][0]['value'] = 10 ** 400
        res = behaviour_check(model, table)
        self.assertFalse(res['ok'])
        self.assertTrue(any('when.input.0.value' in d['where'] for d in res['defects']), res)

    def test_02_C_replay_parameters_must_reach_row_and_not_be_shadowed_by_input_row(self):
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        # Case 1: set_level.low has when.input level < 10, but fixture supplies level=40.
        bad_own = toy_behaviour_table()
        bad_own['operations']['set_level']['rows'][1]['replies']['parameters'] = {'level': 40}
        res_own = behaviour_check(model, bad_own)
        self.assertFalse(res_own['ok'], res_own)
        self.assertTrue(any('set_level.low' in d['where'] for d in res_own['defects']), res_own)
        # Case 2: set_level.ok uses level=5, which is shadowed by earlier input-only row set_level.low (level < 10).
        shadowed = toy_behaviour_table()
        shadowed['operations']['set_level']['rows'][2]['replies']['parameters'] = {'level': 5}
        res_shadow = behaviour_check(model, shadowed)
        self.assertFalse(res_shadow['ok'], res_shadow)
        self.assertTrue(any('set_level.ok' in d['where'] for d in res_shadow['defects']), res_shadow)

    def test_02_C_uart_boot_wait_passes_offline_replay_and_clock_stays_local(self):
        from unittest.mock import patch
        from interface_runtime import transports as transport_module
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        model['channel'] = {'type': 'uart', 'baudrate': 115200, 'boot': {'line_prefix': 'BOOT:', 'timeout_ms': 1000}}
        table = toy_behaviour_table()
        seen_time = []
        real_monotonic = transport_module.time.monotonic
        res = behaviour_check(model, table)
        self.assertTrue(res['ok'], res)
        # Also verify transport_module.time was never globally monkeypatched during replay.
        orig_execute = __import__('interface_runtime.behaviour', fromlist=['execute']).execute
        def spy_execute(*args, **kwargs):
            seen_time.append(transport_module.time.monotonic is real_monotonic)
            return orig_execute(*args, **kwargs)
        with patch('interface_runtime.behaviour.execute', side_effect=spy_execute):
            res2 = behaviour_check(model, table)
        self.assertTrue(res2['ok'], res2)
        self.assertTrue(seen_time and all(seen_time), 'replay globally patched transport_module.time')

    def test_02_C3_interior_enum_overlap_across_split_literal_prefixes_is_detected(self):
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        model['operations']['cmd_a'] = {
            'effect': 'write',
            'parameters': {'arg': {'type': 'string', 'enum': ['A', 'X', 'Z']}},
            'outputs': {},
            'steps': [_line_step([{'text': 'SET M'}, {'arg': 'arg', 'format': 'ascii'}, {'text': '\n'}],
                                 'reply', max_lines=1, end='OK')],
        }
        model['operations']['cmd_b'] = {
            'effect': 'write',
            'parameters': {'arg': {'type': 'string', 'enum': ['A', 'MX', 'Z']}},
            'outputs': {},
            'steps': [
                _line_step([{'text': 'SET '}, {'arg': 'arg', 'format': 'ascii'}, {'text': '\n'}],
                           'r1', max_lines=1, end='OK'),
                _line_step([{'text': 'GO\n'}], 'r2', max_lines=1, end='OK'),
            ],
        }
        model['provenance'].extend([
            {'item': 'operations.cmd_a', 'source': 'toy'},
            {'item': 'operations.cmd_b', 'source': 'toy'},
        ])
        table = toy_behaviour_table()
        table['operations']['cmd_a'] = {'rows': [{
            'id': 'cmd_a.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
            'replies': {'parameters': {'arg': 'A'}, 'steps': [{'lines': ['OK']}]},
            'evidence_refs': ['0x1'], 'description': 'A.',
        }]}
        table['operations']['cmd_b'] = {'rows': [{
            'id': 'cmd_b.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
            'replies': {'parameters': {'arg': 'A'}, 'steps': [{'lines': ['OK']}, {'lines': ['OK']}]},
            'evidence_refs': ['0x2'], 'description': 'B.',
        }]}
        res = behaviour_check(model, table)
        self.assertFalse(res['ok'], res)
        self.assertTrue(any('cmd_b' in d['where'] and 'cmd_a' in d['what'] for d in res['defects']), res)

    def test_02_E_diff_tables_tolerates_malformed_non_list_rows(self):
        import copy
        from interface_runtime.behaviour import diff_tables
        prev = toy_behaviour_table()
        cur = copy.deepcopy(prev)
        cur['operations']['set_level'] = {'rows': 42}
        diff = diff_tables(prev, cur)
        self.assertEqual(diff['removed'], ['set_level.low', 'set_level.ok', 'set_level.running'])
        self.assertEqual(diff['added'], [])

    def test_02_C3_two_simultaneous_interior_enum_arguments_overlap_is_detected(self):
        from interface_runtime.behaviour import behaviour_check
        model = toy_behaviour_model()
        model['operations']['cmd_a'] = {
            'effect': 'write',
            'parameters': {
                'p': {'type': 'string', 'enum': ['a', 'b', 'c']},
                'q': {'type': 'string', 'enum': ['a', 'b', 'c']},
            },
            'outputs': {},
            'steps': [_line_step([{'text': 'SET X'}, {'arg': 'p', 'format': 'ascii'},
                                  {'text': ' Y'}, {'arg': 'q', 'format': 'ascii'}, {'text': '\n'}],
                                 'reply', max_lines=1, end='OK')],
        }
        model['operations']['cmd_b'] = {
            'effect': 'write',
            'parameters': {
                'p': {'type': 'string', 'enum': ['u', 'Xb', 'w']},
                'q': {'type': 'string', 'enum': ['u', 'Yb', 'w']},
            },
            'outputs': {},
            'steps': [
                _line_step([{'text': 'SET '}, {'arg': 'p', 'format': 'ascii'},
                            {'text': ' '}, {'arg': 'q', 'format': 'ascii'}, {'text': '\n'}],
                           'r1', max_lines=1, end='OK'),
                _line_step([{'text': 'GO\n'}], 'r2', max_lines=1, end='OK'),
            ],
        }
        model['provenance'].extend([
            {'item': 'operations.cmd_a', 'source': 'toy'},
            {'item': 'operations.cmd_b', 'source': 'toy'},
        ])
        table = toy_behaviour_table()
        table['operations']['cmd_a'] = {'rows': [{
            'id': 'cmd_a.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
            'replies': {'parameters': {'p': 'a', 'q': 'a'}, 'steps': [{'lines': ['OK']}]},
            'evidence_refs': ['0x1'], 'description': 'A.',
        }]}
        table['operations']['cmd_b'] = {'rows': [{
            'id': 'cmd_b.ok', 'when': {}, 'answer': 'accepts', 'effect': [],
            'replies': {'parameters': {'p': 'u', 'q': 'u'}, 'steps': [{'lines': ['OK']}, {'lines': ['OK']}]},
            'evidence_refs': ['0x2'], 'description': 'B.',
        }]}
        res = behaviour_check(model, table)
        self.assertFalse(res['ok'], res)
        self.assertTrue(any('cmd_b' in d['where'] and 'cmd_a' in d['what'] for d in res['defects']), res)


if __name__ == '__main__':
    unittest.main()
