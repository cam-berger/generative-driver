# The served HTTP server earns the driver's evidence

Status: done (Cameron chose "same evidence pipeline as the driver", 2026-12-06)

Seams: package/runtime (emit check), configurator/workers (fresh reuse gateway), CLI/MCP (`serve`).

## What the evidence covers today

| Layer a tool call passes through | `serve` (stdio or HTTP) | Fresh reuse | Emit check |
| --- | --- | --- | --- |
| Catalog (`mcp.json`, `render_mcp`) | yes | yes (rendered again from the package) | bytes compared with the renderer |
| `ToolAdapter` (input and output schemas, `_request_id`) | yes | yes | no |
| MCP transport | stdio or Streamable HTTP | stdio, gateway module | no |
| Grants and invocation journal (`DeviceAccess._invocation`) | managed session | run assignment | no |
| Child runtime (`run_child` → `execute_package` → `PackageSession`) | yes | yes | no: replays `run_samples` on the engine in process |
| Device | operator binding | run binding, live | recorded transactions |

The verdict is earned by fresh reuse (live) and the emit replay (recorded). Neither runs the HTTP transport, and the emit
replay runs none of the served path above the engine.

## Interfaces

1. **Served replay at emit.** `emit_check` also replays the probe record through the served path: the package's tools on
   a Streamable HTTP server (`device_mcp.serve_tools`, loopback, port 0, a fresh bearer token), called by the SDK's
   HTTP client, each call running in the child runtime (`interface_runtime.child`) over a checked copy with the
   sample's recorded transactions. Each sample's `driver-result/1` outputs, `ok` and transcript must equal the probe's
   result for that sample. The result gains `served_replay` with `status` (`passed`, `failed` or `not_run`) and a
   reason, and a failed one fails the check. A replay the served path cannot reproduce from the probe is
   `not_run`, named, never a pass:
   - the probe's channel declares `resets_on_open` (the probe kept one connection; a served call opens its own);
   - the probe's operation has preconditions (the probe holds no exchanges for their observations).
2. **Fresh reuse over HTTP.** The configurator marks the reuse gateway `streamable-http`; the worker launch
   (`agents.execute`) starts it as a Streamable HTTP server on loopback with a
   per-assignment bearer token and gives Codex `mcp_servers.stage.url` and `bearer_token_env_var` instead of a command.
   The verdict's live operations then pass through the same HTTP transport, adapter and child runtime as `serve`.
3. `docs/extending-drivers-and-mcp.md` says which layers each check covers. The package README is rendered before the
   served replay runs, so it states nothing about it.

## Not covered, said plainly

- Formal proofs: none in this repository, for the driver or the server.
- `serve`'s managed-session bookkeeping is the service's; reuse exercises the run-assignment twin of it, not the same
  function.
