"""Explicit native gate for headless Ghidra. No configuration means failure, never a skipped qualification.

Set GD_NATIVE_GHIDRA_HOME and GD_NATIVE_JAVA_HOME to a Ghidra installation and a JDK it supports. The images
are the hand-assembled Cortex-M3 program of native_ghidra_exports.py and the two hand-assembled programs below, an
RV32IMC one, converted from an ESP32-C3 app image built here, and a Cortex-M one with interrupt handlers; none derives
from a benchmark source, answer key or device firmware. Each run goes through the public command
`python -m generative_driver tool ghidra_run --arguments FILE`, but the one on the interrupt handlers goes through the
configurator's kit analysis. With GD_NATIVE_GHIDRA_EVIDENCE set, each run's result, logs and exports are kept there.

    python -m unittest discover -s tests -p native_ghidra.py -v
"""
import getpass
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from native_ghidra_exports import BANNER, BASE, CLASSIFY, DISPATCH, GREET, LOOKUP, RESET, cortex_m_image
from package_env import package_env

REQUIRED = ("GD_NATIVE_GHIDRA_HOME", "GD_NATIVE_JAVA_HOME")
# The image has no symbols; these are the functions its reset handler reaches by direct calls.
FIXTURE = {"processor": "ARM:LE:32:Cortex", "base_address": "0x%08x" % BASE,
           "functions": [{"name": name, "address": "0x%08x" % address} for name, address in (
               ("reset", RESET), ("dispatch", DISPATCH), ("classify", CLASSIFY), ("greet", GREET),
               ("lookup", LOOKUP), ("banner", BANNER))]}
SUCCEEDED = ("import_succeeded", "analysis_succeeded", "post_analysis_succeeded", "save_succeeded")
FAILED = ("script_error", "invalid_loader", "import_failed")
# Generous for a cold JVM on a hosted runner: the hold script must be running when the timeout ends the run.
HOLD_TIMEOUT_S = 90
HOLD_MESSAGE = "HoldAnalyzer: waiting for the caller timeout"
HOLD_SCRIPT = """// Keeps the headless analyzer busy until the caller's timeout ends the run.
import ghidra.app.script.GhidraScript;

public class HoldAnalyzer extends GhidraScript {
    @Override
    public void run() throws Exception {
        println("%s");
        Thread.sleep(600000);
    }
}
""" % HOLD_MESSAGE


# An RV32IMC program at the start of the ESP32-C3 flash code window, two functions with no symbols: entry calls square.
# Each comment gives the instruction its bytes encode (checked with `llvm-mc -triple=riscv32 -mattr=+m,+c`).
RISCV_ENTRY, RISCV_SQUARE = 0x42000020, 0x4200002E
RISCV_CODE = bytes([
    0x41, 0x11,                # entry:  c.addi  sp, sp, -16
    0x06, 0xC6,                #         c.swsp  ra, 12(sp)
    0x15, 0x45,                #         c.li    a0, 5
    0x21, 0x20,                #         c.jal   square        (+8)
    0xB2, 0x40,                #         c.lwsp  ra, 12(sp)
    0x41, 0x01,                #         c.addi  sp, sp, 16
    0x82, 0x80,                #         c.jr    ra
    0x33, 0x05, 0xA5, 0x02,    # square: mul     a0, a0, a0    (M extension)
    0x82, 0x80,                #         c.jr    ra
])
ESP32_C3 = 5  # esp_chip_id_t in ESP-IDF's esp_app_format.h

# A Cortex-M program whose vector table names these handlers, by vector; 16 is the first interrupt's. Read in the
# table's order, four of them are reached by other code first. Vectors 3 and 15 are called. The reset handler runs on
# into vector 16's, behind a call that never returns. Behind such a call too, `config` runs on into a constant that
# reads as the first half of an instruction, with half of the first one of vector 18's handler as its second half. The
# reset handler calls `config`, which stands right behind the two bytes of vector 14's handler.
HANDLERS = {1: 0x08000080, 3: 0x080000AC, 14: 0x08000090, 15: 0x080000A8, 16: 0x08000088, 18: 0x0800009C,
            23: 0x080000B0}
