"""A worker has the run's supplied device replaced while a write is uncertain
(docs/adr/0011-what-leaves-an-effect-uncertain.md, decision 7; run-faults ticket 12, in `.scratch/resolved.md`).

The device is the gauge of `test_supplied_runs` with a level that takes two requests. It refuses a level above 50 at
the second one, so no reading settles that refusal (decision 6). Workers are scripted, devices are localhost sockets
and homes are temporary: no model runs and no hardware is involved."""
import asyncio
import itertools
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import test_input_paths as generic
import test_supplied_runs as supplied
from generative_driver import device_recovery, tool_process, warning_repair
from generative_driver.device_access import lease_key
from generative_driver.run_store import json_text
from input_path_fixtures import RunCase, sha256, task_of
from line_device import line_device
from owner_ipc_fixture import owner_ipc
from package_env import package_env
from supplied_device import SuppliedDevice
from test_behaviour_table import observe, row

TOOL = 'replace_device'
# What the refusal of a write says while another one is uncertain, up to what it waits for.
HELD = 'Outstanding effect is uncertain; nothing that would change the device is sent until '
OFFERED = HELD + 'you have the device replaced with replace_device ({} left in this stage)'
UNCHANGED = 'The device was not replaced, and the effect stays uncertain: '


class Replies(dict):
    """What one session of the gauge answers. Each request of a write goes to `writes` with the session's number."""

    def __init__(self, writes, session, busy):
        super().__init__(supplied.GAUGE)
        self.writes, self.session, self.armed, self.busy = writes, session, False, busy

    def get(self, line, default=None):
        if line != b'ARM' and not line.startswith(b'W'):
            return super().get(line, default)
        self.writes.append((self.session, line.decode()))
        if self.busy:
            self.busy = False
            return b'ERR busy\n'
        if line == b'ARM':
            self.armed = True
            return b'OK\n'
        if line == b'W77':
            return None
        if not self.armed or int(line[1:]) > 50:
            return b'ERR range\n'
        self.armed = False
        self[b'L?'] = b'L:' + line[1:] + b'\n'
        return b'OK\n'


class TwoStepGauge(SuppliedDevice):
    """The gauge with a level that `ARM` and then `W` with the level set. It refuses a level above 50 and ignores 77,
    both at the second request. One that is `busy` refuses the first request of its first session. Each session is a
    device of its own, in its first state: level 42, not armed."""

    def __init__(self, directory, busy=False, **options):
        self.writes, self.made, self.busy = [], 0, busy
        super().__init__(directory, **{'units': {'gauge': 'percent'}, 'values': {'gauge': 42},
                                       'conditions': supplied.CATALOG, **options})

    def _new_session(self):
        self.replies = Replies(self.writes, self.made, self.busy and not self.made)
        self.made += 1
        super()._new_session()


def two_step(model, table, shown, limit=50):
    """`model` and `table` with the operation `set_level`, whose level the reading `shown` gives back. The table says
    that the device refuses a level above `limit`."""
    model = {**model, 'schema': 'interface-model/9'}
    step = supplied._exchange('', 'reply', expect={'prefix_hex': b'OK'.hex(), 'reject_line_prefix': ['ERR']})
    model['operations']['set_level'] = {
        'effect': 'write', 'outputs': {}, 'parameters': {'level': {'type': 'integer', 'minimum': 0, 'maximum': 100}},
        'steps': [{**step, 'tx': [{'text': 'ARM\n'}], 'capture': 'armed'},
                  {**step, 'tx': [{'text': 'W'}, {'arg': 'level', 'format': 'ascii'}, {'text': '\n'}],
                   'timeout_ms': 500}]}
    model['provenance'].append({'item': 'operations.set_level', 'source': 'the supplied firmware'})
    table['operations']['set_level'] = {'rows': [
        row('set_level.high', 'rejects', [['OK'], ['ERR range']], parameters={'level': 99},
            when={'input': [{'parameter': 'level', 'operator': 'gt', 'value': limit}]}),
        row('set_level.ok', 'accepts', [['OK'], ['OK']], parameters={'level': 10},
            effect=[{'observation': observe(*shown), 'becomes': {'parameter': 'level'}}])]}
    return model, table


