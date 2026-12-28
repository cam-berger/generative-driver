"""Interpretation as tasks: the inventory, the handler tasks, the assembly, the cross-check, how each task is recorded
and the repair.

The configurator in a temporary home, a stand-in analyzer and scripted task workers that recognise their task from
their workspace's instructions; no Ghidra, Java, model or device."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from interpret_task_fixtures import (FRAGMENTS, IDENTIFY, INVENTORY, MEASURE, SINGLE_MODEL, STATUS, RunCase,
                                     cortex_m_image, events, fragment, gone, interpret_notes, launches, scripted_worker,
                                     seen, stopped)


def interpretation(result, revision=None):
    """The interpret notes' account of how the stage interpreted."""
    return interpret_notes(result, revision)['configurator']['interpretation']


class TaskCase(RunCase):
    """A task-mode run in a temporary home."""

    def tasks_run(self, script=None, **params):
        """A run started with interpretation=tasks whose scripted workers follow `script` (by default: the canned
        inventory and fragments, and a cross-check that keeps the assembled files)."""
        if script is None:
            script = {'inventory': INVENTORY, 'fragments': FRAGMENTS, 'single': SINGLE_MODEL}
        return self.start(cortex_m_image(), script=script, interpretation='tasks', **params)


class ModeTests(TaskCase):
    def test_06_B5_interpretation_is_single_or_tasks_and_any_other_value_is_refused_at_start(self):
        controller = self.controller()
        start = {'goal': 'Recover the interface', 'executor_config': {'command': ['no-such-runtime']}}
        for value in ('parallel', 'Tasks', '', 1, ['tasks']):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as caught:
                    controller.call('start', {**start, 'interpretation': value})
                self.assertIn('interpretation', str(caught.exception))
        for value in ('single', 'tasks'):
            with self.subTest(value=value):
                self.assertTrue(controller.call('start', {**start, 'interpretation': value})['ok'])

    def test_06_B5_a_tasks_run_whose_analysis_was_made_interprets_as_tasks_and_the_default_stays_single(self):
        controller, run, _, folder = self.tasks_run()
        stopped(controller, run)
        self.assertEqual(seen(folder)[1]['task'], 'inventory', [record['task'] for record in seen(folder)])
        default = self.root / 'default'
        controller, run, _, folder = self.start(cortex_m_image(), root=default, home=default / 'home',
                                                script={'inventory': INVENTORY, 'single': SINGLE_MODEL})
        result = stopped(controller, run)
        self.assertEqual([record['task'] for record in seen(folder)], ['acquire', 'single'])
        self.assertEqual(interpretation(result)['mode'], 'single')

    def test_06_B5_a_tasks_run_whose_analysis_was_not_made_runs_the_single_worker_and_its_notes_say_so(self):
        controller, run, _, folder = self.tasks_run(named=False)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual([record['task'] for record in seen(folder)], ['acquire', 'single'])
        account = interpretation(result)
        self.assertEqual((account['mode'], account['requested']), ('single', 'tasks'))
        self.assertTrue(any('kit analysis was not made' in note for note in account['notes']), account)


LISTEN = {'schema': 'serial-listen/1', 'baudrate': 115200, 'unsolicited_output': True}


class InventoryTests(TaskCase):
    def test_06_B6_the_inventory_is_a_fresh_worker_given_the_index_the_dispatchers_the_strings_and_the_runs_tasks(self):
        controller, run, _, folder = self.tasks_run(evidence={'serial-listen.json': LISTEN})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        inventory, = seen(folder, 'inventory')
        self.assertTrue({'ANALYSIS_INDEX.json', 'DISPATCHERS.c', 'strings.tsv', 'TASKS.json', 'serial-listen.json',
                         'BINDING_CONTEXT.json', 'INVENTORY.md', 'TASK.json'} <= set(inventory['files']),
                        inventory['files'])
        # Nothing else: not the export, not the image, not the single worker's brief.
        self.assertFalse([name for name in inventory['files']
                          if name.startswith('analysis/') or name in ('image.bin', 'BRIEF.md', 'model.json')])
        # A fresh worker in a workspace of its own.
        workspace = Path(inventory['workspace'])
        self.assertTrue(workspace.name.startswith('gd-task-')
                        and workspace.parent == Path(tempfile.gettempdir()).resolve(), workspace)
        self.assertIn(str(workspace / 'INVENTORY.md'), inventory['prompt'])
        finished, = [e['data'] for e in events(controller, run, 'kit_analysis.finished')]
        kept = self.run_dir(controller, run) / finished['folder']
        self.assertEqual(inventory['index_sha256'],
                         hashlib.sha256((kept / 'ANALYSIS_INDEX.json').read_bytes()).hexdigest())
        # The dispatcher candidates' code by rank, and no other function's.
        code = inventory['DISPATCHERS.c']
        self.assertLess(code.index('void dispatch(char *line)'), code.index('void menu(int key)'))
        self.assertNotIn('uart_puts("DEMO-42")', code)
        self.assertEqual(inventory['sizes']['strings.tsv'], (kept / 'export' / 'strings.tsv').stat().st_size)
        self.assertEqual(inventory['TASKS.json']['tasks'], {'requested': {'meaning': 'Recover the interface of the '
                                                                                     'canned firmware'}})
        self.assertEqual(inventory['TASK.json']['kind'], 'inventory')

    def test_06_B6_the_inventorys_code_and_strings_stay_within_their_bounds(self):
        with patch('generative_driver.analysis_index.CODE_MAX_BYTES', 250), \
                patch('generative_driver.analysis_index.STRINGS_MAX_BYTES', 150):
            controller, run, _, folder = self.tasks_run()
            stopped(controller, run)
        inventory, = seen(folder, 'inventory')
        self.assertLessEqual(inventory['sizes']['DISPATCHERS.c'], 250)
        self.assertRegex(inventory['DISPATCHERS.c'], r'Cut short|Left out')
        self.assertLessEqual(inventory['sizes']['strings.tsv'], 150)
        self.assertGreater(inventory['TASK.json']['strings_left_out'], 0)

    def test_06_B6_an_inventory_that_lists_no_command_or_cannot_be_read_sends_the_attempt_to_the_single_worker(self):
        many = [{'name': 'command_%d' % n, 'handlers': [], 'evidence': []} for n in range(65)]
        for index, (inventory, why) in enumerate([('unreadable', 'cannot be read'),
                                                  ({**INVENTORY, 'commands': []}, 'lists no command'),
                                                  ({**INVENTORY, 'identity': 'reboot'}, 'identity is not one of'),
                                                  ({**INVENTORY, 'commands': many, 'identity': 'command_0'},
                                                   'more than the model')]):
            with self.subTest(why=why):
                root = self.root / str(index)
                controller, run, _, folder = self.tasks_run({'inventory': inventory, 'fragments': FRAGMENTS,
                                                             'single': SINGLE_MODEL}, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                self.assertEqual([record['task'] for record in seen(folder)], ['acquire', 'inventory', 'single'])
                account = interpretation(result)
                self.assertEqual(account['mode'], 'single')
                self.assertTrue(any(why in note for note in account['notes']), account)
                handoff, = [h for h in result['accepted_handoffs'] if h['stage'] == 'interpret']
                model = json.loads((Path(handoff['artifacts'][0]['path']) / 'model.json').read_text(encoding='utf-8'))
                self.assertEqual(model, SINGLE_MODEL)

    def test_06_B6_an_inventory_worker_that_changes_a_sealed_input_stops_the_run(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'tamper': 'inventory'})
        result = stopped(controller, run)
        self.assertEqual((result['status'], result['outcome_category']), ('blocked', 'integrity'), result)
        self.assertIn('TASKS.json', result['reason'])
        self.assertEqual([record['task'] for record in seen(folder)], ['acquire', 'inventory'])