CONFIG = 0x08000092


def handlers_image():
    """That program, for 0x08000000; each comment gives an address's last byte and the Thumb instructions there."""
    table = [0x20001000, *(HANDLERS[vector] | 1 if vector in HANDLERS else 0 for vector in range(1, 32))]
    code = [0xF000, 0xF807, 0xF000, 0xF812,                    # 80, reset:     bl config; bl vector_3
            0xB510, 0xF000, 0xF80D, 0xBD10,                    # 88, vector_16: push {r4,lr}; bl vector_15; pop {r4,pc}
            0x4770,                                            # 90, vector_14: bx lr
            0x4801, 0xF000, 0xF80A, 0x0000, 0xF8D0,            # 92, config:    ldr r0,=0xF8D00000; bl vector_3
            0xE92D, 0x4010, 0xF000, 0xF802, 0xBD10, 0xBF00,    # 9C, vector_18: push.w {r4,lr}; bl vector_15; pop; nop
            0x2001, 0x4770,                                    # A8, vector_15: movs r0,#1; bx lr
            0xE7FE, 0xBF00,                                    # AC, vector_3:  b .; nop
            0x4800, 0x4770, 0x00B8, 0x0800]                    # B0, vector_23: ldr r0,=0x080000B8; bx lr
    return struct.pack("<32I28H", *table, *code) + b"timer fired\0"


def riscv_esp_elf(root):
    """The ELF the kit's ESP converter makes from an ESP32-C3 app image holding RISCV_CODE, at root/app.elf."""
    from generative_driver.toolkit import resources_root
    image = struct.pack("<BBBBI", 0xE9, 1, 2, 0x20, RISCV_ENTRY) + bytes([0xEE, 0, 0, 0]) \
        + struct.pack("<H", ESP32_C3) + bytes(10) + struct.pack("<II", RISCV_ENTRY, len(RISCV_CODE)) + RISCV_CODE
    spec = importlib.util.spec_from_file_location("esp_image_to_elf", resources_root() / "tools/esp_image_to_elf.py")
    converter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(converter)
    converter.write_elf(image, converter.parse(image), str(root / "app.elf"))
    return root / "app.elf"


def export_problems(result, manifest):
    """Every reason a ghidra_run result does not show the image imported as specified and each listed
    function recovered from it, decompiled and disassembled. An empty list is the lane's pass."""
    problems = []
    if result.get("ok") is not True:
        problems.append(f"ghidra_run ok is {result.get('ok')!r}: {result.get('reasons') or result.get('error')}")
    markers = result.get("markers") or {}
    problems += [f"log lacks the {key} marker" for key in SUCCEEDED if markers.get(key) is not True]
    problems += [f"log has the {key} marker" for key in FAILED if markers.get(key) is not False]
    if result.get("loader_used") != "Raw Binary":
        problems.append(f"loader is {result.get('loader_used')!r}, not Raw Binary")
    if not str(result.get("language_used")).startswith(manifest["processor"] + ":"):
        problems.append(f"language is {result.get('language_used')!r}, not {manifest['processor']}")
    base = "%08x" % int(manifest["base_address"], 16)
    if not str(result.get("base_address_applied")).endswith(f'"{base}"'):
        problems.append(f"base address applied is {result.get('base_address_applied')!r}, not {base}")
    if result.get("settings_in_workspace") is not True:
        problems.append("Ghidra's log is outside the workspace")
    exports = Path(result.get("export_dir") or ".")
    try:
        rows = (exports / "functions.tsv").read_text(encoding="utf-8").splitlines()[1:]
        listing = (exports / "disassembly.txt").read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return problems + [f"export unreadable: {exc}"]
    complete = {fields[0]: fields[2] == "true" for fields in (row.split("\t") for row in rows) if len(fields) >= 3}
    listed = {line.split("\t", 1)[0] for line in listing}
    for function in manifest["functions"]:
        address, name = "%08x" % int(function["address"], 16), function["name"]
        if address not in complete:
            problems.append(f"{name} at {address} is not in functions.tsv")
            continue
        source = exports / f"function_{address}.c"
        text = source.read_text(encoding="utf-8") if source.is_file() else ""
        if not complete[address] or not text or "DECOMPILATION FAILED" in text:
            problems.append(f"{name} at {address} has no completed decompilation")
        if address not in listed:
            problems.append(f"{name} at {address} has no instruction in disassembly.txt")
    return problems


