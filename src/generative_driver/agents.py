"""Configured external agent runtimes. No provider keys are read from host stores."""
import contextlib
from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import sys

from . import service_log
from .setup import SUPPORTED_EXECUTORS


REPORT_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'status': {'type': 'string', 'enum': ['completed', 'blocked', 'needs_revision', 'failed']},
        'summary': {'type': 'string'},
        'artifacts': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
            'properties': {'path': {'type': 'string'}, 'sha256': {'type': 'string'}, 'kind': {'type': 'string'}},
            'required': ['path', 'sha256', 'kind']}},
        'checks': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
            'properties': {'name': {'type': 'string'}, 'status': {'type': 'string', 'enum': ['pass', 'fail', 'not_run']},
                           'evidence': {'type': 'array', 'items': {'type': 'string'}}},
            'required': ['name', 'status', 'evidence']}},
        'unresolved': {'type': 'array', 'items': {'type': 'string'}},
    }, 'required': ['status', 'summary', 'artifacts', 'checks', 'unresolved'],
}

OUTPUT_LIMIT_BYTES = 32 * 1024 * 1024
_CHUNK_BYTES = 64 * 1024
_QUEUE_MAX = 128
_RUNTIME_ERROR_MAX = 500

STAGE_BOUNDARY = ('Use only the assigned workspace, supplied inputs, and assigned tool gateway. '
    'Supplied device observations, instrument readings, repair feedback and sealed previous candidates from this '
    'same run are authorized task evidence: readings of a device are device evidence, as a real device\'s readings '
    'would be, never a grade. Use them for requested repairs and grounding; worker reports remain claims to check '
    'against the observations. '
    'Do not read personal skills, home-directory instructions, other repositories, other runs, evaluator '
    'passwords, plaintext oracle files or hidden final answers. '
    'Do not search outside the assigned workspace for task evidence or examples. '
    'Installed runtime libraries and explicitly supplied analysis executables may run normally. '
    'Use the assigned gateway for all device or emulator interactions; never bypass a denied tool through the shell. '
    'If a required input or capability is absent, report it; your report is kept as notes and the run continues.')


@dataclass
class StageRequest:
    stage: str
    workspace: Path
    prompt: str
    budget_seconds: float = 10800
    report_required: bool = True
    allowed_tools: list = field(default_factory=list)
    gateway: dict | None = None
    approve_scoped_tools: bool = False
    # Called with each event the worker prints on its output, as `execute`'s `on_event` is.
    on_event: object = None


def _loopback_direct(env):
    """`env` with the loopback exempt from any proxy it names, so that a worker reaches a gateway served on
    127.0.0.1 directly."""
    env = dict(env)
    for key in ('NO_PROXY', 'no_proxy'):
        listed = [item for item in env.get(key, '').split(',') if item.strip()]
        env[key] = ','.join(listed + [host for host in ('127.0.0.1', 'localhost', '::1') if host not in listed])
    return env