KIT = {'TASKS.json', 'INTERFACE_MODEL.md', 'validate.py', 'qualify.py', 'behaviour_check.py'}


class HandlerTests(TaskCase):
    def test_06_B7_a_handler_task_per_command_runs_one_at_a_time_the_identity_commands_first_with_its_own_inputs(self):
        controller, run, _, folder = self.tasks_run()
        stopped(controller, run)
        handlers = seen(folder, 'handler')
        self.assertEqual([record['command'] for record in handlers], ['identify', 'measure'])
        self.assertEqual(len({record['workspace'] for record in handlers} | {r['workspace'] for r in seen(folder)}),
                         len(seen(folder)))
        identify, measure = handlers
        frame = {'schema': 'interface-model/9', **{key: INVENTORY[key] for key in ('device', 'channel', 'framing')}}
        for record, command in ((identify, INVENTORY['commands'][1]), (measure, INVENTORY['commands'][0])):
            with self.subTest(command=command['name']):
                self.assertTrue(KIT | {'MODEL_FRAME.json', 'COMMAND.json', 'CODE.c', 'STRINGS.json', 'HANDLER.md',
                                       'TASK.json'} <= set(record['files']), record['files'])
                self.assertFalse([name for name in record['files'] if name.startswith('analysis/')
                                  or name in ('ANALYSIS_INDEX.json', 'inventory.json', 'image.bin', 'BRIEF.md')])
                self.assertEqual((record['MODEL_FRAME.json'], record['COMMAND.json']), (frame, command))
                self.assertIn('HANDLER.md', record['prompt'])
        # Only the tasks after the identity command's get the identity operation that task wrote.
        self.assertNotIn('IDENTITY.json', identify['files'])
        self.assertEqual(measure['IDENTITY.json'], {'operation': 'identify', 'model': FRAGMENTS['identify']['model'],
                                                    'replies': FRAGMENTS['identify']['replies']})
        # Its handler functions' code and their callees', nearest first, and the strings they reference.
        functions = lambda code: [line.split(': ')[1] for line in code.splitlines()
                                  if line.startswith('// entry address')]
        self.assertEqual(functions(identify['CODE.c']), ['08000300', '08000400', '08000440'])
        self.assertEqual(functions(measure['CODE.c']), ['08000340', '08000400', '08000480', '08000440'])
        self.assertEqual([string['value'] for string in identify['STRINGS.json']], ['DEMO-42'])
        self.assertEqual([string['value'] for string in measure['STRINGS.json']], ['T:%d.%d'])

    def test_06_B7_a_handlers_code_stays_within_its_bound_with_a_note_of_what_was_cut(self):
        with patch('generative_driver.analysis_index.CODE_MAX_BYTES', 450):
            controller, run, _, folder = self.tasks_run()
            stopped(controller, run)
        measure = seen(folder, 'handler')[1]
        self.assertLessEqual(measure['sizes']['CODE.c'], 450)
        self.assertIn('void handle_measure(', measure['CODE.c'])
        self.assertRegex(measure['CODE.c'], r'(Cut short|Left out): .*08000440')

    def test_06_B7_a_handler_that_wrote_no_usable_fragment_leaves_its_command_out_with_a_note(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'single': SINGLE_MODEL,
                                                     'fragments': {**FRAGMENTS, 'measure': 'unusable'}})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual([record['command'] for record in seen(folder, 'handler')], ['identify', 'measure'])
        self.assertTrue(any('measure' in note and 'no usable fragment' in note
                            for note in interpretation(result)['notes']), interpretation(result))

    def test_06_B7_an_unusable_identity_fragment_sends_the_attempt_to_the_single_worker(self):
        for index, written in enumerate(('unusable', None)):
            with self.subTest(written=written):
                root = self.root / str(index)
                fragments = {'measure': FRAGMENTS['measure'], **({'identify': written} if written else {})}
                controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'single': SINGLE_MODEL,
                                                             'fragments': fragments}, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                self.assertEqual([(record['task'], record['command']) for record in seen(folder)][1:],
                                 [('inventory', None), ('handler', 'identify'), ('single', None)])
                account = interpretation(result)
                self.assertEqual(account['mode'], 'single')
                self.assertTrue(any('identity' in note and 'identify' in note for note in account['notes']), account)


def handed_off(result, revision=None):
    """The files of the interpret stage's handoff (of `revision` when given), by name, as JSON where they are."""
    handoff = [h for h in result['accepted_handoffs'] if h['stage'] == 'interpret'
               and (revision is None or h['revision'] == revision)][-1]
    folder = Path(handoff['artifacts'][0]['path'])
    read = lambda path: (json.loads(path.read_text(encoding='utf-8')) if path.suffix == '.json'
                         else path.read_text(encoding='utf-8'))
    return {path.name: read(path) for path in folder.iterdir() if path.is_file()}


ASSEMBLED = {'schema': 'interface-model/9', 'device': {'name': 'DEMO-42'}, 'channel': {'type': 'tcp'},
             'identity': {'operation': 'identify'}, 'operations': {'identify': IDENTIFY, 'measure': MEASURE},
             'provenance': FRAGMENTS['identify']['provenance'] + FRAGMENTS['measure']['provenance']}


