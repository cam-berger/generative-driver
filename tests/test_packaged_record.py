"""Which probe record a package holds (generality-eval, after ticket 06), and which calls leave one (run-faults ticket
09).

A package holds one record, and the tool's own verdict on a driver rests on it. Both paths are asked here: a run on the
binding an operator names, which is the path a physical device takes, and a run on a device a client supplies.

Hand-written records, and in-process runs with scripted workers on the hand-written gauge. Temporary folders only; no
model, no emulator and no hardware.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import test_behaviour_table as dimmer
import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver.emitted_package import REPLAYED
from generative_driver.integrity import digest
from generative_driver.stage_preparation import _emit_inputs
from generative_driver.supplied.stages import prepare_stage
from generative_driver.toolkit import call_tool
from line_device import line_device


def gauge_model():
    """The gauge's model with three operations that can leave the device unasked: `settle` only waits, `name` sends the
    identity's request, and `ask` sends it when its `pad` is empty."""
    model = supplied.gauge_model()
    identify = model['operations']['identify']['steps'][0]
    ask = {**identify, 'tx': [{'text': 'ID?'}, {'arg': 'pad', 'format': 'raw'}, {'text': '\n'}]}
    read = lambda step, **parameters: {'effect': 'read', 'parameters': parameters, 'outputs': {}, 'steps': [step]}
    model['operations'].update(settle=read({'op': 'delay', 'ms': 1}), name=read(copy.deepcopy(identify)),
                               ask=read(ask, pad={'type': 'bytes', 'min_length': 0, 'max_length': 2}))
    return model


