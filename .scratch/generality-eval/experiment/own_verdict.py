"""What the kit's own verdict says of a right and of a wrong driver (ADR 0013, decision 7).

    PYTHONPATH=src:tests python .scratch/generality-eval/experiment/own_verdict.py

Scripted workers and the tests' invented gauge, whose level is 42 and whose status is 7; no model, no emulator, no
password. The author of the wrong driver took the status command for the level command, in the model and in its
behaviour table. Each driver runs on the operator's binding, as a physical device is run, where the kit's verdict ends
the run; and on a supplied device, whose client grades it. The probe worker tries the identity first or last: the
emit stage packages one of its records and the kit's verdict rests on that one, so the order must not show in the
verdict. It names a row of the table with each call, to show what a verdict that asks for tested rows (ADR 0016) would
say. `stored_verdicts.py` then counts the kit's verdicts against the grades, from the records the graded runs left.
`results.txt` is the recorded output.
"""
import copy
import json
import unittest
from pathlib import Path

import stored_verdicts
import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver import client_interface
from line_device import line_device


def right():
    return supplied.gauge_model(), supplied.gauge_table()


def wrong():
    model, table = right()
    model['operations']['level']['steps'] = copy.deepcopy(model['operations']['status']['steps'])
    model['operations']['level']['outputs']['level']['prefix'] = 'S:'
    table['operations']['level']['rows'][0]['replies'] = {'steps': [['S:7']]}
    return model, table


ORDERS = {'first': ('identify', 'level', 'status'), 'last': ('level', 'status', 'identify')}


class OwnVerdict(supplied.ScriptedCase):
    def workers_of(self, driver, order):
        """The workers of a run that writes `driver` and probes in `order`."""
        def interpret(worker):
            for name, value in zip(('model.json', 'behaviour.json'), driver()):
                worker.write(name, value)

        def probe(worker):
            mapping = (worker.task.get('context') or {}).get('capabilities_output')
            if mapping:
                Path(mapping).write_text(json.dumps(supplied.MAPPING), encoding='utf-8')
            for operation in order:
                worker.tool('probe_run', model_dir=str(generic.given_model(worker)), operation=operation, n=1,
                            row=operation + '.ok')
        return {'interpret': interpret, 'probe': probe}

    def show(self, name, where, when, result, verdict):
        level = next(event['data']['result']['outputs']['level'] for event in self.events('tool.finished')
                     if event['data']['name'].endswith('_level') and event['data']['result'].get('ok'))
        print(f'{name} driver {where}, identity probed {when}: reads the level as {level:g}')
        print('  the run ends:', result['reason'].split(';')[0])
        print("  the kit's own verdict:", stored_verdicts.claim(verdict))
        rows = self.handoffs(result, 'emit')[0]['notes']['inline']['configurator']['behaviour']['counts']
        print(f"  the driver's behaviour table: the device agreed with {rows['agreed']} of {rows['listed']} rows")

    def test_both_drivers(self):
        for driver in (right, wrong):
            for when, order in ORDERS.items():
                with line_device(supplied.GAUGE) as binding:
                    result = self.run_with({**self.workers_of(driver, order), 'emit': generic.emit,
                                            'reuse': generic.reuse}, binding=binding)
                self.show(driver.__name__, "on the operator's binding", when, result, result['equivalence'])
        graded = []
        for driver in (right, wrong):
            for when, order in ORDERS.items():
                device = self.device(f'device-{len(self.homes)}')
                result = self.run_with({**supplied.WORKERS, **self.workers_of(driver, order)}, **self.supplied(device))
                graded.append(self.controller.home)
                equal = driver is right
                frozen = client_interface.frozen_driver(result['accepted_handoffs'])
                grade = {**supplied.VERDICT, 'frozen_artifact_sha256': frozen['sha256'], 'equivalent': equal,
                         'checks': [{'id': 'reads the level', 'passed': equal}], 'passed': int(equal),
                         'diff': [] if equal else [{'id': 'reads the level', 'reason': 'the level differs'}]}
                self.controller.call('record_evaluation', {**self.run, 'token': supplied.TOKEN, 'equivalence': grade})
                result = self.controller.call('result', self.run)
                self.show(driver.__name__, 'on a supplied device', when, result, result['progress']['own_verdict'])
        print('the runs on a supplied device, counted by stored_verdicts.py')
        stored_verdicts.report(graded)


if __name__ == '__main__':
    unittest.main(argv=['own_verdict'], verbosity=0)
