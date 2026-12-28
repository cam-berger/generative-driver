"""A repair that a tester's warning starts, and the driver it may replace
(docs/adr/0019-a-testers-warning-starts-a-repair.md).

The two workers that test a driver, in ground and in fresh reuse, report `needs_revision` when they doubt it. The
device cannot show every fault: a level read with the wrong scale is a level all the same. So the warning starts a
repair, and since it can be wrong, the driver the run has finished by then stays until a repaired one earns its place.

In-process runs with scripted workers on the hand-written gauge, on the binding an operator names, which is the path a
physical device takes, and on a device a client supplies. Temporary folders only; no model, no Codex, no emulator and
no hardware.
"""
import contextlib
import functools
import json
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver import dashboard, interpret_tasks, warning_repair
from generative_driver.client_interface import frozen_driver
from generative_driver.configurator import Controller
from input_path_fixtures import RunCase
from interface_runtime import engine
from interpret_task_fixtures import until
from line_device import line_device
from test_configurator import wait_worker_exit

STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')
CLAIM = 'The level reads a tenth of what the gauge shows'


def gauge(**scales):
    """The gauge's model with its numbers read by a decoder that takes a scale; each operation named in `scales` reads
    its number times that scale."""
    model = {**supplied.gauge_model(), 'schema': engine.SCHEMA}
    for operation, name, prefix, unit in (('level', 'level', 'L:', 'percent'), ('status', 'status', 'S:', 'code')):
        scale = {'scale': scales[operation]} if operation in scales else {}
        model['operations'][operation]['outputs'] = {
            name: {'from': 'reply', 'kind': 'line_number', 'line_prefix': prefix, 'unit': unit, **scale}}
    return model


# The gauge answers `L:42` for a level of 42 percent. Both drivers read it without a fault the device could show.
RIGHT, WRONG = gauge(), gauge(level=.1)
# What the runtime returns for a worker it stopped because the run's time had ended.
OUT_OF_TIME = {'runtime': 'codex', 'status': 'blocked', 'cause': 'run_budget', 'elapsed_seconds': 0, 'usage': None,
               'reason': 'Stage exhausted the remaining run time budget', 'report': None}
# What it returns for a worker that ended without a report. The run goes on.
NO_REPORT = {**OUT_OF_TIME, 'status': 'failed', 'cause': 'no_report',
             'reason': 'Runtime did not produce a structured stage report'}


def report(status, summary=CLAIM):
    """What a tester reports: `status`, with its reason when it is not satisfied."""
    doubt = status != 'completed'
    return {'status': status, 'summary': summary if doubt else 'As expected', 'artifacts': [],
            'checks': [{'name': 'level scale', 'status': 'fail' if doubt else 'pass',
                        'evidence': ['level gave 4.2 where the gauge shows 42 percent'] if doubt else []}],
            'unresolved': ['Which scale does the firmware use?'] if doubt else []}


class Script:
    """The scripted workers of one run. Each argument lists what the first, the second and every later worker of a
    stage does: the `models` interpretation writes (None for no model), the operations `probed` and `tested` in ground,
    the `mappings` of a supplied run's probe, and the status `ground` and `reuse` report, or what a function of the
    worker returns. `endings` maps (stage, number of its worker) to what that worker does last; what it returns counts
    instead of a report. `given` keeps what each interpret worker found in its workspace, `workers` each launched
    worker."""

    def __init__(self, models, *, ground=('completed',), reuse=('completed',), probed=(('level', 'status'),),
                 tested=(('level', 'status'),), mappings=(supplied.MAPPING,), endings=None):
        self.models, self.probed, self.tested, self.mappings = models, probed, tested, mappings
        self.reports, self.endings = {'ground': ground, 'reuse': reuse}, endings or {}
        self.given, self.workers = [], []

    def turn(self, stage, listed):
        """What `listed` holds for the worker of `stage` that runs now, the last entry for every later one."""
        ran = sum(worker.stage == stage for worker in self.workers)
        return listed[min(ran, len(listed)) - 1]

    def of(self, stage):
        return [worker for worker in self.workers if worker.stage == stage]

    def interpret(self, worker):
        read = lambda path: path.read_text(encoding='utf-8')
        self.given.append({path.relative_to(worker.workspace).as_posix(): read(path)
                           for path in worker.workspace.rglob('*.json')})
        model = self.turn('interpret', self.models)
        if model is not None:
            worker.write('model.json', model)
            worker.write('behaviour.json', supplied.gauge_table())

    def probe(self, worker):
        output = worker.task['context'].get('capabilities_output')
        mapped = self.turn('probe', self.mappings)
        if output and mapped is not None:
            Path(output).write_text(json.dumps(mapped), encoding='utf-8')
        for operation in self.turn('probe', self.probed):
            worker.tool('probe_run', model_dir=str(generic.given_model(worker)), operation=operation, n=1)

    def ground(self, worker):
        for operation in self.turn('ground', self.tested):
            worker.tool('interface_execute', model_dir=str(generic.given_model(worker)), operation=operation)
        return self.reported(worker)

    def emit(self, worker):
        return generic.emit(worker)

    def reuse(self, worker, operations=('level', 'status')):
        """Reads each of `operations` with its generated tool, and keeps what it read in `worker.read`. Its request
        ids are those that any worker would choose."""
        tools = [tool['name'] for tool in worker.controller.call('mcp_tools', worker.identity)['tools']]
        worker.read = {}
        for operation in operations:
            [name] = [name for name in tools if name.endswith('_' + operation)]
            told = worker.controller.call('mcp_tool', {**worker.identity, 'name': name, 'arguments': {},
                                                       'request_id': 'read-' + operation})
            worker.read.update(told['outputs'])
        return self.reported(worker)

    def reported(self, worker):
        status = self.turn(worker.stage, self.reports[worker.stage])
        return status(worker) if callable(status) else report(status)

    def workers_by_stage(self, acquire):
        def kept(work):
            def launched(worker):
                self.workers.append(worker)
                said = work(worker)
                ending = self.endings.get((worker.stage, len(self.of(worker.stage))))
                return ending(worker) if ending else said
            return launched
        return {stage: kept(work) for stage, work in (
            ('acquire', acquire), ('interpret', self.interpret), ('probe', self.probe), ('ground', self.ground),
            ('emit', self.emit), ('reuse', self.reuse))}


