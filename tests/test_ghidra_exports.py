"""ghidra_run's export verification through the installed toolchain facade, against a scripted analyzer.

A small Python program stands in for analyzeHeadless and writes the export files each case names, so these are
contract tests of the verification and say nothing about Ghidra. native_ghidra_exports.py runs the real exporter.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LAUNCHER = '''import json, pathlib, sys
spec = pathlib.Path(sys.argv[1])
argv = sys.argv[2:]
spec.with_name("argv.json").write_text(json.dumps(argv), encoding="utf-8")
export = pathlib.Path(argv[argv.index("ExportDecomp.java") + 1])
export.mkdir(parents=True, exist_ok=True)
for name, text in json.loads(spec.read_text(encoding="utf-8")).items():
    (export / name).write_bytes(text.encode("utf-8"))
print("INFO  Import succeeded")
'''

CLASSIC = {
    "functions.tsv": "address\tname\tdecompilation_complete\n08000040\tFUN_08000040\ttrue\n",
    "function_08000040.c": "// entry address: 08000040\nvoid FUN_08000040(void)\n{\n  return;\n}\n",
    "disassembly.txt": "08000040\tbx lr\n",
}
REFERENCES = ("from_address\tfrom_function\tto_address\tto_function\ttype\n"
              "08000042\t08000040\t08000058\t08000058\tUNCONDITIONAL_CALL\n")
STRINGS = ("address\tencoding\tlength\tclipped\tfunctions\trefs_outside_functions\tvalue\n"
           "080000d0\tUS-ASCII\t18\tfalse\t0800005c,0800009c\t\thello from fixture\n")
SWITCHES = ("function\tswitch_address\tcase_value\ttarget\n"
            "0800005c\t08000060\tunknown\t08000078\n")
ONE_ROW = {"rows": 1, "rows_found": 1, "truncated": False}


def manifest(max_bytes=16777216, **tables):
    """navigation.json for one-row tables, with `tables` (references_tsv=...) replacing their counts."""
    counts = {"references.tsv": ONE_ROW, "strings.tsv": ONE_ROW, "switches.tsv": ONE_ROW}
    counts.update({name.replace("_", "."): value for name, value in tables.items()})
    return json.dumps({"schema": "ghidra-navigation/1", "max_bytes": max_bytes, "tables": counts})


def export(references=REFERENCES, strings=STRINGS, switches=SWITCHES, navigation=None):
    return {**CLASSIC, "references.tsv": references, "strings.tsv": strings, "switches.tsv": switches,
            "navigation.json": navigation if navigation is not None else manifest()}


def exporter_arguments(root):
    """The arguments the scripted analyzer received for ExportDecomp.java."""
    argv = json.loads((root / "argv.json").read_text(encoding="utf-8"))
    return argv[argv.index("ExportDecomp.java") + 1:argv.index("-log")]


class GhidraExportVerificationTests(unittest.TestCase):
    def scripted_ghidra(self, files):
        """A directory holding a scripted analyzer that writes `files`, a JDK stand-in and an image."""
        root = Path(tempfile.mkdtemp(prefix="gdexports-")).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        support = root / "ghidra/support"; support.mkdir(parents=True)
        java = root / "jdk/bin"; java.mkdir(parents=True)
        spec = root / "spec.json"
        spec.write_text(json.dumps(files), encoding="utf-8")
        launcher = root / "launcher.py"
        launcher.write_text(LAUNCHER, encoding="utf-8")
        if os.name == "nt":
            (support / "analyzeHeadless.bat").write_text(
                f'@"{sys.executable}" "{launcher}" "{spec}" %*\n', encoding="utf-8")
            (java / "java.exe").write_bytes(b"placeholder")
        else:
            script = support / "analyzeHeadless"
            script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{launcher}" "{spec}" "$@"\n', encoding="utf-8")
            script.chmod(0o700)
            (java / "java").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (java / "java").chmod(0o700)
        (root / "image.bin").write_bytes(bytes(64))
        return root

    def analyze(self, files, **arguments):
        """Run the ghidra_run tool against a scripted analyzer that writes `files`; return the result and root."""
        from generative_driver.toolkit import call_tool
        root = self.scripted_ghidra(files)
        result = call_tool("ghidra_run", {"run_dir": str(root / "run"), "workspace": str(root / "analysis"),
            "image": str(root / "image.bin"), "base_address": "08000000", "processor": "ARM:LE:32:Cortex",
            "ghidra_path": str(root / "ghidra"), "java_home": str(root / "jdk"),
            "export_dir": str(root / "exports"), "timeout_s": 60, **arguments})
        return result, root

    LDEFS = ('<language_definitions>\n'
             '  <language processor="INV" endian="little" size="32" variant="default"\n'
             '            version="1.0" slafile="inv.sla" id="INV:LE:32:default">\n'
             '    <description>Invented</description>\n  </language>\n'
             '  <language processor="INV" endian="little" size="32" variant="small" id="INV:LE:32:small"/>\n'
             '</language_definitions>\n')

    def analyze_as(self, processor, ldefs=True, more=None):
        """Run ghidra_run for `processor` against a scripted Ghidra whose `.ldefs` files list two INV languages and
        one OTHER language, or none with `ldefs` false; return the result and whether the analyzer was launched.
        `more` gives further files by their path under the scripted root, whose `ghidra` folder is the installation
        and whose `analysis` folder is the workspace."""
        from generative_driver.toolkit import call_tool
        root = self.scripted_ghidra(export())
        files = dict(more or {})
        if ldefs:
            for name, text in (("Invented", self.LDEFS), ("Other", '<language id="OTHER:BE:16:default"/>')):
                files[f"ghidra/Ghidra/Processors/{name}/data/languages/{name.lower()}.ldefs"] = text
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        result = call_tool("ghidra_run", {"run_dir": str(root / "run"), "workspace": str(root / "analysis"),
            "image": str(root / "image.bin"), "base_address": "08000000", "processor": processor,
            "ghidra_path": str(root / "ghidra"), "java_home": str(root / "jdk"),
            "export_dir": str(root / "exports"), "timeout_s": 60})
        return result, (root / "argv.json").exists()

    def test_03_L1_a_language_id_no_ldefs_file_lists_is_refused_before_ghidra_is_launched(self):
        result, launched = self.analyze_as("INV:LE:32:IMAC")
        self.assertEqual((result["ok"], launched), (False, False), result)
        self.assertEqual(result["reasons"], ["processor is not a language id of this Ghidra: INV:LE:32:IMAC. "
                                             "Its ids for INV: INV:LE:32:default, INV:LE:32:small"])
        result, launched = self.analyze_as("NONE:LE:32:default")
        self.assertEqual((result["ok"], launched), (False, False), result)
        self.assertEqual(result["reasons"], ["processor is not a language id of this Ghidra: NONE:LE:32:default. "
                                             "It has no NONE language; its processors: INV, OTHER"])

    def test_03_L2_a_listed_language_id_is_launched_as_before(self):
        result, launched = self.analyze_as("INV:LE:32:small")
        self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))

    def test_03_L3_a_folder_with_no_ldefs_file_is_not_checked(self):
        result, launched = self.analyze_as("INV:LE:32:IMAC", ldefs=False)
        self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))

    def test_03_L4_an_id_is_read_as_xml_states_it(self):
        written = ("<?xml version='1.0' encoding='UTF-8'?>\n<language_definitions>\n"
                   "  <language processor='INV' id = 'INV:LE:32:quoted'/>\n"
                   '  <language id\n    =\n    "INV:LE:32:spaced" processor="INV"/>\n'
                   '  <!-- <language id="INV:LE:32:withdrawn"/> -->\n'
                   "</language_definitions>\n")
        more = {"ghidra/Ghidra/Processors/Written/data/languages/written.ldefs": written}
        for processor in ("INV:LE:32:quoted", "INV:LE:32:spaced"):
            with self.subTest(processor):
                result, launched = self.analyze_as(processor, more=more)
                self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))
        result, launched = self.analyze_as("INV:LE:32:withdrawn", more=more)
        self.assertEqual((result["ok"], launched), (False, False), result)
        self.assertEqual(result["reasons"], [
            "processor is not a language id of this Ghidra: INV:LE:32:withdrawn. Its ids for INV: "
            "INV:LE:32:default, INV:LE:32:quoted, INV:LE:32:small, INV:LE:32:spaced"])

    def test_03_L5_the_languages_of_every_module_this_launch_can_load_are_listed(self):
        places = {
            "a module one folder deeper": "ghidra/Ghidra/Extensions/Bundle/CustomCpu/data/languages/custom.ldefs",
            "a module of another kind": "ghidra/Ghidra/Features/Board/data/languages/board.ldefs",
            "a module beside the application": "ghidra/GPL/Gnu/data/languages/gnu.ldefs",
            "a file elsewhere in a module's data": "ghidra/Ghidra/Processors/Deep/data/more/sets/deep.ldefs",
            "an extension in the workspace's settings":
                "analysis/settings/ghidra/ghidra_1.0_PUBLIC/Extensions/Mine/data/languages/mine.ldefs",
        }
        for number, (place, path) in enumerate(places.items()):
            with self.subTest(place):
                processor = f"NEW{number}:LE:32:default"
                result, launched = self.analyze_as(processor, more={path: f'<language id="{processor}"/>'})
                self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))

    @unittest.skipIf(os.name == "nt", "a link to a folder needs a privilege on Windows")
    def test_03_L7_a_module_linked_into_the_installation_is_listed_and_links_back_into_it_end(self):
        import threading
        from generative_driver.toolkit import call_tool
        outside = Path(tempfile.mkdtemp(prefix="gdmodule-")).resolve()
        self.addCleanup(shutil.rmtree, outside, True)
        (outside / "data/languages").mkdir(parents=True)
        (outside / "data/languages/linked.ldefs").write_text('<language id="LINKED:LE:32:default"/>', encoding="utf-8")
        root = self.scripted_ghidra(export())
        listed = root / "ghidra/Ghidra/Processors/Other/data/languages"
        listed.mkdir(parents=True)
        (listed / "other.ldefs").write_text('<language id="OTHER:BE:16:default"/>', encoding="utf-8")
        (root / "ghidra/Ghidra/Extensions").mkdir()
        os.symlink(outside, root / "ghidra/Ghidra/Extensions/Linked")
        for name in ("one", "two", "three"):  # Followed again at every turn, three links back are never read through.
            os.symlink(root / "ghidra/Ghidra", outside / "data" / name)
        results = {}

        def analyze(processor):
            results[processor] = call_tool("ghidra_run", {
                "run_dir": str(root / "run" / processor[-5:]), "workspace": str(root / "analysis" / processor[-5:]),
                "image": str(root / "image.bin"), "base_address": "08000000", "processor": processor,
                "ghidra_path": str(root / "ghidra"), "java_home": str(root / "jdk"),
                "export_dir": str(root / "exports" / processor[-5:]), "timeout_s": 60})

        for processor in ("LINKED:LE:32:default", "LINKED:LE:32:other"):
            call = threading.Thread(target=analyze, args=(processor,), daemon=True)
            call.start()
            call.join(60)
            self.assertFalse(call.is_alive(), "The folders linked back into the installation are still being read")
        self.assertTrue(results["LINKED:LE:32:default"]["ok"], results["LINKED:LE:32:default"].get("reasons"))
        self.assertEqual(results["LINKED:LE:32:other"]["reasons"], [
            "processor is not a language id of this Ghidra: LINKED:LE:32:other. "
            "Its ids for LINKED: LINKED:LE:32:default"])

    def test_03_L6_definitions_that_cannot_be_read_as_xml_leave_nothing_refused(self):
        more = {"ghidra/Ghidra/Processors/Broken/data/languages/broken.ldefs": '<language id="INV:LE:32:cut"'}
        result, launched = self.analyze_as("INV:LE:32:IMAC", more=more)
        self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))

    def test_03_L8_launch_properties_that_name_modules_kept_elsewhere_leave_nothing_refused(self):
        properties = "ghidra/support/launch.properties"
        shipped = "# Set default encoding to UTF8\nVMARGS=-Dfile.encoding=UTF8\n"
        named = {
            "a Java option": "VMARGS=-Dghidra.external.modules=/opt/CustomCpu\n",
            "a Java option of one platform": "  VMARGS_LINUX = -Dghidra.external.modules=/opt/CustomCpu\r\n",
            "an environment variable": "ENVVARS=JAVA_TOOL_OPTIONS=-Dghidra.external.modules=/opt/CustomCpu\n",
        }
        for how, line in named.items():
            with self.subTest(how):
                result, launched = self.analyze_as("INV:LE:32:IMAC", more={properties: shipped + line})
                self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))
        with self.subTest("properties that cannot be read"):
            result, launched = self.analyze_as("INV:LE:32:IMAC", more={properties + "/folder": ""})
            self.assertEqual((result["ok"], launched), (True, True), result.get("reasons"))
        unnamed = {
            "no such option": shipped,
            "comments": shipped + "#VMARGS=-Dghidra.external.modules=/opt/CustomCpu\n"
                                  "  // VMARGS=-Dghidra.external.modules=/opt/CustomCpu\n",
        }
        for how, text in unnamed.items():
            with self.subTest(how):
                result, launched = self.analyze_as("INV:LE:32:IMAC", more={properties: text})
                self.assertEqual((result["ok"], launched), (False, False), result)

    def test_a_truncated_reference_table_verifies_is_reported_and_is_hashed(self):
        files = export(navigation=manifest(references_tsv={"rows": 1, "rows_found": 3, "truncated": True}))
        result, root = self.analyze(files)
        self.assertTrue(result["ok"], result.get("reasons"))
        table = result["exports"]["navigation"]["tables"]["references.tsv"]
        self.assertEqual((table["rows"], table["rows_found"], table["truncated"]), (1, 3, True))
        self.assertEqual(table["bytes"], len(REFERENCES.encode("utf-8")))
        self.assertEqual(result["exports"]["truncated"], ["references.tsv"])
        events = [json.loads(line) for line in (root / "run/events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events[-1]["files"].get(str(root / "exports/references.tsv")),
                         hashlib.sha256(REFERENCES.encode("utf-8")).hexdigest())

    def test_a_missing_or_inconsistent_navigation_table_fails_verification(self):
        header = REFERENCES.split("\n", 1)[0] + "\n"
        long_row = "08000042\t08000040\t08000058\t08000058\t" + "X" * 1100 + "\n"
        cases = {
            "table missing": ({k: v for k, v in export().items() if k != "references.tsv"}, "references.tsv"),
            "manifest missing": ({k: v for k, v in export().items() if k != "navigation.json"}, "navigation.json"),
            "wrong header": (export(references="source\tsource_function\ttarget\ttarget_function\tkind\n"
                                               + REFERENCES.split("\n", 1)[1]), "references.tsv"),
            "stray field": (export(references=header + "08000042\t08000040\t08000058\t08000058\tDATA\textra\n"),
                            "references.tsv"),
            "row count": (export(navigation=manifest(references_tsv={"rows": 2, "rows_found": 2,
                                                                     "truncated": False})), "references.tsv"),
            "unreported truncation": (export(navigation=manifest(references_tsv={"rows": 1, "rows_found": 3,
                                                                                 "truncated": False})),
                                      "references.tsv"),
            "over the bound": (export(references=header + long_row, navigation=manifest(
                1024, references_tsv={"rows": 1, "rows_found": 1, "truncated": False})), "references.tsv"),
            "strings table missing": ({k: v for k, v in export().items() if k != "strings.tsv"}, "strings.tsv"),
            "raw tab in a string value": (export(strings=STRINGS.replace("hello from", "hello\tfrom")),
                                          "strings.tsv"),
            "switch table missing": ({k: v for k, v in export().items() if k != "switches.tsv"}, "switches.tsv"),
            "case without its target": (export(switches=SWITCHES.replace("\t08000078", "")), "switches.tsv"),
        }
        for name, (files, culprit) in cases.items():
            with self.subTest(name):
                result, _ = self.analyze(files)
                self.assertFalse(result["ok"], result.get("exports"))
                self.assertTrue(any(culprit in reason for reason in result["reasons"]), result["reasons"])

    def test_a_requested_table_bound_reaches_the_exporter_and_must_be_the_one_it_records(self):
        recorded = lambda bound: export(navigation=manifest(bound, references_tsv={"rows": 1, "rows_found": 1,
                                                                                    "truncated": False}))
        result, root = self.analyze(recorded(16777216))
        self.assertTrue(result["ok"], result.get("reasons"))
        self.assertEqual(exporter_arguments(root), [str(root / "exports")])
        result, root = self.analyze(recorded(4096), navigation_max_bytes=4096)
        self.assertTrue(result["ok"], result.get("reasons"))
        self.assertEqual(exporter_arguments(root), [str(root / "exports"), "4096"])
        self.assertEqual(result["exports"]["navigation"]["max_bytes"], 4096)
        result, _ = self.analyze(recorded(16777216), navigation_max_bytes=4096)
        self.assertFalse(result["ok"])
        self.assertTrue(any("navigation.json" in reason for reason in result["reasons"]), result["reasons"])
        for bound in (1023, (1 << 30) + 1, True, "4096"):
            with self.subTest(bound=bound):
                result, root = self.analyze(recorded(4096), navigation_max_bytes=bound)
                self.assertFalse(result["ok"])
                self.assertTrue(any("navigation_max_bytes" in reason for reason in result["reasons"]), result)
                self.assertFalse((root / "argv.json").exists())

    def test_the_workspace_helper_passes_a_requested_bound_from_its_command_line(self):
        from generative_driver.toolkit import resources_root
        root = self.scripted_ghidra(export(navigation=manifest(4096, references_tsv={"rows": 1, "rows_found": 1,
                                                                                     "truncated": False})))
        completed = subprocess.run([sys.executable, str(resources_root() / "tools/workspace/ghidra_run.py"),
            "--workspace", str(root / "analysis"), "--image", str(root / "image.bin"), "--base-address", "08000000",
            "--processor", "ARM:LE:32:Cortex", "--ghidra-path", str(root / "ghidra"), "--java-home", str(root / "jdk"),
            "--export-dir", str(root / "exports"),
            "--script-path", str(resources_root() / "tools/workspace"),
            "--navigation-max-bytes", "4096"], capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(exporter_arguments(root), [str(root / "exports"), "4096"])
        self.assertEqual(json.loads(completed.stdout)["exports"]["navigation"]["max_bytes"], 4096)

    def test_01_B5_ghidra_run_without_a_script_path_gives_the_analyzer_the_workspace_helpers_folder(self):
        from generative_driver.toolkit import resources_root
        # As the kit analysis calls it for a raw Cortex-M image: the pre-script named, no script folder.
        result, root = self.analyze(export(), prescripts=["SeedCortexM.java"])
        self.assertTrue(result["ok"], result.get("reasons"))
        argv = json.loads((root / "argv.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(argv[argv.index("-scriptPath") + 1]), resources_root() / "tools" / "workspace")
        self.assertEqual(argv[argv.index("-preScript") + 1], "SeedCortexM.java")

    def test_01_B5_the_two_scripts_are_beside_the_helper_and_the_skills_are_the_three_a_run_uses(self):
        from generative_driver.analysis import firmware_analysis_inputs
        from generative_driver.toolkit import resources_root
        helpers = resources_root() / "tools" / "workspace"
        skills = resources_root() / "toolchain" / "skills"
        self.assertEqual(sorted(path.name for path in skills.iterdir() if not path.name.startswith(".")),
                         ["find-datasheet", "interpret-interface", "interpret-selfdescribing"])
        with tempfile.TemporaryDirectory() as temp:
            named = firmware_analysis_inputs(Path(temp) / "context", {})
        self.assertEqual(Path(named["ghidra_run.py"]), helpers / "ghidra_run.py")
        for script in ("ExportDecomp.java", "SeedCortexM.java"):
            with self.subTest(script=script):
                self.assertEqual(Path(named[script]), helpers / script)
                self.assertTrue((helpers / script).is_file())


if __name__ == "__main__":
    unittest.main()