class AssemblyTests(TaskCase):
    def test_06_B8_the_configurator_assembles_the_fragments_into_the_model_and_its_replies(self):
        controller, run, _, folder = self.tasks_run()
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        files = handed_off(result)
        self.assertEqual(files['model.json'], ASSEMBLED)
        self.assertEqual(files['replies.json'], {'schema': 'interface-replies/1', 'operations': {
            'identify': {'steps': [['DEMO-42']]}, 'measure': {'steps': [['T:21.5']]}}})
        self.assertEqual(interpretation(result)['mode'], 'tasks')
        self.assertNotIn('single', [record['task'] for record in seen(folder)])

    def test_06_B8_the_assembled_replies_name_the_format_their_reply_forms_need(self):
        # An echo before a reply is interface-replies/3 (reply-shapes ticket 07).
        forms = {'interface-replies/2': {'hex': '543a32312e350a'},
                 'interface-replies/3': {'echo_hex': '540a', 'lines': ['T:21.5']}}
        for index, (tag, reply) in enumerate(forms.items()):
            with self.subTest(tag=tag):
                root = self.root / str(index)
                fragments = {**FRAGMENTS, 'measure': fragment('measure', MEASURE, reply)}
                controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': fragments,
                                                             'single': SINGLE_MODEL}, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                self.assertEqual(handed_off(result)['replies.json'], {'schema': tag, 'operations': {
                    'identify': {'steps': [['DEMO-42']]}, 'measure': {'steps': [reply]}}})

    def test_06_B8_a_fragment_that_does_not_validate_on_its_own_or_whose_name_is_taken_is_left_out_with_a_note(self):
        inventory = {**INVENTORY, 'commands': INVENTORY['commands'] + [
            {'name': 'status', 'handlers': ['08000500'], 'evidence': ['menu case 0x1 at 08000530']}]}
        cases = [('does not validate', {**FRAGMENTS, 'measure': fragment('measure', {**MEASURE, 'steps': []}, []),
                                        'status': fragment('status', STATUS, ['S:ok'])}, ['identify', 'status']),
                 ('already taken', {**FRAGMENTS, 'status': fragment('measure', STATUS, ['S:ok'])},
                  ['identify', 'measure']),
                 ('no usable fragment', {**FRAGMENTS, 'measure': 'unusable',
                                         'status': fragment('status', STATUS, ['S:ok'])}, ['identify', 'status'])]
        for index, (why, fragments, kept) in enumerate(cases):
            with self.subTest(why=why):
                root = self.root / str(index)
                controller, run, _, folder = self.tasks_run({'inventory': inventory, 'fragments': fragments,
                                                             'single': SINGLE_MODEL}, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                files = handed_off(result)
                self.assertEqual(sorted(files['model.json']['operations']), kept)
                self.assertEqual(sorted(files['replies.json']['operations']), kept)
                self.assertEqual(files['model.json']['operations']['identify'], IDENTIFY)
                self.assertTrue(any(why in note for note in interpretation(result)['notes']), interpretation(result))

    def test_06_B8_an_identity_fragment_that_does_not_validate_on_its_own_sends_the_attempt_to_the_single_worker(self):
        unchecked = {**IDENTIFY, 'steps': [{key: value for key, value in IDENTIFY['steps'][0].items()
                                            if key != 'expect'}]}
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'single': SINGLE_MODEL, 'fragments': {
            **FRAGMENTS, 'identify': fragment('identify', unchecked, ['DEMO-42'])}})
        result = stopped(controller, run)
        self.assertEqual(handed_off(result)['model.json'], SINGLE_MODEL)
        account = interpretation(result)
        self.assertEqual(account['mode'], 'single')
        self.assertTrue(any('identity' in note and 'does not validate' in note for note in account['notes']), account)


class CrossCheckTests(TaskCase):
    def test_06_B9_the_cross_check_starts_from_the_assembled_files_and_whatever_it_leaves_is_handed_off(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': FRAGMENTS,
                                                     'cross_check': 'edit'})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual([record['task'] for record in seen(folder)][-1], 'cross-check')
        check, = seen(folder, 'cross-check')
        self.assertTrue(KIT | {'model.json', 'replies.json', 'VALIDATION.json', 'inventory.json',
                               'ANALYSIS_INDEX.json', 'HANDLERS.c', 'CROSS_CHECK.md', 'TASK.json',
                               'notes/inventory.md', 'notes/handler-identify.md', 'notes/handler-measure.md'}
                        <= set(check['files']), check['files'])
        self.assertFalse([name for name in check['files'] if name.startswith('analysis/') or name == 'image.bin'])
        self.assertIn('CROSS_CHECK.md', check['prompt'])
        self.assertEqual((check['model.json'], check['inventory.json']), (ASSEMBLED, INVENTORY))
        self.assertEqual((check['VALIDATION.json']['ok'], check['VALIDATION.json']['defects']), (True, []))
        functions = [line.split(': ')[1] for line in check['HANDLERS.c'].splitlines()
                     if line.startswith('// entry address')]
        self.assertEqual(functions, ['08000300', '08000340'])
        # Its files are the attempt's output, handed off as the interpret stage's one handoff.
        handoff, = [h for h in result['accepted_handoffs'] if h['stage'] == 'interpret']
        files = handed_off(result)
        self.assertEqual(files['model.json'], {**ASSEMBLED, 'device': {'name': 'DEMO-42 (cross-checked)'}})
        self.assertEqual(files['NOTES.md'], 'Cross-check notes.\n')
        self.assertEqual(files['replies.json']['operations'], {'identify': {'steps': [['DEMO-42']]},
                                                               'measure': {'steps': [['T:21.5']]}})

    def test_06_B9_a_cross_check_without_a_usable_result_hands_off_the_assembled_files_with_a_note(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': FRAGMENTS,
                                                     'cross_check': 'break'})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        files = handed_off(result)
        self.assertEqual(files['model.json'], ASSEMBLED)
        self.assertEqual(sorted(files['replies.json']['operations']), ['identify', 'measure'])
        note, = [note for note in interpretation(result)['notes'] if 'cross-check' in note]
        self.assertIn('assembled', note)
        self.assertIn(note, files['NOTES.md'])


USAGE = {'input_tokens': 100, 'cached_input_tokens': 0, 'output_tokens': 10, 'reasoning_output_tokens': 0}
TASKS = [('inventory', None), ('handler', 'identify'), ('handler', 'measure'), ('cross-check', None)]