def ghidra_user_dirs():
    """Ghidra's per-user settings, cache and temporary locations when nothing overrides them, from the
    rules in its support/launch.properties. A run configured by ghidra_run must leave all of them alone."""
    user, home, temp = getpass.getuser(), Path.home(), Path(tempfile.gettempdir())
    if os.name == "nt":
        bases = (Path(os.environ["APPDATA"]), Path(os.environ["LOCALAPPDATA"]), temp)
    elif sys.platform == "darwin":
        bases = (home / "Library", Path("/var/tmp"), temp)
    else:
        bases = (home / ".config", Path("/var/tmp"), temp)
    return [base / name for base in bases for name in ("ghidra", user + "-ghidra")]


def footprint(path):
    if not path.exists():
        return None
    return sorted((str(p.relative_to(path)), p.stat().st_size, p.stat().st_mtime_ns) for p in (path, *path.rglob("*")))


def processes_mentioning(path):
    """Command lines of running processes that name `path`; a finished or killed analyzer leaves none."""
    if os.name == "nt":
        shell = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                     "powershell.exe")
        command = [str(shell), "-NoProfile", "-NonInteractive", "-Command",
                   "Get-CimInstance Win32_Process | ForEach-Object { [string]$_.ProcessId + ' ' + $_.CommandLine }"]
    else:
        command = ["/bin/ps", "-axww", "-o", "pid=,command="]
    listing = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=120, check=True).stdout
    fold = str.casefold if os.name == "nt" else str
    return [line.strip() for line in listing.splitlines() if fold(str(path)) in fold(line)]


