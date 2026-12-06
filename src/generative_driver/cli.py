"""Installed developer command line."""
import argparse
import json
import sys
from pathlib import Path
from .setup import PROGRAMS, configure, configure_program, doctor, integration_assets


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="generative-driver")
    parser.add_argument("--home", help="Configurator state directory")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("doctor", help="Check installation and optional tools")
    check.add_argument("--json", action="store_true")
    config = commands.add_parser("configure", help="Configure an already authenticated Codex runtime")
    config.add_argument("--executor", choices=["codex"], required=True)
    config.add_argument("--command", dest="executable", required=True)
    config.add_argument("--argument", action="append", default=[])
    config.add_argument("--model")
    config.add_argument("--provider")
    config.add_argument("--reasoning-effort", help="Codex model reasoning setting")
    program = commands.add_parser("configure-program", help="Save the command of a program a tool starts")
    program.add_argument("--program", choices=list(PROGRAMS), required=True)
    program.add_argument("--command", dest="executable", metavar="PATH", required=True)
    program.add_argument("--argument", action="append", default=[], metavar="ARG")
    setup = commands.add_parser("setup", help="Generate a Codex plugin using this installation")
    setup.add_argument("--host", choices=["codex"], required=True)
    setup.add_argument("--output", required=True)
    service = commands.add_parser("service", help="Manage the independent background configurator")
    service.add_argument("action", choices=["start", "status", "stop"])
    commands.add_parser("smoke", help="Run one whole run through a service of its own, with a scripted worker and a "
                                      "stand-in device; no model, Codex or hardware")
    dashboard = commands.add_parser("dashboard", help="Watch one run's stages and logs in a local browser")
    dashboard.add_argument("run_id")
    dashboard.add_argument("--port", type=int, default=0, help="Local port; default selects an available port")
    dashboard.add_argument("--no-open", action="store_true", help="Print the URL without opening a browser")
    serving = commands.add_parser("serve", help="Serve the tools of a package over MCP, on standard input and output "
                                                "or over Streamable HTTP, through a managed session of its own")
    serving.add_argument("package", help="Folder of a package in the format interface-package/3")
    serving.add_argument("--binding", required=True,
                         help="The connection to the device as JSON; README.md of the package shows its form")
    serving.add_argument("--allow-effect", action="append", default=[], choices=["write", "actuate", "reset"],
                         help="Permit calls that have this effect; repeat the flag for each effect. A read needs none")
    serving.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio",
                         help="stdio (the default) for a client that starts the command, such as Codex; "
                              "streamable-http for one that connects to a URL, such as Open WebUI")
    serving.add_argument("--host", default="127.0.0.1",
                         help="Address to listen on with streamable-http; default 127.0.0.1. Any other address "
                              "needs --token-env")
    serving.add_argument("--port", type=int, default=8000,
                         help="Port to listen on with streamable-http; default 8000, 0 selects a free port")
    serving.add_argument("--token-env", metavar="NAME",
                         help="Environment variable holding the bearer token every HTTP request must carry")
    run = commands.add_parser("run", help="Start a durable run from a JSON specification")
    run.add_argument("--spec", required=True)
    commands.add_parser("tools", help="List installed low-level developer tools")
    tool = commands.add_parser("tool", help="Call one developer tool with explicit arguments")
    tool.add_argument("name")
    tool.add_argument("--arguments", required=True, help="JSON file with tool arguments")
    for method in ("status", "events", "result", "cancel", "resume", "respond"):
        action = commands.add_parser(method, help=method.capitalize() + " a saved run")
        action.add_argument("run_id")
        if method == "events":
            action.add_argument("--after", type=int, default=0)
        if method == "respond":
            action.add_argument("--observation", required=True, help="JSON file containing observation and source")
        if method == "resume":
            action.add_argument("--budget-seconds",type=float,
                                help="Explicitly approved total wall-clock budget from the original start; may only increase")
            action.add_argument("--budget-reason",help="Required explanation for an explicit budget adjustment")
            approval = action.add_mutually_exclusive_group()
            approval.add_argument("--approve-emulator-tools", action="store_true",
                                  help="Explicitly approve only the assigned emulator tools of this run on a supplied device")
            approval.add_argument("--approve-bound-device-tools", action="store_true",
                                  help="Explicitly approve assigned tools for this run's selected device and effects")
    args = parser.parse_args(argv)
    if args.command == "doctor":
        result = doctor(args.home)
        print(json.dumps(result, indent=2))
        return 0 if result["core"]["ok"] else 1
    if args.command == "configure":
        print(json.dumps(configure(args.executor, [args.executable, *args.argument],
                                   args.model, args.provider, args.home, args.reasoning_effort), indent=2))
        return 0
    if args.command == "configure-program":
        try:
            saved = configure_program(args.program, [args.executable, *args.argument], args.home)
        except ValueError as refused:
            program.error(str(refused))
        print(json.dumps(saved, indent=2))
        return 0
    if args.command == "setup":
        print(json.dumps(integration_assets(args.host, args.output, home=args.home), indent=2))
        return 0
    if args.command == "smoke":
        # The smoke never uses the operator's home, so the global --home does not apply to it.
        from .smoke import smoke
        report = smoke()
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1
    if args.command == "serve":
        from .serve import serve
        return serve(args.package, args.binding, args.allow_effect, home=args.home, transport=args.transport,
                     host=args.host, port=args.port, token_env=args.token_env)
    if args.command == "dashboard":
        from .dashboard import watch
        return watch(args.run_id, home=args.home, port=args.port, open_browser=not args.no_open)
    if args.command in ("tools", "tool"):
        from .toolkit import call_tool, list_tools
        if args.command == "tools":
            print(json.dumps(list_tools(), indent=2))
            return 0
        result = call_tool(args.name, json.loads(Path(args.arguments).read_text(encoding="utf-8")))
        print(json.dumps(result, indent=2, default=str))
        return int(result.get("_exit", 0)) or int(result.get("ok") is False)
    from .client import call
    if args.command == "service":
        method = "shutdown" if args.action == "stop" else "ping"
        result = call(method, home=args.home, autostart=args.action == "start")
    elif args.command == "run":
        result = call("start", json.loads(Path(args.spec).read_text(encoding="utf-8")), home=args.home)
    else:
        params = {"run_id": args.run_id}
        if args.command == "events":
            params["after"] = args.after
        if args.command == "respond":
            params["observation"] = json.loads(Path(args.observation).read_text(encoding="utf-8"))
        if args.command == "resume" and args.approve_emulator_tools:
            params["scoped_tool_approval"] = "emulator"
        if args.command == "resume" and args.approve_bound_device_tools:
            params["scoped_tool_approval"] = "bound-device"
        if args.command == "resume" and args.budget_seconds is not None:
            params["budget_seconds"] = args.budget_seconds
            params["budget_reason"] = args.budget_reason
        result = call(args.command, params, home=args.home)
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