class RecordTests(TaskCase):
    def test_06_B10_each_task_is_recorded_under_the_attempts_one_assignment_with_a_report_row_of_its_own(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': FRAGMENTS, 'usage': True})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        assigned, = [e['data'] for e in events(controller, run, 'stage.assigned') if e['data']['stage'] == 'interpret']
        recorded = [(e['kind'], e['data']) for e in events(controller, run, 'task.started', 'task.finished')]
        self.assertEqual([(kind, data['kind'], data.get('command')) for kind, data in recorded],
                         [(kind, *task) for task in TASKS for kind in ('task.started', 'task.finished')])
        self.assertEqual({data['assignment_id'] for _, data in recorded}, {assigned['id']})
        self.assertEqual([(data['status'], data['usage']) for kind, data in recorded if kind == 'task.finished'],
                         [('completed', USAGE)] * 4)
        workspaces = [data['workspace'] for kind, data in recorded if kind == 'task.started']
        self.assertEqual(workspaces, [record['workspace'] for record in seen(folder)][1:])
        for workspace in workspaces:
            self.assertTrue((Path(workspace) / '_agent_events.jsonl').is_file(), workspace)
        # A reports row per task, under an id of its own, naming the assignment and the task: the stage's token total
        # sums every task.
        with controller.store.db() as db:
            rows = [(row['id'], json.loads(row['payload'])) for row in db.execute(
                "SELECT id, payload FROM reports WHERE run_id=? AND stage='interpret' ORDER BY created",
                (run['run_id'],))]
        self.assertEqual([(payload['task']['kind'], payload['task'].get('command')) for _, payload in rows], TASKS)
        self.assertEqual({payload['assignment_id'] for _, payload in rows}, {assigned['id']})
        self.assertEqual(len({row_id for row_id, _ in rows} | {assigned['id']}), 5)
        self.assertEqual(sum(payload['usage']['input_tokens'] for _, payload in rows), 400)

    def test_06_B10_a_task_whose_worker_exits_with_an_error_stops_the_run_as_a_stage_workers_does(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': FRAGMENTS,
                                                     'exit_error': 'handler:measure'})
        result = stopped(controller, run)
        self.assertEqual((result['status'], result['outcome_category']), ('failed', 'host'), result)
        self.assertEqual([(record['task'], record['command']) for record in seen(folder)][1:], TASKS[:3])
        self.assertFalse([h for h in result['accepted_handoffs'] if h['stage'] == 'interpret'])
        finished = [e['data'] for e in events(controller, run, 'task.finished')]
        self.assertEqual((finished[-1]['command'], finished[-1]['status']), ('measure', 'failed'))

    def test_06_B10_the_runs_budget_bounds_each_task_and_one_that_runs_out_stops_the_run(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': FRAGMENTS,
                                                     'hang': 'handler:measure'}, budget_seconds=8)
        result = stopped(controller, run, seconds=60)
        self.assertEqual((result['status'], result['outcome_category']), ('blocked', 'operator'), result)
        self.assertIn('budget', result['reason'])
        self.assertTrue(gone(int((folder / 'waiting-handler-measure').read_text(encoding='utf-8'))))
        self.assertEqual([(record['task'], record['command']) for record in seen(folder)][1:], TASKS[:3])


MEASURE_FIXED = {**MEASURE, 'outputs': {'temperature': {'from': 'reply', 'kind': 'ascii_number', 'prefix': 'T='}}}
IDENTIFY_FIXED = {**IDENTIFY, 'steps': [{**IDENTIFY['steps'][0], 'expect': {'equals_hex': '44454d4f2d34330a'}}]}
MEASURE_DIFF = [{'source': 'probe_diff', 'dispatch_id': '1', 'defects': [
    {'where': 'operations.measure.steps.0', 'what': 'the device answered T=21.5'}]}]
# A run of measure that failed in the identity operation's steps: the transcript's last step is identify's.
IDENTITY_DIFF = [{'source': 'probe_run', 'dispatch_id': '2', 'code': 'expectation', 'what': 'the reply differs',
                  'failed': [{'ok': False, 'operation': 'measure', 'transcript': [
                      {'operation': 'identify', 'step': 0, 'rx_hex': '44454d4f2d34330a'}]}]}]
UNNAMED_DIFF = [{'source': 'model_contract', 'defects': [{'where': 'channel', 'what': 'the device is not on TCP'}]},
                {'source': 'probe_diff', 'dispatch_id': '3',
                 'defects': [{'where': 'operations.reboot', 'what': 'unknown'}]}]