class NativeGhidraTests(unittest.TestCase):
    def setUp(self):
        for name in REQUIRED:
            # Name the variable only: a failure message must not print the rest of the environment.
            self.assertTrue(os.environ.get(name), "Native gate requires explicit " + name)
            self.assertTrue(Path(os.environ[name]).is_absolute() and Path(os.environ[name]).is_dir(), name)

    def ghidra_run(self, label, root, **overrides):
        image = root / "image.bin"
        image.write_bytes(cortex_m_image())
        arguments = {"run_dir": str(root / "run"), "workspace": str(root / "analysis"), "image": str(image),
                     "base_address": FIXTURE["base_address"], "processor": FIXTURE["processor"],
                     "ghidra_path": os.environ["GD_NATIVE_GHIDRA_HOME"], "java_home": os.environ["GD_NATIVE_JAVA_HOME"],
                     "export_dir": str(root / "exports"), "prescripts": ["SeedCortexM.java"], "timeout_s": 900,
                     **overrides}
        (root / "arguments.json").write_text(json.dumps(arguments, indent=1), encoding="utf-8")
        completed = subprocess.run([sys.executable, "-m", "generative_driver", "tool", "ghidra_run", "--arguments",
                                    str(root / "arguments.json")], cwd=root, env={**os.environ, **package_env()},
                                   capture_output=True, text=True, timeout=1200)
        (root / "result.json").write_text(completed.stdout, encoding="utf-8")
        (root / "cli.stderr").write_text(completed.stderr, encoding="utf-8")
        evidence = os.environ.get("GD_NATIVE_GHIDRA_EVIDENCE")
        if evidence:
            kept = Path(evidence) / label
            for name in ("arguments.json", "result.json", "cli.stderr", "run", "exports", "scripts", "analysis/logs"):
                if (root / name).is_dir():
                    shutil.copytree(root / name, kept / name, dirs_exist_ok=True)
                elif (root / name).is_file():
                    kept.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(root / name, kept / name)
            home = Path(os.environ["GD_NATIVE_GHIDRA_HOME"])
            properties = home / "Ghidra" / "application.properties"
            host = {"platform": platform.platform(), "machine": platform.machine(), "python": sys.version,
                    "ghidra": [line for line in properties.read_text(encoding="utf-8").splitlines()
                               if line.startswith(("application.version=", "application.build.date="))],
                    # Shipped decompilers sit in os/<platform>/; a local build adds build/os/<platform>/,
                    # which Ghidra prefers.
                    "decompilers": {p.relative_to(home).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                    for p in sorted(home.glob("Ghidra/Features/Decompiler/**/os/*/decompile*"))},
                    "runner_image": [os.environ.get("ImageOS"), os.environ.get("ImageVersion")],
                    "image_sha256": hashlib.sha256(Path(arguments["image"]).read_bytes()).hexdigest()}
            (kept / "host.json").write_text(json.dumps(host, indent=1), encoding="utf-8")
        try:
            return completed, json.loads(completed.stdout)
        except ValueError:
            self.fail(f"ghidra_run printed no result (exit {completed.returncode}): {completed.stderr[-2000:]}")

    def test_public_tool_imports_the_fixture_and_exports_every_function(self):
        before = {path: footprint(path) for path in ghidra_user_dirs()}
        with tempfile.TemporaryDirectory(prefix="gd-ghidra-", ignore_cleanup_errors=True) as temp:
            root = Path(temp).resolve()
            completed, result = self.ghidra_run("import", root)
            problems = export_problems(result, FIXTURE)
            if (root / "image.bin").read_bytes() != cortex_m_image():
                problems.append("the analyzed image changed")
            problems += [f"Ghidra wrote outside the workspace: {path}" for path, seen in before.items()
                         if footprint(path) != seen]
            problems += [f"left running: {line}" for line in processes_mentioning(root)]
            self.assertEqual(problems, [])
            self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])

    def test_03_L1_a_language_id_this_installation_does_not_list_is_refused_before_ghidra_is_launched(self):
        with tempfile.TemporaryDirectory(prefix="gd-ghidra-", ignore_cleanup_errors=True) as temp:
            root = Path(temp).resolve()
            completed, result = self.ghidra_run("unlisted-language", root, processor="ARM:LE:32:NoSuchVariant")
            self.assertEqual(completed.returncode, 1, completed.stderr[-2000:])
            [reason] = result["reasons"]
            start = "processor is not a language id of this Ghidra: ARM:LE:32:NoSuchVariant. Its ids for ARM: "
            self.assertTrue(reason.startswith(start), reason)
            # The id the import test above is launched with is among those this installation's files list.
            self.assertIn(FIXTURE["processor"], reason[len(start):].split(", "))
            self.assertFalse((root / "analysis" / "logs").exists(), "the analyzer was launched")

    def test_K3_a_riscv_elf_from_an_esp_image_loads_as_the_kit_decides_and_yields_both_functions(self):
        from generative_driver import kit_analysis
        with tempfile.TemporaryDirectory(prefix="gd-ghidra-", ignore_cleanup_errors=True) as temp:
            root = Path(temp).resolve()
            elf = riscv_esp_elf(root)
            decision, why = kit_analysis._decide(elf.read_bytes())
            self.assertIsNotNone(decision, why)
            # The arguments the kit analysis passes for an ELF (kit_analysis._make): no prescript.
            completed, result = self.ghidra_run("riscv-elf", root, image=str(elf), processor=decision["processor"],
                                                loader=decision["loader"], base_address=decision["load_address"],
                                                prescripts=None)
            self.assertTrue(result.get("ok"), result.get("reasons") or completed.stderr[-2000:])
            self.assertTrue(str(result.get("loader_used")).startswith("Executable and Linking Format"),
                            result.get("loader_used"))
            self.assertTrue(str(result.get("language_used")).startswith("RISCV:LE:32:"), result.get("language_used"))
            exports = Path(result["export_dir"])
            functions = {row.split("\t")[0]: row.split("\t") for row in
                         (exports / "functions.tsv").read_text(encoding="utf-8").splitlines()[1:]}
            listed = {line.split("\t", 1)[0] for line in
                      (exports / "disassembly.txt").read_text(encoding="utf-8").splitlines()}
            for name, address in (("entry", RISCV_ENTRY), ("square", RISCV_SQUARE)):
                with self.subTest(name):
                    key = "ram:%08x" % address  # the ELF loader names its address space
                    self.assertIn(key, functions)
                    source = exports / f"function_ram_{address:08x}.c"
                    text = source.read_text(encoding="utf-8") if source.is_file() else ""
                    self.assertEqual(functions[key][2], "true", functions[key])
                    self.assertTrue(text and "DECOMPILATION FAILED" not in text, text[:500])
                    self.assertIn(key, listed)
            # The M extension decodes: square multiplies rather than holding undecoded bytes.
            square = (exports / f"function_ram_{RISCV_SQUARE:08x}.c").read_text(encoding="utf-8")
            self.assertIn("param_1 * param_1", square)
            self.assertEqual(processes_mentioning(root), [])

    def test_01_V3_every_handler_of_the_vector_table_gets_a_function_also_where_other_code_reached_it_first(self):
        from generative_driver import analysis_index, kit_analysis
        with tempfile.TemporaryDirectory(prefix="gd-ghidra-", ignore_cleanup_errors=True) as temp:
            root = Path(temp).resolve()
            (root / "image.bin").write_bytes(handlers_image())
            # The kit analysis of a run: its decision, the script with that decision's arguments, the export.
            analysis = kit_analysis.prepare(
                root / "run", root / "image.bin", {"ghidra_home": os.environ["GD_NATIVE_GHIDRA_HOME"],
                                                   "java_home": os.environ["GD_NATIVE_JAVA_HOME"]},
                stop=lambda: None, event=lambda kind, payload: None,
                context={"log": str(root / "service.log"), "run_id": "native", "stage": "interpret"})
            if os.environ.get("GD_NATIVE_GHIDRA_EVIDENCE"):
                shutil.copytree(root / "run", Path(os.environ["GD_NATIVE_GHIDRA_EVIDENCE"]) / "handlers")
            self.assertTrue(analysis["made"], analysis)
            result = json.loads((root / "run" / analysis["folder"] / "helper-result.json").read_text(encoding="utf-8"))
            self.assertEqual(export_problems({**result, "export_dir": analysis["export"]}, {**FIXTURE, "functions": [
                {"name": name, "address": "0x%08x" % address} for name, address in (
                    *((f"the handler of vector {vector}", address) for vector, address in HANDLERS.items()),
                    ("config", CONFIG))]}), [])
            # The decision and the script read the same handlers from the table, and the kit finds none missing.
            self.assertEqual(analysis["decision"]["programs"][0]["seeds"], ["0x%08x" % a for a in HANDLERS.values()])
            self.assertEqual({address: row["name"] for address, row in
                              analysis_index.Export(analysis["export"]).functions.items()
                              if row["name"].startswith("vector_")},
                             {"%08x" % address: f"vector_{vector}"
                              for vector, address in HANDLERS.items() if vector != 1})
            self.assertEqual((analysis["handlers_without_function"], analysis["reported"]), ([], []))

    def test_timeout_ends_the_analyzer_process_tree(self):
        from generative_driver.toolkit import resources_root
        with tempfile.TemporaryDirectory(prefix="gd-ghidra-", ignore_cleanup_errors=True) as temp:
            root = Path(temp).resolve()
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy(resources_root() / "tools/workspace/ExportDecomp.java", scripts)
            (scripts / "HoldAnalyzer.java").write_text(HOLD_SCRIPT, encoding="utf-8")
            completed, result = self.ghidra_run("timeout", root, script_path=str(scripts),
                                                prescripts=["HoldAnalyzer.java"], timeout_s=HOLD_TIMEOUT_S)
            self.assertEqual(completed.returncode, 1, completed.stderr[-2000:])
            self.assertTrue(result.get("timed_out"), result.get("reasons"))
            self.assertFalse(result["ok"])
            logs = root / "analysis" / "logs"
            output = "".join((logs / name).read_text(encoding="utf-8", errors="replace")
                             for name in ("analyzeHeadless.stdout", "script.log") if (logs / name).is_file())
            self.assertIn(HOLD_MESSAGE, output, "the analyzer was not yet running the hold script")
            self.assertEqual(processes_mentioning(root), [])


if __name__ == "__main__":
    unittest.main()