class PackagedRecordTests(unittest.TestCase):
    """What the emit stage gets of the records the probe and ground workers wrote."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.handoffs = 0

    def handoff(self, stage, model, calls=()):
        """An accepted handoff of `stage` on `model`, with the record of each of `calls`: an operation, its parameters
        and whether the call succeeded. A record holds as `written` its stage, its number, from 1, and its operation."""
        self.handoffs += 1
        folder = self.root / f'{self.handoffs}-{stage}'
        driver = folder / 'model' / 'model.json'
        driver.parent.mkdir(parents=True)
        driver.write_text(json.dumps(model), encoding='utf-8')
        if stage == 'interpret':
            return {'stage': stage, 'artifacts': [{'path': str(driver.parent), 'sha256': digest(driver.parent)}]}
        artifacts, bound = [{'path': str(driver), 'sha256': digest(driver)}], []
        for number, (operation, parameters, ok) in enumerate(calls, 1):
            path = folder / f'{number}-interface-{number}.json'
            path.write_text(json.dumps({
                'schema': 'interface-probe/1', 'ok': ok, 'model_sha256': digest(driver), 'operation': operation,
                'parameters': parameters, 'written': f'{stage} {number} {operation}'}), encoding='utf-8')
            artifacts.append({'path': str(path), 'sha256': digest(path)})
            bound.append({'name': path.name, 'sha256': digest(path), 'model_sha256': digest(driver.parent)})
        return {'stage': stage, 'artifacts': artifacts, 'notes': {'inline': {'configurator': {'records': bound}}}}

    def taken(self, accepted):
        """The model and the record each path gives its emit worker, the record as `written` names it."""
        on_binding, _ = _emit_inputs(accepted)
        self.handoffs += 1
        on_device = prepare_stage(
            'emit', self.root / 'run', self.root / f'{self.handoffs}-emit', accepted, {},
            firmware=supplied.hand_written_firmware(self.root), mission=supplied.MISSION)['inputs']
        read = lambda path: json.loads(Path(path).read_text(encoding='utf-8'))
        return {path: (read(Path(model) / 'model.json'), read(record)['written'])
                for path, (model, record) in (('binding', on_binding), ('supplied device', on_device))}

    def test_eval06_V10_a_package_holds_the_newest_record_of_a_function_whatever_else_was_probed(self):
        model = gauge_model()
        ran = lambda operation, ok=True, **parameters: (operation, parameters, ok)
        identity, level, status = ran('identify'), ran('level'), ran('status')
        for name, probed, grounded, taken in (
                ('the identity last', [level, identity], [], 'probe 1 level'),
                ('the identity first', [identity, level], [], 'probe 2 level'),
                ('two functions', [level, status], [], 'probe 2 status'),
                ('the identity alone in ground', [level], [identity], 'probe 1 level'),
                ('a function in both stages', [level], [status, identity], 'ground 1 status'),
                ('a function that failed since', [level, ran('status', False)], [identity], 'probe 1 level'),
                ('nothing else asked of the device', [level], [ran('settle'), ran('name'), ran('ask', pad='')],
                 'probe 1 level'),
                ('an argument that asks something else', [level, ran('ask', pad='31')], [ran('ask', pad='')],
                 'probe 2 ask'),
                # Without a function the newest record is taken, and the verdict says that it shows none.
                ('no function', [identity, ran('level', False)], [ran('name'), identity], 'ground 2 identify')):
            with self.subTest(name):
                accepted = [self.handoff('interpret', model), self.handoff('probe', model, probed),
                            self.handoff('ground', model, grounded)]
                self.assertEqual(self.taken(accepted), dict.fromkeys(('binding', 'supplied device'), (model, taken)))

    def test_eval06_V11_a_function_an_earlier_model_ran_does_not_put_that_model_in_the_package(self):
        first, repaired = gauge_model(), gauge_model()
        repaired['operations']['level']['outputs']['level']['scale'] = 0.1
        read = lambda *operations: [(operation, {}, True) for operation in operations]
        accepted = [self.handoff('interpret', first), self.handoff('probe', first, read('level')),
                    self.handoff('interpret', repaired), self.handoff('probe', repaired, read('identify'))]
        self.assertEqual(self.taken(accepted),
                         dict.fromkeys(('binding', 'supplied device'), (repaired, 'probe 1 identify')))


class ProbingOrderTests(supplied.ScriptedCase):
    """The tool's own verdict on a driver whose worker read the identity before and after the functions."""

    def judged(self, **run):
        """The result of a run on the gauge, and the operation whose record its package holds."""
        def interpret(worker):
            worker.write('model.json', supplied.gauge_model())
            worker.write('behaviour.json', supplied.gauge_table())

        def probe(worker):
            for operation in ('identify', 'level', 'status', 'identify'):
                worker.tool('probe_run', model_dir=str(generic.given_model(worker)), operation=operation, n=1)
        result = self.run_with({'acquire': run.pop('acquire', None), 'interpret': interpret, 'probe': probe,
                                'emit': generic.emit}, **run)
        [package] = self.handoffs(result, 'emit')[0]['artifacts']
        [record] = (Path(package['path']) / 'evidence').iterdir()
        return result, json.loads(record.read_text(encoding='utf-8'))['operation']

    def test_eval06_V12_on_the_operators_binding_the_verdict_is_about_the_last_function_the_worker_read(self):
        with line_device(supplied.GAUGE) as binding:
            result, operation = self.judged(binding=binding)
        self.assertEqual((operation, result['reason']), ('status', 'Final verdict: equivalent'))

    def test_eval06_V12_on_a_supplied_device_the_verdict_is_about_the_last_function_the_worker_read(self):
        result, operation = self.judged(acquire=supplied.acquire, **self.supplied())
        self.assertEqual((operation, result['progress']['own_verdict']),
                         ('status', {'equivalent': True, 'basis': 'self-evidence', 'diff': []}))


