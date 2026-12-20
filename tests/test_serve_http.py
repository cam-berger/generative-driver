"""`generative-driver serve PACKAGE --binding JSON --transport streamable-http` serves the same tools over Streamable
HTTP, for a client that connects to a URL, such as Open WebUI (serve-over-http, in `.scratch/resolved.md`, Behaviours
H1 to H4).

The command runs as a child process; the test speaks to it as the SDK's Streamable HTTP client does. The device is a
scripted one on a local socket and packages are emitted from invented models with replayed evidence. No model runs
and nothing here is physical evidence."""
import asyncio
import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from package_env import package_env

from test_device_sessions import demonstration_device
from test_package_data import samp1
from test_package_tools import mcp_of, served, three_operations
from test_serve import SESSION, ServeCase, arguments

URL = re.compile(r'serving (http://\S+)')
TOKEN = 'a-token-for-this-test-only'


class HttpChild:
    """The command as a child process serving over Streamable HTTP, with what it writes to standard error."""

    def __init__(self, given, environment=None):
        self.process = subprocess.Popen([sys.executable, *given], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                        env={**os.environ, **package_env(), **(environment or {})})
        self.errors, self.output = [], []
        self._readers = [threading.Thread(target=self._read, args=(stream, lines), daemon=True)
                         for stream, lines in ((self.process.stderr, self.errors), (self.process.stdout, self.output))]
        for reader in self._readers:
            reader.start()

    @staticmethod
    def _read(stream, lines):
        for line in iter(stream.readline, ''):
            lines.append(line)

    def found(self, pattern, timeout=60):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            match = pattern.search(''.join(self.errors))
            if match:
                return match.group(1)
            if self.process.poll() is not None:
                break
            time.sleep(.02)
        raise AssertionError('the command did not write ' + pattern.pattern + '; standard error: '
                             + ''.join(self.errors))

    def stop(self, number=signal.SIGINT, timeout=60):
        """The exit status and the standard error once the command ended on the signal `number`."""
        self.process.send_signal(number)
        status = self.process.wait(timeout)
        for reader in self._readers:
            reader.join(10)
        for stream in (self.process.stdout, self.process.stderr):
            with contextlib.suppress(OSError, ValueError):
                stream.close()
        return status, ''.join(self.errors)


def http(home, package, binding, *effects, host='127.0.0.1', port=0, token_env=None):
    given = arguments(home, package, binding, *effects) + ['--transport', 'streamable-http', '--host', host,
                                                          '--port', str(port)]
    return given + (['--token-env', token_env] if token_env else [])


async def talk(url, token=None, call=None):
    """What a client of `url` sees: (the server's name, the tools it lists, the reply to `call` or None)."""
    headers = {'Authorization': 'Bearer ' + token} if token else None
    async with create_mcp_http_client(headers=headers) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                announced = await session.initialize()
                tools = (await session.list_tools()).tools
                reply = await session.call_tool(call, {}) if call else None
    return announced.server_info.name, tools, reply


class HttpCase(ServeCase):
    def child(self, *given, environment=None):
        child = HttpChild(given, environment)
        self.addCleanup(lambda: child.process.poll() is None and child.process.kill())
        return child


