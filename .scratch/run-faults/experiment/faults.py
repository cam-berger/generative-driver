"""What the kit does with the faults of run-faults tickets 08 to 11 (docs/adr/). Scripted workers on the invented
devices of the tests: no model runs, and no firmware or physical device is involved. results.txt holds the output at
40a2a5c.

From the root of a checkout, in about twenty seconds: uv run python .scratch/run-faults/experiment/faults.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))

import reply_shape_devices as shell
import test_behaviour_table as dimmer
import test_input_paths as generic
from input_path_fixtures import RunCase, sha256
from interface_runtime.behaviour import behaviour_check
from interface_runtime.engine import validate_model
from interface_runtime.qualify import QualifyError, validate_replies
from line_device import line_device
from test_supplied_runs import CATALOG, GAUGE, MAPPING, WORKERS, ScriptedCase, _exchange, gauge_model, gauge_table
from generative_driver.toolkit import call_tool


def reply_entry(model, operation, entry):
    try:
        validate_replies(model, {'schema': 'interface-replies/2', 'operations': {operation: entry}})
    except QualifyError as error:
        return f'refused: {error}'
    return 'valid'


def say(*lines):
    print(*lines, sep='\n   ', flush=True)


def ending(case, result):
    """The stages a run launched and whether it ended with a package, in one line."""
    packaged = any(handoff['stage'] == 'emit' and handoff['artifacts'] for handoff in result['accepted_handoffs'])
    return (' '.join(request.stage for request, _ in case.launched), ('ends with a package' if packaged else
            'ends WITHOUT a package') + f"; {result['status']}, {result['outcome_category']}: {result['reason']}")


def acquire(worker):
    for path in worker.task['inputs']:
        worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                    expected_sha256=sha256(Path(path).read_bytes()))


def start_named(worker):
    """What an interpretation's workspace names as its start: each earlier model with its number of operations, the
    sentences about it, and the sources of the feedback."""
    folder = worker.workspace
    if not (folder / 'REPAIR_CONTEXT.json').is_file():
        return None
    models = [f"{path.relative_to(folder).as_posix()} ({len(json.loads(path.read_text())['operations'])} operations)"
              for path in sorted(folder.glob('previous*/**/model.json'))]
    said = (folder / 'REPAIR_CONTEXT.json').read_text() + worker.request.prompt
    told = [text for text in ('Use them to correct the latest candidate', 'Start from previous-model/',
                              'Start from the latest candidate') if text in said]
    [feedback] = [folder / name for name in ('DEFECTS.json', 'defects.json') if (folder / name).is_file()][:1]
    return (f"has {', '.join(models)}", f"is told {'; '.join(told)}",
            f"feedback from {', '.join(entry['source'] for entry in json.loads(feedback.read_text()))}")


class OnASuppliedDevice(ScriptedCase):
    where = 'supplied device'
    read = 'level'

    def model(self):
        return gauge_model()

    def table(self):
        return gauge_table()

    def one_wrong(self, worker):
        model = gauge_model()
        model['operations']['status']['steps'][0]['tx'] = [{'text': 'Z\n'}]
        worker.write('model.json', model)

    def go(self, *, replies=None, **workers):
        self.launched = []
        device = self.device('gauge-' + str(len(self.homes)), units={'gauge': 'percent'}, values={'gauge': 42},
                             conditions=CATALOG, **({'replies': {**GAUGE, **replies}} if replies else {}))
        packaging = lambda worker: WORKERS['emit'](worker) if 'probe' in worker.task['context'] else None
        return self.run_with({**WORKERS, 'emit': packaging, **workers},
                             **self.supplied(device, effects=['read', 'write']))

    def model_dir(self, worker):
        context = worker.task['context']
        if 'capabilities_output' in context:
            Path(context['capabilities_output']).write_text(json.dumps(MAPPING), encoding='utf-8')
        return context['model_dir']


class OnTheOperatorsBinding(RunCase):
    where = "operator's binding"
    read = 'measure'

    def model(self):
        return generic.model()

    def table(self):
        return generic.table(generic.model())

    def one_wrong(self, worker):
        model = generic.model()
        model['operations']['measure']['steps'][0]['tx'] = [{'text': 'Z\n'}]
        generic.hand_on(worker, model)

    def go(self, *, replies=None, **workers):
        self.launched = []
        (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)
        with line_device({b'ID?': b'DEMO-42\n', b'T': b'T:21.5\n', **(replies or {})}) as binding:
            return self.run_with({'acquire': acquire, 'probe': generic.probe_each, 'emit': generic.emit, **workers},
                                 binding=binding, effects=['read', 'write'],
                                 inputs={'firmware.bin': str(self.root / 'firmware.bin')})

    def model_dir(self, worker):
        return str(generic.given_model(worker))


class Faults:
    """Each case on both paths."""

    def right(self, worker):
        worker.write('model.json', self.model())
        worker.write('behaviour.json', self.table())

    def no_operations(self, worker):
        worker.write('model.json', {**self.model(), 'operations': {}, 'provenance': []})
        worker.write('NOTES.md', 'Stopped before the operations were read.\n')

    def rounds(self, title, *writes):
        starts = []

        def interpret(worker):
            starts.append(start_named(worker))
            writes[min(len(starts), len(writes)) - 1](worker)
        result = self.go(interpret=interpret)
        say(f'08 {self.where}: {title}', *ending(self, result),
            *(f'round {number} ' + '\n      '.join(start) for number, start in enumerate(starts, 1) if start))

    def test_08_a_model_without_operations(self):
        self.rounds('a model without operations, then the right one', self.no_operations, self.right)
        self.rounds('one wrong operation, then twice a model without operations', self.one_wrong, self.no_operations)
        self.rounds('control: one wrong operation, then twice no model at all', self.one_wrong,
                    lambda worker: worker.write('NOTES.md', 'Stopped before the operations were read.\n'))

    def test_09_a_model_tested_without_probe_run(self):
        answers = []

        def execute(worker):
            answers.append(worker.tool('interface_execute', model_dir=self.model_dir(worker), operation=self.read))
        result = self.go(interpret=self.right, probe=execute, ground=execute)
        say(f'09 {self.where}: probe and ground call interface_execute alone, ok: {[got["ok"] for got in answers]}',
            *ending(self, result))

    def test_11_a_write_the_device_refuses(self):
        calls = []

        def interpret(worker):
            model, table = {**self.model(), 'schema': 'interface-model/9'}, self.table()
            step = _exchange('', 'reply', expect={'prefix_hex': b'OK'.hex(), 'reject_line_prefix': ['ERR']})
            model['operations']['set_level'] = {
                'effect': 'write', 'outputs': {},
                'parameters': {'level': {'type': 'integer', 'minimum': 0, 'maximum': 100}},
                'steps': [{**step, 'tx': [{'text': 'W'}, {'arg': 'level', 'format': 'ascii'}, {'text': '\n'}]}]}
            model['provenance'].append({'item': 'operations.set_level', 'source': 'the supplied firmware'})
            above = {'input': [{'parameter': 'level', 'operator': 'gt', 'value': 50}]}
            table['operations']['set_level'] = {'rows': [
                dimmer.row('set_level.high', 'rejects', [['ERR range']], when=above, parameters={'level': 99}),
                dimmer.row('set_level.ok', 'accepts', [['OK']], parameters={'level': 10})]}
            worker.write('model.json', model)
            worker.write('behaviour.json', table)

        def probe(worker):
            folder = self.model_dir(worker)
            for operation, parameters in (('set_level', {'level': 99}), (self.read, {}), ('set_level', {'level': 10})):
                got = worker.tool('interface_execute', model_dir=folder, operation=operation, parameters=parameters)
                last = {} if isinstance(got, Exception) else got['transcript'][-1]
                calls.append(f'{operation} {parameters}: ' + (
                    'NOT SENT: ' + str(got) if isinstance(got, Exception) else 'ok' if got['ok'] else
                    f"answered {bytes.fromhex(last['rx_hex'])}, device_rejected {last.get('device_rejected')}, "
                    f"predicted by {got.get('predicted')}"))
        result = self.go(replies={b'W99': b'ERR range\n', b'W10': b'OK\n'}, interpret=interpret, probe=probe)
        say(f'11 {self.where}: a write the device answers with ERR, a read, another write', *calls,
            ' '.join(request.stage for request, _ in self.launched)
            + f"; {result['status']}, {result['outcome_category']}: {result['reason']}",
            f"device replaced: {sum(event['kind'] == 'emulator.recovered' for event in self.events())}")


class Supplied(Faults, OnASuppliedDevice):
    pass


class Operators(Faults, OnTheOperatorsBinding):
    pass


class Drops(dimmer.Firmware):
    """The dimmer of the tests, whose running mode answers `SET` as if accepted, and stores the level or not."""
    stores = False

    def get(self, line):
        if line.startswith(b'SET ') and self.mode == 3:
            self.level = int(line[4:]) if self.stores else self.level
            return b'SET DONE\n'
        return super().get(line)


class DroppedCommands(RunCase):
    def call(self, serving, model, table, operation, row, parameters):
        with tempfile.TemporaryDirectory() as temporary, serving as binding:
            folder = Path(temporary).resolve() / 'model'
            folder.mkdir()
            (folder / 'model.json').write_text(json.dumps(model), encoding='utf-8')
            (folder / 'behaviour.json').write_text(json.dumps(table), encoding='utf-8')
            return call_tool('interface_execute', {
                'run_dir': str(folder.parent / 'run'), 'model_dir': str(folder), 'operation': operation, 'row': row,
                'parameters': parameters, 'binding': binding, 'allow_effects': ['write']})

    def test_10_a_command_the_device_drops(self):
        checked = lambda model, table: 'valid' if behaviour_check(model, table)['ok'] else 'a defect'
        say('10 dropped, and nothing comes back: a silent row is ' + checked(dimmer.dimmer(), dimmer.behaviour()))
        table = dimmer.live_behaviour()
        table['operations']['set_level']['rows'][0] = dimmer.row(
            'set_level.running', 'accepts', [['SET DONE']], when=dimmer.RUNNING, parameters={'level': 40})
        table['operations']['read_level']['rows'].pop(0)
        lines = ['an accepts row with no effect is ' + checked(dimmer.dimmer(), table)]
        for stores in (False, True):
            device = Drops(mode=3, faults=('answers while running',))
            device.stores, before = stores, device.level
            got = self.call(line_device(device), dimmer.dimmer(), table, 'set_level', 'set_level.running',
                            {'level': 77})
            lines.append(f'the level goes from {before} to {device.level}: the row is marked {got["row"]["mark"]}')
        say('10 dropped, and answered as if accepted', *lines)
        model, table = dimmer.dimmer(), dimmer.behaviour()
        [step] = model['operations']['sleep']['steps']
        step.pop('expect')
        step['rx'] = {'mode': 'exact', 'length': 0}
        nothing = {'steps': [{'hex': ''}]}
        table['operations']['sleep']['rows'] = [dimmer.row('sleep.ok', 'accepts', nothing['steps'])]
        say('10 a command that never has a reply, on a serial channel: the model is '
            + ('valid' if validate_model(model)['ok'] else 'a defect'),
            'a row that says so is ' + checked(model, table),
            'an entry of replies.json that says so is ' + reply_entry(model, 'sleep', nothing))
        busy, lines = {'unobservable': 'the shell is busy storing'}, []
        for answer in ('accepts', 'rejects', 'silent'):
            table = shell.shell_behaviour()
            replies = [] if answer == 'silent' else [shell.said('level')]
            table['operations']['read_level']['rows'].insert(
                0, shell._row('read_level.busy', answer, replies, 'Dropped while busy.', busy, {}))
            lines.append(f'a row that says {answer} is ' + checked(shell.shell_model(), table))
        dropping = lambda: shell.serving(shell.shell(replies={b'level': b'level\r\n> '}))
        got = self.call(dropping(), shell.shell_model(), table, 'read_level', 'read_level.busy', {})
        lines.append(f'on the device, the silent row is marked {got["row"]["mark"]}, answer {got["row"]["answer"]}, '
                     f'error {got["error"]["fault"]}: {got["error"]["message"]}')
        (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)

        def interpret(worker):
            for name, content in (('model.json', shell.shell_model()), ('replies.json', shell.shell_replies()),
                                  ('behaviour.json', table)):
                worker.write(name, content)

        def probe(worker):
            worker.tool('interface_execute', model_dir=str(generic.given_model(worker)), operation='read_level',
                        row='read_level.busy')
        with dropping() as binding:
            self.run_with({'acquire': acquire, 'interpret': interpret, 'probe': probe}, binding=binding,
                          inputs={'firmware.bin': str(self.root / 'firmware.bin')}, effects=['read', 'write'],
                          max_revisions=1)
        lines.append(f"in a run, repairs started: {sum(event['kind'] == 'run.revision' for event in self.events())}")
        say('10 dropped, and only the prompt comes back', *lines)


if __name__ == '__main__':
    names = ['Supplied.test_08_a_model_without_operations', 'Operators.test_08_a_model_without_operations',
             'Supplied.test_09_a_model_tested_without_probe_run', 'Operators.test_09_a_model_tested_without_probe_run',
             'DroppedCommands.test_10_a_command_the_device_drops',
             'Supplied.test_11_a_write_the_device_refuses', 'Operators.test_11_a_write_the_device_refuses']
    suite = unittest.defaultTestLoader.loadTestsFromNames(names, sys.modules[__name__])
    sys.exit(not unittest.TextTestRunner(verbosity=0).run(suite).wasSuccessful())