class Hands:
    """What the worker of a stage does with the gauge, through the tools of its stage. What the tools refuse comes back
    as the `ValueError` it was."""

    def __init__(self, worker):
        self.worker, self.controller = worker, worker.controller
        self.requests = ('request-' + str(number) for number in itertools.count())

    def call(self, name, /, **arguments):
        if self.worker.stage != 'reuse':
            return self.worker.tool(name, **arguments)
        try:
            return self.controller.call('mcp_tool', {**self.worker.identity, 'name': name, 'arguments': arguments,
                                                     'request_id': next(self.requests)})
        except ValueError as refusal:
            return refusal

    def run(self, operation, **parameters):
        if self.worker.stage == 'reuse':
            return self.call('gauge_1_' + operation, **parameters)
        return self.call('interface_execute', model_dir=self.worker.task['context']['model_dir'], operation=operation,
                         parameters=parameters)

    def write(self, level):
        return self.run('set_level', level=level)

    def read(self):
        return self.run('level')

    def replace(self, **arguments):
        return self.call(TOOL, **arguments)

    def tools(self):
        return self.controller.call('mcp_tools' if self.worker.stage == 'reuse' else 'tools',
                                    self.worker.identity)['tools']

    def recorded(self):
        """What the configurator holds of the run's device, in one reading of its database."""
        run_id, store = self.worker.identity['run_id'], self.controller.store
        with store.db() as db:
            assigned = db.execute('SELECT payload FROM assignments WHERE id=?',
                                  (self.worker.identity['assignment_id'],)).fetchone()
            leases = db.execute('SELECT identity FROM bindings WHERE run_id=?', (run_id,)).fetchall()
            uncertain = db.execute('SELECT uncertain FROM runs WHERE id=?', (run_id,)).fetchone()
            return {**store.progress(run_id, db)['device'], 'assigned': json.loads(assigned['payload'])['binding'],
                    'leases': [lease['identity'] for lease in leases], 'uncertain': bool(uncertain['uncertain']),
                    'pending': len(self.controller.dispatch_record.pending(run_id, db))}


class GaugeCase(supplied.ScriptedCase):
    """Scripted runs on the gauge."""

    def gauge(self, **options):
        gauge = TwoStepGauge(self.root / ('gauge-' + str(len(self.homes))), **options)
        self.addCleanup(gauge.close)
        return gauge

    def interpret(self, worker, **more):
        model, table = two_step(supplied.gauge_model(), supplied.gauge_table(), ('level', 'level'), **more)
        worker.write('model.json', model)
        worker.write('behaviour.json', table)

    def workers_that(self, does):
        """Each stage's scripted worker. `does` maps a stage to `work(hands)`, which a probe worker does after it has
        mapped and read the tasks. A fresh worker without a `work` reads the level."""
        def scripted(stage):
            def work(worker):
                if stage == 'probe':
                    supplied.probe(worker)
                if stage in does:
                    return does[stage](Hands(worker))
                return Hands(worker).read() and None if stage == 'reuse' else None
            return work
        return {**supplied.WORKERS, 'interpret': self.interpret,
                **{stage: scripted(stage) for stage in ('probe', 'ground', 'reuse')}}

    def go(self, gauge, does, *, effects=('read', 'write'), **params):
        """The result of a run on `gauge` that is granted `effects`, with no repair unless `params` gives one."""
        return self.run_with(self.workers_that(does), **self.supplied(gauge, effects=list(effects)),
                             **{'max_revisions': 0, **params})

    def assertStoppedForSafety(self, result):
        self.assertEqual((result['status'], result['outcome_category'], result['uncertain_effect']),
                         ('blocked', 'safety', True), result['reason'])