def _environment(config):
    # Preserve runtime-managed auth location; never inspect auth files. Discard
    # unrelated variables, particularly evaluator credentials and UI plugins.
    keep = {'PATH', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'SYSTEMROOT', 'WINDIR',
            'COMSPEC', 'PATHEXT', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL', 'USER', 'LOGNAME',
            'CODEX_HOME', 'OPENAI_API_KEY', 'CODEX_API_KEY', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
            'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
            'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}
    keep.update(config.get('env_keys', []))
    env = {k: v for k, v in os.environ.items() if k in keep and 'GROUNDTRUTH' not in k.upper() and 'EVALUATOR' not in k.upper()}
    return env


def _skill_overrides(work):
    roots = {Path.home()/'.agents/skills', Path(os.environ.get('CODEX_HOME',Path.home()/'.codex'))/'skills',
             Path('/etc/codex/skills')}
    roots.update(parent/'.agents/skills' for parent in (work,*work.parents))
    paths, visited = [], set()
    for root in roots:
        for directory, children, files in os.walk(root,followlinks=True):
            resolved=Path(directory).resolve()
            if resolved in visited:
                children[:]=[]
                continue
            visited.add(resolved)
            if 'SKILL.md' in files:
                # Codex matches the instruction-file path, not its containing directory.
                paths.append(str((resolved/'SKILL.md').resolve()))
    return 'skills.config=[' + ','.join('{path=' + json.dumps(p) + ',enabled=false}' for p in sorted(set(paths))) + ']'


def validate_report(value):
    """Validate the small report contract without trusting runtime schema promises."""
    def check(item, schema):
        kind = schema.get('type')
        if kind == 'object':
            if not isinstance(item,dict) or set(item) != set(schema['required']):
                return False
            return all(check(item[k],s) for k,s in schema['properties'].items())
        if kind == 'array':
            return isinstance(item,list) and all(check(v,schema['items']) for v in item)
        if kind == 'string':
            return isinstance(item,str) and ('enum' not in schema or item in schema['enum'])
        return False
    return check(value,REPORT_SCHEMA)


def _replay_launch(request, config):
    """The replay runtime: the installed replay worker of this package, given the candidate and the stage gateway on its
    command line and the prompt on stdin, as Codex is. It runs no model, names no configured command and receives no
    provider credentials."""
    work = Path(request.workspace).resolve()
    work.mkdir(parents=True, exist_ok=True)
    package = str(Path(__file__).resolve().parents[1])
    command = [sys.executable, '-c', 'import sys; sys.path.insert(0,' + repr(package) + '); '
               'from generative_driver.replay import main; main()',
               '--candidate', config['candidate'], '--candidate-sha256', config['candidate_sha256'], '--stage', request.stage]
    env = {k: v for k, v in _environment(config).items() if k not in ('CODEX_HOME', 'OPENAI_API_KEY', 'CODEX_API_KEY')}
    if request.gateway:
        if request.gateway.get('url'):
            given = {'url': request.gateway['url'], 'bearer_token_env_var': request.gateway['bearer_token_env_var']}
            env = _loopback_direct({**env, **request.gateway.get('env', {})})
        else:
            given = {'command': request.gateway['command'], 'args': request.gateway.get('args', [])}
        command += ['--gateway', json.dumps(given)]
    return command, env, request.prompt


def _command(config):
    """The argument list a launch runs for `config`: its `command`, a single string becoming a one-item list. Anything
    but a non-empty string or a non-empty list of non-empty strings raises `ValueError`."""
    command = config.get('command') if isinstance(config, dict) else None
    if isinstance(command, str):
        command = [command]
    if not isinstance(command, list) or not command or not all(isinstance(v, str) and v for v in command):
        raise ValueError('executor command must be a nonempty argument array')
    return list(command)


def _codex_launch(request, config):
    command = _command(config)
    work = Path(request.workspace).resolve()
    work.mkdir(parents=True, exist_ok=True)
    env = _environment(config)
    model = config.get('model')
    if config.get('provider') not in (None,'openai'):
        raise ValueError('Codex adapter currently supports its built-in openai provider; custom provider definitions are not inherited')
    command += ['exec', '--json', '--ephemeral', '--ignore-user-config', '--ignore-rules',
                '--skip-git-repo-check', '--sandbox', 'workspace-write', '-C', str(work),
                '-c', 'approval_policy="never"', '-c', 'web_search="disabled"',
                '-c', 'features.plugins=false', '-c', 'features.memories=false',
                '-c', 'agents.enabled=false', '-c', 'project_doc_max_bytes=0',
                '-c', 'shell_environment_policy.inherit="core"', '-c', _skill_overrides(work),
                '-c', 'developer_instructions=' + json.dumps(STAGE_BOUNDARY)]
    if request.report_required:
        schema = work / '_report_schema.json'
        schema.write_text(json.dumps(REPORT_SCHEMA), encoding='utf-8')
        command += ['--output-schema', str(schema)]
    if model:
        command += ['--model', model]
    if config.get('provider'):
        command += ['-c', 'model_provider=' + json.dumps(config['provider'])]
    if config.get('reasoning_effort'):
        command += ['-c', 'model_reasoning_effort=' + json.dumps(config['reasoning_effort'])]
    if request.gateway:
        gateway = request.gateway
        if gateway.get('url'):
            # A gateway served over Streamable HTTP: Codex connects to its URL with the bearer token in its environment.
            settings = (('url', gateway['url']), ('bearer_token_env_var', gateway['bearer_token_env_var']))
            env = _loopback_direct({**env, **gateway.get('env', {})})
        else:
            settings = (('command', gateway['command']), ('args', gateway.get('args', [])))
        for name, value in settings:
            command += ['-c', 'mcp_servers.stage.' + name + '=' + json.dumps(value)]
        command += ['-c', 'mcp_servers.stage.tool_timeout_sec=600']
        command += ['-c', 'mcp_servers.stage.enabled_tools=' + json.dumps(request.allowed_tools)]
        if request.approve_scoped_tools:
            # CLI dotted override keys split on dots without parsing quoted
            # TOML keys. Put tool names inside the parsed table value.
            policies=','.join(json.dumps(tool)+'={approval_mode="approve"}' for tool in request.allowed_tools)
            command += ['-c', 'mcp_servers.stage.tools={' + policies + '}']
    command += ['-']
    return command, env, request.prompt


# `_terminate` stops a process with its children, which it can reach only while the process leads its own group.
_OWN_GROUP = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}