class LiveCallRecordTests(supplied.ScriptedCase):
    """A live `interface_execute` that succeeds leaves the record `probe_run` leaves, so a worker that tests its model
    with it alone has tested the driver the run ends with."""

    def each_path(self, *, interpret=supplied.interpret, **workers):
        """The name of each path, the result of a run on it with the scripted `workers`, and the request lines its gauge
        got. `self.replies` are the answers of the gauge that runs, which a worker may change."""
        script, grants = {'interpret': interpret, 'emit': generic.emit, **workers}, {'effects': ['read', 'write']}
        self.replies, lines = {**supplied.GAUGE, b'Z0': b'OK\n'}, []
        with line_device(self.replies, lines) as binding:
            yield 'binding', self.run_with(script, binding=binding, max_revisions=0, **grants), lines
        device = self.device('gauge-' + str(len(self.homes)), replies=self.replies)
        self.replies = device.replies
        yield 'supplied device', self.run_with({**script, 'acquire': supplied.acquire},
                                               **self.supplied(device, max_revisions=0, **grants)), device.lines

    @staticmethod
    def call(worker, operation, tool='interface_execute', model=None, **more):
        return worker.tool(tool, model_dir=str(model or generic.given_model(worker)), operation=operation,
                           **({'n': 1} if tool == 'probe_run' else {}), **more)

    @staticmethod
    def with_a_write(*kept):
        """An interpretation that leaves the gauge's model with the operations `kept` and the write `zero`."""
        def interpret(worker):
            model, table = supplied.gauge_model(), supplied.gauge_table()
            for operation in set(model['operations']) - set(kept):
                del model['operations'][operation], table['operations'][operation]
            step = supplied._exchange('Z', 'reply', expect={'equals_hex': b'OK\n'.hex()})
            step['tx'] += [{'arg': 'channel', 'format': 'ascii'}, {'text': '\n'}]
            model['operations']['zero'] = {
                'effect': 'write', 'parameters': {'channel': {'type': 'integer', 'minimum': 0, 'maximum': 1}},
                'outputs': {}, 'steps': [step]}
            model['provenance'] = [{'item': 'operations.' + name, 'source': 'the supplied firmware'}
                                   for name in model['operations']]
            table['operations']['zero'] = {'rows': [{**table['operations']['identify']['rows'][0], 'id': 'zero.ok',
                                                     'replies': {'steps': [['OK']], 'parameters': {'channel': 0}}}]}
            worker.write('model.json', model)
            worker.write('behaviour.json', table)
        return interpret

    def packaged(self, result):
        """The operation of the record in the run's package, and how the emit check verified that package."""
        [emitted] = self.handoffs(result, 'emit')
        [package], [check] = emitted['artifacts'], emitted['checks']
        [record] = (Path(package['path']) / 'evidence').iterdir()
        return json.loads(record.read_text(encoding='utf-8'))['operation'], check['verified_by']

    def test_09_V13_a_probe_worker_that_only_executes_ends_the_run_with_a_package_that_replays_the_device(self):
        for path, result, _ in self.each_path(probe=lambda worker: self.call(worker, 'level'), reuse=supplied.reuse):
            with self.subTest(path=path):
                self.assertEqual(self.packaged(result), ('level', [REPLAYED]))
                [reuse] = self.workers('reuse')
                self.assertEqual([called['ok'] for called in reuse.reused], [True, True])

    def test_09_V14_a_call_that_fails_a_replay_and_a_row_that_does_not_apply_leave_no_record(self):
        folder, firmware = self.root / 'model', dimmer.Firmware()
        folder.mkdir()
        (folder / 'model.json').write_text(json.dumps(dimmer.dimmer()), encoding='utf-8')
        (folder / 'behaviour.json').write_text(json.dumps(dimmer.live_behaviour()), encoding='utf-8')
        with line_device(firmware) as binding:
            execute = lambda **more: call_tool('interface_execute', {
                'run_dir': str(self.root / 'run'), 'model_dir': str(folder), 'operation': 'read_level', **more})
            answered = execute(binding=binding)
            recorded = json.loads(Path(answered['probe']).read_text(encoding='utf-8'))
            replay = self.root / 'replay.json'
            replay.write_text(json.dumps({'schema': 'interface-replay/1', 'transactions': recorded['transactions']}),
                              encoding='utf-8')
            firmware.mode = 3    # Running, the dimmer answers a level query with an error.
            for name, ok, got in (('a call that fails', False, execute(binding=binding)),
                                  ('a row that does not apply', False, execute(binding=binding, row='read_level.ok')),
                                  ('a replay', True, execute(replay=str(replay)))):
                with self.subTest(name):
                    self.assertEqual((got['ok'], 'probe' in got), (ok, False), got)
        self.assertEqual(list((self.root / 'run').rglob('interface-*.json')), [Path(answered['probe'])])

    def test_09_V15_a_model_whose_only_function_writes_is_packaged_from_the_one_write_that_succeeded(self):
        def probe(worker):
            self.call(worker, 'zero', parameters={'channel': 0})
        for path, result, lines in self.each_path(interpret=self.with_a_write('identify'), probe=probe):
            with self.subTest(path=path):
                self.assertEqual(self.packaged(result), ('zero', [REPLAYED]))
                self.assertEqual(lines.count(b'Z0'), 1, lines)

    def test_09_V16_after_many_calls_a_stage_hands_on_the_newest_successful_record_of_each_operation(self):
        def test(worker):
            self.replies[b'S?'] = b'S:7\n'
            worker.write('mine/model.json', {**supplied.gauge_model(), 'device': {'name': 'GAUGE-1, rewritten'}})
            calls = [('level',), ('status',), ('level', 'probe_run'), ('level',), ('level', 'probe_run'), ('level',),
                     ('level', 'interface_execute', worker.workspace / 'mine')]
            worker.got = [self.call(worker, *call) for call in calls]
            self.replies[b'S?'] = b'?\n'
            self.assertFalse(self.call(worker, 'status')['ok'])
        for path, result, _ in self.each_path(probe=test, ground=test):
            for stage in ('probe', 'ground'):
                with self.subTest(path=path, stage=stage):
                    [worker], [handoff] = self.workers(stage), self.handoffs(result, stage)
                    observed = handoff['notes']['inline']['configurator']
                    records = observed['records']
                    # Every record of probe_run, and of the calls the last that succeeded of each operation of a model.
                    self.assertEqual([record['sha256'] for record in records],
                                     [digest(worker.got[number]['probe']) for number in (1, 2, 4, 5, 6)])
                    self.assertLessEqual({record['sha256'] for record in records},
                                         {artifact['sha256'] for artifact in handoff['artifacts']})
                    # The worker's own model tested nothing that was assigned: its call is named as another model's.
                    self.assertEqual([check['other_model_runs'] for check in observed['checks']
                                      if 'other_model_runs' in check], [[records[-1]['dispatch_id']]])

    def test_09_V17_the_identity_alone_gives_the_verdict_it_gives_through_probe_run(self):
        def verdicts(tool):
            """The tool's own verdict of a run on each path whose workers read the identity alone with `tool`."""
            return {path: result['progress'].get('own_verdict') or result['equivalence']
                    for path, result, _ in self.each_path(probe=lambda worker: self.call(worker, 'identify', tool))}
        executed, probed = verdicts('interface_execute'), verdicts('probe_run')
        for path in probed:
            with self.subTest(path=path):
                self.assertIs(probed[path]['equivalent'], False)
                self.assertEqual(*({key: verdict[path][key] for key in ('equivalent', 'basis', 'diff')}
                                   for verdict in (executed, probed)))

    def test_09_V18_a_write_that_succeeded_stays_one_when_the_host_cannot_write_its_record(self):
        def probe(worker):
            blocked = worker.workspace / 'tools' / 'probe'    # A file stands where the folder of the records belongs.
            blocked.parent.mkdir(exist_ok=True)
            blocked.write_text('not a folder', encoding='utf-8')
            worker.got = [self.call(worker, 'zero', tool, parameters={'channel': 0})
                          for tool in ('interface_execute', 'probe_run')]
            blocked.unlink()
            self.call(worker, 'level')
        for path, result, lines in self.each_path(interpret=self.with_a_write('identify', 'level'), probe=probe):
            with self.subTest(path=path):
                [worker] = self.workers('probe')
                executed, probed = worker.got
                for got, record in ((executed, executed), (probed, probed['results'][0])):
                    self.assertEqual((got['ok'], got['_exit'], got['probe']), (True, 0, None), got)
                    self.assertIn('FileExistsError', got['record_error'])
                    # What the device did is in the result, whatever became of the record.
                    self.assertEqual([step['rx_hex'] for step in record['transcript']][-1], b'OK\n'.hex())
                # The outcome of each write is known, so the run goes on and nothing holds back the next call.
                self.assertEqual((lines.count(b'Z0'), result['uncertain_effect']), (2, False), result)
                self.assertEqual(self.packaged(result), ('level', [REPLAYED]))


if __name__ == '__main__':
    unittest.main()
