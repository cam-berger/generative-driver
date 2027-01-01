"""A stand-in for `esptool` and `espefuse`, the programs that talk to the loader of an ESP32 on a serial port.

The kit starts them as `[sys.executable, '-m', 'esptool', ...]`, and they are optional. `installed(folder)` writes
modules of these names, and a test puts that folder first on PYTHONPATH, so that the stand-ins are started in place of
any installed ones on macOS and on Windows alike.

It reads no chip. It prints what esptool 5.7.0 prints (its source, and what it said on a port that is not there and to
an ESP32 in Espressif's emulator), and it hands out the flash that the test gives it. So it shows what the kit asks of
these programs and what it makes of their answers, and nothing a test sees through it is physical evidence.

The environment variable `ESPTOOL_STAND_IN_STATE` names a folder the test owns. `chip(folder, flash, **scenario)` puts
the chip there, and each launch appends one JSON line to `launches.jsonl`: the program, the kind of launch, its
arguments, and whether the application ran before it. `application` in the folder says whether it runs now: a launch
with `--before default-reset` stops it, and one that ends with a hard reset starts it. A key of the scenario that is
absent takes the value of `DEFAULTS`:

- `name`, `mac`, `flash_size`: what the chip says of itself, `flash_size` as esptool prints it, or null for `Unknown`.
- `fuses`: the values that `espefuse summary` prints, by fuse. `secure_download`: whether the chip is in Secure
  Download Mode, in which it answers nothing but its name.
- `stub`: whether esptool's own program runs on the chip, which sends a checksum of each reading.
- `port`: whether the port can be opened. `reset_line`: whether it can reset the chip, which a TCP socket cannot; then
  every launch says so and still ends with 0. `installed`: whether the programs are installed, or `old` for version 4.
- `exit`: the exit code of a kind of launch, or a list of them for its launches in turn. The kinds are `flash-id`,
  `read-flash`, `chip-id`, `get-security-info` and `summary`.
- `too_fast`: the speeds at which a reading fails.
- `wrong`: for each reading in turn, the addresses whose bytes come out wrong; a reading past the list has none.
- `outlast`: for a kind of launch, the seconds it waits before it does anything, or a list of them in turn.
- `writes`: an address whose byte the application changes each time it runs between two launches.

This module holds no test. A test imports it for `installed`, `chip`, `launches` and `runs`.
"""
import json
import os
import sys
import time
from pathlib import Path

STATE = 'ESPTOOL_STAND_IN_STATE'
DEFAULTS = {'name': 'ESP32-S3 (QFN56) (revision v0.2)', 'mac': '80:45:6b:2d:2f:6c', 'flash_size': '1MB',
            'fuses': {'SPI_BOOT_CRYPT_CNT': 'Disable', 'SECURE_BOOT_EN': 'False'}, 'secure_download': False,
            'stub': True, 'port': True, 'reset_line': True, 'installed': True, 'exit': {}, 'too_fast': [], 'wrong': [],
            'outlast': {}, 'writes': None}
KINDS = ('flash-id', 'read-flash', 'chip-id', 'get-security-info', 'summary')


def installed(folder):
    """Put modules `esptool` and `espefuse` that are this stand-in into `folder`."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    for program in ('esptool', 'espefuse'):
        (Path(folder) / (program + '.py')).write_text(
            'import sys\nsys.path.insert(0, %r)\nfrom esptool_stand_in import main\nraise SystemExit(main(%r))\n'
            % (str(Path(__file__).resolve().parent), program), encoding='utf-8')
    return str(folder)


def chip(folder, flash=None, **scenario):
    """Put a chip into `folder`: its `flash`, unless that is given already, and the scenario of its launches. Its
    application runs."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    if flash is not None:
        (Path(folder) / 'flash.bin').write_bytes(flash)
        (Path(folder) / 'application').write_text('runs')
    (Path(folder) / 'scenario.json').write_text(json.dumps(scenario), encoding='utf-8')


def launches(folder):
    """The launches recorded in `folder`, in order, each as its record."""
    path = Path(folder) / 'launches.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.is_file() else []


def runs(folder):
    """Whether the chip's application runs now."""
    return (Path(folder) / 'application').is_file()


def _after(arguments):
    return arguments[arguments.index('--after') + 1] if '--after' in arguments else None