def _terminate(proc):
    try:
        if os.name == 'nt':
            if proc.poll() is None:
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    finally:
        if os.name != 'nt':
            # The group can outlive its leader and keep inherited output pipes
            # open. Cancellation owns the entire stage process group.
            try:
                os.killpg(proc.pid,signal.SIGKILL)
            except OSError:
                pass


VERSION_ANSWER_SECONDS = 10


def codex_identity(config):
    """What the configured Codex command says it is: the `path` its first item resolves to and the `version` it
    reports, or the `reason` it reported none.

    `doctor` asks this so that its answer is what a start would find. The stored command
    itself is launched, as a start launches it, never the path it resolved to: the two can differ, as for a name
    that resolves to a Windows batch file."""
    command = _command(config)
    path = shutil.which(command[0])
    if path is None:
        version, reason = None, 'The configured Codex executable was not found: ' + command[0]
    else:
        version, reason = _reported_version(command, config)
    if version is None and os.path.dirname(command[0]) and not os.path.isabs(command[0]):
        reason += ' A start runs from another directory, so the path must be absolute.'
    return {'path': path, 'version': version, 'reason': reason}


def reported_version(config, stop=None):
    """The version the configured Codex command reports now and None, or None and the reason it reported none.

    Setting `stop`, a `threading.Event`, ends the asking early, as running out of time does."""
    try:
        command = _command(config)
    except ValueError as error:
        return None, 'No version was asked: ' + str(error)
    return _reported_version(command, config, stop)


def _reported_version(command, config, stop=None):
    """The version `command` reports for `--version` and None, or None and the reason it reported none.

    It is asked as a worker is launched, with the same environment, but where it can change nothing: it gets no input
    and a new empty directory, removed afterwards. One that has not exited after `VERSION_ANSWER_SECONDS`, or when
    `stop` is set, is stopped with its child processes."""
    with tempfile.TemporaryDirectory(prefix='generative-driver-doctor-') as empty:
        try:
            proc = subprocess.Popen([*command, '--version'], cwd=empty, env=_environment(config),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, encoding='utf-8', errors='replace', **_OWN_GROUP)
        except OSError as error:
            return None, f'Cannot start the configured Codex command: {error}'
        with proc:
            until = time.monotonic() + VERSION_ANSWER_SECONDS
            while True:
                try:
                    # Collecting the output may be taken up again after its time ran out.
                    answers = proc.communicate(timeout=max(0, until - time.monotonic()) if stop is None else .05)
                    break
                except subprocess.TimeoutExpired:
                    if stop is not None and stop.is_set():
                        _terminate(proc)
                        return None, 'The asking was stopped before the configured command answered `--version`.'
                    if time.monotonic() >= until:
                        _terminate(proc)
                        return None, ('The configured command gave no answer to `--version` in time and was stopped '
                                      f'after {VERSION_ANSWER_SECONDS} seconds.')
    first, other = ((text.splitlines() or [''])[0].strip() for text in answers)
    version = first.removeprefix('codex-cli ').strip() if first.startswith('codex-cli ') else ''
    if proc.returncode == 0 and version:
        return version, None
    printed = first or other
    return None, ('The configured command did not answer `--version` as the Codex CLI '
                  f'(exit status {proc.returncode}). '
                  + ('It printed: ' + printed[:200] if printed else 'It printed nothing.'))


