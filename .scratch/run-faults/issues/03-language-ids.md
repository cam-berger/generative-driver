# A language id that is not installed

Status: resolved

Seams: analysis kit (`resources/tools/workspace/ghidra_run.py`).

## What to build

Interface 3 of the spec.

## Behaviours to test first

- L1. An id that no `.ldefs` file lists is refused before Ghidra is launched, with the ids of the same processor.
- L2. A listed id is launched as before.
- L3. A folder with no `.ldefs` file is not checked.
- L4. An id is read as XML states it: either quote, space around `=`, nothing from a comment.
- L5. The languages of every module the launch can load are listed: a module one folder deeper, of another kind,
  beside the application (`GPL`), a file elsewhere in a module's data, an extension in the workspace's settings.
- L6. Definitions that cannot be read as XML leave nothing refused.
- L7. A module linked into the installation is listed, and links back into it end.
- L8. Launch properties that name modules kept elsewhere, or that cannot be read, leave nothing refused; a comment
  that names them does not count.

## Done

`installed_languages` and `unknown_language` in `ghidra_run.py`, called by `run` beside `preflight`;
`test_03_L1` to `L3` in `tests/test_ghidra_exports.py`, against a scripted Ghidra with invented `.ldefs` files. The
files read were those of `Ghidra/Processors/*/data/languages` and `Ghidra/Extensions/*/data/languages`, found by a
pattern.

After review (2026-12-20): that list could be short, and a short list refuses an id Ghidra accepts. Ghidra (read at
11.3.2 and 12.2) finds a module up to three folders below `Ghidra` and below `GPL`
(`ModuleUtilities.findModuleRootDirectories`), takes every entry of its extension folders as one
(`GhidraApplicationLayout.findGhidraModules`), collects `.ldefs` files from anywhere in a module's `data`
(`GModule.accumulateDataFilesByExtension`) and reads `id` with an XML parser (`SleighLanguageProvider.read`). Its
second extension folder is in the user's settings, which `build_env` puts in the workspace
(`-Dapplication.settingsdir`), so extensions the operator installed for their own use are not loaded by this launch
and are not looked for. `installed_languages` now reads every `.ldefs` file under `Ghidra`, `GPL` and the
workspace's `settings`, following links, as XML, and gives no list when one cannot be read (L4 to L7). It is not
asked for a folder `preflight` refused. `tests/native_ghidra.py` has L1 for the real-Ghidra jobs.

After the second review (2026-12-20): the launcher (`support/launch.sh` and `launch.bat`, read at 11.3.2 and 12.2)
gives every launch the `VMARGS` lines of the installation's `support/launch.properties` as Java options, ahead of
the helper's own, and sets its `ENVVARS` lines as environment variables where they are unset, which the Java
option variables are once `build_env` has dropped them. A line there can so define `ghidra.external.modules`, and
Ghidra then loads the modules it lists (`GhidraApplicationLayout.findGhidraModules`), which the list above lacks.
`names_external_modules` reads that file as the launcher's `LaunchProperties` does, a line that starts with `#` or
`//` being a comment, and `installed_languages` gives no list when a line names the property or the file cannot be
read (L8). The folders the property lists are not read instead: that needs the launcher's reading of the value
(variables it expands, the platform's path separator) repeated here, for a property Ghidra's source describes as a
developer's.

Left: the property is looked for by its name in that file only. One that reaches the launch from text the file
takes from elsewhere, a `${variable}` the launcher expands (12.2) or a file of Java options a line names, is not
seen. A file Ghidra would not load, in a `build` folder or an uninstalled extension, still counts, so its ids are
let through to Ghidra.