class WarnedRuns:
    """What both paths share. `gauge_run(script, **params)` runs a `Script` on the path's gauge, whose `replies` a test
    may change while it answers, `work` is that script as a resume takes it, and `withdraw()` takes the gauge away."""

    def time_passes(self, seconds=86400):
        """The clock stands `seconds` later from now on. After a day the time of a run that started before has ended."""
        later = patch('time.time', lambda now=time.time: now() + seconds)
        later.start()
        self.addCleanup(later.stop)

    def cancel(self, worker):
        """The operator stops the run while `worker` runs."""
        run = {'run_id': next((self.controller.home / 'runs').iterdir()).name}
        operator = threading.Thread(target=self.controller.call, args=('cancel', run))  # It waits for the worker.
        operator.start()
        self.addCleanup(operator.join)
        until(lambda: self.controller.call('status', run)['status'] == 'cancelled')

    def run_through_a_restart(self, script):
        """The result of a run whose service ends while a worker of `script` runs (it raises SystemExit) or right after
        one, as the service that is started next has it."""
        def restarted(controller, run, timeout):
            wait_worker_exit(controller, run)
            controller.close()
            self.controller = Controller(controller.home)
            self.addCleanup(self.controller.close)
            return self.controller.call('result', run)
        with patch.object(self, 'stopped', restarted):
            return self.gauge_run(script)

    def models_of(self, result):
        """The model of each driver the run froze, in the order it froze them."""
        return [self.model_in(handoff['artifacts'][0]) for handoff in self.handoffs(result, 'emit')
                if handoff['artifacts']]

    @staticmethod
    def model_in(package):
        [driver] = (Path(package['path']) / 'drivers').iterdir()
        return json.loads(driver.read_text(encoding='utf-8'))

    def driver(self, result):
        """The model of the driver the run ends with, as a client finds it."""
        return self.model_in(frozen_driver(result['accepted_handoffs']))

    def launched_stages(self, script):
        return [worker.stage for worker in script.workers]

    def reasons(self, kind):
        return [event['data']['reason'] for event in self.events(kind)]

    def verdict(self, result):
        """What the tool itself says of the driver: a supplied run awaits its client's verdict beside it."""
        return result['progress'].get('own_verdict') or {key: result['equivalence'][key]
                                                         for key in ('equivalent', 'basis', 'diff')}

    def assert_ends_with_the_first_driver(self, result, model, why):
        """The run ended as it would have after its first pass, and says `why` it kept that driver."""
        self.assertEqual(result['status'], 'completed', result['reason'])
        self.assertEqual(self.driver(result), model)
        self.assertEqual(self.reasons('run.restored'), [why])
        self.assertEqual((result['progress']['revision'], result['progress']['feedback']), (0, None))
        first = {handoff['stage']: handoff for handoff in result['accepted_handoffs'][:len(STAGES)]}
        last = {handoff['stage']: handoff for handoff in result['accepted_handoffs']}
        for stage in STAGES:
            same = lambda handoff: {key: handoff[key] for key in ('stage', 'revision', 'assignment_id', 'artifacts',
                                                                  'checks', 'notes')}
            self.assertEqual(same(last[stage]), same(first[stage]), stage)
        self.assertEqual({notes['stage']: notes['revision'] for notes in result['stage_notes']},
                         dict.fromkeys(STAGES, 0))
        self.assertEqual(self.verdict(result), {'equivalent': True, 'basis': 'self-evidence', 'diff': []})

    # A true warning about a wrong driver.

    def test_warn_W1_a_ground_warning_repairs_the_driver_once_the_run_has_finished_it(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'))
        result = self.gauge_run(script)
        self.assertEqual(self.launched_stages(script), [*STAGES, *STAGES[1:]], result['reason'])
        self.assertEqual((result['progress']['repairs'], result['progress']['revision']), (1, 1))
        self.assertEqual(self.reasons('run.revision'), ['The ground worker doubts the finished driver'])
        # The device answers the fresh worker of the repaired driver, although it names its calls like the first one.
        self.assertEqual([worker.read for worker in script.of('reuse')],
                         [{'level': 4.2, 'status': 7}, {'level': 42, 'status': 7}])
        self.assertEqual(self.driver(result), RIGHT)
        self.assertEqual(self.verdict(result)['equivalent'], True)
        # The driver of the first pass, which a run without this repair would have ended with, stays among the records.
        self.assertEqual(self.models_of(result), [WRONG, RIGHT])
        self.assertEqual(self.events('run.restored'), [])

    def test_warn_W2_so_does_a_warning_of_the_fresh_reuse_worker(self):
        script = Script([WRONG, RIGHT], reuse=('needs_revision', 'completed'))
        result = self.gauge_run(script)
        self.assertEqual(self.launched_stages(script), [*STAGES, *STAGES[1:]], result['reason'])
        self.assertEqual(self.reasons('run.revision'), ['The reuse worker doubts the finished driver'])
        self.assertEqual(self.driver(result), RIGHT)

    def test_warn_W3_the_interpreter_gets_the_warning_as_a_claim_beside_the_record_of_that_workers_device_calls(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'),
                        reuse=('needs_revision', 'completed'))
        self.gauge_run(script)
        self.assertEqual(self.reasons('run.revision'), ['The ground and reuse workers doubt the finished driver'])
        self.assertNotIn(self.FEEDBACK, script.given[0])
        entries = json.loads(script.given[1][self.FEEDBACK])
        self.assertEqual([(entry['source'], entry['stage'], entry['revision']) for entry in entries],
                         [('tester', 'ground', 0), ('tester', 'reuse', 0)])
        for entry in entries:
            self.assertEqual(entry['claim'], {
                'summary': CLAIM, 'unresolved': ['Which scale does the firmware use?'],
                'failed_checks': [{'name': 'level scale',
                                   'evidence': ['level gave 4.2 where the gauge shows 42 percent']}]})
            # What the device answered, by the configurator's own record: the interpreter can decode it for itself.
            [level] = [call for call in entry['calls'] if call['operation'] == 'level']
            self.assertEqual((level['ok'], level['outputs'], level['units']), (True, {'level': 4.2},
                                                                              {'level': 'percent'}))
            self.assertIn({'tx_hex': b'L?\n'.hex(), 'rx_hex': b'L:42\n'.hex()},
                          [{key: step[key] for key in ('tx_hex', 'rx_hex')} for step in level['transcript']])
        # It is told whose claim this is, that it can be wrong, and what to do when it is.
        context = script.given[1]['REPAIR_CONTEXT.json']
        for words in ('source tester', 'can be wrong', 'hand back the same model'):
            self.assertIn(words, context)

    def test_warn_W4_a_call_the_worker_of_a_repaired_driver_cancels_is_its_own_and_not_the_first_workers(self):
        script, told = Script([WRONG, RIGHT], ground=('needs_revision', 'completed')), []

        def reuse(worker, work=script.reuse):
            if len(script.of('reuse')) > 1:
                call = {**worker.identity, 'request_id': 'read-level'}
                told.extend([self.controller.call('mcp_cancel', call),
                             self.controller.call('mcp_tool', {**call, 'name': 'gauge_1_level', 'arguments': {}})])
            return work(worker, ('status',) if told else ('level', 'status'))
        script.reuse = reuse
        self.gauge_run(script)
        self.assertEqual([(answer['error']['code'], answer['session_id']) for answer in told],
                         [('cancelled', self.run['run_id'])] * 2)

    def test_warn_W5_what_the_device_contradicts_in_a_repaired_driver_is_repaired_in_turn(self):
        broken = gauge()
        broken['operations']['level']['steps'][0]['expect'] = {'equals_hex': b'L:41\n'.hex()}
        result = self.gauge_run(Script([WRONG, broken, RIGHT], ground=('needs_revision', 'completed')))
        self.assertEqual((self.driver(result), self.events('run.restored')), (RIGHT, []))
        self.assertEqual(self.reasons('run.revision'), ['The ground worker doubts the finished driver',
                                                        'Run evidence contradicts the model'])

    # A false warning about a correct driver.

    def test_warn_W6_a_correct_driver_that_the_interpreter_hands_back_unchanged_stays_the_runs(self):
        for stage in ('ground', 'reuse'):
            with self.subTest(warned=stage):
                script = Script([RIGHT], **{stage: ('needs_revision',)})
                result = self.gauge_run(script)
                self.assert_ends_with_the_first_driver(result, RIGHT, 'The repair handed back the same driver')
                # Nothing is packaged or tested again.
                self.assertEqual(self.launched_stages(script), [*STAGES, *self.UNCHANGED_AFTER])
                self.assertEqual(result['progress']['repairs'], 1)

    def test_warn_W7_a_correct_driver_is_not_replaced_by_one_that_a_tester_doubts_again(self):
        script = Script([RIGHT, WRONG], ground=('needs_revision',))
        result = self.gauge_run(script, max_revisions=1)
        self.assert_ends_with_the_first_driver(result, RIGHT, 'The ground worker doubts the repaired driver too')
        # The doubt came in ground, so nothing of the repaired driver is packaged.
        self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret', 'probe', 'ground'])

    def test_warn_W8_a_second_repair_starts_from_the_new_doubt_while_repairs_remain(self):
        script = Script([RIGHT, WRONG, RIGHT], reuse=('needs_revision',))
        result = self.gauge_run(script)
        self.assert_ends_with_the_first_driver(result, RIGHT, 'The repair handed back the same driver')
        self.assertEqual(result['progress']['repairs'], 2)
        self.assertEqual(self.reasons('run.revision'), ['The reuse worker doubts the finished driver',
                                                        'The reuse worker doubts the repaired driver too'])
        self.assertEqual([entry['revision'] for entry in json.loads(script.given[2][self.FEEDBACK])], [1])

    def test_warn_W9_a_repaired_driver_whose_change_no_worker_ran_on_the_device_does_not_replace_the_first(self):
        # Both testers of the repaired driver are satisfied, and none of them ran what the repair changed.
        script = Script([RIGHT, gauge(status=10)], ground=('needs_revision', 'completed'),
                        probed=(('level', 'status'), ('level',)), tested=(('level', 'status'), ('level',)))
        script.reuse = functools.partial(script.reuse, operations=('level',))
        result = self.gauge_run(script)
        self.assert_ends_with_the_first_driver(
            result, RIGHT, 'No worker saw status, which the repair changed, work on the device')

    def test_warn_W10_nor_does_one_whose_probe_ran_nothing_on_the_device(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'), probed=(('level', 'status'), ()))
        self.assert_ends_with_the_first_driver(
            self.gauge_run(script), WRONG,
            'The repaired driver did not pass observed_probe_execution, as the finished one did')
        self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret', 'probe'])

    def test_warn_W11_a_repaired_driver_that_lost_an_operation_does_not_replace_the_first(self):
        def with_raw(model, table):
            """The gauge with an operation that sends what `level` sends and gives the number as the device's code."""
            model['operations']['raw'] = {**model['operations']['level'], 'outputs': {
                'raw': {'from': 'reply', 'kind': 'line_number', 'line_prefix': 'L:', 'unit': 'code'}}}
            model['provenance'].append({'item': 'operations.raw', 'source': 'the supplied firmware'})
            table['operations']['raw'] = {'rows': [{**table['operations']['level']['rows'][0], 'id': 'raw.ok'}]}
            return model, table

        def without(name, model, table):
            del model['operations'][name], table['operations'][name]
            model['provenance'] = [entry for entry in model['provenance'] if entry['item'] != 'operations.' + name]
            return model, table
        for lost, first, repaired in (
                ('status', (gauge(), supplied.gauge_table()),
                 without('status', gauge(level=.1), supplied.gauge_table())),
                # Another operation sends the same request, and still nothing gives what this one gave.
                ('raw', with_raw(gauge(), supplied.gauge_table()), (gauge(), supplied.gauge_table()))):
            with self.subTest(lost=lost):
                script = Script([first[0], repaired[0]], ground=('needs_revision', 'completed'), tested=(('level',),),
                                probed=(('level',),))

                def interpret(worker, write=script.interpret, script=script, tables=(first[1], repaired[1])):
                    write(worker)
                    worker.write('behaviour.json', tables[len(script.given) - 1])
                script.interpret = interpret
                script.reuse = functools.partial(script.reuse, operations=('level',))
                result = self.gauge_run(script)
                self.assert_ends_with_the_first_driver(result, first[0], 'The repair dropped ' + lost)
                self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret'])

    def test_warn_W12_a_repaired_driver_the_device_contradicts_does_not_replace_the_first(self):
        broken = gauge()
        broken['operations']['level']['steps'][0]['expect'] = {'equals_hex': b'L:41\n'.hex()}
        result = self.gauge_run(Script([RIGHT, broken], ground=('needs_revision', 'completed')), max_revisions=1)
        self.assert_ends_with_the_first_driver(result, RIGHT, 'Run evidence contradicts the repaired driver')

    def test_warn_W13_a_repair_that_leaves_no_model_does_not_cost_the_run_its_driver(self):
        result = self.gauge_run(Script([RIGHT, None], ground=('needs_revision',)), max_revisions=1)
        self.assert_ends_with_the_first_driver(result, RIGHT, 'The repair left no model')

    def test_warn_W44_the_repair_after_one_that_left_no_model_knows_the_warning_and_starts_from_the_first_driver(self):
        for left in (None, {**RIGHT, 'operations': {}}):
            with self.subTest(left='no file' if left is None else 'no operation'):
                script = Script([WRONG, left, RIGHT], ground=('needs_revision', 'completed'))
                result = self.gauge_run(script)
                self.assertEqual((self.driver(result), self.events('run.restored')), (RIGHT, []))
                doubted, again = (json.loads(given[self.FEEDBACK]) for given in script.given[1:])
                self.assertEqual(({entry['source'] for entry in doubted}, again), ({'tester'}, doubted))
                context = json.loads(script.given[2]['REPAIR_CONTEXT.json'])
                self.assertEqual(json.loads(script.given[2][context['start'] + 'model.json']), WRONG)
                for words in ('ended without a usable model', 'can be wrong', 'hand back the same model'):
                    self.assertIn(words, script.given[2]['REPAIR_CONTEXT.json'])

    def test_warn_W14_a_tester_that_did_not_finish_is_no_consent(self):
        ended = lambda worker: NO_REPORT
        for first, now, reuse in (('needs_revision', 'blocked', ('completed',)),
                                  ('needs_revision', 'failed', ('completed',)),
                                  # Neither is it when the first driver had no more from that tester.
                                  ('failed', 'failed', ('needs_revision', 'completed')),
                                  (ended, ended, ('needs_revision', 'completed'))):
            with self.subTest(first=first, now=now):
                result = self.gauge_run(Script([WRONG, RIGHT], ground=(first, now), reuse=reuse))
                self.assert_ends_with_the_first_driver(
                    result, WRONG, 'The ground worker did not finish its test of the repaired driver')

    def test_warn_W15_a_tester_the_runs_limits_block_for_both_drivers_does_not_keep_the_repaired_one_back(self):
        # A tester says `blocked` for what the operator or the host did not give it, which is nothing of the driver's.
        for stage, other in (('ground', 'reuse'), ('reuse', 'ground')):
            with self.subTest(blocked=stage):
                script = Script([WRONG, RIGHT], **{stage: ('blocked',), other: ('needs_revision', 'completed')})
                if stage == 'reuse':
                    script.reuse = functools.partial(script.reuse, operations=())
                result = self.gauge_run(script)
                self.assertEqual((self.driver(result), self.events('run.restored')), (RIGHT, []))

    def test_warn_W16_a_change_that_stopped_working_does_not_replace_the_first(self):
        # The changed operation worked in probe and in ground, and not when it ran last.
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'))

        def reuse(worker, work=script.reuse):
            if len(script.of('reuse')) > 1:
                self.replies[b'L?'] = b'?\n'
            return work(worker)
        script.reuse = reuse
        result = self.gauge_run(script)
        self.assert_ends_with_the_first_driver(
            result, WRONG, 'No worker saw level, which the repair changed, work on the device')

    def test_warn_W17_nor_does_a_repaired_driver_that_fresh_reuse_did_not_run(self):
        # Neither when the worker before it doubted the first driver without running it.
        for tester, first in (('ground', ('level', 'status')), ('reuse', ())):
            with self.subTest(first_ran=first):
                script = Script([WRONG, RIGHT], **{tester: ('needs_revision', 'completed')})
                script.reuse = lambda worker, work=script.reuse, script=script, first=first: work(
                    worker, () if len(script.of('reuse')) > 1 else first)
                self.assert_ends_with_the_first_driver(self.gauge_run(script), WRONG,
                                                       'The reuse worker did not run the repaired driver')

    def test_warn_W18_nor_does_one_that_the_tools_own_verdict_does_not_hold_for(self):
        # Emit replays the one probe record of the repaired model, of which both testers ran the identity alone.
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'),
                        probed=(('level', 'status'), ('identify',)), tested=(('level', 'status'), ('identify',)))
        self.assert_ends_with_the_first_driver(
            self.gauge_run(script), WRONG,
            "The tool's own verdict holds for the finished driver and not for the repaired one")

    def test_warn_W19_nor_does_a_repaired_model_that_became_no_driver(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'))
        script.emit = lambda worker: generic.emit(worker) if len(script.of('emit')) == 1 else None
        result = self.gauge_run(script)
        self.assert_ends_with_the_first_driver(result, WRONG, 'Emit packaged no driver of the repaired model')
        self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret', 'probe', 'ground', 'emit'])

    def test_warn_W20_nor_does_a_model_the_runtime_refuses(self):
        for fault, broken in (('an argument that is a list', {'op': 'exchange', 'tx': [{'arg': []}]}),
                              ('a step that is none', None)):
            with self.subTest(fault=fault):
                refused = gauge()
                refused['operations']['level']['steps'] = [broken]
                result = self.gauge_run(Script([RIGHT, refused], ground=('needs_revision',)), max_revisions=1)
                self.assert_ends_with_the_first_driver(result, RIGHT, 'Run evidence contradicts the repaired driver')

    def test_warn_W21_a_changed_operation_the_operator_did_not_grant_is_left_out_of_what_must_work(self):
        def zeroing(level, zero):
            """The gauge's model with an operation that writes, which the operator does not grant."""
            model = gauge(**level)
            model['operations']['zero'] = {**supplied.gauge_model()['operations']['identify'], 'effect': 'write',
                                           'steps': [supplied._exchange(zero, 'reply')]}
            model['provenance'].append({'item': 'operations.zero', 'source': 'the supplied firmware'})
            return model
        table = supplied.gauge_table()
        table['operations']['zero'] = {'rows': [{**table['operations']['level']['rows'][0], 'id': 'zero.ok'}]}
        first = zeroing({'level': .1}, 'Z\n')
        with patch.object(supplied, 'gauge_table', lambda: table):
            # The change of level was seen to work, so a change of zero beside it does not keep the driver back.
            result = self.gauge_run(Script([first, zeroing({}, 'Y\n')], ground=('needs_revision', 'completed')))
            self.assertEqual((self.driver(result), self.events('run.restored')), (zeroing({}, 'Y\n'), []))
            # Of a change of zero alone the device showed nothing.
            result = self.gauge_run(Script([first, zeroing({'level': .1}, 'Y\n')],
                                           ground=('needs_revision', 'completed')))
            self.assert_ends_with_the_first_driver(
                result, first, 'No worker saw zero, which the repair changed, work on the device')

    def test_warn_W22_a_repair_of_what_an_operation_says_it_means_counts_as_one(self):
        said = gauge()
        said['operations']['level']['description'] = 'The fill level of the tank, not of the pipe.'
        script = Script([RIGHT, said], ground=('needs_revision', 'completed'))
        result = self.gauge_run(script)
        self.assertEqual((self.driver(result), self.events('run.restored')), (said, []))
        # Its workers have no operation to run again for it.
        self.assertNotIn('changed_operations', script.of('ground')[1].task['context'])

    # When no repair starts.

    def test_warn_W23_a_warning_starts_no_repair_without_one_left_and_stays_an_open_question(self):
        script = Script([WRONG], ground=('needs_revision',))
        result = self.gauge_run(script, max_revisions=0)
        self.assertEqual(self.launched_stages(script), list(STAGES))
        self.assertEqual((result['status'], self.driver(result)), ('completed', WRONG))
        self.assertIn('Worker reported needs_revision: ' + CLAIM,
                      self.handoffs(result, 'ground')[0]['notes']['inline']['open_questions'])

    def test_warn_W24_a_tester_that_is_blocked_or_failed_and_a_satisfied_one_start_no_repair(self):
        for status in ('blocked', 'failed', 'completed'):
            with self.subTest(status=status):
                script = Script([WRONG], ground=(status,), reuse=(status,))
                result = self.gauge_run(script)
                self.assertEqual(self.launched_stages(script), list(STAGES))
                self.assertEqual((self.events('run.revision'), self.events('run.restored')), ([], []))
                self.assertEqual(len(result['accepted_handoffs']), len(STAGES))

    def test_warn_W25_a_doubt_of_a_model_that_became_no_driver_starts_a_repair_as_well(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'))
        script.emit = lambda worker: generic.emit(worker) if len(script.of('emit')) > 1 else None
        result = self.gauge_run(script)
        self.assertEqual(self.reasons('run.revision'), ['The ground worker doubts the model'])
        self.assertEqual((result['status'], self.driver(result)), ('completed', RIGHT))

    # When the run ends in the middle of a repair.

    def test_warn_W26_a_run_whose_time_ends_in_a_repair_ends_with_the_driver_it_had_finished(self):
        for when, ending in (('between two stages', {('interpret', 2): lambda worker: self.time_passes()}),
                             ('in a stage', {('probe', 2): lambda worker: OUT_OF_TIME})):
            with self.subTest(ended=when):
                script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'), endings=ending)
                result = self.gauge_run(script)
                self.assert_ends_with_the_first_driver(result, WRONG, 'The run budget ended before the repair did')

    def test_warn_W27_a_repair_that_was_stopped_goes_on_when_the_run_resumes(self):
        def service_ends(worker):
            raise SystemExit('The service ends')
        for stop, run, status in ((self.cancel, self.gauge_run, 'cancelled'),
                                  (service_ends, self.run_through_a_restart, 'blocked')):
            with self.subTest(status=status):
                script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'), endings={('probe', 2): stop})
                self.assertEqual(run(script)['status'], status)
                result = self.resume_with(self.work)
                self.assertEqual((result['status'], self.driver(result)), ('completed', RIGHT), result['reason'])
                self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret', 'probe', *STAGES[2:]])
                self.assertEqual(self.events('run.restored'), [])

    def test_warn_W28_once_its_time_has_ended_it_resumes_to_the_driver_it_had_finished_without_worker_or_device(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'), endings={('probe', 2): self.cancel})
        self.assertEqual(self.gauge_run(script)['status'], 'cancelled')
        self.time_passes()
        self.withdraw()
        result = self.resume_with(self.work)
        self.assert_ends_with_the_first_driver(result, WRONG, 'The run budget ended before the repair did')
        self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret', 'probe'])

    def test_warn_W29_a_resume_that_gives_it_more_time_goes_on_with_the_repair(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'), endings={('probe', 2): self.cancel})
        self.gauge_run(script)
        self.time_passes()
        result = self.resume_with(self.work, budget_seconds=2 * 86400, budget_reason='The repair may go on')
        self.assertEqual((result['status'], self.driver(result)), ('completed', RIGHT), result['reason'])
        self.assertEqual(self.events('run.restored'), [])

    def test_warn_W30_a_repair_that_leaves_an_effect_uncertain_stays_stopped_until_the_operator_answers(self):
        def uncertain(worker):
            with self.controller.store.db() as db:
                db.execute('UPDATE runs SET uncertain=1')
            self.time_passes()
            return OUT_OF_TIME
        result = self.gauge_run(Script([WRONG, RIGHT], ground=('needs_revision',), endings={('probe', 2): uncertain}))
        self.assertEqual((result['status'], result['uncertain_effect']), ('blocked', True))
        self.assertEqual(self.events('run.restored'), [])
        with self.assertRaisesRegex(ValueError, 'Outstanding effect is uncertain'):
            self.controller.call('resume', self.run)
        self.assertEqual(self.events('run.restored'), [])
        self.controller.call('respond', {**self.run, 'effect_resolution': 'confirmed_safe', 'observation': {
            'source': 'scripted operator', 'message': 'Checked the gauge', 'prior_execution_stopped': True}})
        self.assert_ends_with_the_first_driver(self.resume_with({}), WRONG,
                                               'The run budget ended before the repair did')

    def test_warn_W31_a_service_that_ends_right_after_the_finished_driver_was_put_back_leaves_only_the_verdict(self):
        script = Script([RIGHT], ground=('needs_revision',))
        with patch.object(Controller, '_finalize', side_effect=SystemExit('The service ends')):
            result = self.run_through_a_restart(script)
        self.withdraw()
        if result['status'] != 'completed':  # A supplied run's records end with the restart, as they need no worker.
            result = self.resume_with(self.work)
        self.assert_ends_with_the_first_driver(result, RIGHT, 'The repair handed back the same driver')

    def test_warn_W32_a_clock_that_is_set_back_in_a_repair_does_not_change_which_driver_is_the_last(self):
        back = {('interpret', 2): lambda worker: self.time_passes(-60)}
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'), endings=back)
        self.assertEqual(self.driver(self.gauge_run(script)), RIGHT)
        result = self.gauge_run(Script([RIGHT, WRONG], ground=('needs_revision',), endings=back), max_revisions=1)
        self.assert_ends_with_the_first_driver(result, RIGHT, 'The ground worker doubts the repaired driver too')

    # What the workers of a repair are told.

    def test_warn_W33_the_repairs_probe_and_ground_workers_are_asked_to_run_what_it_changed(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'))
        self.gauge_run(script)
        for stage in ('probe', 'ground'):
            first, second = (worker.task['context'] for worker in script.of(stage))
            self.assertNotIn('changed_operations', first)
            self.assertEqual(second['changed_operations']['names'], ['level'])
        # The testers judge the repaired driver for themselves: they are not told what was doubted.
        self.assertNotIn(CLAIM, json.dumps(script.of('ground')[1].task))
        self.assertNotIn(CLAIM, json.dumps(script.of('reuse')[1].task))

    def test_warn_W34_a_call_of_a_model_the_tester_wrote_itself_says_so_and_no_path_of_its_workspace_goes_on(self):
        def doubting(worker):
            worker.write('mine/model.json', gauge(level=.01))
            worker.tool('interface_execute', model_dir=str(worker.workspace / 'mine'), operation='level')
            return report('needs_revision', 'See ' + str(worker.workspace / 'mine'))
        script = Script([WRONG, RIGHT], ground=(doubting, 'completed'))
        self.gauge_run(script)
        [entry] = json.loads(script.given[1][self.FEEDBACK])
        self.assertEqual([(call['operation'], call['outputs'].get('level'), call.get('model'))
                          for call in entry['calls']],
                         [('level', 4.2, None), ('status', None, None), ('level', .42, 'written by the tester')])
        self.assertTrue(entry['claim']['summary'].startswith('See <ground workspace>'), entry['claim'])
        self.assertNotIn('assignment_id', entry)
        self.assertNotIn(script.of('ground')[0].workspace.name, script.given[1][self.FEEDBACK])

    def test_warn_W35_the_newest_device_calls_that_fit_go_on_and_the_others_are_counted(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'),
                        tested=(('level',) * 6 + ('status',), ('level',)))
        with patch.object(warning_repair, 'CALLS_SIZE', 2000):
            self.gauge_run(script)
        [entry] = json.loads(script.given[1][self.FEEDBACK])
        self.assertEqual(entry['calls'][-1]['operation'], 'status')
        self.assertGreater(len(entry['calls']), 1)
        self.assertEqual(len(entry['calls']) + entry['calls_omitted'], 7)

    def test_warn_W36_the_activity_of_the_run_says_what_the_warning_did(self):
        self.gauge_run(Script([RIGHT], ground=('needs_revision',)))
        lines = [dashboard._event_line(event)['message'] for event in self.events('run.revision', 'run.restored')]
        self.assertEqual(lines, [
            'Repair 1: The ground worker doubts the finished driver',
            'Kept the driver finished before the repair: The repair handed back the same driver'])


class OnTheOperatorsBinding(WarnedRuns, RunCase):
    """A run on the binding an operator names, the path a physical device takes."""
    FEEDBACK = 'defects.json'
    # The interpreter's model is the driver, so nothing runs after a repair that hands it back.
    UNCHANGED_AFTER = ('interpret',)

    def gauge_run(self, script, **params):
        firmware = self.root / 'firmware.bin'
        firmware.write_bytes(generic.FIRMWARE)

        def acquire(worker):
            for path in worker.task['inputs']:
                worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                            expected_sha256=generic.sha256(Path(path).read_bytes()))
        self.replies = dict(supplied.GAUGE)
        serving = contextlib.ExitStack()
        self.addCleanup(serving.close)
        self.withdraw = serving.close
        self.work = script.workers_by_stage(acquire)
        return self.run_with(self.work, **{'binding': serving.enter_context(line_device(self.replies)),
                                           'inputs': {'firmware.bin': str(firmware)}, **params})


    def test_warn_W37_a_run_without_a_device_starts_no_repair(self):
        # Nothing could bear a repair out.
        script = Script([WRONG], ground=('needs_revision',))
        result = self.gauge_run(script, binding=None)
        self.assertEqual((result['status'], self.events('run.revision')), ('completed', []), result['reason'])


class OnASuppliedDevice(WarnedRuns, supplied.ScriptedCase):
    """A run on a device its client supplies."""
    FEEDBACK = 'DEFECTS.json'
    # The probe worker maps the mission's tasks onto the model, and a warning can be about that mapping.
    UNCHANGED_AFTER = ('interpret', 'probe')

    def gauge_run(self, script, **params):
        device = self.device('gauge-' + str(len(self.homes)))
        self.replies, self.withdraw = device.replies, device.close
        self.work = script.workers_by_stage(supplied.acquire)
        return self.run_with(self.work, **self.supplied(device, **params))

    # On this path the driver is judged with the mapping of the mission's tasks onto it, which the probe worker writes.

    SWAPPED = {**supplied.MAPPING, 'tasks': {**supplied.MAPPING['tasks'], 'read_level': {
        'operation': 'status', 'constants': {}, 'inputs': {},
        'outputs': {'level': {'output': 'status', 'unit': 'percent'}}}}}

    def mapped(self, result):
        """The mapping that stands with the driver the run ends with."""
        probe = self.handoffs(result, 'probe')[-1]
        [path] = [artifact['path'] for artifact in probe['artifacts'] if artifact['path'].endswith('capabilities.json')]
        return json.loads(Path(path).read_text(encoding='utf-8'))

    def test_warn_W38_a_warning_can_be_about_the_mapping_alone(self):
        script = Script([RIGHT], ground=('needs_revision', 'completed'), mappings=(self.SWAPPED, supplied.MAPPING))
        result = self.gauge_run(script)
        self.assertEqual(self.launched_stages(script), [*STAGES, *STAGES[1:]], result['reason'])
        self.assertEqual((self.mapped(result), self.events('run.restored')), (supplied.MAPPING, []))

    def test_warn_W39_the_worker_that_maps_a_repaired_model_starts_from_the_mapping_before_and_knows_the_warning(self):
        script = Script([WRONG, RIGHT], ground=('needs_revision', 'completed'),
                        mappings=(self.SWAPPED, supplied.MAPPING))
        self.gauge_run(script)
        first, second = ({Path(path).name: path for path in worker.task['inputs']} for worker in script.of('probe'))
        self.assertEqual(second.keys() - first.keys(), {'previous-capabilities.json', 'TESTER_WARNING.json'})
        read = lambda name: json.loads(Path(second[name]).read_text(encoding='utf-8'))
        self.assertEqual(read('previous-capabilities.json'), self.SWAPPED)
        [entry] = read('TESTER_WARNING.json')
        self.assertEqual((entry['stage'], entry['claim']['summary'], len(entry['calls'])), ('ground', CLAIM, 2))
        told = [worker.task['objective'] for worker in script.of('probe')]
        self.assertNotIn('TESTER_WARNING.json', told[0])
        self.assertIn('TESTER_WARNING.json says why the driver is repaired', told[1])

    def test_warn_W40_a_repaired_model_whose_mapping_no_longer_holds_does_not_replace_the_first(self):
        less = {**supplied.MAPPING, 'tasks': {'read_level': supplied.MAPPING['tasks']['read_level']}}
        script = Script([RIGHT, WRONG], ground=('needs_revision', 'completed'), mappings=(supplied.MAPPING, less))
        result = self.gauge_run(script)
        self.assert_ends_with_the_first_driver(
            result, RIGHT, 'The repaired driver did not pass capability_mapping, as the finished one did')
        self.assertEqual(self.launched_stages(script), [*STAGES, 'interpret', 'probe'])

    def test_warn_W41_the_clients_verdict_is_about_the_driver_the_run_ends_with(self):
        for script, last in ((Script([WRONG, RIGHT], reuse=('needs_revision', 'completed')), 1),
                             (Script([RIGHT, WRONG], reuse=('needs_revision',)), 0)):
            with self.subTest(ends_with=last):
                result = self.gauge_run(script, max_revisions=1)
                # The finished driver, the repaired one and, when it was put back, the finished one again.
                hashes = [handoff['artifacts'][0]['sha256'] for handoff in self.handoffs(result, 'emit')][:2]
                self.assertEqual(frozen_driver(result['accepted_handoffs'])['sha256'], hashes[last])
                post = lambda sha: self.controller.call('record_evaluation', {
                    **self.run, 'token': supplied.TOKEN,
                    'equivalence': {**supplied.VERDICT, 'frozen_artifact_sha256': sha}})
                with self.assertRaisesRegex(ValueError, 'not the run\'s accepted emitted package'):
                    post(hashes[1 - last])
                self.assertEqual(post(hashes[last])['equivalence']['equivalent'], True)


class InTaskMode(unittest.TestCase):

    def test_warn_W42_a_testers_doubt_goes_to_the_single_interpret_worker_and_the_notes_say_why(self):
        doubt = [{'source': 'tester', 'stage': 'ground', 'revision': 0, 'claim': {'summary': CLAIM}, 'calls': []}]
        ran = [{'stage': 'interpret', 'artifacts': [], 'notes': {'inline': {'configurator': {
            'interpretation': {'mode': 'tasks', 'record': '/a/record.json'}}}}}]
        spec = {'interpretation': 'tasks', '_revision': 1, '_feedback': doubt}
        self.assertEqual(interpret_tasks.choose(spec, {'made': True}, ran), ('single', [
            'A doubt of a tester names no operation to repair as a task, so the single worker interprets.'], None))


if __name__ == '__main__':
    unittest.main()
