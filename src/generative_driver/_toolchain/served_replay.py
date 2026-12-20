"""The probe record of a package, replayed through the server a package is served by
(serve-over-http, verified serving, interface 1, in `.scratch/resolved.md`).

The emit check already replays the probe on the runtime's engine in its own process. This replays the same samples
through what an agent reaches: the package's tools on a Streamable HTTP server on the loopback (`device_mcp`), called
by the MCP SDK's HTTP client, each call checked by the tool adapter and run in the child runtime
(`interface_runtime.child`) on a checked copy of the package, with that sample's recorded transactions in place of a
device. Each sample's result must be the probe's. Replay shows consistency with recorded exchanges; it is no new
observation of a device."""
import asyncio
import json
import secrets
import threading

# What a served sample must reproduce of the probe's result for it.
COMPARED = ('ok', 'outputs', 'transcript')


def _not_run(reason):
    return {'status': 'not_run', 'reason': reason, 'samples': 0}


def _failed(reason, samples=0):
    return {'status': 'failed', 'reason': reason, 'samples': samples}


def _per_sample(model, probe):
    """The probe's transactions split by sample, as the engine consumes them, or None when the engine does not
    consume them all."""
    from interface_runtime.engine import execute
    from interface_runtime.evidence import RecordingFactory, ReplayFactory
    player = ReplayFactory({'schema': 'interface-replay/1', 'transactions': probe['transactions']})
    split = []
    for _ in probe['results']:
        recorder = RecordingFactory(player)
        execute(model, probe['operation'], probe['parameters'], allow_effects=probe['allow_effects'],
                transport_factory=recorder, delay_fn=lambda seconds: None)
        split.append(probe['transactions'][player.position - len(recorder.transactions):player.position])
    return split if player.exhausted() else None


def _serve(catalog, invoke, token):
    """Start the package's server on a thread of its own: (its URL, the event that stops it, the thread)."""
    from ..device_mcp import serve_tools
    listening, stop, failed = [], threading.Event(), []

    def run():
        try:
            serve_tools(catalog['server'], catalog['tools'], invoke, http={
                'host': '127.0.0.1', 'port': 0, 'token': token, 'on_listening': listening.append, 'stop': stop})
        except BaseException as error:  # the caller reports it as this replay's failure
            failed.append(error)
    thread = threading.Thread(target=run, name='served-replay', daemon=True)
    thread.start()
    while not listening and not failed and thread.is_alive():
        thread.join(0.05)
    if not listening:
        stop.set()
        raise OSError('the served replay could not listen: ' + (repr(failed[0]) if failed else 'server ended'))
    return listening[0], stop, thread


async def _call_all(url, token, tool, calls):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client
    replies = []
    async with create_mcp_http_client(headers={'Authorization': 'Bearer ' + token}) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                listed = {each.name for each in (await session.list_tools()).tools}
                if tool not in listed:
                    raise LookupError('the server lists no tool ' + tool)
                for arguments in calls:
                    reply = await session.call_tool(tool, arguments)
                    replies.append(reply.structured_content)
    return replies


def served_replay(package, checked, probe):
    """The served replay of `probe` for the package in the folder `package`, a checked copy whose check is `checked`:
    {status: passed, failed or not_run, reason (None when passed), samples (the number served)}. A probe the served
    path cannot reproduce is `not_run` with the reason, never passed."""
    from interface_runtime.catalog import render_mcp
    from interface_runtime.evidence import _comparable_results
    from interface_runtime.package import the_driver
    from ..tool_adapter import failure
    from .interface import run_child
    model = the_driver(checked)[1]
    operation = probe['operation']
    if model['channel'].get('resets_on_open'):
        return _not_run('the channel resets the device when it opens, so the probe kept one connection for every '
                        'sample, and each served call opens its own')
    if model['operations'][operation].get('preconditions'):
        return _not_run('operation ' + operation + ' has preconditions, whose observations the probe does not record')
    try:
        split = _per_sample(model, probe)
    except (ValueError, TypeError, KeyError, OSError) as error:
        return _failed('the probe could not be split by sample: ' + str(error))
    if split is None:
        return _failed('the engine did not consume the probe\'s transactions')
    catalog = render_mcp(checked['drivers'])
    [tool] = [name for name, entry in catalog['operations'].items() if entry['operation'] == operation]
    grants = [grant for grant in probe['allow_effects'] if grant != 'read']
    queue = list(split)

    def invoke(name, arguments, *, cancel=None, request_id=None):
        if name != tool or not queue:
            return failure(name, 'replay_mismatch', 'the served replay has no recorded sample for this call', 'host')
        transactions = queue.pop(0)
        done = run_child(package, operation, arguments, None, grants,
                         replay={'schema': 'interface-replay/1', 'transactions': transactions})
        result = done['stdout_json']
        if type(result) is not dict:
            return failure(operation, done['error_code'] or 'package_output', done['error_message'] or '', 'host')
        return result
    token = secrets.token_urlsafe(32)
    try:
        url, stop, thread = _serve(catalog, invoke, token)
    except OSError as error:
        return _failed(str(error))
    try:
        calls = [{**probe['parameters'], '_request_id': 'served-replay-' + str(index)}
                 for index in range(len(split))]
        replies = asyncio.run(_call_all(url, token, tool, calls))
    except Exception as error:
        return _failed('the served replay ended early: ' + type(error).__name__ + ': ' + str(error))
    finally:
        stop.set()
        thread.join(30)
    expected = _comparable_results(probe['results'])
    for index, (reply, recorded) in enumerate(zip(replies, expected), 1):
        if type(reply) is not dict:
            return _failed('sample ' + str(index) + ' came back without a structured result', index)
        got = {key: reply.get(key) for key in COMPARED}
        want = {key: recorded.get(key) for key in COMPARED}
        if got != want:
            differing = [key for key in COMPARED if got[key] != want[key]]
            return _failed('sample ' + str(index) + ' differs from the probe in ' + ', '.join(differing) + ': '
                           + json.dumps({key: got[key] for key in differing}, sort_keys=True)[:500], index)
    return {'status': 'passed', 'reason': None, 'samples': len(replies)}
