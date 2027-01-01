"""The two kinds of chip that the kit reads firmware from, and how each is identified, read and left.

`firmware_source` reads a source of a run through one of the readers below, which have one interface: `identify`,
`read` one block, `leave`. A reader that cannot go on raises `Ended`, which says how the reading ended
(`firmware-acquisition` ticket 02, ADR 0020). The tools `acquire_flash` and `acquire_stm32_flash` share what the readers
know of the programs they launch, until ticket 03 turns the readers into rows of data."""
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ..service_log import caught

# The states in which a reading ends (ADR 0020, decision 8).
COMPLETE, UNSETTLED, BLANK, PROTECTED, REFUSED, FAILED, SKIPPED = (
    'complete', 'unsettled', 'blank', 'protected', 'refused', 'failed', 'skipped')
# How long a launch may run, in seconds: one that asks the chip what it is, one that reads a block, and the one that
# returns the chip to its application.
IDENTIFY_SECONDS, READ_SECONDS, RETURN_SECONDS = 60, 600, 30
# Where an STM32's main flash begins: the one address its readers read from.
STM32_FLASH_START = 0x08000000
_ESCAPE_SEQUENCE = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])')

# The fuses that protect an ESP32's flash, as `espefuse summary` names them: those of the first ESP32, then those of the
# later chips.
_FUSES = (
    (('FLASH_CRYPT_CNT', 'crypt_cnt'), ('ABS_DONE_0', 'bool'), ('ABS_DONE_1', 'bool')),
    (('SPI_BOOT_CRYPT_CNT', 'crypt_cnt'), ('SECURE_BOOT_EN', 'bool')),
)
# What esptool 4 and 5 print once their own program, the stub, runs on the chip. It sends a checksum of what it read,
# and esptool compares it. The loader in the chip's ROM sends none.
ESP_STUB_RUNS = re.compile(r'\bstub (?:flasher )?(?:is already )?running', re.IGNORECASE)
# What esptool says on a port without the lines that reset a chip, such as `socket://`. It still ends with 0.
_NO_RESET = 'not possible to reset the chip'


class Ended(Exception):
    """A reading that ended before its flash was whole: its `state`, a `reason` that a worker may read and so never
    names the connection, a `cause` in the words of the program for the operator, and `details`."""

    def __init__(self, state, reason, cause=None, **details):
        super().__init__(reason)
        self.state, self.reason, self.cause, self.details = state, reason, cause, details