def execute(request, config, cancel_event=None, on_event=None):
    """Execute exactly one fresh external session and retain its actual output.

    A gateway whose `transport` is streamable-http is started here, on loopback with a token of its own, for the
    session's lifetime; the session reaches it by URL. Raises RuntimeError if it does not start.

    A result that is not completed names its `cause`: runtime_unavailable, run_budget, cancelled,
    exit_error, output_limit, no_report or invalid_report.

    No version of the runtime is in the result: whoever launches workers asks the command (`reported_version`).

    `runtime_error` is the message of the runtime's last `error` or `turn.failed` event, as one line of at most
    500 characters, or None. An exit with an error gives it as the reason. Nothing is decided from its words."""
    gateway = request.gateway
    if gateway and gateway.get('transport') == 'streamable-http':
        from .device_mcp import HttpGateway, TOKEN_VARIABLE
        served = HttpGateway(gateway['command'], gateway.get('args', []))
        try:
            given = {**{k: v for k, v in gateway.items() if k != 'transport'}, 'url': served.url,
                     'bearer_token_env_var': TOKEN_VARIABLE, 'env': dict(served.env)}
            return execute(replace(request, gateway=given), config, cancel_event, on_event)
        finally:
            served.stop()
    runtime = config.get('runtime', 'codex')
    if runtime not in SUPPORTED_EXECUTORS:
        raise ValueError(f'Unsupported executor {runtime!r}')
    if runtime == 'codex' and not config.get('command'):
        # Never look the runtime up on PATH: whatever has that name there may be another program.
        return {'runtime': runtime, 'model': config.get('model'), 'provider': config.get('provider'), 'report': None,
                'usage': None, 'status': 'blocked', 'cause': 'runtime_unavailable', 'elapsed_seconds': 0,
                'reason': 'No Codex command is configured. Run `generative-driver configure --executor codex --command <path>`.'}
    launch = _replay_launch if runtime == 'replay' else _codex_launch
    command, env, prompt = launch(request, config)
    on_event = on_event or getattr(request, 'on_event', None)
    work = Path(request.workspace).resolve()
    transcript = work / '_agent_events.jsonl'
    stderr_path = work / '_agent_stderr.txt'
    result = {'runtime': runtime,
              'provider': config.get('provider') or ('openai' if runtime=='codex' else None), 'model': config.get('model'),
              'settings': {k: config[k] for k in ('reasoning_effort', 'max_turns') if k in config},
              'report': None, 'usage': None, 'runtime_error': None, 'transcript': str(transcript),
              'stderr': str(stderr_path),
              'boundary': 'fresh session; explicit workspace and configured tools; filesystem read and direct-device isolation unverified'}
    if runtime == 'replay':
        result.update(candidate_sha256=config['candidate_sha256'], boundary='replay of a saved candidate through the '
                      'assigned stage gateway; no language model; filesystem read and direct-device isolation unverified')
    started = time.monotonic()
    if os.name == 'nt':
        command = [sys.executable,str(Path(__file__).with_name('_windows_worker.py')),*command]
    try:
        proc = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', **_OWN_GROUP)
    except OSError as exc:
        service_log.caught(exc, step='launch')
        return {**result, 'status': 'blocked', 'cause': 'runtime_unavailable',
                'reason': 'Cannot start configured runtime: ' + str(exc), 'elapsed_seconds': 0}
    stop_reading = threading.Event()
    messages = queue.Queue(maxsize=_QUEUE_MAX)
    def reader(stream, channel):
        def put(item):
            while not stop_reading.is_set():
                try:
                    messages.put(item, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False
        try:
            while not stop_reading.is_set():
                chunk = stream.readline(_CHUNK_BYTES)
                if not chunk:
                    break
                if not put((channel, chunk)):
                    return
        except (OSError, ValueError):
            pass
        finally:
            put((channel, None))
    text_parts = []
    done = set()
    outcome = None
    launch_error = None
    size = 0
    out_buf = []
    def handle_stdout_line(line, transcript_file):
        nonlocal launch_error
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict):
            event = {'type': 'unparsed_stdout', 'text': line.rstrip()}
        transcript_file.write(json.dumps(event) + '\n')
        transcript_file.flush()
        if on_event:
            on_event(event)
        if event.get('type') == 'generative_driver.runtime_start_failed' and isinstance(event.get('error'), str):
            launch_error = event['error']
        if event.get('type') == 'turn.completed' and isinstance(event.get('usage'), dict):
            usage = event['usage']
            result['usage'] = {key: usage.get(key) for key in ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens')}
        kind = event.get('type')
        said = event if kind == 'error' else event.get('error') if kind == 'turn.failed' else None
        if isinstance(said, dict) and isinstance(said.get('message'), str):
            result['runtime_error'] = ' '.join(said['message'].split())[:_RUNTIME_ERROR_MAX] or result['runtime_error']
        item = event.get('item')
        if (isinstance(item, dict) and item.get('type') == 'agent_message'
                and event.get('type') == 'item.completed' and isinstance(item.get('text'), str)):
            text_parts.append(item['text'])
    def writer():
        try:
            for offset in range(0, len(prompt), _CHUNK_BYTES):
                if stop_reading.is_set():
                    break
                proc.stdin.write(prompt[offset:offset + _CHUNK_BYTES])
                proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError, ValueError):
                proc.stdin.close()
    io_threads = []
    terminated = False
    exited_cleanly = False
    try:
        for channel, stream in (('out', proc.stdout), ('err', proc.stderr)):
            t = threading.Thread(target=reader, args=(stream, channel), daemon=True)
            t.start()
            io_threads.append((t, stream))
        prompt_writer = threading.Thread(target=writer, daemon=True)
        prompt_writer.start()
        io_threads.append((prompt_writer, proc.stdin))
        with transcript.open('w', encoding='utf-8') as transcript_file, stderr_path.open('w', encoding='utf-8') as stderr_file:
            while len(done) < 2 or proc.poll() is None:
                if cancel_event and cancel_event.is_set():
                    outcome = ('cancelled', 'Run cancelled; external worker stopped', 'cancelled')
                    stop_reading.set()
                    terminated = True
                    _terminate(proc)
                    break
                if time.monotonic() - started > request.budget_seconds:
                    outcome = ('blocked', 'Stage exhausted the remaining run time budget', 'run_budget')
                    stop_reading.set()
                    terminated = True
                    _terminate(proc)
                    break
                try:
                    channel, chunk = messages.get(timeout=0.1)
                except queue.Empty:
                    continue
                if chunk is None:
                    if channel == 'out' and out_buf:
                        handle_stdout_line(''.join(out_buf), transcript_file)
                        out_buf.clear()
                    done.add(channel)
                    continue
                size += len(chunk.encode('utf-8', errors='replace'))
                if size > OUTPUT_LIMIT_BYTES:
                    outcome = ('failed', 'External worker output exceeded 32 MiB', 'output_limit')
                    stop_reading.set()
                    terminated = True
                    _terminate(proc)
                    break
                if channel == 'err':
                    stderr_file.write(chunk)
                    stderr_file.flush()
                    continue
                out_buf.append(chunk)
                if chunk.endswith('\n'):
                    handle_stdout_line(''.join(out_buf), transcript_file)
                    out_buf.clear()
        result.update(exit_code=proc.wait(), elapsed_seconds=time.monotonic() - started)
        exited_cleanly = outcome is None and len(done) == 2
    finally:
        stop_reading.set()
        if proc.poll() is None:
            _terminate(proc)
        elif os.name != 'nt' and not terminated and (not exited_cleanly or len(done) < 2):
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
        for t, pipe in io_threads:
            t.join(timeout=1.0)
            if not t.is_alive() and pipe is not None:
                with contextlib.suppress(OSError, ValueError):
                    pipe.close()
    if outcome:
        return {**result, 'status': outcome[0], 'reason': outcome[1], 'cause': outcome[2]}
    if launch_error is not None:
        # The Windows wrapper caught the launch's exception in its own process and reported the message alone.
        service_log.caught(OSError(launch_error), step='launch')
        return {**result, 'status': 'blocked', 'cause': 'runtime_unavailable', 'reason': 'Cannot start configured runtime: ' + launch_error}
    for text in reversed(text_parts):
        try:
            candidate = json.loads(text)
            if isinstance(candidate, dict) and candidate.get('status') in ('completed', 'blocked', 'failed', 'needs_revision'):
                result['report'] = candidate
                break
        except ValueError:
            pass
    result['final_text'] = text_parts[-1] if text_parts else ''
    if result['exit_code']:
        said = result['runtime_error']
        return {**result, 'status': 'failed', 'cause': 'exit_error', 'reason': 'Configured runtime exited with an error'
                + (': ' + said if said else '; inspect retained stderr')}
    if request.report_required and result['report'] is None:
        return {**result, 'status': 'failed', 'cause': 'no_report', 'reason': 'Runtime did not produce a structured stage report'}
    if request.report_required and not validate_report(result['report']):
        return {**result, 'status':'failed','cause':'invalid_report','reason':'Runtime report does not match the stage report schema'}
    return {**result, 'status': 'completed'}
