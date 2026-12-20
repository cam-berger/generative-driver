"""Dashboard contracts through the same read-only run interfaces as the CLI."""
import importlib
import json
import os
from multiprocessing.connection import Client, Listener
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import uuid
from pathlib import Path


class DashboardTests(unittest.TestCase):
    def dashboard(self):
        try:
            return importlib.import_module('generative_driver.dashboard')
        except ImportError as exc:
            self.fail('Run dashboard is unavailable: ' + str(exc))

    def scripted_worker(self, root, *, alter_input=False):
        home, ready, release = root / 'owner', root / 'ready', root / 'release'
        script = root / 'scripted_worker.py'
        # Asked for its version the script is no worker: it touches no marker and alters nothing.
        script.write_text(f'''import json, pathlib, sys, time
if sys.argv[-1] == '--version': raise SystemExit('a stand-in with no version')
prompt = sys.stdin.read()
marker = pathlib.Path({str(root / 'altered')!r})
if {alter_input!r} and not marker.exists():
    marker.touch()
    pathlib.Path(json.loads(prompt.split('\\n', 1)[1])['inputs'][0]).write_bytes(b'altered assigned input')
print(json.dumps({{'type':'item.completed','item':{{'type':'agent_message','text':'Scripted worker is active'}}}}), flush=True)
pathlib.Path({str(ready)!r}).touch()
until = time.monotonic() + 30
while not pathlib.Path({str(release)!r}).exists() and time.monotonic() < until: time.sleep(.02)
report = {{'status':'completed','summary':'scripted dashboard contract','artifacts':[],'checks':[],'unresolved':[]}}
print(json.dumps({{'type':'item.completed','item':{{'type':'agent_message','text':json.dumps(report)}}}}), flush=True)
''', encoding='utf-8')
        return home, ready, release, script

    def test_loopback_dashboard_starts_without_a_reverse_name_lookup(self):
        # A local observer must start even if the system name service is stalled.
        with tempfile.TemporaryDirectory() as directory, patch(
                'socket.getfqdn', side_effect=RuntimeError('Name service is unavailable')):
            server = self.dashboard().create_server('run-offline', home=Path(directory))
            try:
                self.assertGreater(server.server_port, 0)
                self.assertTrue(server.url.startswith('http://127.0.0.1:'))
            finally:
                server.server_close()

    def test_repair_progress_does_not_count_superseded_gates_as_accepted(self):
        # Counting the previous revision's handoffs would falsely complete probe.
        result = {'run_id': 'run-example', 'status': 'running', 'stage': 'interpret',
                  'created': 10, 'updated': 20, 'uncertain_effect': False,
                  'progress': {'revision': 1, 'repairs': 1},
                  'accepted_handoffs': [
                      {'stage': 'acquire', 'revision': 0},
                      {'stage': 'interpret', 'revision': 0},
                      {'stage': 'probe', 'revision': 0}],
                  'worker_reports': [], 'agent': {'model': 'example-model'},
                  'case_options': {'evaluator_password': 'PRIVATE-DO-NOT-SHOW'}}
        snapshot = self.dashboard().project_run(result, now=30)
        self.assertEqual([(s['name'], s['status']) for s in snapshot['stages']], [
            ('acquire', 'accepted'), ('interpret', 'running'), ('probe', 'pending'),
            ('ground', 'pending'), ('emit', 'pending'), ('reuse', 'pending')])
        self.assertEqual(snapshot['accepted_count'], 1)
        self.assertEqual(snapshot['repairs'], 1)
        self.assertEqual(snapshot['elapsed_seconds'], 20)
        self.assertNotIn('PRIVATE-DO-NOT-SHOW', str(snapshot))

    def test_http_monitor_preserves_a_blocked_run_and_refuses_control_requests(self):
        from generative_driver.client import call
        dashboard = self.dashboard()
        self.assertTrue(hasattr(dashboard, 'create_server'), 'Local dashboard server is missing')
        with tempfile.TemporaryDirectory(prefix='dashboard owner ') as directory:
            home = Path(directory)
            try:
                run = call('start', {'goal': 'Dashboard contract; no model or hardware',
                    'executor_config': {'command': ['missing-dashboard-contract-runtime']}}, home=home)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    original = call('result', run, home=home)
                    if original['status'] == 'blocked' and not original['stopping']:
                        break
                    time.sleep(.01)
                self.assertEqual(original['status'], 'blocked')
                events_before = call('events', run, home=home)
                server = dashboard.create_server(run['run_id'], home=home)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with urllib.request.urlopen(server.url + 'api/run', timeout=5) as response:
                        snapshot = json.load(response)
                        self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    self.assertEqual(snapshot['run_id'], run['run_id'])
                    self.assertEqual(snapshot['status'], 'blocked')
                    self.assertEqual(snapshot['stages'][0]['status'], 'blocked')
                    self.assertIn('Cannot start', snapshot['reason'])
                    self.assertTrue(any('blocked' in entry['message'] for entry in snapshot['logs']))
                    with self.assertRaises(urllib.error.HTTPError) as absent:
                        urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/api/run', timeout=5)
                    self.assertEqual(absent.exception.code, 404)
                    request = urllib.request.Request(server.url + 'api/run', data=b'{"method":"resume"}',
                                                     headers={'Content-Type': 'application/json'})
                    with self.assertRaises(urllib.error.HTTPError) as refused:
                        urllib.request.urlopen(request, timeout=5)
                    self.assertEqual(refused.exception.code, 405)
                    request = urllib.request.Request(server.url + 'api/run', headers={'Host': 'other.example'})
                    with self.assertRaises(urllib.error.HTTPError) as foreign:
                        urllib.request.urlopen(request, timeout=5)
                    self.assertEqual(foreign.exception.code, 403)
                    self.assertEqual(call('events', run, home=home), events_before)
                    self.assertEqual(call('result', run, home=home), original)
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(5)
            finally:
                call('shutdown', home=home)

    def test_worker_activity_reads_only_a_bounded_tail_and_omits_command_payloads(self):
        dashboard = self.dashboard()
        self.assertTrue(hasattr(dashboard, 'read_activity'), 'Worker activity reader is missing')
        with tempfile.TemporaryDirectory(prefix='dashboard log ') as directory:
            root = Path(directory).resolve()
            rows = [json.dumps({'type': 'item.completed', 'item': {
                'type': 'agent_message', 'text': 'Analyzing the firmware'}}),
                json.dumps({'type': 'item.completed', 'item': {'type': 'command_execution',
                    'command': 'tool --password PRIVATE', 'aggregated_output': 'PRIVATE', 'exit_code': 0}}),
                json.dumps({'type': 'unrecognized', 'response': 'PRIVATE'})]
            (root / '_agent_events.jsonl').write_text('x' * 100000 + '\n' + '\n'.join(rows) + '\n{', encoding='utf-8')
            activity = dashboard.read_activity(root)
            self.assertEqual(activity['entries'], ['Analyzing the firmware', 'Shell command finished (exit 0)'])
            self.assertNotIn('PRIVATE', str(activity))
            self.assertLess(activity['age_seconds'], 5)
            self.assertEqual(dashboard.read_activity(root / 'missing')['entries'], [])

    def test_projection_shows_the_equivalence_verdict_and_the_latest_notes_of_each_stage(self):
        def notes(kind, questions, checks=(), summary='scripted', diff=None):
            return {'inline': {'schema': 'stage-notes/1', 'worker': {'status': 'completed', 'summary': summary},
                               'configurator': {'checks': list(checks), 'device_diff': diff},
                               'open_questions': questions, 'outcome': {'kind': kind, 'reason': 'scripted ' + kind}}}
        diff = [{'id': 'fresh_reuse_live_operations', 'reason': 'emit_test_live failed on the device (dispatch 9)'}]
        result = {'run_id': 'run-final', 'status': 'completed', 'stage': 'finalize', 'reason': 'Final verdict: not equivalent',
                  'created': 10, 'updated': 20, 'progress': {'revision': 1, 'repairs': 1, 'next_stage': None},
                  'accepted_handoffs': [
                      {'stage': 'acquire', 'revision': 0, 'notes': notes('advance', [])},
                      {'stage': 'probe', 'revision': 0, 'notes': notes('revise', ['superseded question'],
                                                                         diff=[{'source': 'probe_diff'}])},
                      {'stage': 'probe', 'revision': 1, 'notes': notes('advance', ['latest question'],
                          [{'name': 'observed_probe_execution', 'passed': False}, {'name': 'executable_model_contract', 'passed': True}],
                          summary='x' * 5000)},
                      {'stage': 'reuse', 'revision': 1}],
                  'worker_reports': [],
                  'equivalence': {'equivalent': False, 'basis': 'self-evidence', 'diff': diff,
                                  'checks': [{'id': 'fresh_reuse_live_operations', 'passed': False}]}}
        snapshot = self.dashboard().project_run(result, now=30)
        self.assertEqual(snapshot['equivalence'], {'equivalent': False, 'basis': 'self-evidence', 'label': 'not equivalent', 'diff': diff})
        stages = {s['name']: s for s in snapshot['stages']}
        self.assertEqual([s['status'] for s in snapshot['stages']], ['accepted', 'pending', 'accepted', 'pending', 'pending', 'accepted'])
        probe = stages['probe']['notes']
        self.assertEqual((probe['revision'], probe['outcome'], probe['open_questions'], probe['failed_checks']),
                         (1, 'advance', ['latest question'], ['observed_probe_execution']))
        self.assertLessEqual(len(probe['summary']), 300)
        self.assertEqual(stages['acquire']['notes']['outcome'], 'advance')
        self.assertIsNone(stages['reuse']['notes'])
        self.assertIsNone(stages['ground']['notes'])
        running = self.dashboard().project_run({**result, 'status': 'running', 'equivalence': None}, now=30)
        self.assertIsNone(running['equivalence'])

    def test_ledger01_H4_the_run_page_shows_the_rows_not_met_not_observed_and_unobservable(self):
        counts = {'listed': 5, 'implemented': 5, 'agreed': 1, 'differed': 0, 'not_tested': 4, 'condition_not_met': 1,
                  'condition_not_observed': 2, 'unobservable_listed': 3}
        notes = {'inline': {'schema': 'stage-notes/1', 'worker': {'status': 'completed', 'summary': 'scripted'},
                            'configurator': {'checks': [], 'behaviour': {'rows': [], 'counts': counts}},
                            'open_questions': [], 'outcome': {'kind': 'advance', 'reason': 'scripted'}}}
        result = {'run_id': 'run-ledger', 'status': 'running', 'stage': 'ground', 'reason': None, 'created': 10,
                  'updated': 20, 'progress': {'revision': 0, 'repairs': 0},
                  'accepted_handoffs': [{'stage': 'probe', 'revision': 0, 'notes': notes}], 'worker_reports': []}
        stages = {s['name']: s for s in self.dashboard().project_run(result, now=30)['stages']}
        self.assertEqual(stages['probe']['notes']['behaviour'], counts)
        page = (Path(self.dashboard().__file__).parent / 'resources' / 'dashboard' / 'app.js').read_text(encoding='utf-8')
        line = page[page.index('function ledgerLine'):]
        line = line[:line.index('\n}\n')]
        for key in ('condition_not_met', 'condition_not_observed', 'unobservable_listed'):
            self.assertIn('c.' + key, line)
        self.assertIn('ledgerLine(ledger)', page)
        node = subprocess.run(['node', '-e', line + '\n}\nprocess.stdout.write(ledgerLine(' + json.dumps(counts) + '))'],
                              capture_output=True, text=True, encoding='utf-8') if shutil.which('node') else None
        if node is not None:
            self.assertEqual(node.stdout, 'rows 5 listed · 1 agreed · 0 differed · 4 not tested (1 not met, '
                                          '2 not observed) · 3 unobservable', node.stderr)
            older = {key: counts[key] for key in ('listed', 'implemented', 'agreed', 'differed', 'not_tested')}
            node = subprocess.run(['node', '-e', line + '\n}\nprocess.stdout.write(ledgerLine(' + json.dumps(older) + '))'],
                                  capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(node.stdout, 'rows 5 listed · 1 agreed · 0 differed · 4 not tested (? not met, '
                                          '? not observed) · ? unobservable', node.stderr)

    def test_the_activity_line_of_a_final_verdict_names_an_unknown_grade_unknown(self):
        # Catches an evaluator's unknown grade printed as unscored in the activity feed, beside a panel that says unknown. The
        # event holds no status; an evaluator's unscored grade never finalizes a run, so an evaluator verdict with no
        # verdict is unknown, while a generic run's self-evidence with none is still unscored.
        dashboard = self.dashboard()
        line = lambda **data: dashboard._event_line({'id': 7, 'time': 1, 'kind': 'run.finalized', 'data': {'diff': [], **data}})
        self.assertEqual(line(equivalent=None, basis='evaluator')['message'], 'Final verdict: unknown (evaluator)')
        self.assertEqual(line(equivalent=None, basis='self-evidence')['message'], 'Final verdict: unscored (self-evidence)')
        for basis in ('evaluator', 'self-evidence'):
            self.assertEqual(line(equivalent=True, basis=basis)['message'], f'Final verdict: equivalent ({basis})')
            self.assertEqual(line(equivalent=False, basis=basis)['message'], f'Final verdict: not equivalent ({basis})')
        # The panel is given the whole record, which says it.
        unknown = {'status': 'unknown', 'equivalent': None, 'basis': 'evaluator', 'diff': [{'id': 'a', 'reason': 'unreadable state'}]}
        result = {'run_id': 'run-unknown', 'status': 'completed', 'stage': 'finalize', 'created': 1, 'updated': 2,
                  'progress': {'revision': 0, 'repairs': 0}, 'accepted_handoffs': [], 'worker_reports': [], 'equivalence': unknown}
        self.assertEqual(dashboard.project_run(result, now=3)['equivalence']['label'], 'unknown')

    def test_finished_worker_stays_in_checking_until_its_handoff_is_accepted(self):
        result = {'run_id': 'run-checking', 'status': 'running', 'stage': 'probe',
                  'created': 10, 'updated': 20, 'progress': {'revision': 1},
                  'accepted_handoffs': [{'stage': 'acquire', 'revision': 0},
                                        {'stage': 'interpret', 'revision': 1}],
                  'worker_reports': [{'stage': 'probe', 'revision': 1, 'status': 'completed'}]}
        snapshot = self.dashboard().project_run(result, now=30)
        self.assertEqual(snapshot['stages'][2]['status'], 'checking')
        self.assertEqual(snapshot['accepted_count'], 2)

    def test_cli_opens_a_live_page_and_its_exit_leaves_the_run_running(self):
        from generative_driver.client import call
        with tempfile.TemporaryDirectory(prefix='dashboard CLI ') as directory:
            root = Path(directory).resolve()
            home, ready, release, script = self.scripted_worker(root)
            process = None
            try:
                run = call('start', {'goal': 'Scripted dashboard contract; no model or hardware',
                    'executor_config': {'command': [sys.executable, str(script)]}}, home=home)
                deadline = time.monotonic() + 10
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(ready.exists(), 'Scripted worker did not start')
                stdout, stderr = root / 'dashboard.out', root / 'dashboard.err'
                with stdout.open('wb') as out, stderr.open('wb') as err:
                    process = subprocess.Popen([sys.executable, '-m', 'generative_driver', '--home',
                        str(home), 'dashboard', run['run_id'], '--no-open'], cwd=root,
                        stdin=subprocess.DEVNULL, stdout=out, stderr=err)
                    deadline = time.monotonic() + 10
                    while not stdout.stat().st_size and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertIsNone(process.poll(), stderr.read_text(encoding='utf-8'))
                    url = stdout.read_text(encoding='utf-8').strip()
                    self.assertTrue(url.startswith('http://127.0.0.1:'), url)
                    with urllib.request.urlopen(url, timeout=5) as response:
                        self.assertEqual(response.headers.get_content_type(), 'text/html')
                        self.assertGreater(len(response.read()), 100)
                    with urllib.request.urlopen(url + 'app.js', timeout=5) as response:
                        self.assertEqual(response.headers.get_content_type(), 'text/javascript')
                    with urllib.request.urlopen(url + 'api/run', timeout=5) as response:
                        snapshot = json.load(response)
                    self.assertEqual(snapshot['status'], 'running')
                    self.assertIn('Scripted worker is active', snapshot['activity']['entries'])
                    process.terminate()
                    process.wait(timeout=5)
                    self.assertEqual(call('status', run, home=home)['status'], 'running')
                    release.touch()
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        final = self.dashboard().RunReader(run['run_id'], home).snapshot()
                        # A read that found the service busy has no status; the next read has one.
                        if final.get('status') not in (None, 'queued', 'running'):
                            break
                        time.sleep(.02)
                    self.assertNotIn(final.get('status'), (None, 'queued', 'running'), final)
                    # An evidence-free acquire report is handed on with notes instead of blocking the run.
                    self.assertEqual(final['stages'][0]['status'], 'accepted')
            finally:
                release.touch()
                if process is not None and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
                call('shutdown', home=home)

    def test_resumed_worker_is_running_despite_an_older_completed_report(self):
        from generative_driver.client import call
        with tempfile.TemporaryDirectory(prefix='dashboard resume ') as directory:
            root = Path(directory).resolve()
            home, ready, release, script = self.scripted_worker(root, alter_input=True)
            source = root / 'source.bin'; source.write_bytes(b'scripted input')
            release.touch()
            try:
                # The first worker completes but alters its assigned input, an integrity stop at acquire.
                run = call('start', {'goal': 'Scripted resume contract; no model or hardware',
                    'inputs': {'image.bin': str(source)},
                    'executor_config': {'command': [sys.executable, str(script)]}}, home=home)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    original = call('result', run, home=home)
                    if original['status'] == 'blocked' and not original['stopping']:
                        break
                    time.sleep(.02)
                self.assertEqual(original['worker_reports'][0]['status'], 'completed')
                self.assertEqual((original['stage'], original['outcome_category']), ('acquire', 'integrity'))
                ready.unlink()
                release.unlink()
                call('resume', run, home=home)
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(ready.exists(), 'Resumed worker did not start')
                snapshot = self.dashboard().RunReader(run['run_id'], home).snapshot()
                self.assertEqual(snapshot['status'], 'running')
                self.assertEqual(snapshot['stages'][0]['status'], 'running')
            finally:
                release.touch()
                call('shutdown', home=home)

    def test_reconnect_only_read_has_a_reply_deadline_without_retrying_the_owner(self):
        from generative_driver.client import call
        suffix = uuid.uuid4().hex[:12]
        address = (r'\\.\pipe\gd-ui-' + suffix if os.name == 'nt' else
                   str(Path(tempfile.gettempdir()) / ('gd-ui-' + suffix + '.sock')))
        family = 'AF_PIPE' if os.name == 'nt' else 'AF_UNIX'
        auth = secrets.token_bytes(32)
        release, entered = threading.Event(), threading.Event()
        with Listener(address, family=family, authkey=auth) as listener, tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            metadata = json.dumps({'address': address, 'family': family, 'authkey': auth.hex()})
            (home / 'service.json').write_text(metadata, encoding='utf-8')
            requests = []
            def slow_owner():
                try:
                    with listener.accept() as connection:
                        requests.append(json.loads(connection.recv_bytes()))
                        entered.set()
                        release.wait(5)
                except (OSError, EOFError):
                    pass
            thread = threading.Thread(target=slow_owner, daemon=True)
            thread.start()
            try:
                started = time.monotonic()
                try:
                    result = call('result', {'run_id': 'run-slow'}, home=home,
                                  autostart=False, read_timeout=.05)
                except TypeError as exc:
                    self.fail('Read-only reply deadline is unavailable: ' + str(exc))
                self.assertFalse(result['ok'])
                self.assertLess(time.monotonic() - started, 1)
                self.assertTrue(entered.is_set())
                self.assertEqual(requests, [{'method': 'result', 'params': {'run_id': 'run-slow'}}])
                self.assertEqual((home / 'service.json').read_text(encoding='utf-8'), metadata)
                with self.assertRaises(ValueError):
                    call('start', home=home, autostart=False, read_timeout=1)
            finally:
                release.set()
                if not entered.is_set():
                    with Client(address, family=family, authkey=auth) as connection:
                        connection.send_bytes(b'{"method":"fixture-cleanup","params":{}}')
                thread.join(5)

    def test_stalled_owner_does_not_queue_additional_monitor_reads(self):
        suffix = uuid.uuid4().hex[:12]
        address = (r'\\.\pipe\gd-ui-' + suffix if os.name == 'nt' else
                   str(Path(tempfile.gettempdir()) / ('gd-ui-' + suffix + '.sock')))
        family = 'AF_PIPE' if os.name == 'nt' else 'AF_UNIX'
        auth, release, entered = secrets.token_bytes(32), threading.Event(), threading.Event()
        with Listener(address, family=family, authkey=auth) as listener, tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / 'service.json').write_text(json.dumps({'address': address, 'family': family,
                                                         'authkey': auth.hex()}), encoding='utf-8')
            requests, snapshots = [], []
            def slow_owner():
                with listener.accept() as connection:
                    requests.append(json.loads(connection.recv_bytes()))
                    entered.set()
                    release.wait(5)
            owner = threading.Thread(target=slow_owner, daemon=True)
            owner.start()
            reader = self.dashboard().RunReader('run-slow', home)
            first = threading.Thread(target=lambda: snapshots.append(reader.snapshot()), daemon=True)
            second = threading.Thread(target=lambda: snapshots.append(reader.snapshot()), daemon=True)
            try:
                first.start()
                self.assertTrue(entered.wait(1))
                second.start()
                second.join(.3)
                self.assertFalse(second.is_alive(), 'A stalled read queues another dashboard request')
                first.join(2.5)
                self.assertFalse(first.is_alive(), 'Dashboard did not apply its short reply deadline')
                self.assertEqual(len(snapshots), 2)
                self.assertTrue(all(not snapshot['ok'] for snapshot in snapshots))
                self.assertEqual(requests, [{'method': 'result', 'params': {'run_id': 'run-slow'}}])
            finally:
                (home / 'service.json').unlink(missing_ok=True)
                release.set()
                first.join(5)
                if second.ident is not None:
                    second.join(5)
                owner.join(5)