class RepairTests(TaskCase):
    def repaired(self, diff, script):
        """A task-mode run whose probe sends the first attempt back with `diff`."""
        controller, run, ghidra, folder = self.tasks_run(script, diffs=lambda revision: diff if revision == 0 else None)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        tasks = [(record['task'], record['command']) for record in seen(folder)]
        return result, tasks[tasks.index(('probe', None)) + 1:], folder, ghidra

    def test_06_B11_a_repair_reruns_only_the_handler_task_of_each_operation_a_difference_names(self):
        result, repair, folder, ghidra = self.repaired(MEASURE_DIFF, {
            'inventory': INVENTORY, 'fragments': FRAGMENTS,
            'repair_fragments': {'measure': fragment('measure', MEASURE_FIXED, ['T=21.5'])}})
        self.assertEqual(repair, [('handler', 'measure'), ('cross-check', None)])
        handler = seen(folder, 'handler')[-1]
        first = handed_off(result, 0)
        self.assertEqual(handler['PREVIOUS_FRAGMENT.json'], FRAGMENTS['measure'])
        self.assertEqual(handler['PREVIOUS_OPERATION.json'], {'operation': 'measure', 'model': MEASURE})
        self.assertEqual(handler['DIFFERENCES.json'], MEASURE_DIFF)
        self.assertEqual(handler['IDENTITY.json'], {'operation': 'identify', 'model': IDENTIFY,
                                                    'replies': FRAGMENTS['identify']['replies']})
        self.assertEqual(handler['MODEL_FRAME.json'], {'schema': 'interface-model/9', 'device': {'name': 'DEMO-42'},
                                                       'channel': {'type': 'tcp'}, 'framing': INVENTORY['framing']})
        # The cross-check runs again with the previous final model and every difference.
        check = seen(folder, 'cross-check')[-1]
        self.assertEqual(check['DIFFERENCES.json'], MEASURE_DIFF)
        self.assertIn('previous-model/model.json', check['files'])
        self.assertEqual(check['model.json']['operations'], {'identify': IDENTIFY, 'measure': MEASURE_FIXED})
        # Every other operation comes from the previous final model; the re-run operation replaces its own.
        files = handed_off(result, 1)
        self.assertEqual(files['model.json']['operations'], {'identify': first['model.json']['operations']['identify'],
                                                             'measure': MEASURE_FIXED})
        self.assertEqual(files['replies.json']['operations']['measure'], {'steps': [['T=21.5']]})
        self.assertEqual([entry['item'] for entry in files['model.json']['provenance']],
                         ['operations.identify', 'operations.measure'])
        self.assertEqual(len(launches(ghidra)), 1)
        self.assertEqual(interpretation(result, 1)['mode'], 'tasks')

    def test_06_B11_a_failure_inside_the_identity_operations_steps_names_the_identity_operation(self):
        result, repair, folder, _ = self.repaired(IDENTITY_DIFF, {
            'inventory': INVENTORY, 'fragments': FRAGMENTS,
            'repair_fragments': {'identify': fragment('identify', IDENTIFY_FIXED, ['DEMO-43'])}})
        self.assertEqual(repair, [('handler', 'identify'), ('cross-check', None)])
        self.assertEqual(handed_off(result, 1)['model.json']['operations'], {'identify': IDENTIFY_FIXED,
                                                                             'measure': MEASURE})

    def test_06_B11_differences_that_name_no_operation_a_handler_wrote_go_to_the_cross_check(self):
        result, repair, folder, _ = self.repaired(UNNAMED_DIFF, {'inventory': INVENTORY, 'fragments': FRAGMENTS})
        self.assertEqual(repair, [('cross-check', None)])
        check = seen(folder, 'cross-check')[-1]
        self.assertEqual(check['DIFFERENCES.json'], UNNAMED_DIFF)
        self.assertEqual(check['model.json'], handed_off(result, 0)['model.json'])

    def test_06_B11_the_inventory_and_fragments_are_kept_in_the_run_folder_with_their_hashes_in_the_notes_alone(self):
        controller, run, _, folder = self.tasks_run(diffs=lambda revision: MEASURE_DIFF if revision == 0 else None)
        result = stopped(controller, run)
        account = interpretation(result, 0)
        run_dir = self.run_dir(controller, run)
        kept = [account['record'], account['inventory'], *account['fragments'].values()]
        for entry in kept:
            path = run_dir / entry['path']
            self.assertTrue(path.is_file() and path.is_relative_to(run_dir / 'interpret-tasks'), entry)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), entry['sha256'])
        self.assertEqual(json.loads((run_dir / account['inventory']['path']).read_text(encoding='utf-8')), INVENTORY)
        self.assertEqual(sorted(account['fragments']), ['identify', 'measure'])
        # Not among the handoff's artifacts, so probe and ground never receive them.
        handoff = [h for h in result['accepted_handoffs'] if h['stage'] == 'interpret' and h['revision'] == 0][-1]
        artifacts = [Path(a['path']) for a in handoff['artifacts']]
        self.assertFalse([a for a in artifacts if a.is_relative_to(run_dir / 'interpret-tasks')])
        self.assertFalse([name for a in artifacts for name in (p.name for p in a.rglob('*'))
                          if name in ('inventory.json', 'fragment.json', 'record.json')])
        probe, = [e['data'] for e in events(controller, run, 'stage.assigned') if e['data']['stage'] == 'probe']
        self.assertFalse([path for path in probe['inputs'] if 'interpret-tasks' in path])

    def test_06_B11_a_repair_after_an_attempt_that_fell_back_repairs_the_single_workers_way(self):
        result, repair, folder, _ = self.repaired(MEASURE_DIFF, {'inventory': 'unreadable', 'single': SINGLE_MODEL})
        self.assertEqual(repair, [('single', None)])
        self.assertEqual(interpretation(result, 1)['mode'], 'single')

    def test_06_B11_a_resume_repeats_an_interrupted_repair_with_the_one_kit_analysis(self):
        script = {'inventory': INVENTORY, 'fragments': FRAGMENTS,
                  'repair_fragments': {'measure': fragment('measure', MEASURE_FIXED, ['T=21.5'])}}
        controller, run, ghidra, folder = self.tasks_run({**script, 'exit_error': 'repair-handler:measure'},
                                                         diffs=lambda revision: MEASURE_DIFF if revision == 0 else None)
        self.assertEqual(stopped(controller, run)['status'], 'failed')
        scripted_worker(folder, **script)
        controller.call('resume', run)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        tasks = [(record['task'], record['command']) for record in seen(folder)]
        self.assertEqual(tasks[tasks.index(('probe', None)) + 1:],
                         [('handler', 'measure'), ('handler', 'measure'), ('cross-check', None)])
        self.assertEqual(handed_off(result, 1)['model.json']['operations']['measure'], MEASURE_FIXED)
        self.assertEqual(len(launches(ghidra)), 1)


# The temperature reading with the meanings a handler wrote, and a status reading a precondition can observe.
DESCRIBED = {**MEASURE, 'description': 'Read the temperature of the probe.',
             'uncertainties': [{'code': 'range_unverified', 'message': 'The code bounds no reading.',
                                'evidence_refs': ['handle_measure at 08000340']}],
             'outputs': {'temperature': {**MEASURE['outputs']['temperature'], 'unit': 'Cel',
                                         'description': 'Temperature of the probe.',
                                         'value': {'type': 'number', 'minimum': -40, 'maximum': 125}}}}
READY = {'id': 'ready', 'description': 'The device measures only while its status is ok.',
         'observation': {'operation': 'status', 'parameters': {}, 'output': 'status'},
         'operator': 'eq', 'expected': 'S:ok'}
STATUS_COMMAND = {'name': 'status', 'handlers': ['08000500'], 'evidence': ['menu case 0x1 at 08000530']}
WITH_STATUS = {**INVENTORY, 'commands': INVENTORY['commands'] + [STATUS_COMMAND]}


def model_of(**operations):
    """The model the configurator assembles from the canned fragments of `operations`, by name."""
    return {'schema': 'interface-model/9', 'device': {'name': 'DEMO-42'}, 'channel': {'type': 'tcp'},
            'identity': {'operation': 'identify'}, 'operations': operations,
            'provenance': [{'item': 'operations.' + name, 'source': 'handler code of ' + name} for name in operations]}


def rows(name, reply, description='Always answers.'):
    """The rows a handler task writes for its operation: here one, which accepts."""
    return [{'id': name + '.ok', 'when': {}, 'answer': 'accepts', 'effect': [], 'replies': {'steps': [reply]},
             'evidence_refs': ['handler code of ' + name], 'description': description}]


TABLED = {name: {**entry, 'rows': rows(name, entry['replies']['steps'][0])} for name, entry in FRAGMENTS.items()}


