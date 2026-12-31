"""What the kit does with the faults of run-faults tickets 10 and 11 (docs/adr/). Scripted workers on the invented
devices of the tests: no model runs, and no firmware or physical device is involved. results.txt holds the output.

From the root of a checkout, in a few seconds: uv run python .scratch/run-faults/experiment/faults.py"""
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
from interface_runtime.qualify import QualifyError, qualify, validate_replies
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


def acquire(worker):
    for path in worker.task['inputs']:
        worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                    expected_sha256=sha256(Path(path).read_bytes()))


class OnASuppliedDevice(ScriptedCase):
    where = 'supplied device'
    read = 'level'

    def model(self):
        return gauge_model()

    def table(self):
        return gauge_table()

    def go(self, *, replies=None, **workers):
        self.launched = []
        device = self.device('gauge-' + str(len(self.homes)), units={'gauge': 'percent'}, values={'gauge': 42},
                             conditions=CATALOG, **({'replies': {**GAUGE, **replies}} if replies else {}))
        return self.run_with({**WORKERS, **workers}, **self.supplied(device, effects=['read', 'write']))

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

    def go(self, *, replies=None, **workers):
        self.launched = []
        (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)
        with line_device({b'ID?': b'DEMO-42\n', b'T': b'T:21.5\n', **(replies or {})}) as binding:
            return self.run_with({'acquire': acquire, 'probe': generic.probe_each, 'emit': generic.emit, **workers},
                                 binding=binding, effects=['read', 'write'],
                                 inputs={'firmware.bin': str(self.root / 'firmware.bin')})

    def model_dir(self, worker):
        return str(generic.given_model(worker))


class RefusedWrite:
    """The case of ticket 11 on both paths."""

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


class Supplied(RefusedWrite, OnASuppliedDevice):
    pass


class Operators(RefusedWrite, OnTheOperatorsBinding):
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

    def test_10_a_driver_that_takes_the_prompt_alone_for_an_acceptance(self):
        """The busy shell ignores `level 7` and prints its prompt. Each driver reports that as done, and the worker
        that wrote the driver wrote the table."""
        command = [{'text': 'level '}, {'arg': 'level', 'format': 'ascii'}]
        echo_line = shell.command(command, 'done', 2)
        del echo_line['echo']    # An undeclared echo is the first line of the reply.
        echo_line['expect'] = {'first_line_prefix': 'level ', 'reject_line_prefix': ['ERR']}
        prompt = shell.command(command, 'done', 1)
        prompt['rx'] = {'mode': 'until', 'delimiter_hex': b'> '.hex(), 'max_bytes': 256}
        prompt['expect'] = {'contains_text': '> ', 'reject_line_prefix': ['ERR']}
        echo = b'level 7\r\n'.hex()
        lines = []
        for title, step, ignored, done in (
                ('checks an echo it does not declare', echo_line, ['level 7', '> '], ['level 7', 'OK', '> ']),
                ('checks the prompt', prompt, {'echo_hex': echo, 'hex': b'> '.hex()},
                 {'echo_hex': echo, 'hex': b'OK\r\n> '.hex()})):
            model, table, replies = shell.shell_model(), shell.shell_behaviour(), shell.shell_replies()
            model['operations']['set_level']['steps'] = [step]
            replies['operations']['set_level']['steps'] = [done]
            accepted = shell._row('set_level.ok', 'accepts', [done], 'Stores the level.', None, {'level': 7})
            accepted['effect'] = [{'observation': {'operation': 'read_level', 'parameters': {}, 'output': 'level'},
                                   'becomes': {'parameter': 'level'}}]
            table['operations']['set_level']['rows'] = [
                shell._row('set_level.busy', 'accepts', [ignored], 'Ignored while busy.',
                           {'unobservable': 'the shell is busy storing'}, {'level': 7}), accepted]
            suite = qualify(model, replies)['operations']['set_level']
            gaps = sorted({gap for variant in suite['variants'].values() for gap in variant['guard_gaps']})
            lines.append(f"{title}: the model is {'valid' if validate_model(model)['ok'] else 'a defect'}, the table is "
                         f"{'valid' if behaviour_check(model, table)['ok'] else 'a defect'}, the driver "
                         + ('qualifies' if suite['qualifies'] else 'does not qualify (' + ', '.join(gaps) + ')'))
            state, calls = {'level': 40}, []
            (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)

            def interpret(worker):
                for name, content in (('model.json', model), ('replies.json', replies), ('behaviour.json', table)):
                    worker.write(name, content)

            def probe(worker):
                worker.tool('probe_run', model_dir=str(generic.given_model(worker)), operation='read_level', n=1)

            def ground(worker):
                calls.append(worker.tool('interface_execute', model_dir=str(generic.given_model(worker)),
                                         operation='set_level', row='set_level.busy', parameters={'level': 7}))
            with shell.serving(shell.shell(state, {b'level 7': b'level 7\r\n> '})) as binding:
                result = self.run_with({'acquire': acquire, 'interpret': interpret, 'probe': probe, 'ground': ground,
                                        'emit': generic.emit}, binding=binding, effects=['read', 'write'],
                                       inputs={'firmware.bin': str(self.root / 'firmware.bin')})
            [got] = calls
            lines.append(f"   in a run: level 7 is reported {'done' if got['ok'] else 'not done'}, the level stays "
                         f"{state['level']}, the row is marked {got['row']['mark']}; repairs started: "
                         f"{sum(event['kind'] == 'run.revision' for event in self.events())}; {result['reason']}")
        say('10 dropped, only the prompt comes back, and the driver takes that for an acceptance', *lines)


if __name__ == '__main__':
    names = ['DroppedCommands.test_10_a_command_the_device_drops',
             'DroppedCommands.test_10_a_driver_that_takes_the_prompt_alone_for_an_acceptance',
             'Supplied.test_11_a_write_the_device_refuses', 'Operators.test_11_a_write_the_device_refuses']
    suite = unittest.defaultTestLoader.loadTestsFromNames(names, sys.modules[__name__])
    sys.exit(not unittest.TextTestRunner(verbosity=0).run(suite).wasSuccessful())
