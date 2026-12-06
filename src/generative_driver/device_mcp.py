"""Serve tools over MCP with the installed MCP SDK, on standard input and output or over Streamable HTTP
(docs/features/package-format/03-package.md, Behaviour 03-B13; .scratch/serve-over-http/spec.md).

`serve_tools` is the server of every tool the kit serves. Run as a module, this serves the generated tools of one
reuse assignment, which it reaches through the configurator's gateway; `generative-driver serve` is the one way to
serve a package to an agent."""
import argparse
import asyncio
import hmac
import json
import threading


GRACE_SECONDS = 10


def _guarded(app, token, stopping):
    """`app` behind two checks on every HTTP request: once `stopping` holds a signal the request is answered 503, and
    with a `token` a request without `Authorization: Bearer <token>` is answered 401. Neither reaches the server. The
    lifespan of `app` passes through."""
    expected = token and ('Bearer ' + token).encode('utf-8')

    async def guarded(scope, receive, send):
        if scope['type'] == 'http' and stopping:
            await send({'type': 'http.response.start', 'status': 503,
                        'headers': [(b'content-type', b'text/plain; charset=utf-8')]})
            await send({'type': 'http.response.body', 'body': b'The server is stopping\n'})
            return
        if scope['type'] == 'http' and expected:
            given = b''.join(value for key, value in scope['headers'] if key.lower() == b'authorization')
            if not hmac.compare_digest(given, expected):
                await send({'type': 'http.response.start', 'status': 401,
                            'headers': [(b'content-type', b'text/plain; charset=utf-8'),
                                        (b'www-authenticate', b'Bearer')]})
                await send({'type': 'http.response.body', 'body': b'A bearer token is required\n'})
                return
        await app(scope, receive, send)
    return guarded


async def _serve_http(server, host, port, token, path, on_listening, stopping):
    import uvicorn
    app = server.streamable_http_app(streamable_http_path=path, host=host)
    app = _guarded(app, token, stopping)
    # A peer that holds a request or stream open cannot keep the command from its close: after the grace period the
    # server cancels what is left, which cancels a call still waiting in the session (03-B10), and serve then waits
    # for any device call already running before it closes.
    web = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level='warning', lifespan='on',
                                        timeout_graceful_shutdown=GRACE_SECONDS))

    async def announce():
        while not web.started:
            await asyncio.sleep(0.05)
        if stopping:
            # A stop that came before the web server took the signals over.
            web.should_exit = True
            return
        if on_listening is None:
            return
        bound = web.servers[0].sockets[0].getsockname()[1]
        shown = '[' + host + ']' if ':' in host else host
        on_listening('http://' + shown + ':' + str(bound) + path)
    announcing = asyncio.ensure_future(announce())
    try:
        await web.serve()
    except SystemExit:
        # uvicorn says why on standard error and ends with SystemExit when it cannot listen.
        raise OSError('could not listen on ' + host + ' port ' + str(port)) from None
    finally:
        announcing.cancel()


def serve_tools(name, tools, invoke=None, *, http=None):
    """Serve `tools` as the MCP server `name` until the transport ends. With `http` None the transport is standard
    input and output, which ends when the client closes the input. Otherwise `http` is a mapping of `host`, `port`,
    `token` (None for no check) and, optionally, `path` (default `/mcp`), `on_listening`, called with the URL once
    the server listens, and `stopping`, a list a signal handler appends to: when it is not empty once the server
    has taken the signals over, the server stops at once; the server then speaks Streamable HTTP until the process gets SIGINT or SIGTERM."""
    from mcp import MCPError
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, ListToolsResult, CallToolResult, TextContent, INVALID_PARAMS
    from .tool_adapter import ToolAdapter
    adapter = ToolAdapter(tools, invoke)
    names = {tool['name'] for tool in adapter.tools}

    async def list_tools(context, params):
        return ListToolsResult(tools=[Tool(**definition) for definition in tools])

    async def call_tool(context, params):
        if params.name not in names:
            raise MCPError(INVALID_PARAMS, 'Unknown tool: '+params.name)
        cancel = threading.Event()
        try:
            result = await asyncio.to_thread(adapter.invoke, params.name,
                {} if params.arguments is None else params.arguments, cancel=cancel)
        except asyncio.CancelledError:
            cancel.set()
            raise
        return CallToolResult(content=[TextContent(type='text', text=json.dumps(result, allow_nan=False))],
                              structured_content=result, is_error=not result.get('ok', True))

    server = Server(name, on_list_tools=list_tools,
                    on_call_tool=call_tool if invoke is not None else None)

    async def run():
        async with stdio_server() as streams:
            await server.run(*streams, server.create_initialization_options())
    if http is None:
        asyncio.run(run())
    else:
        asyncio.run(_serve_http(server, http['host'], http['port'], http.get('token'), http.get('path', '/mcp'),
                                http.get('on_listening'), http.get('stopping', [])))


def main():
    parser = argparse.ArgumentParser(description='The generated tools of one reuse assignment, served over MCP')
    # Neither is required of the parser, so that an option it does not know is refused as one.
    parser.add_argument('--run')
    parser.add_argument('--assignment')
    parser.add_argument('--home')
    args = parser.parse_args()
    if not args.run or not args.assignment:
        parser.error('--run and --assignment are required')
    from .client import call
    from .tool_adapter import failure
    identity = {'run_id': args.run, 'assignment_id': args.assignment}
    catalog = call('mcp_tools', identity, args.home, autostart=False)
    if not catalog.get('ok'):
        parser.error(catalog.get('reason', 'Inactive MCP assignment'))

    def invoke_assigned(name, arguments, *, cancel=None, request_id=None):
        from .sdk import _call_with_cancellation
        result = _call_with_cancellation('mcp_tool',
            {**identity, 'name': name, 'arguments': arguments, 'request_id': request_id},
            args.home, cancel=cancel, cancel_method='mcp_cancel',
            cancel_params={**identity, 'request_id': request_id})
        if result.get('schema') == 'driver-result/1':
            return result
        return failure(name, 'managed_execution_failed', result.get('reason', 'Managed execution failed'), 'host')
    serve_tools(catalog['server'], catalog['tools'], invoke_assigned)


if __name__ == '__main__':
    main()