class ReplacedTests(GaugeCase):
    """A replacement that works."""

    def test_12_R1_a_worker_has_the_device_replaced_and_its_next_write_goes_to_the_new_one(self):
        for stage in ('probe', 'ground', 'reuse'):
            with self.subTest(stage=stage):
                gauge, told = self.gauge(), []
                result = self.go(gauge, {stage: lambda hands: told.extend(
                    [hands.write(99), hands.write(10), hands.replace(), hands.read(), hands.write(10), hands.read()])})
                refused, held, replaced, first, accepted, stored = told
                self.assertEqual((refused['ok'], refused['error']['fault']), (False, 'model'), refused)
                self.assertEqual(str(held), OFFERED.format(3))
                self.assertEqual(replaced, {
                    'schema': 'driver-result/1', 'operation': TOOL, 'ok': True, 'warnings': [],
                    'outputs': {'device': device_recovery.FIRST_STATE, 'replacements_left': 2}})
                self.assertIn('in its first state', device_recovery.FIRST_STATE)
                self.assertEqual((first['outputs'], accepted['ok'], stored['outputs']),
                                 ({'level': 42}, True, {'level': 10}))
                # The refused level is not sent again, and the next one goes to the new device alone.
                self.assertEqual(gauge.writes, [(0, 'ARM'), (0, 'W99'), (1, 'ARM'), (1, 'W10')])
                self.assertEqual((result['status'], result['uncertain_effect'], result['emulator_recovery_count']),
                                 ('completed', False, 1), result['reason'])

    def test_12_R1_so_it_does_after_a_write_that_the_device_ignored(self):
        gauge, told = self.gauge(), []
        self.go(gauge, {'probe': lambda hands: told.extend([hands.write(77), hands.replace(), hands.write(10)])})
        ignored, replaced, accepted = told
        self.assertEqual((ignored['error']['code'], replaced['ok'], accepted['ok']), ('timeout', True, True), told)
        self.assertEqual(gauge.writes, [(0, 'ARM'), (0, 'W77'), (1, 'ARM'), (1, 'W10')])

    def test_12_R2_the_session_the_bindings_and_the_settled_effect_are_recorded_together(self):
        gauge, seen = self.gauge(), []
        first = {'session_id': gauge.session_id, 'binding': gauge.binding}
        result = self.go(gauge, {'ground': lambda hands: seen.extend(
            [hands.write(99), hands.recorded(), hands.replace(), hands.recorded()])}, budget_seconds=3600)
        _, before, _, after = seen
        self.assertEqual(before, {**first, 'receipts': [], 'assigned': first['binding'], 'uncertain': True,
                                  'pending': 1, 'leases': [lease_key(first['binding'])]})
        [receipt] = after['receipts']
        self.assertEqual((receipt['old_session_id'], receipt['new_session_id']),
                         (first['session_id'], gauge.session_id))
        self.assertEqual(after, {'session_id': gauge.session_id, 'binding': gauge.binding, 'receipts': [receipt],
                                 'assigned': gauge.binding, 'uncertain': False, 'pending': 0,
                                 'leases': [lease_key(gauge.binding)]})
        # The rest of the run is on the new device.
        self.assertEqual(result['progress']['device'], {key: after[key] for key in ('session_id', 'binding',
                                                                                    'receipts')})
        # The records name the worker, its stage and the write, and the provider is asked as it is after a stage.
        [write] = [event for event in self.events('tool.finished') if event['data'].get('operation') == 'set_level']
        [worker] = self.workers('ground')
        about = {'assignment_id': worker.identity['assignment_id'], 'actor': 'worker', 'stage': 'ground', 'revision': 0,
                 'unresolved_evidence_ids': [str(write['id'])],
                 'unresolved_dispatch_ids': [write['data']['dispatch_id']]}
        [started], [recovered] = self.events('emulator.recovery_started'), self.events('emulator.recovered')
        self.assertEqual(started['data'], about)
        self.assertEqual(recovered['data'], {**about, 'receipt': receipt, 'repairs': 0})
        self.assertEqual(result['emulator_recoveries'], [recovered['data']])
        [request] = gauge.sent('replace')
        # The answer must come while the worker still waits for its tool.
        self.assertTrue(500 < request.pop('deadline_seconds') <= 540)
        self.assertEqual(request, {'expected_session_id': first['session_id'],
                                   'evidence_ids': about['unresolved_evidence_ids'],
                                   'dispatch_ids': about['unresolved_dispatch_ids']})

    def test_12_R2_the_new_device_has_refused_nothing(self):
        gauge, told = self.gauge(busy=True), []
        self.go(gauge, {'probe': lambda hands: told.extend(
            [hands.write(10), hands.write(99), hands.replace(), hands.write(10)])})
        busy, refused, replaced, accepted = told
        # The first refusal is settled by reading the level, and its request is not sent to that device again.
        self.assertIs(busy['rejection']['settled'], True, busy)
        self.assertEqual((refused['ok'], replaced['ok']), (False, True), told)
        self.assertEqual(gauge.writes, [(0, 'ARM'), (0, 'ARM'), (0, 'W99'), (1, 'ARM'), (1, 'W10')], accepted)

    def test_12_R8_the_journal_that_ground_reads_says_where_the_device_was_replaced(self):
        gauge, journal = self.gauge(), []
        self.go(gauge, {
            'probe': lambda hands: [hands.write(10), hands.write(99), hands.replace(), hands.read()],
            'ground': lambda hands: journal.extend((hands.worker.workspace / 'ground-evidence' /
                                                    'live-observations.jsonl').read_text('utf-8').splitlines()),
            'reuse': lambda hands: [hands.write(99), hands.replace(), hands.read()]})
        entries = [json.loads(line) for line in journal]
        self.assertEqual([entry.get('operation') for entry in entries],
                         ['level', 'status', 'set_level', 'set_level', None, 'level'])
        self.assertEqual(entries[4], {'device_replaced': device_recovery.FIRST_STATE})
        self.assertEqual(entries[5]['result']['outputs'], {'level': 42})
        kept = (self.run_dir() / 'supplied' / 'live-observations-0.jsonl').read_text('utf-8').splitlines()
        self.assertEqual(kept, journal, 'fresh reuse writes nothing into the journal of probe and ground')
        # The record of the calls on the package holds those calls alone. A client tells by the numbers which of them
        # went to the old device.
        package = [json.loads(line) for line in (self.run_dir() / 'supplied' / 'package-events.jsonl').read_text(
            'utf-8').splitlines()]
        [_, replaced] = self.events('emulator.recovered')
        self.assertEqual([(line['operation'], int(line['mcp']['dispatch_id']) < replaced['id']) for line in package],
                         [('set_level', True), ('level', False)])

    def test_12_R8_the_calls_that_a_repair_gets_say_where_the_device_was_replaced(self):
        given = []

        def interpret(worker):
            defects = worker.workspace / 'DEFECTS.json'
            given.append(json.loads(defects.read_text('utf-8')) if defects.is_file() else None)
            self.interpret(worker)

        def doubt(hands):
            for level in (20, 99):
                hands.write(level)
            hands.replace()
            hands.read()
            # For this one the configurator replaces the device once the worker has ended, after all of its calls.
            hands.write(99)
            return {'status': 'needs_revision', 'summary': 'The level is lost', 'artifacts': [], 'checks': [],
                    'unresolved': []}
        mark = {'device_replaced': device_recovery.FIRST_STATE}
        every, sizes = ['set_level', 'set_level', mark, 'level', 'set_level'], None
        # How many entries do not fit, and how many calls are among them: the mark is no call.
        for left_out, omitted in ((0, 0), (2, 2), (3, 2)):
            size = (sum(sizes[left_out:]) + sizes[left_out - 1] // 2) if sizes else warning_repair.CALLS_SIZE
            with self.subTest(left_out=left_out), patch.object(warning_repair, 'CALLS_SIZE', size):
                given.clear()
                gauge = self.gauge()
                script = {**self.workers_that({'ground': doubt}), 'interpret': interpret}
                self.run_with(script, **self.supplied(gauge, effects=['read', 'write']), max_revisions=1)
                [entry] = given[1]
                sizes = sizes or [len(json_text(call)) for call in entry['calls']]
                self.assertEqual([call.get('operation', call) for call in entry['calls']], every[left_out:])
                self.assertEqual(entry.get('calls_omitted', 0), omitted)
                self.assertEqual([event['data'].get('actor') for event in self.events('emulator.recovered')],
                                 ['worker', None])

    def test_12_R9_both_tool_servers_list_the_tool_and_pass_its_answer_on(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        told = {}

        async def through_its_server(worker):
            gateway = worker.request.gateway
            async with stdio_client(StdioServerParameters(command=gateway['command'], args=gateway['args'],
                                                          env=package_env())) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    listed = [tool.name for tool in (await client.list_tools()).tools]
                    answer = await client.call_tool(TOOL, {})
                    return listed, json.loads(answer.content[0].text)

        def work(hands):
            hands.write(99)
            with owner_ipc(hands.controller):
                told[hands.worker.stage] = asyncio.run(through_its_server(hands.worker))
        gauge = self.gauge()
        result = self.go(gauge, {'probe': work, 'reuse': work})
        for stage, (listed, answer) in told.items():
            with self.subTest(stage=stage):
                self.assertEqual(listed.count(TOOL), 1, listed)
                self.assertEqual((answer['ok'], answer['outputs']),
                                 (True, {'device': device_recovery.FIRST_STATE, 'replacements_left': 2}), answer)
        self.assertEqual((sorted(told), result['status'], len(gauge.sent('replace'))),
                         (['probe', 'reuse'], 'completed', 2), result['reason'])


class OfferedTests(GaugeCase):
    """Who gets the tool."""

    def test_12_R3_the_stages_that_use_the_device_get_the_tool_in_a_run_that_may_change_it(self):
        for effects, given in ((('read', 'write'), ['probe', 'ground', 'reuse']),
                               (('read', 'actuate'), ['probe', 'ground', 'reuse']), (('read', 'reset'), [])):
            with self.subTest(effects=effects):
                listed = {}

                def look(hands):
                    listed[hands.worker.stage] = [tool['name'] for tool in hands.tools()]
                result = self.go(self.gauge(), dict.fromkeys(('probe', 'ground', 'reuse'), look), effects=effects)
                self.assertEqual(result['status'], 'completed', result['reason'])
                self.assertEqual([stage for stage, names in listed.items() if TOOL in names], given)
                # What a worker is told, what its runtime lets it call and what its gateway lists are the same tools.
                tasks = {request.stage: task_of(request.prompt) for request, _ in self.launched}
                self.assertEqual([stage for stage, task in tasks.items()
                                  if task and TOOL in task['allowed_tools']], given)
                for stage, names in listed.items():
                    request, _ = self.launches(stage)[-1]
                    self.assertEqual((sorted(names), sorted(tasks[stage]['allowed_tools'])),
                                     (sorted(request.allowed_tools),) * 2)
                # Fresh reuse is told to use the generated tools alone, so its objective names this one too.
                self.assertEqual([stage for stage, task in tasks.items() if task and TOOL in task['objective']],
                                 given[2:])

    def test_12_R3_a_generated_tool_of_that_name_keeps_it(self):
        def interpret(worker):
            model, table = supplied.gauge_model(), supplied.gauge_table()
            model['device']['name'] = 'replace'
            for operations in (model['operations'], table['operations']):
                operations['device'] = json.loads(json.dumps(operations['level']))
            table['operations']['device']['rows'][0]['id'] = 'device.ok'
            model['provenance'].append({'item': 'operations.device', 'source': 'the supplied firmware'})
            worker.write('model.json', model)
            worker.write('behaviour.json', table)
        gauge, told = self.gauge(), []
        script = {**self.workers_that({'reuse': lambda hands: told.extend(
            [[tool['name'] for tool in hands.tools()], hands.replace()])}), 'interpret': interpret}
        self.run_with(script, **self.supplied(gauge, effects=['read', 'write']), max_revisions=0)
        names, read = told
        self.assertEqual(names.count(TOOL), 1, names)
        self.assertEqual((read['operation'], read['outputs']), ('device', {'level': 42}))
        [(request, _)] = self.launches('reuse')
        self.assertEqual(request.allowed_tools.count(TOOL), 1)

    def test_12_R3_a_stage_that_has_no_model_is_skipped_as_before(self):
        script = {**self.workers_that({}), 'interpret': lambda worker: None}
        result = self.run_with(script, **self.supplied(self.gauge(), effects=['read', 'write']), max_revisions=0)
        self.assertEqual(result['status'], 'completed', result['reason'])
        self.assertEqual([request.stage for request, _ in self.launched], ['acquire', 'interpret'])


class RefusedTests(GaugeCase):
    """A replacement that is refused or fails."""

    def test_12_R4_a_stage_has_three_replacements_and_the_one_after_it_is_not_among_them(self):
        gauge, told, later = self.gauge(), [], []

        def probe(hands):
            for _ in range(4):
                told.extend([hands.write(99), hands.replace()])
            told.extend([hands.write(10), hands.read()])
        result = self.go(gauge, {'probe': probe, 'ground': lambda hands: later.extend(
            [hands.write(99), hands.write(10), hands.replace()])})
        self.assertEqual([reply['outputs']['replacements_left'] for reply in told[1:7:2]], [2, 1, 0])
        self.assertEqual(str(told[7]), 'The 3 replacements of this stage are used up')
        self.assertEqual(str(told[8]), HELD + 'this stage has ended: its 3 replacements are used up')
        self.assertTrue(told[9]['ok'], told[9])
        # The configurator replaces the device after the stage, as it does for a stage that never asked, and the next
        # stage has replacements of its own.
        self.assertEqual([event['data'].get('actor') for event in self.events('emulator.recovered')],
                         ['worker'] * 3 + [None, 'worker'])
        self.assertEqual((str(later[1]), later[2]['outputs']['replacements_left']), (OFFERED.format(3), 2))
        self.assertEqual((result['status'], result['uncertain_effect']), ('completed', False), result['reason'])

    def test_12_R4_a_resumed_stage_keeps_its_count_and_a_repair_starts_a_new_one(self):
        left, told = [], []

        def interpret(worker):
            # The first table says that the device accepts 60. It does not, so probe sends the model back.
            self.interpret(worker, **({'limit': 60} if len(self.workers('interpret')) == 1 else {}))

        def replaced(hands):
            hands.write(99)
            left.append(hands.replace()['outputs']['replacements_left'])

        def crashed(hands):
            replaced(hands)
            return {'runtime': 'codex', 'status': 'failed', 'reason': 'scripted crash', 'elapsed_seconds': 0,
                    'usage': None, 'report': None, 'cause': 'host'}

        def resumed(hands):
            told.append(hands.write(10))
            replaced(hands)
            hands.call('interface_execute', model_dir=hands.worker.task['context']['model_dir'],
                       operation='set_level', row='set_level.ok', parameters={'level': 60})
            left.append(hands.replace()['outputs']['replacements_left'])
        script = {**self.workers_that({'probe': crashed}), 'interpret': interpret}
        gauge = self.gauge()
        first = self.run_with(script, **self.supplied(gauge, effects=['read', 'write']), max_revisions=1)
        self.assertEqual((first['status'], first['uncertain_effect'], left), ('failed', False, [2]), first['reason'])
        probes = iter((resumed, replaced))
        script['probe'] = self.workers_that({'probe': lambda hands: next(probes)(hands)})['probe']
        # The stage is resumed on the device that its first worker had put in place.
        result = self.resume_with(script)
        self.assertTrue(told[0]['ok'], told)
        self.assertEqual((result['status'], result['progress']['revision']), ('completed', 1), result['reason'])
        self.assertEqual(left, [2, 1, 0, 2])

    def test_12_R5_it_is_refused_while_nothing_is_uncertain_and_with_arguments(self):
        for stage in ('probe', 'reuse'):
            with self.subTest(stage=stage):
                gauge, told = self.gauge(), []
                result = self.go(gauge, {stage: lambda hands: told.extend(
                    [hands.replace(), hands.write(99), hands.replace(reason='stuck'), hands.replace(),
                     hands.replace()])})
                # A worker that did not get the answer to its call learns from the number that the call worked.
                settled = 'No effect is uncertain, so the device is not replaced ({} left in this stage)'
                refused = [str(told[place]) for place in (0, 2, 4)]
                self.assertEqual(refused, [settled.format(3), TOOL + ' takes no arguments', settled.format(2)])
                # None of them counts, and all are among what the stage's tools refused.
                self.assertEqual((told[3]['outputs']['replacements_left'], len(gauge.sent('replace'))), (2, 1))
                [handoff] = self.handoffs(result, stage)
                refusals = [refusal for refusal in handoff['notes']['inline']['configurator']['tool_refusals']
                            if refusal['name'] == TOOL]
                self.assertEqual([refusal['reason'] for refusal in refusals], refused)

    def test_12_R5_an_effect_that_is_not_the_models_is_left_to_the_operator(self):
        gauge, told = self.gauge(), []

        def work(hands):
            with patch.object(hands.controller.device_access, 'device_call',
                              side_effect=RuntimeError('scripted crash')):
                with self.assertRaisesRegex(RuntimeError, 'scripted crash'):
                    hands.write(10)
            told.extend([hands.write(20), hands.replace(), hands.read()])
        result = self.go(gauge, {'probe': work})
        held, refused, read = told
        # The call ended without a result, so nothing says that the model is at fault. The refusal does not send the
        # worker to a tool that would not help.
        self.assertEqual(str(held), HELD + 'the operator resolves it')
        self.assertEqual(str(refused), 'Outstanding effect requires operator reconciliation')
        self.assertTrue(read['ok'], read)
        self.assertEqual(gauge.sent('replace'), [])
        self.assertStoppedForSafety(result)

    def test_12_R6_a_provider_that_refuses_settles_nothing_and_the_attempt_counts(self):
        gauge, told = self.gauge(), []

        def work(hands):
            told.append(hands.write(99))
            gauge.refused.add('replace')
            told.extend([hands.replace(), hands.recorded()])
            gauge.refused.discard('replace')
            told.extend([hands.write(10), hands.replace(), hands.write(10)])
        result = self.go(gauge, {'probe': work}, budget_seconds=400)
        _, refused, recorded, held, replaced, accepted = told
        self.assertEqual(str(refused), UNCHANGED + 'Device provider refused replace: The hand-written device refuses '
                                                   'replace')
        self.assertEqual((recorded['uncertain'], recorded['pending'], recorded['receipts']), (True, 1, []))
        self.assertEqual(str(held), OFFERED.format(2))
        self.assertEqual((replaced['outputs']['replacements_left'], accepted['ok']), (1, True), told)
        [failed] = self.events('emulator.recovery_failed')
        [worker] = self.workers('probe')
        self.assertEqual(failed['data']['assignment_id'], worker.identity['assignment_id'])
        self.assertIn('The hand-written device refuses replace', failed['data']['reason'])
        # The provider has no longer than the run.
        self.assertTrue(all(request['deadline_seconds'] <= 400 for request in gauge.sent('replace')))
        self.assertEqual(result['status'], 'completed', result['reason'])

    def test_12_R6_a_receipt_that_is_not_verified_or_a_commit_that_fails_settles_nothing(self):
        def unverified(gauge, hands):
            answer = gauge._answer
            return patch.object(gauge, '_answer', lambda method, params: {
                **answer(method, params), **({'initial_state_verified': False} if method == 'replace' else {})})

        def uncommitted(gauge, hands):
            write = hands.controller.store.event

            def event(run_id, kind, payload, db=None):
                if kind == 'emulator.recovered':
                    raise RuntimeError('scripted failure of the commit')
                return write(run_id, kind, payload, db)
            return patch.object(hands.controller.store, 'event', event)
        for what, broken, reason in (
                ('receipt', unverified, "The provider's receipt is not a verified replacement of the run's device "
                                        'session'),
                ('commit', uncommitted, 'scripted failure of the commit')):
            with self.subTest(what=what):
                gauge, told = self.gauge(), []

                def work(hands):
                    told.extend([hands.write(99), hands.recorded()])
                    with broken(gauge, hands):
                        told.append(hands.replace())
                    told.extend([hands.recorded(), hands.write(10)])
                result = self.go(gauge, {'probe': work})
                _, before, refused, after, held = told
                self.assertEqual(str(refused), UNCHANGED + reason)
                self.assertEqual((after, str(held)), (before, OFFERED.format(2)))
                self.assertEqual((self.events('emulator.recovered'), result['emulator_recoveries']), ([], []))
                journal = (self.run_dir() / 'supplied' / 'live-observations-0.jsonl').read_text('utf-8')
                self.assertNotIn('device_replaced', journal)
                # The device that runs now is not the one the run knows, so nothing more is sent and the run stops.
                self.assertEqual(gauge.writes, [(0, 'ARM'), (0, 'W99')])
                self.assertStoppedForSafety(result)

    def test_12_R6_a_run_that_is_cancelled_meanwhile_takes_no_replacement(self):
        gauge, told, asked, cancelled = self.gauge(), [], threading.Event(), threading.Event()
        answer = gauge._answer

        def slow(method, params):
            if method == 'replace':
                asked.set()
                cancelled.wait(20)
            return answer(method, params)

        def work(hands):
            run = {'run_id': hands.worker.identity['run_id']}

            def operator():
                asked.wait(20)
                hands.controller.call('cancel', run)
                cancelled.set()
            hands.write(99)
            thread = threading.Thread(target=operator, daemon=True)
            thread.start()
            told.extend([hands.replace(), hands.recorded()])
            thread.join(20)
        with patch.object(gauge, '_answer', slow):
            first = gauge.session_id
            result = self.go(gauge, {'probe': work})
        refused, recorded = told
        self.assertEqual(str(refused), UNCHANGED + 'Recovery cancelled before durable reconciliation')
        self.assertEqual((recorded['session_id'], recorded['uncertain']), (first, True))
        self.assertEqual((result['status'], result['uncertain_effect'], result['emulator_recoveries']),
                         ('cancelled', True, []), result['reason'])

    def test_12_R6_a_cancel_in_the_last_moment_before_the_commit_comes_first(self):
        gauge, told, commit = self.gauge(), [], device_recovery.commit

        def overtaken(controller, run_id, *recorded):
            controller.call('cancel', {'run_id': run_id})
            return commit(controller, run_id, *recorded)

        def work(hands):
            hands.write(99)
            with patch.object(device_recovery, 'commit', overtaken):
                told.append(hands.replace())
            told.append(hands.recorded())
        first = {'session_id': gauge.session_id, 'binding': gauge.binding}
        result = self.go(gauge, {'probe': work})
        refused, recorded = told
        self.assertEqual(str(refused), UNCHANGED + 'Recovery cancelled before durable reconciliation')
        self.assertEqual(recorded, {**first, 'receipts': [], 'assigned': first['binding'], 'uncertain': True,
                                    'pending': 1, 'leases': [lease_key(first['binding'])]})
        self.assertEqual((result['status'], result['uncertain_effect'], result['emulator_recoveries']),
                         ('cancelled', True, []), result['reason'])

    def test_12_R6_a_request_that_was_cancelled_before_its_turn_replaces_nothing(self):
        gauge, told = self.gauge(), []

        def work(hands):
            hands.write(99)
            request = {**hands.worker.identity, 'request_id': 'given-up'}
            told.append(hands.controller.call('mcp_cancel', request))
            told.append(hands.controller.call('mcp_tool', {**request, 'name': TOOL, 'arguments': {}}))
            told.append(hands.replace())
        self.go(gauge, {'reuse': work})
        self.assertEqual([reply['error']['code'] for reply in told[:2]], ['cancelled'] * 2)
        self.assertEqual((told[2]['outputs']['replacements_left'], len(gauge.sent('replace'))), (2, 1))

    def test_12_R6_a_request_that_waited_too_long_for_its_turn_replaces_nothing(self):
        for stage in ('probe', 'reuse'):
            with self.subTest(stage=stage):
                gauge, told = self.gauge(), []

                def work(hands):
                    hands.write(99)
                    # How long the service still has for the call when it is its turn. The provider's answer may take 30
                    # seconds longer than the deadline it gets, and the worker has to learn that the device is new.
                    for seconds in (0, 59, 90):
                        with patch.object(tool_process, 'LIMIT_SECONDS', seconds):
                            told.append(hands.replace())
                self.go(gauge, {stage: work})
                self.assertEqual([str(reply) for reply in told[:2]], [
                    'This call waited too long for its turn, so the device is not replaced. Call it again'] * 2)
                [request] = gauge.sent('replace')
                self.assertTrue(30 < request['deadline_seconds'] <= 60, request)
                self.assertEqual(told[2]['outputs']['replacements_left'], 2)


class OperatorsBindingTests(RunCase):
    """Nothing changes on the binding an operator names."""

    def test_12_R3_an_uncertain_write_stops_the_run_and_no_worker_can_ask_for_another_device(self):
        (self.root / 'firmware.bin').write_bytes(generic.FIRMWARE)
        told = []

        def acquire(worker):
            for path in worker.task['inputs']:
                worker.tool('acquire_firmware_artifact', source_path=path, origin='provided_binary',
                            expected_sha256=sha256(Path(path).read_bytes()))

        def interpret(worker):
            model, table = two_step(generic.model(), generic.table(generic.model()), ('measure', 'temperature'))
            worker.write('model.json', model)
            worker.write('behaviour.json', table)

        def probe(worker):
            generic.probe_each(worker)
            write = lambda level: worker.tool('interface_execute', model_dir=str(generic.given_model(worker)),
                                              operation='set_level', parameters={'level': level})
            told.extend([worker.tools(), write(99), write(10), worker.tool(TOOL)])
        with line_device({b'ID?': b'DEMO-42\n', b'T': b'T:21.5\n', b'ARM': b'OK\n',
                          b'W99': b'ERR range\n'}) as binding:
            result = self.run_with({'acquire': acquire, 'interpret': interpret, 'probe': probe}, binding=binding,
                                   effects=['read', 'write'], inputs={'firmware.bin': str(self.root / 'firmware.bin')})
        tools, refused, held, replaced = told
        self.assertNotIn(TOOL, tools)
        self.assertEqual(refused['error']['fault'], 'model', refused)
        self.assertEqual([str(held), str(replaced)],
                         [HELD + 'the operator resolves it', 'Tool is not assigned to this worker'])
        self.assertEqual((result['status'], result['outcome_category'], result['uncertain_effect']),
                         ('blocked', 'safety', True), result['reason'])
        self.assertEqual(self.events('emulator.recovery_started', 'emulator.recovered'), [])


if __name__ == '__main__':
    unittest.main()
