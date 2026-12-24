"""What the kit's own verdict says of a right and of a wrong driver (generality-eval ticket 06).

    PYTHONPATH=src:tests python .scratch/generality-eval/experiment/own_verdict.py

Scripted workers and the tests' invented gauge, whose level is 42 and whose status is 7; no model, no emulator, no
password. The author of the wrong driver took the status command for the level command, in the model and in its
behaviour table. Each driver makes two runs: one on the operator's binding, as a physical device is run, which the
kit judges itself; and one on a supplied device, which waits for a grader. The second run's own records are then given
to the rule that judged the first. `results.txt` beside this file is the recorded output, 2026-12-23 at `6f56c2b`.
"""
import copy
import json
import unittest
from unittest.mock import patch

import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver import configurator
from line_device import line_device

right_model, right_table = supplied.gauge_model, supplied.gauge_table


def wrong_model():
    model = right_model()
    model['operations']['level']['steps'] = copy.deepcopy(model['operations']['status']['steps'])
    model['operations']['level']['outputs']['level']['prefix'] = 'S:'
    return model


def wrong_table():
    table = right_table()
    table['operations']['level']['rows'][0]['replies'] = {'steps': [['S:7']]}
    return table


DRIVERS = (('right', right_model, right_table), ('wrong', wrong_model, wrong_table))


def show(verdict):
    print(f"  the kit's rule: equivalent {verdict['equivalent']}", *(row['reason'] for row in verdict['diff']),
          sep='\n    ')


def level(events):
    return next(event['result']['outputs']['level'] for event in events
                if event['name'].endswith('_level') and event['result'].get('ok'))


class OnABinding(generic.RunCase):
    def test_the_kit_judges_the_run(self):
        for name, model, table in DRIVERS:
            def interpret(worker):
                worker.write('model.json', model())
                worker.write('behaviour.json', table())
            with line_device(supplied.GAUGE) as binding:
                result = self.run_with({'interpret': interpret, 'probe': generic.probe_each,
                                        'ground': generic.probe_each, 'emit': generic.emit, 'reuse': generic.reuse},
                                       binding=binding)
            print(f"{name} driver, on the operator's binding: reads the level as "
                  f"{level([event['data'] for event in self.events('tool.finished')]):g}")
            print('  the run ends:', result['reason'])
            show(result['equivalence'])


class OnASuppliedDevice(supplied.FullRunCase):
    @classmethod
    def setUpClass(cls):
        """Each driver makes a run of its own, below."""

    def test_the_run_waits_for_a_grader(self):
        for name, model, table in DRIVERS:
            with patch.object(supplied, 'gauge_model', model), patch.object(supplied, 'gauge_table', table):
                supplied.FullRunCase.setUpClass.__func__(type(self))
            run_id = self.fixture.run['run_id']
            with self.fixture.controller._db() as db:
                events = db.execute('SELECT seq, kind, payload FROM events WHERE run_id=? ORDER BY seq',
                                    (run_id,)).fetchall()
                reuses = db.execute("SELECT id, payload FROM assignments WHERE run_id=? AND stage='reuse'",
                                    (run_id,)).fetchall()
            finished = [json.loads(row['payload']) for row in events if row['kind'] == 'tool.finished']
            started = [{**json.loads(row['payload']), 'dispatch_id': str(row['seq'])}
                       for row in events if row['kind'] == 'tool.started']
            assigned = [{'id': row['id'], 'inputs': json.loads(row['payload']).get('inputs')} for row in reuses]
            judge = lambda handoffs: configurator._self_evidence(handoffs, finished, started, assigned,
                                                                 self.start['effects'])
            print(f'{name} driver, on a supplied device: reads the level as {level(finished):g}')
            print('  the run ends:', self.result['reason'])
            handoffs = self.result['accepted_handoffs']
            show(judge(handoffs))
            named = copy.deepcopy(handoffs)
            [check] = [check for handoff in named if handoff['stage'] == 'emit' for check in handoff['checks']]
            check['verified_by'] = [configurator.REPLAYED]
            print('  once its emit check says how it verified the package, as the first run\'s does')
            show(judge(named))


if __name__ == '__main__':
    unittest.main(argv=['own_verdict'], verbosity=0)
