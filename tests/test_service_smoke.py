"""`generative-driver smoke`: one whole run through the background service, a scripted worker and a stand-in device,
with no model, no Codex and no hardware.

Each test runs the command as a child process in folders of its own: its system temporary directory, its home
directory and its operator homes are new folders the test removes. Tests that read the same smoke share one, run once
for their class (test-speed ticket 01, in `.scratch/resolved.md`)."""
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from package_env import package_env

STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')
SEAM = '_GENERATIVE_DRIVER_SMOKE_TEST'


def _processes_naming(text):
    """(pid, command line) of each running process whose command line holds `text`."""
    if os.name == 'nt':
        listing = subprocess.run(['powershell', '-NoProfile', '-Command',
                                  'Get-CimInstance Win32_Process | '
                                  'ForEach-Object { "$($_.ProcessId) $($_.CommandLine)" }'],
                                 capture_output=True, text=True, timeout=60).stdout
    else:
        listing = subprocess.run(['ps', '-axww', '-o', 'pid=,command='], capture_output=True, text=True,
                                 timeout=60).stdout
    found = []
    for line in listing.splitlines():
        pid, _, command = line.strip().partition(' ')
        if text in command and pid.isdigit() and int(pid) != os.getpid():
            found.append((int(pid), command))
    return found


def _kill(pid):
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, timeout=30)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _alive(pid):
    from generative_driver.client import _wait_for_exit
    return not _wait_for_exit(pid, 0)


class SmokeCase(unittest.TestCase):
    """Runs the smoke as a child process with `package_env()`, its temporary directory, home and default
    configurator home redirected into a folder of this test."""

    def setUp(self):
        # A short root, left unresolved: the service's socket lives under the child's temporary directory, and macOS
        # refuses a socket path over 104 bytes.
        self.root = Path(tempfile.mkdtemp(prefix='gds'))
        self.temp = self.root / 't'
        self.user = self.root / 'u'
        for folder in (self.temp, self.user):
            folder.mkdir()
        self.addCleanup(self._clean)

    def _clean(self):
        # Whatever a failed smoke left behind is stopped before its folder goes.
        for pid, _ in _processes_naming(str(self.root)):
            _kill(pid)
        shutil.rmtree(self.root, ignore_errors=True)

    def environment(self, seam=None, **values):
        env = {key: value for key, value in os.environ.items()
               if key not in ('GENERATIVE_DRIVER_HOME', 'CODEX_HOME', SEAM)}
        env.update(package_env(), TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp),
                   HOME=str(self.user), USERPROFILE=str(self.user), LOCALAPPDATA=str(self.user / 'local'),
                   XDG_STATE_HOME=str(self.user / 'state'))
        if seam is not None:
            env[SEAM] = json.dumps(seam)
        env.update(values)
        return env

    def smoke(self, *arguments, env=None, timeout=600):
        """Exit status and report of one smoke."""
        completed = subprocess.run([sys.executable, '-m', 'generative_driver', *arguments, 'smoke'],
                                   cwd=self.root, env=env or self.environment(), capture_output=True, text=True,
                                   timeout=timeout)
        try:
            report = json.loads(completed.stdout)
        except ValueError:
            self.fail('The smoke printed no JSON report (exit ' + str(completed.returncode) + '):\n'
                      + completed.stdout[-3000:] + '\n' + completed.stderr[-3000:])
        return completed.returncode, report

    def hung_in(self, stage, budgets=(4, 16, 64), **seam):
        """Exit status and report of a smoke whose scripted worker waits without end in `stage`, so that the run is
        there when the smoke's budget is spent. The budget is the first of `budgets` in which the run got that far:
        the stages before it take about a second on one machine and several on another. A longer budget cannot help
        a run that stops earlier for any other reason."""
        earlier = STAGES[:STAGES.index(stage)]
        for attempt, budget in enumerate(budgets):
            if attempt:  # a temporary directory of its own: the folder the shorter budget's smoke kept is not counted
                self.temp = self.root / ('t' + str(attempt))
                self.temp.mkdir()
            code, report = self.smoke(env=self.environment({'budget_seconds': budget, 'worker': ['--hang', stage],
                                                            **seam}))
            if report.get('failed_stage') not in earlier:
                break
        return code, report

    def homes(self):
        """The smoke folders left in the child's temporary directory."""
        return sorted(self.temp.glob('generative-driver-smoke-*'))

    @staticmethod
    def _rows(home, query):
        uri = (Path(home) / 'runs.sqlite3').as_uri() + '?mode=ro'
        db = sqlite3.connect(uri, uri=True)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    @classmethod
    def events(cls, home):
        """The run events the kept home holds, oldest first, read without starting a service."""
        return [{'kind': kind, 'data': json.loads(payload)}
                for kind, payload in cls._rows(home, 'SELECT kind, payload FROM events ORDER BY seq')]

    @classmethod
    def records(cls, home, table):
        """The payloads of a table the kept home holds (reports, handoffs), oldest first."""
        rows = cls._rows(home, 'SELECT payload FROM ' + table + ' ORDER BY created')
        return [json.loads(payload) for payload, in rows]

    def assert_kept(self, report, stage):
        """The failure report keeps its home and names its logs: the service's, and the failed stage worker's."""
        [home] = self.homes()
        self.assertEqual(Path(report['home']).resolve(), home.resolve())
        self.assertEqual(Path(report['logs']['service']).resolve(), (home / 'daemon.log').resolve())
        self.assertTrue(Path(report['logs']['service']).is_file())
        if stage is None:
            self.assertEqual(set(report['logs']), {'service'})
            return home
        attempt = [a for a in self.events(home) if a['kind'] == 'stage.assigned' and a['data']['stage'] == stage][-1]
        workspace = Path(attempt['data']['workspace'])
        self.assertEqual(Path(report['logs']['worker_stderr']), workspace / '_agent_stderr.txt')
        self.assertEqual(Path(report['logs']['worker_events']), workspace / '_agent_events.jsonl')
        self.assertTrue(all(Path(path).is_file() for path in report['logs'].values()), report['logs'])
        return home

    def assert_nothing_running(self, report):
        """Neither the service nor any worker or gateway of this smoke is left running."""
        self.assertFalse(_alive(report['service']['pid']))
        deadline = time.monotonic() + 5  # a gateway ends when its worker's pipe closes
        while _processes_naming(str(self.root)) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(_processes_naming(str(self.root)), [])


