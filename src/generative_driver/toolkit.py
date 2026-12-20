"""Installed, client-independent access to the reusable driver compiler tools.

The configurator owns assignments and hardware access. This facade owns portable
resource lookup and deterministic tool dispatch. It never launches an agent.
"""
from __future__ import annotations

import copy
import json
import importlib
import inspect
from pathlib import Path


_MODULE_TOOLS = {
    "acquire": ("acquire_firmware_artifact", "acquire_flash", "acquire_serial_listen", "acquire_datasheet",
                "acquire_selfdescription", "acquire_protocol_spec", "acquire_classify",
                "acquire_bus_scan", "acquire_register_sweep", "acquire_stm32_flash"),
    "documents": ("acquire_document",),
    "bench": ("bus_prepare",),
    "interpret": ("interpret_run", "interpret_collect", "model_validate", "behaviour_check", "behaviour_status"),
    "probe": ("probe_run", "probe_diff"),
    "emit": ("emit_package", "emit_check", "emit_test_live"),
    "interface": ("interface_describe", "interface_execute", "model_qualify"),
    "usage": ("usage_record", "usage_summary"),
    "imagemap": ("image_map_check",),
    "ghidra": ("ghidra_run",),
}
_DISPATCH = {name: module for module, names in _MODULE_TOOLS.items() for name in names}
_PATH_ARGUMENTS = {"run_dir", "source_path", "model_dir", "probe", "probe_json", "package_dir", "image",
                   "workspace", "workspace_root", "ghidra_path", "java_home", "export_dir", "script_path",
                   "transcript", "replies", "replay"}
# Path arguments of one tool only: any other tool ignores an argument of that name, as it always did.
_TOOL_PATH_ARGUMENTS = {"acquire_document": {"inputs_dir"}}
# What an input argument must name before its tool runs: the file that must be in the folder it names (None when the
# path is itself the file), and what to say when it is not there, which names what writes it.
_MODEL = ("model.json", "No model.json in this folder. An interface model is written by interpretation")
_RECORD = (None, "No file at this path. A probe record is written by probe_run")
_REPLAY = (None, "No file at this path. A replay names a recorded trace of the device's replies")
_REPLIES = (None, "No file at this path. A model's predicted replies are written by interpretation, beside the model")
# The inputs the dispatcher answers for. A tool that is not here refuses an absent input of its own by name.
_INPUTS = {
    "interface_describe": {"model_dir": _MODEL},
    "interface_execute": {"replay": _REPLAY},
    "probe_run": {"replay": _REPLAY},
    "model_qualify": {"model_dir": _MODEL, "replies": _REPLIES},
    "probe_diff": {"model_dir": _MODEL, "probe": _RECORD},
    "emit_package": {"model_dir": _MODEL, "probe": _RECORD},
}


def resources_root() -> Path:
    """Installed generic assets, never a location for run outputs."""
    return Path(__file__).resolve().parent / "resources"


def list_tools() -> list[dict]:
    """Return MCP-compatible contracts without loading optional dependencies."""
    manifest = json.loads((resources_root() / "toolchain/tools.json").read_text(encoding="utf-8"))
    result = []
    for item in manifest["tools"]:
        if item["name"] not in _DISPATCH:
            continue
        schema = copy.deepcopy(item["inputSchema"])
        schema.setdefault("properties", {})["run_dir"] = {
            "type": "string", "description": "Absolute directory for this run's outputs and evidence."
        }
        required = schema.setdefault("required", [])
        if "run_dir" not in required:
            required.append("run_dir")
        if item["name"] == "interpret_run":
            schema["properties"]["mode"] = {"type": "string", "enum": ["prepare"], "default": "prepare"}
        result.append({"name": item["name"], "description": item["description"], "inputSchema": schema})
    return result


def call_tool(name: str, arguments: dict) -> dict:
    """Call one generic tool, recording evidence outside installed resources.

    Paths supplied by clients are absolute; this makes calls independent of the
    UI's working directory and prevents accidental writes into the installation.
    Agent execution is owned by the configurator, so interpretation only prepares
    a handoff here.

    A call that names an absent input of `_INPUTS` is refused before its tool runs,
    with one defect for each: the argument as the caller named it and what writes it.
    """
    try:
        if name not in _DISPATCH:
            raise ValueError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be an object")
        arguments = dict(arguments)
        named = {}
        if name in ("emit_package", "probe_diff") and "probe_json" in arguments:
            if "probe" in arguments and arguments["probe"] != arguments["probe_json"]:
                raise ValueError("probe and probe_json must name the same evidence")
            arguments["probe"] = arguments.pop("probe_json")
            named["probe"] = "probe_json"
        run = arguments.get("run_dir")
        if not isinstance(run, str) or not Path(run).is_absolute():
            raise ValueError("run_dir must be an absolute path")
        if Path(run).resolve().is_relative_to(Path(__file__).resolve().parent):
            raise ValueError("run_dir must be outside installed resources")
        for key in (_PATH_ARGUMENTS | _TOOL_PATH_ARGUMENTS.get(name, set())) & arguments.keys():
            value = arguments[key]
            if value is not None and (not isinstance(value, str) or not Path(value).is_absolute()):
                raise ValueError(f"{key} must be an absolute path")
        if "inputs" in arguments:
            inputs = arguments["inputs"]
            if not isinstance(inputs, dict) or any(not isinstance(value, str) or not Path(value).is_absolute()
                                                   for value in inputs.values()):
                raise ValueError("inputs must map workspace names to absolute paths")
        if name == "interpret_run":
            if arguments.get("mode", "prepare") != "prepare":
                raise ValueError("The configurator launches agents; interpret_run supports mode='prepare' only")
            arguments["mode"] = "prepare"
        absent = [{"where": named.get(key, key), "what": what} for key, (holds, what) in _INPUTS.get(name, {}).items()
                  if isinstance(arguments.get(key), str)
                  and not (Path(arguments[key]) / holds if holds else Path(arguments[key])).is_file()]
        if absent:
            # No tool ran, so nothing was opened: a trusted tool's result must say so, or its write counts as sent.
            return {"ok": False, "defects": absent, "transport_open_attempted": False, "_exit": 1}
        module = importlib.import_module(f"generative_driver._toolchain.{_DISPATCH[name]}")
        function = getattr(module, name)
        signature = inspect.signature(function)
        if "run_dir" not in signature.parameters and not any(
                parameter.kind == parameter.VAR_KEYWORD for parameter in signature.parameters.values()):
            arguments.pop("run_dir")
        result = function(**arguments)
        result.setdefault("_exit", 0)
        return result
    except (ValueError, TypeError, OSError, ImportError) as exc:
        from .service_log import caught
        caught(exc, tool=name)
        return {"ok": False, "_exit": 1, "error": str(exc)}