@unittest.skipIf(os.name == 'nt', 'the child is stopped with SIGINT or SIGTERM, which Windows does not deliver')
class ServingOverHttpTests(HttpCase):
    def test_H1_serve_over_streamable_http_lists_the_tools_of_mcp_json_and_a_read_returns_its_driver_result(self):
        state = {'writes': 0}
        package = self.package(three_operations())
        with demonstration_device(state) as binding:
            child = self.child(*http(self.home, package, binding))
            session = child.found(SESSION)
            url = child.found(URL)
            self.assertRegex(url, r'^http://127\.0\.0\.1:\d+/mcp$')
            name, tools, reply = asyncio.run(talk(url, call='samp1_measure'))
            # H2: a second client, after the first is gone, is served through the same session.
            again = asyncio.run(talk(url, call='samp1_measure'))[2]
            status, errors = child.stop()
        self.assertEqual(name, 'samp1')
        self.assertEqual([served(tool) for tool in tools], mcp_of(package)['tools'])
        for each in (reply, again):
            self.assertFalse(each.is_error, each)
            result = each.structured_content
            self.assertEqual((result['schema'], result['ok'], result['outputs'], result['session_id']),
                             ('driver-result/1', True, {'temperature': 21.5}, session), result)
        self.assertEqual(state.get('measurements'), 2)
        # H2: the signal ends the server and the one close frees the binding.
        self.assertEqual(status, 0, errors)
        self.assertEqual(self.service('device_status', session_id=session)['status'], 'closed')
        self.assertEqual(''.join(child.output), '')

    def test_H1_a_write_is_refused_over_http_naming_the_missing_grant(self):
        from test_serve import writing_model
        state = {'writes': 0}
        package = self.package(writing_model())
        with demonstration_device(state) as binding:
            child = self.child(*http(self.home, package, binding))
            url = child.found(URL)

            async def write():
                async with streamable_http_client(url) as streams:
                    async with ClientSession(streams[0], streams[1]) as session:
                        await session.initialize()
                        return await session.call_tool('samp1_set_level', {'level': 3, '_request_id': 'refused-write'})
            reply = asyncio.run(write())
            status, errors = child.stop()
        self.assertTrue(reply.is_error)
        self.assertIn('--allow-effect write', reply.structured_content['error']['message'])
        self.assertEqual(state['writes'], 0)
        self.assertEqual(status, 0, errors)

    def test_H2_a_peer_that_holds_a_request_open_does_not_keep_the_command_from_its_close(self):
        from generative_driver.device_mcp import GRACE_SECONDS
        package = self.package(samp1())
        with demonstration_device() as binding:
            child = self.child(*http(self.home, package, binding))
            session = child.found(SESSION)
            host, port = re.match(r'http://([^:]+):(\d+)/', child.found(URL)).groups()
            with socket.create_connection((host, int(port)), timeout=30) as held:
                # A request whose body never comes.
                held.sendall(b'POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n'
                             b'Accept: application/json, text/event-stream\r\nContent-Length: 1000\r\n\r\n{')
                time.sleep(.5)
                started = time.monotonic()
                status, errors = child.stop(timeout=GRACE_SECONDS + 30)
                took = time.monotonic() - started
        self.assertEqual(status, 0, errors)
        self.assertLess(took, GRACE_SECONDS + 15)
        self.assertEqual(self.service('device_status', session_id=session)['status'], 'closed')

    def test_H3_with_a_token_a_request_without_it_is_refused_401_and_one_with_it_is_served(self):
        package = self.package(samp1())
        with demonstration_device() as binding:
            child = self.child(*http(self.home, package, binding, token_env='GD_TEST_TOKEN'),
                               environment={'GD_TEST_TOKEN': TOKEN})
            url = child.found(URL)
            for given in (None, 'Bearer wrong', TOKEN):
                headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
                if given:
                    headers['Authorization'] = given
                request = urllib.request.Request(url, method='POST', headers=headers, data=json.dumps(
                    {'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}).encode())
                with self.subTest(given=given), self.assertRaises(urllib.error.HTTPError) as refused:
                    urllib.request.urlopen(request, timeout=30)
                self.assertEqual(refused.exception.code, 401)
            name = asyncio.run(talk(url, token=TOKEN))[0]
            self.assertEqual(name, 'samp1')
            # SIGTERM ends the server as SIGINT does, and the token never appears in what the command writes.
            status, errors = child.stop(signal.SIGTERM)
        self.assertEqual(status, 0, errors)
        self.assertNotIn(TOKEN, errors)


class RefusingOverHttpTests(HttpCase):
    def refused(self, given, environment=None):
        done = subprocess.run([sys.executable, *given], input='', capture_output=True, text=True, encoding='utf-8',
                              timeout=120, env={**os.environ, **package_env(), **(environment or {})})
        self.assertEqual(done.stdout, '')
        return done.returncode, done.stderr

    def test_H4_serve_refuses_a_host_beyond_the_loopback_without_a_token_and_a_token_variable_without_a_value(self):
        state = {'writes': 0}
        package = self.package(samp1())
        with demonstration_device(state) as binding:
            cases = {
                'another host without a token': (
                    http(self.home, package, binding, host='0.0.0.0'), {}, 'needs --token-env'),
                'a token variable that is not set': (
                    http(self.home, package, binding, token_env='GD_TEST_UNSET'), {}, 'GD_TEST_UNSET'),
                'a token variable that is blank': (
                    http(self.home, package, binding, token_env='GD_TEST_BLANK'), {'GD_TEST_BLANK': ' '},
                    'GD_TEST_BLANK'),
                'a port out of range': (http(self.home, package, binding, port=70000), {}, 'port'),
            }
            os.environ.pop('GD_TEST_UNSET', None)
            for case, (given, environment, reason) in cases.items():
                with self.subTest(case):
                    status, errors = self.refused(given, environment)
                    self.assertNotEqual(status, 0)
                    self.assertIn(reason, errors)
                    self.assertNotRegex(errors, SESSION)
        self.assertEqual(state.get('connections', 0), 0, 'a refused command opened a transport')

    def test_H4_a_server_that_cannot_listen_closes_its_session_and_exits_non_zero(self):
        package = self.package(samp1())
        with contextlib.closing(socket.socket()) as taken, demonstration_device() as binding:
            if os.name == 'nt':
                # uvicorn binds with SO_REUSEADDR, which on Windows shares a port no socket holds exclusively.
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            taken.bind(('127.0.0.1', 0))
            taken.listen()
            status, errors = self.refused(http(self.home, package, binding, port=taken.getsockname()[1]))
        self.assertEqual(status, 1, errors)
        self.assertIn('could not listen on 127.0.0.1 port', errors)
        [session] = SESSION.findall(errors)
        self.assertEqual(self.service('device_status', session_id=session)['status'], 'closed')


@unittest.skipIf(os.name == 'nt', 'Windows does not deliver SIGTERM to a handler')
class StartupSignalTests(unittest.TestCase):
    def test_H2_a_signal_before_the_server_listens_ends_the_command_without_serving_and_closes_the_session(self):
        from unittest import mock
        from generative_driver import serve as command
        closed, served = [], []

        class Driver:
            session_id = '0' * 32

            def close(self):
                closed.append(True)
                return {'ok': True, 'status': 'closed'}

        def described(driver):
            signal.raise_signal(signal.SIGTERM)
            return {'server': 'samp1', 'tools': [], 'operations': {}}
        before = {each: signal.getsignal(each) for each in (signal.SIGINT, signal.SIGTERM)}
        self.addCleanup(lambda: [signal.signal(each, handler) for each, handler in before.items()])
        with mock.patch.object(command, '_session', return_value=(Driver(), {'channel': {}})), \
                mock.patch.object(command, '_tools', described), \
                mock.patch('generative_driver.device_mcp.serve_tools', lambda *a, **k: served.append(a)):
            status = command.serve('package', '{}', transport='streamable-http', port=0)
        self.assertEqual((status, served, closed), (0, [], [True]))

    def test_H2_a_stop_kept_before_the_web_server_takes_the_signals_ends_it_once_it_listens(self):
        from generative_driver.device_mcp import serve_tools
        listening, ended = [], threading.Event()

        def run():
            serve_tools('samp1', [], lambda *a, **k: {}, http={
                'host': '127.0.0.1', 'port': 0, 'token': None, 'on_listening': listening.append,
                'stopping': [signal.SIGTERM]})
            ended.set()
        # Off the main thread uvicorn takes no signals, so only the kept stop can end the server.
        threading.Thread(target=run, daemon=True).start()
        self.assertTrue(ended.wait(30), 'the server went on serving after a kept stop')
        self.assertEqual(listening, [])

    def test_H2_a_request_that_comes_after_a_kept_stop_is_refused_before_it_reaches_a_tool(self):
        from generative_driver.device_mcp import _guarded
        reached, sent = [], []

        async def app(scope, receive, send):
            reached.append(scope['type'])

        async def send(message):
            sent.append(message)
        guarded = _guarded(app, None, [signal.SIGTERM])
        asyncio.run(guarded({'type': 'http', 'headers': []}, None, send))
        asyncio.run(guarded({'type': 'lifespan'}, None, send))
        self.assertEqual(sent[0]['status'], 503)
        self.assertEqual(reached, ['lifespan'])


class ClientEntryTests(HttpCase):
    def test_H5_the_codex_entry_in_a_package_readme_is_toml_naming_the_server_and_a_command_serve_accepts(self):
        import tomllib
        package = self.package(samp1())
        text = (package / 'README.md').read_text(encoding='utf-8')
        [entry] = re.findall(r'```toml\n(.*?)```', text, re.S)
        server = tomllib.loads(entry)['mcp_servers']
        self.assertEqual(list(server), ['samp1'])
        self.assertEqual(server['samp1']['command'], 'generative-driver')
        args = server['samp1']['args']
        self.assertEqual(args[:2], ['serve', 'PACKAGE'])
        self.assertGreater(server['samp1']['startup_timeout_sec'], 10)
        # The binding is the channel's form, with placeholders the operator replaces.
        self.assertEqual(args[2], '--binding')
        self.assertIn('"host"', args[3])
        self.assertIn('http://host.docker.internal:8000/mcp', text)


if __name__ == '__main__':
    unittest.main()