class SharedSmokeCase(SmokeCase):
    """One smoke shared by the tests of a class, run once in folders of the class's own before its first test: by
    default with the scripted worker's and stand-in device's instruction `seam`, otherwise as `run_smoke` runs it. A
    test reads its exit status and report as `code` and `report`, and its folders through `root`, `temp` and `homes`."""
    seam = None

    @classmethod
    def setUpClass(cls):
        fixture = cls('shared_smoke')
        SmokeCase.setUp(fixture)
        cls.addClassCleanup(fixture.doCleanups)
        cls.root, cls.user = fixture.root, fixture.user
        cls.code, cls.report = cls.run_smoke(fixture)
        # After the smoke: `hung_in` gives each budget it tries a temporary directory of its own.
        cls.temp = fixture.temp

    @classmethod
    def run_smoke(cls, fixture):
        """Exit status and report of the class's smoke, run by `fixture` in the class's folders."""
        return fixture.smoke(env=fixture.environment(cls.seam))

    def setUp(self):
        """The class's folders hold the shared smoke: a test makes none of its own."""

    def shared_smoke(self):
        """Not a test: the name under which the class builds the fixture that runs the shared smoke."""


class PassingSmokeTests(SharedSmokeCase):
    """A smoke with nothing changed, which passes."""

    def test_03_B1_a_whole_run_passes_every_stage_and_reports_each_attempt(self):
        code, report = self.code, self.report
        self.assertEqual(code, 0, report)
        self.assertIs(report['ok'], True, report)
        self.assertRegex(report['run_id'], r'^run-[0-9a-f]{16}$')
        self.assertEqual([attempt['stage'] for attempt in report['stages']], list(STAGES), report)
        for attempt in report['stages']:
            self.assertEqual(set(attempt), {'stage', 'accepted', 'skipped', 'worker', 'failed_checks', 'seconds'})
            self.assertEqual((attempt['accepted'], attempt['skipped'], attempt['worker'], attempt['failed_checks']),
                             (True, None, 'completed', []), attempt)
            self.assertGreaterEqual(attempt['seconds'], 0)
        self.assertEqual(report['verdict'], {'equivalent': True, 'basis': 'self-evidence', 'failed_checks': []})
        self.assertIs(report['service']['stopped'], True, report)
        self.assertGreater(report['seconds'], 0)
        for words in ('scripted worker', 'stand-in device', 'service path works on this machine', 'model',
                      'firmware image', 'real device'):
            self.assertIn(words, report['evidence'])

    def test_03_B7_a_passing_smoke_removes_its_folder_and_leaves_nothing_running(self):
        code, report = self.code, self.report
        self.assertEqual(code, 0, report)
        self.assertEqual(self.homes(), [])
        self.assert_nothing_running(report)