class BehaviourTableTests(TaskCase):
    """Task mode writes the behaviour table: each handler its operation's rows, the configurator joins them
    (pilot-20261127 ticket 02, part B, in `.scratch/resolved.md`)."""

    def test_pilot02_B4_the_rows_of_each_fragment_are_assembled_into_the_behaviour_table(self):
        controller, run, _, folder = self.tasks_run({'inventory': INVENTORY, 'fragments': TABLED})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(handed_off(result)['behaviour.json'], {'schema': 'interface-behaviour/1', 'operations': {
            'identify': {'rows': TABLED['identify']['rows']}, 'measure': {'rows': TABLED['measure']['rows']}}})
        # The cross-check starts from the assembled table and may change it.
        check, = seen(folder, 'cross-check')
        self.assertIn('behaviour.json', check['files'])
        self.assertIn('behaviour.json', check['TASK.json']['writes'])

    def test_pilot02_B5_a_fragment_without_rows_leaves_its_operation_out_of_the_table(self):
        unlisted = {**FRAGMENTS['measure'], 'rows': 'none'}
        for name, fragments, listed in (('one without', {**TABLED, 'measure': FRAGMENTS['measure']}, ['identify']),
                                        ('rows that are no list', {**TABLED, 'measure': unlisted}, ['identify']),
                                        ('none with', FRAGMENTS, None)):
            with self.subTest(fragments=name):
                root = self.root / name.replace(' ', '-')
                controller, run, _, _ = self.tasks_run({'inventory': INVENTORY, 'fragments': fragments}, root=root,
                                                       home=root / 'home')
                files = handed_off(stopped(controller, run))
                self.assertEqual(sorted(files['behaviour.json']['operations']) if 'behaviour.json' in files else None,
                                 listed)

    def test_pilot02_B6_a_repair_puts_the_rerun_operations_rows_in_place_of_its_own(self):
        fixed = rows('measure', ['T=21.5'], 'Answers in the repaired form.')
        result, _, folder, _ = RepairTests.repaired(self, MEASURE_DIFF, {
            'inventory': INVENTORY, 'fragments': TABLED,
            'repair_fragments': {'measure': {**fragment('measure', MEASURE_FIXED, ['T=21.5']), 'rows': fixed}}})
        self.assertEqual(handed_off(result, 1)['behaviour.json']['operations'],
                         {'identify': {'rows': TABLED['identify']['rows']}, 'measure': {'rows': fixed}})
        self.assertIn('behaviour.json', seen(folder, 'cross-check')[-1]['files'])


    def test_pilot02_B15_a_repair_takes_an_earlier_table_nested_too_deep_to_read_or_copy_as_absent(self):
        # `nest_table` cannot be parsed; `nest_rows` parses, but is nested deeper than any table and than a copy
        # can follow.
        for action in ('nest_table', 'nest_rows'):
            with self.subTest(cross_check=action):
                self.root = Path(tempfile.mkdtemp(dir=self.root, prefix=action + '-'))
                result, _, _, _ = RepairTests.repaired(self, MEASURE_DIFF, {
                    'inventory': INVENTORY, 'fragments': TABLED, 'cross_check': action,
                    'repair_fragments': {'measure': fragment('measure', MEASURE_FIXED, ['T=21.5'])}})
                self.assertEqual(handed_off(result, 1)['model.json']['operations']['measure'], MEASURE_FIXED)
                self.assertTrue(any('behaviour.json' in note and 'absent' in note
                                    for note in interpretation(result, 1)['notes']), interpretation(result, 1))


