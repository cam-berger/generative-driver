"""Which probe record a package holds (generality-eval, after ticket 06).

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

import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver.configurator import Controller
from generative_driver.integrity import digest
from generative_driver.supplied.stages import prepare_stage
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
        on_binding, _ = Controller._emit_inputs(accepted)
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


if __name__ == '__main__':
    unittest.main()