class KeptSmokeTests(SharedSmokeCase):
    """A passing smoke told to keep its folder, so that a test reads the run's records. It is the one smoke for every
    test that reads a passing run's records, so it runs as each of them needs: with an operator home named by --home,
    one named by GENERATIVE_DRIVER_HOME and the default one, each configuring a Codex that would leave a mark, and a
    program named codex on PATH that would too (B4), and with the package under test copied to a folder that only the
    smoke's PYTHONPATH names (B8)."""
    seam = {'keep': True}

    @classmethod
    def run_smoke(cls, fixture):
        root = fixture.root
        cls.mark = root / 'marks' / 'launched'
        cls.mark.parent.mkdir()
        recorder = root / 'record_launch.py'
        recorder.write_text('import sys\nopen(' + repr(str(cls.mark)) + ', "a").write(" ".join(sys.argv) + "\\n")\n',
                            encoding='utf-8')
        bin_dir = root / 'bin'
        bin_dir.mkdir()
        if os.name == 'nt':
            (bin_dir / 'codex.cmd').write_text('@"' + sys.executable + '" "' + str(recorder) + '" %*\r\n')
        else:
            codex = bin_dir / 'codex'
            codex.write_text('#!/bin/sh\nexec "' + sys.executable + '" "' + str(recorder) + '" "$@"\n')
            codex.chmod(0o755)
        # The package under test, copied to a folder found only through the smoke's PYTHONPATH, which a worker launch
        # drops: as a source checkout or an installed wheel no editable install points at.
        from package_env import PACKAGE_ROOT
        cls.copy = root / 'p'
        for package in ('generative_driver', 'interface_runtime'):
            shutil.copytree(Path(PACKAGE_ROOT) / package, cls.copy / package,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        named, inherited = root / 'named home', root / 'inherited home'
        env = fixture.environment(cls.seam, GENERATIVE_DRIVER_HOME=str(inherited), PYTHONPATH=str(cls.copy),
                                  PATH=str(bin_dir) + os.pathsep + os.environ.get('PATH', ''))
        from unittest.mock import patch
        from generative_driver.client import default_home
        with patch.dict(os.environ, {k: v for k, v in env.items() if k != 'GENERATIVE_DRIVER_HOME'}, clear=True), \
                patch.object(Path, 'home', lambda: fixture.user):
            cls.default_home = default_home()
        cls.operator_homes = (named, inherited, cls.default_home)
        for home in cls.operator_homes:
            home.mkdir(parents=True)
            (home / 'config.json').write_text(json.dumps({'executors': {'codex': {
                'command': [sys.executable, str(recorder), str(home)]}}}), encoding='utf-8')
        cls.before = {home: sorted(path.relative_to(home).as_posix() for path in home.rglob('*'))
                      for home in cls.operator_homes}
        return fixture.smoke('--home', str(named), env=env)

    def test_03_B2_goes_through_a_service_of_its_own_the_codex_launch_and_each_stage_gateway(self):
        code, report = self.code, self.report
        self.assertEqual(code, 0, report)
        # Its own service, started as `service start` starts one, in a new folder under the system temporary directory.
        [home] = self.homes()
        pid = report['service']['pid']
        self.assertEqual(json.loads((home / 'service.json').read_text(encoding='utf-8'))['pid'], pid)
        self.assertTrue((home / 'daemon.log').is_file())
        self.assertNotEqual(pid, os.getpid())
        self.assertIs(report['service']['stopped'], True)
        self.assertFalse(_alive(pid))
        events = self.events(home)
        assignments = [event['data'] for event in events if event['kind'] == 'stage.assigned']
        self.assertEqual([assignment['stage'] for assignment in assignments], list(STAGES))
        for assignment in assignments:
            with self.subTest(stage=assignment['stage']):
                record = Path(assignment['workspace']) / '_scripted_worker.json'
                self.assertTrue(record.is_file(), 'The scripted worker recorded no launch in ' + str(record))
                launch = json.loads(record.read_text(encoding='utf-8'))
                # The arguments the configurator passes Codex, its workspace among them.
                arguments = launch['arguments']
                self.assertEqual(arguments[:3], ['exec', '--json', '--ephemeral'])
                self.assertEqual(arguments[arguments.index('-C') + 1], assignment['workspace'])
                self.assertEqual(arguments[-1], '-')
                named = dict(value.split('=', 1) for flag, value in zip(arguments, arguments[1:])
                             if flag == '-c' and value.startswith('mcp_servers.stage.'))
                called = [event['data']['name'] for event in events if event['kind'] == 'tool.started'
                          and event['data']['assignment_id'] == assignment['id']]
                if not assignment['allowed_tools']:
                    # Interpretation runs sealed, with no gateway and no tools.
                    self.assertEqual((named, launch['gateway'], launch['called_tools'], called), ({}, None, [], []))
                    continue
                # It started the gateway the launch names, listed its tools over MCP and called only enabled ones,
                # each of which the configurator dispatched.
                if assignment['stage'] == 'reuse':
                    # Fresh reuse connects to the generated tools over Streamable HTTP, with the bearer token in the
                    # variable the launch names.
                    self.assertEqual(launch['gateway'], {
                        'url': json.loads(named['mcp_servers.stage.url']),
                        'bearer_token_env_var': json.loads(named['mcp_servers.stage.bearer_token_env_var'])})
                    self.assertNotIn('mcp_servers.stage.command', named)
                else:
                    self.assertEqual(launch['gateway'], {
                        'command': json.loads(named['mcp_servers.stage.command']),
                        'args': json.loads(named['mcp_servers.stage.args'])})
                enabled = json.loads(named['mcp_servers.stage.enabled_tools'])
                self.assertEqual(enabled, assignment['allowed_tools'])
                self.assertEqual(sorted(launch['listed_tools']), sorted(enabled))
                self.assertTrue(called)
                self.assertEqual(launch['called_tools'], called)
                self.assertLessEqual(set(called), set(enabled))
                if assignment['stage'] != 'reuse':
                    self.assertIn(assignment['id'], launch['gateway']['args'])
        reuse = assignments[-1]
        self.assertIn(reuse['id'], [event['data']['assignment_id'] for event in events
                                    if event['kind'] == 'mcp.catalog_served'])

    def test_03_B3_each_stage_does_its_work_with_its_own_tools(self):
        from generative_driver.toolkit import resources_root
        code, report = self.code, self.report
        self.assertEqual(code, 0, report)
        [home] = self.homes()
        events = self.events(home)
        assigned = {event['data']['stage']: event['data'] for event in events if event['kind'] == 'stage.assigned'}
        finished = {stage: [event['data'] for event in events if event['kind'] == 'tool.finished'
                            and event['data']['assignment_id'] == assigned[stage]['id']] for stage in STAGES}
        # acquire imports the small firmware stand-in the smoke wrote.
        [imported] = finished['acquire']
        self.assertEqual((imported['name'], imported['ok']), ('acquire_firmware_artifact', True))
        self.assertEqual([imported['result']['sha256']], list(assigned['acquire']['inputs'].values()))
        self.assertLess(imported['result']['size'], 1024)
        # interpret writes the stand-in model as model.json.
        stand_in = json.loads((resources_root() / 'smoke/model.json').read_text(encoding='utf-8'))
        [interpreted] = [h for h in self.records(home, 'handoffs') if h['stage'] == 'interpret']
        written = Path(interpreted['artifacts'][0]['path']) / 'model.json'
        self.assertEqual(json.loads(written.read_text(encoding='utf-8')), stand_in)
        self.assertEqual(finished['interpret'], [])
        # probe and ground each run the model's operations on the stand-in device.
        for stage in ('probe', 'ground'):
            self.assertEqual([(e['name'], e['ok'], e['connected'], e['result']['evidence_kind'])
                              for e in finished[stage]],
                             [('probe_run', True, True, 'live')] * len(stand_in['operations']), stage)
        # emit builds the package.
        self.assertEqual([(e['name'], e['ok']) for e in finished['emit']], [('emit_package', True)])
        # reuse, given only the package and the objective, calls an operation beyond identity through the package's
        # generated tools, served by the gateway its launch names.
        [package] = assigned['reuse']['inputs']
        self.assertTrue((Path(package) / 'mcp.json').is_file())
        [called] = finished['reuse']
        self.assertEqual((called['ok'], called['connected'], called['result']['mcp']['schema']),
                         (True, True, 'driver-mcp-call/1'))
        self.assertNotEqual(called['result']['operation'], stand_in['identity']['operation'])
        record = Path(assigned['reuse']['workspace']) / '_scripted_worker.json'
        launch = json.loads(record.read_text(encoding='utf-8'))
        # Fresh reuse reached the generated tools over Streamable HTTP, the transport `serve` offers.
        self.assertRegex(launch['gateway']['url'], r'^http://127\.0\.0\.1:\d+/mcp$')
        self.assertEqual(launch['gateway']['bearer_token_env_var'], 'GENERATIVE_DRIVER_GATEWAY_TOKEN')
        # A report at every stage, interpret included.
        self.assertEqual([(r['stage'], r['report']['status']) for r in self.records(home, 'reports')],
                         [(stage, 'completed') for stage in STAGES])

    def test_03_B6_gives_its_run_300_seconds_and_the_default_repair_budget(self):
        code, report = self.code, self.report
        self.assertEqual(code, 0, report)
        [home] = self.homes()
        [spec] = [json.loads(spec) for spec, in self._rows(home, 'SELECT spec FROM runs')]
        self.assertEqual(spec['budget_seconds'], 300)
        self.assertNotIn('max_revisions', spec)

    def test_03_B4_leaves_the_operator_home_codex_and_devices_alone(self):
        """An operator home named by --home, by GENERATIVE_DRIVER_HOME and by default each configure a Codex that
        would leave a mark, and a program named codex on PATH would too: the smoke reads none of them."""
        code, report = self.code, self.report
        self.assertTrue(self.default_home.is_relative_to(self.user), self.default_home)
        self.assertEqual(code, 0, report)
        self.assertIs(report['ok'], True, report)
        self.assertFalse(self.mark.exists(), self.mark.read_text() if self.mark.exists() else '')
        for home in self.operator_homes:
            self.assertEqual(sorted(path.relative_to(home).as_posix() for path in home.rglob('*')), self.before[home],
                             home)
            self.assertEqual(json.loads((home / 'config.json').read_text(encoding='utf-8'))['executors']['codex']
                             ['command'][-1], str(home))
        # The stand-in device: TCP on this machine only, at the port the system gave it for this smoke.
        [home] = self.homes()
        bindings = [event['data']['binding'] for event in self.events(home) if event['kind'] == 'stage.assigned']
        self.assertEqual(len(bindings), len(STAGES))
        self.assertEqual({tuple(sorted(binding)) for binding in bindings}, {('host', 'port')})
        self.assertEqual({binding['host'] for binding in bindings}, {'127.0.0.1'})
        self.assertEqual(len({binding['port'] for binding in bindings}), 1)
        self.assertTrue(all(0 < binding['port'] < 65536 for binding in bindings))

    def test_03_B8_the_scripted_worker_finds_the_package_although_its_launch_passes_no_pythonpath(self):
        """The smoke's PYTHONPATH names the package's copy, and the worker launch drops it."""
        code, report = self.code, self.report
        self.assertEqual((code, report['ok']), (0, True), report)
        [home] = self.homes()
        assigned = [event['data'] for event in self.events(home) if event['kind'] == 'stage.assigned']
        self.assertEqual([assignment['stage'] for assignment in assigned], list(STAGES))
        for assignment in assigned:
            with self.subTest(stage=assignment['stage']):
                record = Path(assignment['workspace']) / '_scripted_worker.json'
                launch = json.loads(record.read_text(encoding='utf-8'))
                self.assertEqual(launch['pythonpath'], None)
                self.assertEqual(Path(launch['package']).resolve(),
                                 (self.copy / 'generative_driver' / '__init__.py').resolve())

    def test_02_B12_the_smoke_runs_on_the_one_format_and_reuse_is_served_the_models_description(self):
        """The smoke runs on the one driver format: its stand-in model says what `measure` means, the scripted
        interpret worker hands on that model alone, and fresh reuse is served the tool the model renders
        (docs/adr/0010-a-package-is-data-in-one-format.md, decision 3)."""
        from generative_driver.toolkit import resources_root
        code, report = self.code, self.report
        self.assertEqual((code, report['ok']), (0, True), report)
        [home] = self.homes()
        events = self.events(home)
        # The stand-in model is of the one format and describes `measure` and its temperature. The stand-in device's
        # `T:21.5` states no unit, so the model has none and an uncertainty that says so.
        stand_in = json.loads((resources_root() / 'smoke/model.json').read_text(encoding='utf-8'))
        self.assertEqual(stand_in['schema'], 'interface-model/9')
        measure = stand_in['operations']['measure']
        temperature = measure['outputs']['temperature']
        self.assertTrue(measure['description'].strip() and temperature['description'].strip())
        self.assertNotIn('unit', temperature)
        self.assertEqual([caveat['code'] for caveat in temperature['uncertainties']], ['unit_not_stated'])
        # The scripted interpret worker hands on the model alone.
        [interpreted] = [h for h in self.records(home, 'handoffs') if h['stage'] == 'interpret']
        handed = Path(interpreted['artifacts'][0]['path'])
        self.assertEqual(json.loads((handed / 'model.json').read_text(encoding='utf-8')), stand_in)
        self.assertEqual([path.name for path in handed.rglob('*') if 'contract' in path.name], [])
        # Reuse is served the tools of the package it was given, and its tool shows what the model says.
        [reuse] = [e['data'] for e in events if e['kind'] == 'stage.assigned' and e['data']['stage'] == 'reuse']
        [package] = reuse['inputs']
        catalog = json.loads((Path(package) / 'mcp.json').read_text(encoding='utf-8'))
        served = [e['data'] for e in events if e['kind'] == 'mcp.catalog_served']
        # The served tools are named by the hash of their JSON with sorted keys.
        rendered = json.dumps(catalog['tools'], sort_keys=True, ensure_ascii=False).encode('utf-8')
        self.assertEqual([entry['catalog_sha256'] for entry in served], [hashlib.sha256(rendered).hexdigest()])
        tool = next(tool for tool in catalog['tools'] if tool['name'] == 'stand_in_device_measure')
        self.assertEqual(tool['description'], measure['description'])
        shown = tool['outputSchema']['properties']['outputs']['properties']['temperature']['description']
        self.assertEqual(shown.split('\n'), [temperature['description'], 'Unit: not stated by the device.',
                                             'Warning: ' + temperature['uncertainties'][0]['message']])


class FailingSmokeTests(SharedSmokeCase):
    """A smoke whose stand-in device gives another identity than the stand-in model expects, so probing fails."""
    seam = {'replies': {'ID?': 'OTHER-1\n'}}

    def test_03_B1_a_failing_report_does_not_claim_that_the_service_path_works(self):
        code, report = self.code, self.report
        self.assertEqual((code, report['ok']), (1, False), report)
        self.assertNotIn('shows that', report['evidence'])
        for words in ('scripted worker', 'stand-in device', "whether the kit's service path works on this machine",
                      'model', 'firmware image', 'real device'):
            self.assertIn(words, report['evidence'])

    def test_03_B3_a_failed_step_writes_its_error_and_stops_the_run_in_that_stage(self):
        code, report = self.code, self.report
        self.assertEqual(code, 1, report)
        [home] = self.homes()
        events = self.events(home)
        stopped = [event['data'] for event in events if event['kind'] in ('run.failed', 'run.blocked', 'run.completed')]
        self.assertEqual([(stop['stage'], stop['outcome_category']) for stop in stopped], [('probe', 'host')], stopped)
        self.assertEqual([event['data']['stage'] for event in events if event['kind'] == 'stage.assigned'],
                         ['acquire', 'interpret', 'probe'])
        worker = self.records(home, 'reports')[-1]
        self.assertEqual((worker['stage'], worker['cause']), ('probe', 'exit_error'))
        self.assertNotEqual(worker['exit_code'], 0)
        stderr = Path(worker['stderr']).read_text(encoding='utf-8')
        [failed] = [event['data'] for event in events if event['kind'] == 'tool.finished' and not event['data']['ok']]
        self.assertEqual(failed['name'], 'probe_run')
        self.assertIn('probe_run', stderr)
        self.assertIn(failed['result']['error_message'], stderr)

    def test_03_B5_a_run_that_stops_names_its_stage_its_reason_and_its_logs(self):
        code, report = self.code, self.report
        self.assertEqual((code, report['ok']), (1, False), report)
        self.assertEqual(report['failed_stage'], 'probe')
        self.assertIn('Configured runtime exited with an error', report['reason'])
        self.assertIn('host', report['reason'])
        self.assert_kept(report, 'probe')
        self.assertIn('probe_run', Path(report['logs']['worker_stderr']).read_text(encoding='utf-8'))


class SpentBudgetSmokeTests(SharedSmokeCase):
    """A smoke whose scripted worker waits without end in probe, so that the run's budget is spent there while the
    worker and its gateway still run."""

    @classmethod
    def run_smoke(cls, fixture):
        return fixture.hung_in('probe')

    def test_03_B6_a_run_whose_budget_is_spent_is_stopped_by_the_configurator(self):
        code, report = self.code, self.report
        self.assertEqual((code, report['ok'], report['failed_stage']), (1, False, 'probe'), report)
        self.assertIn('Stage exhausted the remaining run time budget', report['reason'])
        self.assertIn('operator', report['reason'])
        self.assert_kept(report, 'probe')

    def test_03_B7_a_failing_smoke_keeps_its_folder_and_leaves_nothing_running(self):
        code, report = self.code, self.report
        self.assertEqual((code, report['ok'], report['failed_stage']), (1, False, 'probe'), report)
        self.assertIs(report['service']['stopped'], True)
        self.assertEqual([home.resolve() for home in self.homes()], [Path(report['home']).resolve()])
        self.assert_nothing_running(report)


class SmokeTests(SmokeCase):
    def test_03_B5_a_run_that_cannot_start_names_no_stage(self):
        """A budget the configurator refuses: the run is never started."""
        code, report = self.smoke(env=self.environment({'budget_seconds': 0}))
        self.assertEqual((code, report['ok'], report['run_id']), (1, False, None), report)
        self.assertIsNone(report['failed_stage'])
        self.assertIn('budget_seconds must be positive', report['reason'])
        self.assert_kept(report, None)

    def test_03_B5_a_completed_run_names_the_first_attempt_that_failed_a_condition(self):
        """The scripted worker does no work in ground but reports it completed, so only ground's device-test check
        fails; the run still completes, with the probe records handed on."""
        code, report = self.smoke(env=self.environment({'worker': ['--idle', 'ground']}))
        self.assertEqual((code, report['ok']), (1, False), report)
        self.assertEqual([attempt['stage'] for attempt in report['stages']], list(STAGES))
        self.assertEqual(report['failed_stage'], 'ground')
        self.assertIn('observed_device_test', report['reason'])
        self.assert_kept(report, 'ground')

    def test_03_B5_a_service_that_stops_answering_mid_run_is_named_at_once_with_its_stage(self):
        """A test of the smoke kills its service while probe's worker waits with its gateway open."""
        code, report = self.smoke(env=self.environment({'budget_seconds': 60, 'grace_seconds': 2,
                                                        'worker': ['--hang', 'probe'], 'kill_in': 'probe'}),
                                  timeout=180)
        self.assertEqual((code, report['ok'], report['failed_stage']), (1, False, 'probe'), report)
        self.assertIn('stopped answering', report['reason'])
        self.assertIn('may still run', report['reason'])
        # The attempts read before it stopped answering stay in the report.
        self.assertEqual([attempt['stage'] for attempt in report['stages']], ['acquire', 'interpret', 'probe'])
        # At once, not after the run's budget and grace (62 seconds). The bound leaves out acquire and interpret, which
        # took 15 seconds on a Windows runner with other tests beside it: what is left is the service's start, probe
        # until the kill, and the smoke's report after it.
        before_probe = sum(attempt['seconds'] for attempt in report['stages'][:2])
        self.assertLess(report['seconds'] - before_probe, 15, report)
        self.assertEqual([(attempt['accepted'], attempt['worker']) for attempt in report['stages'][:2]],
                         [(True, 'completed')] * 2)
        # It ended, but not as the smoke asked, and what it launched may still run.
        self.assertIs(report['service']['stopped'], False)
        self.assertFalse(_alive(report['service']['pid']))
        self.assert_kept(report, 'probe')

    def test_03_B6_a_run_not_ended_after_its_budget_and_grace_is_cancelled(self):
        """The service gets a longer budget than the smoke waits for, so the run is still running when the smoke's
        wait ends."""
        code, report = self.hung_in('probe', grace_seconds=2, run_budget_seconds=300)
        self.assertEqual((code, report['ok'], report['failed_stage']), (1, False, 'probe'), report)
        self.assertIn('did not end in time', report['reason'])
        home = self.assert_kept(report, 'probe')
        self.assertEqual([event['kind'] for event in self.events(home) if event['kind'] in
                          ('run.cancelled', 'run.failed', 'run.blocked', 'run.completed')], ['run.cancelled'])
        self.assertIs(report['service']['stopped'], True)

    def test_03_B7_an_error_in_the_smoke_itself_stops_the_service_it_started(self):
        """The smoke raises an error of its own while a stage's worker waits with its gateway open."""
        code, report = self.smoke(env=self.environment({'error_in': 'probe', 'worker': ['--hang', 'probe']}))
        self.assertEqual((code, report['ok'], report['failed_stage']), (1, False, 'probe'), report)
        self.assertIn('The smoke itself failed', report['reason'])
        self.assertIs(report['service']['stopped'], True)
        self.assert_kept(report, 'probe')
        self.assert_nothing_running(report)

    @unittest.skipIf(os.name == 'nt', 'A test cannot send Ctrl-C to one child process alone on Windows')
    def test_03_B7_ctrl_c_stops_the_service_and_reports_the_interruption(self):
        process = subprocess.Popen([sys.executable, '-m', 'generative_driver', 'smoke'], cwd=self.root,
                                   env=self.environment({'worker': ['--hang', 'probe']}), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        deadline = time.monotonic() + 60
        while not list(self.temp.glob('generative-driver-smoke-*/runs/*/work/probe/*')) and time.monotonic() < deadline:
            time.sleep(0.1)
        time.sleep(2)  # the probe worker starts and opens its gateway
        process.send_signal(signal.SIGINT)
        stdout, stderr = process.communicate(timeout=120)
        self.assertNotEqual(process.returncode, 0, stderr)
        report = json.loads(stdout)
        self.assertEqual((report['ok'], report['failed_stage']), (False, 'probe'), report)
        self.assertIn('interrupted', report['reason'])
        self.assertIs(report['service']['stopped'], True)
        self.assert_kept(report, 'probe')
        self.assert_nothing_running(report)

    def test_03_B7_a_service_that_does_not_stop_is_terminated(self):
        """The smoke asks with a ping, which never stops a service, in place of a service that does not stop."""
        code, report = self.smoke(env=self.environment({'ignore_shutdown': True, 'stop_seconds': 2}))
        self.assertEqual((code, report['ok'], report['failed_stage']), (1, False, None), report)
        self.assertIs(report['service']['stopped'], False)
        self.assertIn('did not stop', report['reason'])
        self.assertFalse(_alive(report['service']['pid']))
        self.assert_kept(report, None)


if __name__ == '__main__':
    unittest.main()