class OneFormatTaskTests(TaskCase):
    """Task mode writes meanings into the model (docs/adr/0010-a-package-is-data-in-one-format.md, decision 3)."""

    def test_02_B10_a_fragment_holds_its_meanings_in_the_model_and_a_contract_it_still_writes_is_ignored(self):
        still = {**fragment('measure', DESCRIBED, ['T:21.5']), 'contract': {'description': 'A worker still wrote one.'}}
        controller, run, _, folder = self.tasks_run({'inventory': WITH_STATUS, 'single': SINGLE_MODEL, 'fragments': {
            'identify': fragment('identify', IDENTIFY, ['DEMO-42']), 'measure': still,
            'status': fragment('status', STATUS, ['S:ok'])}})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        # A fragment without a contract is usable, so the attempt ran as tasks.
        self.assertEqual(interpretation(result)['mode'], 'tasks', interpretation(result))
        files = handed_off(result)
        self.assertEqual(files['model.json'], model_of(identify=IDENTIFY, measure=DESCRIBED, status=STATUS))
        self.assertEqual(files['replies.json']['operations'], {
            'identify': {'steps': [['DEMO-42']]}, 'measure': {'steps': [['T:21.5']]}, 'status': {'steps': [['S:ok']]}})
        # The assembly writes the model and its replies, and nothing of a contract.
        self.assertNotIn('contract.json', files)
        self.assertNotIn('worker still wrote', json.dumps(files))

    def test_02_B10_a_handlers_precondition_is_left_out_and_the_cross_check_writes_them(self):
        guarded = model_of(identify=IDENTIFY, measure={**DESCRIBED, 'preconditions': [READY]}, status=STATUS)
        controller, run, _, folder = self.tasks_run({'inventory': WITH_STATUS, 'single': SINGLE_MODEL, 'fragments': {
            'identify': fragment('identify', IDENTIFY, ['DEMO-42']),
            'measure': fragment('measure', {**DESCRIBED, 'preconditions': [READY]}, ['T:21.5']),
            'status': fragment('status', STATUS, ['S:ok'])}, 'cross_check': guarded})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(interpretation(result)['mode'], 'tasks', interpretation(result))
        # The assembly took the handler's operation without the precondition it wrote ...
        check, = seen(folder, 'cross-check')
        self.assertEqual(check['model.json'], model_of(identify=IDENTIFY, measure=DESCRIBED, status=STATUS))
        # ... and the cross-check, which sees the whole model, wrote it.
        self.assertEqual(handed_off(result)['model.json'], guarded)

    def test_02_B10_the_inventory_names_no_format_and_the_configurator_writes_the_one_tag(self):
        for index, (case, inventory) in enumerate((('no schema', INVENTORY),
                                                   ('a schema a worker still writes',
                                                    {**INVENTORY, 'schema': 'interface-model/4'}))):
            with self.subTest(inventory=case):
                root = self.root / str(index)
                controller, run, _, folder = self.tasks_run({'inventory': inventory, 'single': SINGLE_MODEL,
                                                             'fragments': FRAGMENTS}, root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(interpretation(result)['mode'], 'tasks', interpretation(result))
                frame = {'schema': 'interface-model/9', 'device': {'name': 'DEMO-42'}, 'channel': {'type': 'tcp'},
                         'framing': INVENTORY['framing']}
                self.assertEqual([record['MODEL_FRAME.json'] for record in seen(folder, 'handler')], [frame, frame])
                self.assertEqual(handed_off(result)['model.json']['schema'], 'interface-model/9')

    def test_02_B10_no_task_gets_a_contract_guide_a_contract_tool_or_a_contract_file(self):
        from worker_texts import earlier_names, model_document, texts_of
        controller, run, _, folder = self.tasks_run()
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        records = seen(folder, 'inventory') + seen(folder, 'handler') + seen(folder, 'cross-check')
        self.assertEqual(len(records), 4)
        for record in records:
            with self.subTest(task=record['task'], command=record['command']):
                self.assertFalse({'CONTRACT.md', 'contract.py', 'contract.json'} & set(record['files']))
                texts = texts_of(record['workspace'])
                self.assertEqual(earlier_names({**texts, 'the prompt': record['prompt']}), [])
                if record['task'] != 'inventory':
                    self.assertEqual(texts['INTERFACE_MODEL.md'].encode('utf-8'), model_document().read_bytes())
        check = records[-1]
        self.assertEqual(check['TASK.json']['writes'], ['model.json', 'replies.json', 'behaviour.json', 'NOTES.md'])
        self.assertTrue({'model.json', 'replies.json'} <= set(check['files']))
        # The handler's guide: meanings are fields of the model, and a needed precondition goes into the notes.
        guide = ' '.join(texts_of(records[1]['workspace'])['HANDLER.md'].split())
        self.assertIn('Write no precondition', guide)
        self.assertIn('name it in `NOTES.md`', guide)
        self.assertNotIn('contract', guide)

    def test_07_N2_each_task_is_told_that_the_firmwares_names_are_evidence(self):
        from worker_texts import NAMES, one_line
        controller, run, _, folder = self.tasks_run()
        stopped(controller, run)
        told = lambda record, brief: NAMES in one_line((Path(record['workspace']) / brief).read_text(encoding='utf-8'))
        self.assertEqual([(task, record['command'], told(record, brief)) for task, brief in (
            ('inventory', 'INVENTORY.md'), ('handler', 'HANDLER.md'), ('cross-check', 'CROSS_CHECK.md'))
            for record in seen(folder, task)], [('inventory', None, True), ('handler', 'identify', True),
                                                ('handler', 'measure', True), ('cross-check', None, True)])

    def test_02_B10_a_repair_takes_the_rerun_operation_with_its_meanings_and_keeps_the_previous_preconditions(self):
        guarded = model_of(identify=IDENTIFY, measure={**DESCRIBED, 'preconditions': [READY]}, status=STATUS)
        fixed = {**DESCRIBED, 'description': 'Read the temperature the probe reports after T=.',
                 'outputs': {'temperature': {**DESCRIBED['outputs']['temperature'], 'prefix': 'T='}}}
        other = {**READY, 'id': 'a_handler_wrote_this', 'expected': 'S:busy'}
        controller, run, _, folder = self.tasks_run({
            'inventory': WITH_STATUS, 'single': SINGLE_MODEL, 'cross_check': guarded,
            'fragments': {'identify': fragment('identify', IDENTIFY, ['DEMO-42']),
                          'measure': fragment('measure', DESCRIBED, ['T:21.5']),
                          'status': fragment('status', STATUS, ['S:ok'])},
            'repair_fragments': {'measure': fragment('measure', {**fixed, 'preconditions': [other]}, ['T=21.5'])}},
            diffs=lambda revision: MEASURE_DIFF if revision == 0 else None)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(handed_off(result, 0)['model.json'], guarded)
        self.assertEqual(interpretation(result, 1)['mode'], 'tasks', interpretation(result, 1))
        # The re-run operation replaces its own with its meanings, under the preconditions the previous final model
        # has for it; what the handler wrote of a precondition is left out.
        check = seen(folder, 'cross-check')[-1]
        repaired = {**fixed, 'preconditions': [READY]}
        self.assertEqual(check['model.json']['operations'], {'identify': IDENTIFY, 'measure': repaired,
                                                             'status': STATUS})
        self.assertEqual(check['replies.json']['operations']['measure'], {'steps': [['T=21.5']]})
        self.assertFalse({'contract.json', 'previous-model/contract.json'} & set(check['files']))
        self.assertEqual(handed_off(result, 1)['model.json']['operations']['measure'], repaired)


class WorkerFaultToleranceTests(TaskCase):
    """Feature 2: bad worker output in interpret tasks never stops a run as a host fault."""

    def test_02_B2_malformed_fragment_replies_steps_is_dropped_or_falls_back_without_crashing(self):
        # Non-identity handler with non-list replies.steps -> omitted with a note, run completes.
        bad_measure = {**FRAGMENTS['measure'], 'replies': {'steps': 1}}
        controller, run, _, _ = self.tasks_run({'inventory': INVENTORY, 'single': SINGLE_MODEL,
                                                'fragments': {**FRAGMENTS, 'measure': bad_measure}})
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(sorted(handed_off(result)['model.json']['operations']), ['identify'])
        self.assertTrue(any('measure' in note and 'no usable fragment' in note
                            for note in interpretation(result)['notes']), interpretation(result))
        # Identity handler with non-list replies.steps -> falls back to single worker, run completes.
        root = self.root / 'id-bad'
        bad_id = {**FRAGMENTS['identify'], 'replies': {'steps': 1}}
        controller, run, _, _ = self.tasks_run({'inventory': INVENTORY, 'single': SINGLE_MODEL,
                                                'fragments': {**FRAGMENTS, 'identify': bad_id}},
                                               root=root, home=root / 'home')
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(interpretation(result)['mode'], 'single')

    def test_02_B3_malformed_cross_check_replies_falls_back_to_assembled_and_repair_tolerates_unreadable_replies(self):
        for index, action in enumerate(('break_replies', 'bad_replies_steps')):
            with self.subTest(action=action):
                root = self.root / f'cc-{index}'
                controller, run, _, _ = self.tasks_run(
                    {'inventory': INVENTORY, 'fragments': FRAGMENTS, 'cross_check': action},
                    root=root, home=root / 'home')
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                files = handed_off(result)
                self.assertEqual(files['model.json'], ASSEMBLED)
                self.assertEqual(sorted(files['replies.json']['operations']), ['identify', 'measure'])
                self.assertTrue(any('cross-check' in note and 'assembled' in note
                                    for note in interpretation(result)['notes']), interpretation(result))
        # Direct repair check: an unreadable replies.json from an earlier handoff is treated as absent, not a crash.
        from generative_driver import interpret_tasks
        real_replies_problem = interpret_tasks._replies_problem
        seen_calls = []
        def allow_first_cross_check(path):
            seen_calls.append(path)
            if len(seen_calls) == 1:
                return None
            return real_replies_problem(path)
        root2 = self.root / 'corrupt-repair'
        with patch.object(interpret_tasks, '_replies_problem', side_effect=allow_first_cross_check):
            controller2, run2, _, _ = self.tasks_run(
                {'inventory': INVENTORY, 'fragments': FRAGMENTS, 'cross_check': 'break_replies',
                 'repair_fragments': {'measure': fragment('measure', MEASURE_FIXED, ['T=21.5'])}},
                root=root2, home=root2 / 'home',
                diffs=lambda rev: MEASURE_DIFF if rev == 0 else None)
            result2 = stopped(controller2, run2)
        self.assertEqual(result2['status'], 'completed', result2)
        self.assertEqual(handed_off(result2, 1)['model.json']['operations']['measure'], MEASURE_FIXED)
        self.assertTrue(any('replies.json' in note and 'absent' in note
                            for note in interpretation(result2, 1)['notes']), interpretation(result2, 1))

    def test_02_B4_missing_decompiled_handler_code_is_listed_separately_and_later_addresses_still_fill(self):
        from generative_driver.analysis_index import Export
        from interpret_task_fixtures import export_files
        export_dir = self.root / 'export'
        export_dir.mkdir()
        for name, text in export_files().items():
            path = export_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        export = Export(export_dir)
        excerpt = export.excerpt(['0800dead', '08000300', '08000340'], 'Handler code')
        self.assertIn('No decompiled code: 0800dead.', excerpt)
        self.assertNotIn('Left out: 0800dead', excerpt)
        self.assertIn('Included whole: 08000300, 08000340.', excerpt)
        self.assertIn('void handle_identify(', excerpt)
        self.assertIn('void handle_measure(', excerpt)

    def test_02_B5_identity_json_carries_replies_on_first_and_repair_and_handler_self_check_qualifies(self):
        import subprocess
        import sys
        # Use contains_text and an output on identify so qualify.py passes both LF and CRLF framings cleanly.
        id_out = {'id': {'from': 'id', 'kind': 'utf8', 'strip': True}}
        identify_qualifiable = {**IDENTIFY, 'outputs': id_out,
                                'steps': [{**IDENTIFY['steps'][0], 'expect': {'contains_text': 'DEMO-42'}}]}
        identify_repaired = {**IDENTIFY, 'outputs': id_out,
                             'steps': [{**IDENTIFY['steps'][0], 'expect': {'contains_text': 'DEMO-43'}}]}
        both_diffs = MEASURE_DIFF + IDENTITY_DIFF
        controller, run, _, folder = self.tasks_run(
            {'inventory': INVENTORY,
             'fragments': {**FRAGMENTS, 'identify': fragment('identify', identify_qualifiable, ['DEMO-42'])},
             'repair_fragments': {
                 'identify': fragment('identify', identify_repaired, ['DEMO-43']),
                 'measure': fragment('measure', MEASURE_FIXED, ['T=21.5'])}},
            diffs=lambda rev: both_diffs if rev == 0 else None)
        result = stopped(controller, run)
        self.assertEqual(result['status'], 'completed', result)
        handlers = seen(folder, 'handler')
        first_measure = handlers[1]
        repaired_measure = handlers[3]
        self.assertEqual(first_measure['IDENTITY.json'], {
            'operation': 'identify', 'model': identify_qualifiable, 'replies': {'steps': [['DEMO-42']]}})
        self.assertEqual(repaired_measure['IDENTITY.json'], {
            'operation': 'identify', 'model': identify_repaired, 'replies': {'steps': [['DEMO-43']]}})
        # Follow HANDLER.md's self-check instructions literally in first_measure's workspace using IDENTITY.json.
        ws = Path(first_measure['workspace'])
        guide = (ws / 'HANDLER.md').read_text(encoding='utf-8')
        self.assertIn('IDENTITY.json', guide)
        self.assertIn('replies', guide.split('Check it before you finish.')[1])
        check_dir = ws / 'self_check'
        check_dir.mkdir()
        frame = first_measure['MODEL_FRAME.json']
        ident = first_measure['IDENTITY.json']
        check_model = {
            'schema': frame['schema'], 'device': frame['device'], 'channel': frame['channel'],
            'identity': {'operation': ident['operation']},
            'operations': {ident['operation']: ident['model'], 'measure': MEASURE},
            'provenance': [{'item': 'operations.identify', 'source': 'identity'},
                           {'item': 'operations.measure', 'source': 'handler'}],
        }
        check_replies = {
            'schema': 'interface-replies/1',
            'operations': {ident['operation']: ident['replies'], 'measure': FRAGMENTS['measure']['replies']},
        }
        (check_dir / 'model.json').write_text(json.dumps(check_model), encoding='utf-8')
        (check_dir / 'replies.json').write_text(json.dumps(check_replies), encoding='utf-8')
        ran = subprocess.run([sys.executable, str(ws / 'qualify.py'), str(check_dir), str(check_dir / 'replies.json')],
                             cwd=ws, capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn('all supplied operations qualify: True', ran.stdout)

    def test_02_B6_repair_reruns_only_the_command_that_supplied_the_assembled_operation(self):
        # Case 1: 'measure' wins assembly, 'status' also outputs operation 'measure' (dropped as already taken).
        # Repair for MEASURE_DIFF must rerun only 'measure', not 'status'.
        for index, (label, first_frags, expected_rerun, repair_frags, expected_output) in enumerate((
                ('first command won', {**FRAGMENTS, 'status': fragment('measure', STATUS, ['S:ok'])},
                 'measure',
                 {'measure': fragment('measure', MEASURE_FIXED, ['T=21.5']),
                  'status': fragment('measure', STATUS, ['S:wrong'])},
                 MEASURE_FIXED),
                ('second command won after first failed validation',
                 {**FRAGMENTS, 'measure': fragment('measure', {**MEASURE, 'steps': []}, []),
                  'status': fragment('measure', MEASURE, ['T:21.5'])},
                 'status',
                 {'measure': fragment('measure', STATUS, ['S:wrong']),
                  'status': fragment('measure', MEASURE_FIXED, ['T=21.5'])},
                 MEASURE_FIXED))):
            with self.subTest(case=label):
                root = self.root / f'dup-{index}'
                controller, run, _, folder = self.tasks_run(
                    {'inventory': WITH_STATUS, 'single': SINGLE_MODEL,
                     'fragments': first_frags, 'repair_fragments': repair_frags},
                    root=root, home=root / 'home',
                    diffs=lambda rev: MEASURE_DIFF if rev == 0 else None)
                result = stopped(controller, run)
                self.assertEqual(result['status'], 'completed', result)
                tasks = [(record['task'], record['command']) for record in seen(folder)]
                after_probe = tasks[tasks.index(('probe', None)) + 1:]
                self.assertEqual(after_probe, [('handler', expected_rerun), ('cross-check', None)])
                self.assertEqual(handed_off(result, 1)['model.json']['operations']['measure'], expected_output)


if __name__ == '__main__':
    unittest.main()