def _printed(kind, arguments, scenario, port):
    """What a launch of this kind prints once the chip answered, and its exit code."""
    lines = ['Connected to ESP32-S3 on %s:' % port]
    if scenario['secure_download'] and kind != 'get-security-info':
        return [*lines, 'Chip type:          ESP32-S3 in Secure Download Mode', '',
                "A fatal error occurred: The '%s' command is not available in Secure Download Mode." % kind], 2
    if kind == 'get-security-info':
        return [*lines, 'Chip type:          ESP32-S3 in Secure Download Mode', '', 'Security Information:',
                'Hard resetting via RTS pin...'], 0
    if kind == 'summary':
        fuses = ['%-50s %-50s = %s R/W (0b000)' % (name + ' (BLOCK0)', 'A fuse', value)
                 for name, value in scenario['fuses'].items()]
        return ['EFUSE_NAME (Block) Description  = [Meaningful Value] [Readable/Writeable] (Hex Value)', '-' * 80,
                'Security fuses:', *fuses], 0
    lines += ['Chip type:          ' + scenario['name'], 'Features:           Wi-Fi, BT 5 (LE), Dual Core + LP Core',
              'Crystal frequency:  40MHz', 'MAC:                ' + scenario['mac'], '']
    if scenario['stub']:
        lines += ['Uploading stub flasher...', 'Running stub flasher...', 'Stub flasher running.', '']
    else:
        lines += ['Stub flasher is not yet supported on ESP32-S3, it will be available in a future release', '']
    if kind == 'flash-id':
        lines += ['Flash Memory Information:', '=' * 25, 'Manufacturer: 5e', 'Device: 4014',
                  'Detected flash size: ' + (scenario['flash_size'] or 'Unknown')]
    elif kind == 'read-flash':
        lines.append('Read %s bytes from %s in 1.0 seconds (900.0 kbit/s) to %r.' % (
            arguments[-2], arguments[-3], arguments[-1]))
    if _after(arguments) == 'hard-reset':
        lines.append('Hard resetting via RTS pin...')
    else:
        lines.append('Staying in bootloader.')  # The stub goes back to the loader too.
    return lines, 0


def _read(folder, scenario, arguments, earlier):
    """Leave the flash that a reading asks for in its file, with the wrong bytes of the scenario."""
    start, size = int(arguments[-3], 0), int(arguments[-2], 0)
    data = bytearray((folder / 'flash.bin').read_bytes()[start:start + size])
    for address in (scenario['wrong'][earlier:] or [()])[0]:
        if start <= address < start + len(data):
            data[address - start] ^= 0x10
    Path(arguments[-1]).write_bytes(data)


def main(program):
    arguments = sys.argv[1:]
    folder = Path(os.environ[STATE])
    scenario = {**DEFAULTS, **json.loads((folder / 'scenario.json').read_text(encoding='utf-8'))}
    kind = next((name for name in KINDS if name in arguments), None)
    if scenario['installed'] is False:
        sys.stderr.write("%s: No module named %s\n" % (sys.executable, program))
        return 1
    if scenario['installed'] == 'old' and kind == 'flash-id':
        sys.stderr.write("esptool: error: argument operation: invalid choice: 'flash-id' (choose from 'load_ram')\n")
        return 2
    launches_before = launches(folder)
    earlier = sum(launch['kind'] == kind for launch in launches_before)
    port, running = arguments[arguments.index('--port') + 1], runs(folder)
    with open(folder / 'launches.jsonl', 'a', encoding='utf-8') as stream:
        stream.write(json.dumps({'program': program, 'kind': kind, 'arguments': arguments,
                                 'application_ran': running}) + '\n')
    wait = scenario['outlast'].get(kind, 0)
    time.sleep((wait[earlier:] or [0])[0] if isinstance(wait, list) else wait)
    print('esptool v5.7.0' if program == 'esptool' else 'espefuse v5.7.0')
    print('Serial port %s:' % port)
    if not scenario['port']:
        sys.stderr.write("\nERROR: A fatal error occurred: Could not open %s, the port is busy or doesn't exist.\n"
                         '\nHint: Check if the port is correct and ESP connected\n' % port)
        return 2
    if running and scenario['writes'] is not None and kind != 'chip-id':
        # The application ran since the last launch, and wrote one byte of the flash.
        flash = bytearray((folder / 'flash.bin').read_bytes())
        flash[scenario['writes']] ^= 0x01
        (folder / 'flash.bin').write_bytes(flash)
    codes = scenario['exit'].get(kind, 0)
    code = (codes[earlier:] or [0])[0] if isinstance(codes, list) else codes
    if not scenario['reset_line']:
        print("NOTE: It's not possible to reset the chip over a TCP socket. Automatic resetting to bootloader has been "
              'disabled, reset the chip manually.')
        code = code or (2 if running else 0)  # The application does not answer.
    elif 'default-reset' in arguments:
        (folder / 'application').unlink(missing_ok=True)
    speed = int(arguments[arguments.index('-b') + 1]) if '-b' in arguments else None
    if code or speed in scenario['too_fast']:
        sys.stderr.write('\nA fatal error occurred: Failed to connect to ESP32-S3: No serial data received.\n')
        return code or 2
    lines, code = _printed(kind, arguments, scenario, port)
    if kind == 'read-flash' and not code:
        _read(folder, scenario, arguments, earlier)
    print('\n'.join(lines))
    if _after(arguments) == 'hard-reset' and not code and scenario['reset_line']:
        (folder / 'application').write_text('runs')
    return code
