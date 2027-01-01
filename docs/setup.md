# Installation and runtime setup

[Install first](../README.md). Below, `python` means your installation’s executable: `.venv/bin/python` on macOS or `.venv\Scripts\python.exe` on Windows. Quote paths containing spaces. No activation is required. With uv, use `uv run` in place of `python` from the checkout, for example `uv run python -m generative_driver doctor`; clients that need an absolute interpreter path take the same `.venv` executable.

For an older Windows checkout created before `.gitattributes`, use a fresh clone: converted line endings change bytes that the tool hashes.

## Configure Codex

Install and authenticate the Codex CLI. [Verify the OpenAI CLI](codex.md#verify-the-openai-cli) before selecting a command named `codex`.

```sh
python -m generative_driver configure --executor codex --command "/absolute/path/to/codex" --model YOUR_MODEL
```

Model runs default to the configured Codex executor. Use the installed `.exe` path on Windows. Pass wrapper arguments with repeated `--argument` flags. Credentials stay with Codex. Select the model explicitly and optionally set `--reasoning-effort`.

Codex workers inherit standard `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` settings, including lowercase forms, so provider connections work through the operator's proxy.

State defaults to `~/Library/Application Support/GenerativeDriver` on macOS and `%LOCALAPPDATA%\GenerativeDriver` on Windows. Use a leading `--home DIRECTORY` or `GENERATIVE_DRIVER_HOME` for another location. Configure all clients against the same location.

## Start the configurator

On Windows, open a standalone PowerShell window separately from Codex and run these commands.

```powershell
python -m generative_driver service start
python -m generative_driver service status
```

Windows clients require this independent owner because closing a client can terminate its child processes. macOS clients can start it automatically. Generated integrations pin the state directory; manual MCP connections must set matching `GENERATIVE_DRIVER_HOME`.

Restart after upgrades or installation edits too: `service status` reports `"compatible": false` when client/owner code differs; run `service stop`, then `service start`. Restart after reboot or sign-out. Stop explicitly with `python -m generative_driver service stop`; closing a chat does not stop it. Keep the computer awake during runs.

## Add optional hardware tools

From the checkout, with uv, name every extra you want in one command, because `uv sync` removes extras it is not given:

```sh
uv sync --extra dev --extra hardware --extra docs
uv run generative-driver doctor
```

Without uv:

```sh
python -m pip install -e ".[hardware,docs]"
python -m generative_driver doctor
```

USB drivers, permissions, Ghidra and Java are separate installations. Follow vendor instructions and check [supported paths](support.md). Optional analysis tools may run in [Podman](https://podman.io/) containers, which `doctor` reports; native core operation does not require containers or provide container USB forwarding.

Supply the objective, exact serial/USB/FTDI binding and allowed effects. Reads are the default; discovery does not authorize a device. For approved noninteractive tools, set `scoped_tool_approval` to `"bound-device"`. The configurator enforces assigned tools, binding and effects without changing global Codex settings. Resume with `--approve-bound-device-tools` when authorization is already established. The value `"emulator"` and `--approve-emulator-tools` apply only to a run on a supplied device, which a client of the [client interface](client-interface.md) starts.

UART can bind by USB identity from doctor’s `serial_ports`: `{"vendor_id":4292,"product_id":60000,"serial_number":"..."}`. Resolve it each run; missing/ambiguous matches are operator faults. Grants are `read`, `write`, `actuate`, `reset`. Acquisition listens for 500 ms; unsolicited output marks reset-on-open. Such a binding needs `reset` before connecting; ESP flash resets only with that grant.

Firmware runs accept optional absolute `ghidra_home`/`java_home` in run JSON or `driver_start`. The interpreter gets the sealed analysis kit and `ANALYSIS_TOOLS.json`; workers infer architecture/mapping. Missing optional analysis is reported.

## Read a device's firmware

List the places where a run may get the device's firmware, in the order to try them, in run JSON or in `driver_start`:

```json
{"binding": {"port": "/dev/ttyUSB0"}, "effects": ["read", "reset"],
 "firmware_sources": [{"reader": "esptool", "port": "/dev/ttyUSB0"},
                      {"reader": "file", "path": "/absolute/path/to/pump.hex", "origin": "public_release"}]}
```

| `reader` | Where the firmware is | Keys beside `reader` |
|---|---|---|
| `esptool` | An ESP32 on a serial port. It needs esptool 5, which the `hardware` extra installs, and the `reset` grant, because its application is stopped for the reading. | `port`; `size` if the chip reports none |
| `stm32-programmer` | An STM32 behind an ST-LINK debug probe. It needs [STM32CubeProgrammer](#stm32-through-an-st-link). | `probe`, the serial number of the ST-LINK, if several are attached; `size` if the program reports none |
| `file` | A raw binary, an ELF, or a file in Intel HEX, S-record or UF2. | `path`, which is absolute; `origin`, which is `device_dump`, `provided_binary` or `public_release`; `sha256` if you know it |

`size` is hex text, such as `0x400000`. A start is refused when a key is wrong, a file is damaged, STM32CubeProgrammer is needed and not configured, or another run holds a connection.

The configurator reads the sources before the first worker starts. It stops at the first complete one and opens no port that is not listed. Nothing is written, erased or unlocked. A flash is read in blocks of 1 MiB. A block counts once a checksum that the chip computed confirms it, or once two readings in a row agree, of five at most. Interpretation gets every intact application in an ESP32's flash, and `image.bin` is the one that the device starts.

The run's event `firmware_source.finished` says how each source ended, and why:

| State | Meaning |
|---|---|
| `complete` | Every block was confirmed. Only such a reading is used. |
| `unsettled` | No two readings in a row of some block agreed. Check the wiring. An STM32 that is read without the `reset` grant may be writing its flash meanwhile. |
| `blank` | Every byte has the same value. |
| `protected` | The chip reports readout protection, flash encryption or secure boot. |
| `refused` | The chip answered, but its flash shows no application that it starts, or its fuses do not say whether it is protected. |
| `failed` | Nothing answered, or the reading broke off. |
| `skipped` | The `reset` grant, esptool 5 or the size is missing, or STM32CubeProgrammer could not be started. |

- Without a complete reading the run goes on [without firmware](codex.md#documents-and-runs-without-firmware).
- `returned_to_application` in the event says whether a chip that was stopped runs its application again. If it is false, reset the device. A cancel, a shutdown or a spent budget stops a reading, and the chip is returned then too.
- Confirmed blocks stay in the run's folder. A resumed run reads only what is missing from an ESP32. An STM32 is read anew, because ST's program does not tell one chip from another.
- A run on a supplied device takes no sources, because its client gives the firmware.

### STM32 through an ST-LINK

The reading starts `STM32_Programmer_CLI`, the command-line program of STM32CubeProgrammer, which is a separate installation from ST. Save its command once:

```sh
python -m generative_driver configure-program --program stm32-programmer --command "/absolute/path/to/STM32_Programmer_CLI"
```

Use the `.exe` path on Windows. A path that is not absolute is refused, and so is a `.bat` or `.cmd` file. Pass arguments that stand before the tool's own with repeated `--argument` flags. `doctor` reports the program under `dependencies.stm32_programmer` and never starts it. A run keeps the command it started with.

- Without the `reset` grant the chip is neither reset nor halted, and its application runs on. With the grant it is reset to connect and stays halted until the reading is done.
- One run with a debug probe runs at a time. A second is refused until the first has ended.
- On many STM32 families, attaching a probe to a read-protected chip stops its application until the next power cycle. This has not been checked on a chip.
- `"debug_probe": {"kind": "stlink", "serial_number": "..."}` in the run's binding is read as the last source of the list. Its `serial_number` is the source's `probe`.

## Recovery

Save the run ID. Reconnect with `driver_status` or `driver_result`; provide independent observations with `driver_respond`. Cancel explicitly. Resume after resolving the reported cause and checking uncertain physical effects.

An uncertain effect is a write or an actuation that may have been sent to the device and whose outcome the configurator does not know. A write that the device refused is one only when the configurator's readings could not show that nothing changed; `rejection` in the result of that call says why. While one remains, reads go on and every call that would change the device is refused. Stop the earlier execution yourself, check the device, then resolve the effect with one statement:

| Field | Value |
|---|---|
| `effect_resolution` | `confirmed_safe` |
| `observation` | An object with the three fields below. |
| `source` | Who or what observed the device: text that is not blank. |
| `message` | What was observed: text that is not blank. |
| `prior_execution_stopped` | `true`: the earlier execution has stopped. |

The command line and `driver_respond` send the observation alone, so put `effect_resolution` inside it. An `observation.json` for `respond`:

```json
{"effect_resolution": "confirmed_safe", "source": "operator at the bench", "message": "The earlier worker has stopped and the output reads off.", "prior_execution_stopped": true}
```

```sh
python -m generative_driver respond RUN_ID --observation observation.json
```

A statement that lacks a field is refused and changes nothing. A `respond` without `effect_resolution` is an operator message and resolves nothing. A managed session takes the same statement through `device.reconcile(observation, effect_resolution="confirmed_safe")`, as the [extension guide](extending-drivers-and-mcp.md#managed-use-and-generated-mcp) shows.

After a restart of the configurator, a run that was queued or running is blocked until you resume it. It is uncertain only when it holds a pending effect: the stored mark of a write or an actuation whose outcome is not known. A run granted `write` or `actuate` with no pending write or actuation resumes without a statement.

Budgets count wall time from the original start, including stopped time. With explicit approval, extend the total:

```sh
python -m generative_driver resume RUN_ID --budget-seconds 21600 --budget-reason "User-approved continuation after pause"
```

This sets six hours total, not six additional hours. The maximum is seven days; repeating a total adds nothing. MCP uses `budget_seconds` and `budget_reason`. Extensions retain start time, attempts and evidence and record a `run.budget_extended` event.

## Serve a package

A run emits a package: five files of data that the installed tool runs. One command serves a package's tools to an agent over MCP:

```sh
generative-driver serve PACKAGE --binding '{"host": "127.0.0.1", "port": 12345}'
```

The binding above is an example. The package's `README.md` gives the form of the binding for its channel, and its `mcp.json` holds the entry for an MCP client. Reads need no flag. Add `--allow-effect write`, `--allow-effect actuate` or `--allow-effect reset` for each other effect the agent may use. From a checkout, write `uv run generative-driver` or `python -m generative_driver` in place of `generative-driver`. Add `--transport streamable-http --port 8000` for a client that connects to a URL, such as Open WebUI. The [extension guide](extending-drivers-and-mcp.md#serve-a-package) describes the command and gives the entries for Codex and Open WebUI.

The command opens a managed session, in which the configurator holds the device for this package, and writes the session's id to standard error. It closes the session when it ends. In two cases the session stays open and keeps the binding:

- The command was killed, so it never tried the close.
- The close was refused, because a call was still active or an effect is uncertain. The command then writes the reason and the session's id to standard error and exits with a non-zero status.

The session's id is in the command's standard error: at the start, and again with the reason when the close is refused. Where that output goes is up to the MCP client that started the command. Free the session through the SDK, with the package's folder and that id:

```python
from generative_driver.sdk import ManagedDriver

session = ManagedDriver("PACKAGE", "SESSION_ID")
print(session.status("REQUEST_ID"))
print(session.close())
```

Pass `home="DIRECTORY"` to `ManagedDriver` when the command ran with another state directory. The configurator must be running; start it with `service start` when it is not.

`status` with the `_request_id` of a call gives that call's saved result as `result`. After a lost reply, read the result this way and send nothing again. When `result` is null, `invocation_status` says why: `pending` while the call still runs, `interrupted` when it never finished, `unknown` when the session never got that id.

`close` frees the binding. It is refused while a call is still active or an effect is uncertain. The operator then checks the device and resolves the uncertain effect, as the [extension guide](extending-drivers-and-mcp.md#managed-use-and-generated-mcp) says, and closes again. Nothing here repeats a call.

## Developer command line

| Action | Command after `python -m generative_driver` |
|---|---|
| List tools | `tools` |
| Direct tool call | `tool NAME --arguments arguments.json` |
| Start managed run | `run --spec run.json` |
| Inspect | `status RUN_ID`, `events RUN_ID --after CURSOR`, `result RUN_ID` |
| Control | `cancel RUN_ID`, `resume RUN_ID` |
| Supply observation | `respond RUN_ID --observation observation.json` |

The run JSON contains `goal`, `executor`, `inputs`, `binding`, `effects` and `budget_seconds`; a stable `request_id` makes retries idempotent. Put `--home DIRECTORY` before the command. Direct tool calls bypass managed ownership and stage progression.