def launched(command, folder, seconds, started=lambda: None):
    """One launch of an installed program, as its exit code and its text: its standard output, then its standard
    error, each decoded as UTF-8 with replacement and with escape sequences removed. A launch that runs past `seconds`
    is stopped, and its exit code is None. `command` is an argument list, started without a shell in `folder`;
    `started()` is called once the program runs, so a launch the system could not start is told from one that touched
    the chip."""
    with tempfile.TemporaryFile(dir=folder) as output, tempfile.TemporaryFile(dir=folder) as errors:
        process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=output, stderr=errors)
        started()
        try:
            code = process.wait(seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = None
        parts = []
        for stream in (output, errors):
            stream.seek(0)
            parts.append(_ESCAPE_SEQUENCE.sub('', stream.read().decode('utf-8', 'replace')))
    return code, ''.join(parts)


class Reader:
    """What the readers of both chips share. `source` is a run's source as its record holds it, and `folder` gets
    `launches.txt`, the text of every launch. `allow_reset` says whether the operator allows the application to be
    stopped."""

    def __init__(self, source, folder, allow_reset):
        self.source, self.folder, self.allow_reset = source, Path(folder), allow_reset
        self.entered = False  # Whether a launch may have stopped the application.
        self.answered = False  # Whether a chip answered, or may have: a launch that was stopped does not say.
        self.details = {}  # What the launches said of the chip, for the operator.

    def _launch(self, command, seconds):
        """The exit code and the text of one launch, which is also kept in `launches.txt` with its command."""
        code, text = launched(command, self.folder, seconds)
        ended = 'stopped after %d seconds' % seconds if code is None else 'exit %d' % code
        try:
            with open(self.folder / 'launches.txt', 'a', encoding='utf-8') as log:
                log.write('$ %s\n%s\n(%s)\n\n' % (' '.join(command), text.strip(), ended))
        except OSError as error:  # What the launch did to the chip counts all the same.
            caught(error, tool='read_firmware_source')
        return code, text

    def _size(self):
        """The size to read: what the source says, otherwise what the chip reported. Without one there is no
        reading."""
        given = self.source.get('size')
        size = int(given, 16) if given else self.details['reported_size']
        if not size:
            raise Ended(SKIPPED, 'The chip reports no flash size, and the source gives none')
        return size

    def leave(self):
        """Whether the chip runs its application again, or None when no launch stopped it."""
        if not self.entered:
            return None
        try:
            code, text = self._launch(self._returning(), RETURN_SECONDS)
        except OSError:
            return False
        return code == 0 and _NO_RESET not in text

    def _returning(self):
        """The command of the launch that returns the chip to its application."""
        raise NotImplementedError


class Esp32(Reader):
    """An ESP32 on a serial port. Its loader answers `esptool`, and the application is stopped while it does, so a
    reading needs the reset grant."""

    def __init__(self, source, folder, allow_reset):
        super().__init__(source, folder, allow_reset)
        self.baud = 921600
        self.secure = False  # Whether the chip is in Secure Download Mode.

    def _esptool(self, *arguments, after='no-reset', program='esptool'):
        after = [] if program == 'espefuse' else ['--after', after]  # espefuse has no such option.
        return [sys.executable, '-m', program, '--port', self.source['port'], '--before', 'default-reset', *after,
                *arguments]

    def identify(self):
        """What the chip is, {name, id, protection, start, size}: the flash to read begins at `start`. `id` is its MAC
        address."""
        if not self.allow_reset:
            raise Ended(SKIPPED, 'Reading an ESP32 stops its application, which needs the reset grant')
        code, text = self._launch(self._esptool('flash-id'), IDENTIFY_SECONDS)
        if re.search(r"No module named '?esptool|invalid choice: '?flash-id", text):
            raise Ended(SKIPPED, 'esptool 5 or later is not installed; install "generative-driver[hardware]"')
        # A port that could not be opened reached no chip. Any other launch may have stopped the application.
        self.entered = 'Could not open' not in text
        self.secure = 'Secure Download Mode' in text
        self.answered = code in (0, None) or self.secure
        if self.secure:
            raise Ended(PROTECTED, 'The chip is in Secure Download Mode, in which its flash cannot be read')
        if code != 0:
            raise Ended(FAILED, 'No ESP32 answered', cause=said(text))
        name = esp_chip_name(text)
        mac = re.search(r'^MAC:\s*(\S+)', text, re.MULTILINE)
        self.details = {'chip': name, **({'mac': mac[1]} if mac else {})}
        size = re.search(r'^Detected flash size:\s*(\d+)\s*([KM])B', text, re.MULTILINE)
        code, summary = self._launch(self._esptool('summary', program='espefuse'), IDENTIFY_SECONDS)
        if code != 0:
            raise Ended(FAILED, 'The fuses of the ESP32 could not be read, so its protection is not known',
                        cause=said(summary))
        protection, why = esp_protection_state(summary)
        if protection == 'locked':
            raise Ended(PROTECTED, 'Flash encryption or secure boot is on')
        if protection != 'unlocked':
            raise Ended(REFUSED, 'The fuses do not show whether the flash is protected', cause=why)
        self.details['reported_size'] = int(size[1]) * {'K': 1 << 10, 'M': 1 << 20}[size[2]] if size else None
        return {'name': name, 'id': mac[1] if mac else None, 'protection': 'off', 'start': 0, 'size': self._size()}

    def read(self, address, size, path, seconds):
        """Read `size` bytes from `address` into `path` and return whether the chip sent a checksum of them, which its
        loader does once esptool's own program, the stub, runs. After a failed launch the next ones read slower."""
        code, text = self._launch(self._esptool('-b', str(self.baud), 'read-flash', '0x%08x' % address,
                                                '0x%x' % size, str(path)), min(seconds, READ_SECONDS))
        if code != 0:
            self.baud = 115200
            raise Ended(FAILED, 'A launch that reads the flash failed' if code is not None else
                        'A launch that reads the flash did not end in time', cause=said(text))
        return bool(ESP_STUB_RUNS.search(text))

    def _returning(self):
        # Any command does, since the reset follows it. In Secure Download Mode the chip answers this one only.
        return self._esptool('get-security-info' if self.secure else 'chip-id', after='hard-reset')


class Stm32(Reader):
    """An STM32 behind an ST-LINK probe, read with the operator's `STM32_Programmer_CLI`. Without the reset grant each
    launch connects while the application runs. With it each launch resets and halts the chip, which stays halted
    between two launches, so that a running application cannot write the flash while it is read."""

    def __init__(self, source, folder, allow_reset):
        super().__init__(source, folder, allow_reset)
        self.connection = 'normal' if allow_reset else 'hotplug'

    def _connection(self):
        probe = ['sn=' + self.source['probe']] if self.source.get('probe') else []
        mode = ['mode=NORMAL', 'reset=SWrst'] if self.allow_reset else ['mode=HOTPLUG']
        return [*self.source['program'], '-c', 'port=SWD', *mode, *probe]

    def identify(self):
        """What the chip is, as `Esp32.identify` says it; ST's program names no id of a single chip."""
        try:
            code, text = self._launch([*self._connection(), '-ob', 'displ'], IDENTIFY_SECONDS)
        except OSError as error:
            raise Ended(SKIPPED, 'The program of the debug probe could not be started', cause=str(error)) from None
        self.entered = self.allow_reset
        self.answered = code in (0, None)
        if code != 0:
            raise Ended(FAILED, 'No STM32 answered through the debug probe', cause=said(text))
        protection = stm32_line(text, r'\bRDP[ \t]*:[ \t]*0x([0-9a-f]{2})\b')
        if protection and protection[1].upper() != 'AA':
            raise Ended(PROTECTED, 'The readout protection of the STM32 is on')
        named = stm32_line(text, r'Device name[ \t]*:(.*)$')
        reported = stm32_line(text, r'Flash size[ \t]*:[ \t]*([0-9]+)[ \t]*([KM])Bytes')
        name = (named[1].strip() or None) if named else None
        self.details = {**({'chip': name} if name else {}), 'connection': self.connection, 'reported_size':
                        int(reported[1]) * {'K': 1 << 10, 'M': 1 << 20}[reported[2].upper()] if reported else None}
        return {'name': name, 'id': None, 'protection': 'off' if protection else None, 'start': STM32_FLASH_START,
                'size': self._size()}

    def read(self, address, size, path, seconds):
        """Read `size` bytes from `address` into `path`. ST's program sends no checksum of them, so this returns
        False."""
        code, text = self._launch([*self._connection(), '--upload', '0x%08x' % address, str(size), str(path)],
                                  min(seconds, READ_SECONDS))
        if code != 0:
            raise Ended(FAILED, 'A launch that reads the flash failed' if code is not None else
                        'A launch that reads the flash did not end in time', cause=said(text))
        return False

    def _returning(self):
        probe = ['sn=' + self.source['probe']] if self.source.get('probe') else []
        return [*self.source['program'], '-c', 'port=SWD', 'mode=HOTPLUG', *probe, '-rst']


# The reader of each kind of source that is a chip. A file needs none.
CHIPS = {'esptool': Esp32, 'stm32-programmer': Stm32}


def said(text):
    """The end of a program's `text`, which says why it failed, on one line."""
    return ' '.join(text.split())[-300:] or None


def stm32_line(text, pattern):
    """The first match of `pattern` in the text of ST's program, without regard to letter case, or None."""
    return re.search(pattern, text, re.IGNORECASE | re.MULTILINE)


def stm32_command(program):
    """Whether `program` is a command that can be started: a list of nonempty strings whose first is the absolute path
    of an existing file. A path is absolute as it is where the command is configured: on Windows it names its
    drive."""
    return (isinstance(program, list) and bool(program) and all(isinstance(part, str) and part for part in program)
            and Path(program[0]).is_absolute() and os.path.isfile(program[0]))


def esp_chip_name(output):
    """Parse the chip description from esptool 4 (`Chip is ...`) or esptool 5 (`Chip type: ...`) output."""
    for line in output.splitlines():
        if 'Chip is' in line:
            parsed = line.split('Detecting chip type...')[-1].strip()
            return parsed or line.strip()
        match = re.match(r'^\s*Chip type:\s*(.+?)\s*$', line, re.IGNORECASE)
        if match:
            return match.group(1)
    return 'unknown'


def _fuse_status(kind, token):
    """Classify one efuse value token as 'locked', 'unlocked' or 'unknown'."""
    lowered = token.lower()
    if kind == 'bool':
        if lowered in ('true', '1', '0b1', 'enable', 'enabled'):
            return 'locked'
        if lowered in ('false', '0', '0b0', 'disable', 'disabled'):
            return 'unlocked'
        return 'unknown'
    if lowered in ('enable', 'enabled'):
        return 'locked'
    if lowered in ('disable', 'disabled'):
        return 'unlocked'
    try:
        value = int(token, 0)
    except ValueError:
        return 'unknown'
    if value < 0:
        return 'unknown'
    return 'locked' if value.bit_count() % 2 == 1 else 'unlocked'


def esp_protection_state(summary):
    """('locked' | 'unlocked' | 'unknown', reason) from the text of `espefuse summary`. Its fuses tell the first ESP32
    from the later chips. The chip's name does not count, since esptool also puts into it what the package holds."""
    seen = {}
    for line in summary.splitlines():
        for field, kind in itertools.chain(*_FUSES):
            match = re.match(r'^\s*' + re.escape(field) + r'\b[^=]*=\s*(\S+)', line)
            if match:
                seen[field] = _fuse_status(kind, match.group(1))
    if any(state == 'locked' for state in seen.values()):
        return 'locked', 'flash encryption or secure boot is set; class 1 unavailable'
    missing = min(([field for field, _ in fuses if seen.get(field) != 'unlocked'] for fuses in _FUSES), key=len)
    if missing:
        return ('unknown', 'Flash protection state is unknown (missing or unreadable fuse fields: '
                + ', '.join(missing) + '); no dump was attempted')
    return 'unlocked', None


def esp_image_identity(app, elf):
    """{chip_id, arch} of a carved app image: the id its header names, and the architecture the converter wrote
    `elf` for (None when `elf` is None, as it is when nothing was converted)."""
    chip_id = arch = None
    try:
        with open(app, "rb") as fh:
            header = fh.read(14)
        if len(header) == 14 and header[0] == 0xE9:
            chip_id = int.from_bytes(header[12:14], "little")
        if elf is not None:
            with open(elf + ".segments.json", encoding="utf-8") as fh:
                arch = json.load(fh).get("arch")
    except (OSError, ValueError):
        pass
    return {"chip_id": chip_id, "arch": arch}
