# Serve a package over Streamable HTTP, with client entries

Status: resolved

Seams: CLI/MCP (`generative-driver serve`, `device_mcp.serve_tools`), package (`README.md` renderer).

## Problem

- `serve` speaks MCP on standard input and output only. Codex starts it that way and works, but Open WebUI
  (0.6.31+) connects only to a Streamable HTTP URL and runs no command, so a package could reach it only through a
  bridge such as mcpo.
- Nothing gave a user an entry to paste into a client: no Codex `config.toml` table, no Open WebUI URL. Codex's
  default `startup_timeout_sec` of 10 is short for a command that opens a session, and may start the configurator,
  before it answers `initialize`.
- Not a problem: the server is the official MCP Python SDK's (mcp 2.x, where FastMCP is now `MCPServer`). It uses the
  low-level `Server` because a package's tools are data with their own JSON schemas; `MCPServer`'s decorators derive
  schemas from Python signatures, which a package of data has none of (ADR 0010). Clients cannot tell the two apart.

## Interfaces

1. `serve` takes `--transport stdio|streamable-http` (default `stdio`), `--host` (default `127.0.0.1`), `--port`
   (default 8000, 0 for a free port) and `--token-env NAME`. With `streamable-http` it opens the same one session and
   serves the same tools at `http://HOST:PORT/mcp`, written to standard error as `serving URL`.
2. Any host other than the loopback is refused before a session opens unless `--token-env` names a variable with a
   value; then every request needs `Authorization: Bearer <token>` and is otherwise answered 401.
3. Over HTTP the command ends on SIGINT or SIGTERM (Windows: Ctrl+C; SIGTERM there ends the process at once), lets a running call end and makes the one close.
   A server that cannot listen closes its session and exits 1.
4. A package's `README.md` gains "Use from an MCP client": a Codex `[mcp_servers.<server>]` table with
   `startup_timeout_sec = 30`, and the Open WebUI command and URL, including Docker's `host.docker.internal`.

## Behaviours (tests/test_serve_http.py)

- H1: over HTTP the server is named after the driver, lists the tools of `mcp.json`, a read returns its
  `driver-result/1` and a write without its grant is refused naming the grant.
- H2: a second client is served through the same session; SIGINT ends the server and the session is closed.
- H3: with a token, a request without it or with a wrong one is 401 and one with it is served; SIGTERM ends it; the
  token never appears on standard error.
- H4: another host without a token, an unset or blank token variable and a port out of range are refused with no
  session; a port in use closes the session and exits 1.
- H5: the README's Codex entry is TOML naming the server and a command `serve` accepts.

## Not done

- No OAuth: Codex and Open WebUI both send a static bearer token, which covers a single operator.
- No SSE transport: deprecated in MCP and not accepted by Open WebUI.
- The configurator's reuse gateway (`python -m generative_driver.device_mcp --run ...`) stays on standard input and
  output.
