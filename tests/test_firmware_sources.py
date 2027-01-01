"""The firmware sources that an operator lists with a run, and the reading that the configurator makes of them
(`firmware-acquisition` ticket 02, ADR 0020).

In-process runs with the scripted workers of `input_path_fixtures.py`, and one service behind the client's MCP server.
Espressif's programs are the stand-ins of `esptool_stand_in.py`, and ST's is that of `stm32_programmer_stand_in.py`.
Temporary homes only: no model, no hardware, and nothing here is physical evidence.
"""
import asyncio
import contextlib
import hashlib
import json
import os
import struct
import sys
import threading
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import esptool_stand_in
import stm32_programmer_stand_in
from generative_driver import tool_process
from generative_driver._toolchain import firmware_readers, firmware_source
from generative_driver.client import call
from generative_driver.setup import configure
from generative_driver.toolkit import call_tool
from package_env import package_env
from test_firmware_acquisition import FACTORY, TWO_REGIONS, flash_image, ota_entry
from test_firmware_formats import hex_line, srec_line, uf2_block
from test_stm32_probe_runs import SERIAL_PORT, STLINK, ProbeCase

PORT, ANOTHER_PORT = '/dev/stand-in-controller', '/dev/another-controller'
ESP32 = {'reader': 'esptool', 'port': PORT}
STM32 = {'reader': 'stm32-programmer'}
HEX_FILE = (hex_line(0, 0, bytes(range(16))) + '\n' + hex_line(0, 1, b'') + '\n').encode()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class SourceCase(ProbeCase):
    """Runs that list firmware sources, in temporary homes."""

    def setUp(self):
        super().setUp()
        self.esp32 = self.root / 'esp32'
        programs = esptool_stand_in.installed(self.root / 'programs')
        path = os.pathsep.join(part for part in (programs, os.environ.get('PYTHONPATH')) if part)
        environment = patch.dict(os.environ, {esptool_stand_in.STATE: str(self.esp32), 'PYTHONPATH': path})
        environment.start()
        self.addCleanup(environment.stop)

    def file(self, data, name='firmware.bin', **more):
        """A source that is a file of these bytes."""
        path = self.root / name
        path.write_bytes(data)
        return {'reader': 'file', 'path': str(path), 'origin': 'provided_binary', **more}


class StartTests(SourceCase):
    """A start with a wrong source is refused before a run exists, and the refusal names the source and the key."""

    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.configure(home=self.home)
        self.controller = self.configurator(self.home)

    def refusals(self, cases):
        """Hold a start with the sources of each case to its refusal."""
        with self.workers(self.controller):
            for label, sources, text in cases:
                with self.subTest(label):
                    self.refused(self.controller, text, firmware_sources=sources)

    def test_02_S1_a_list_that_holds_something_else_than_sources_is_refused(self):
        self.refusals((
            ('no list', 'pump.hex', "firmware_sources must be a list of sources: 'pump.hex'"),
            ('a text', [ESP32, 'pump.hex'], "Firmware source 2 must be an object: 'pump.hex'"),
            ('no reader', [{'port': PORT}],
             'Firmware source 1: reader is missing and must be one of esptool, file, stm32-programmer'),
            ('an unknown reader', [ESP32, {'reader': 'jtag'}],
             "Firmware source 2: reader must be one of esptool, file, stm32-programmer: 'jtag'"),
            ('a reader that is no text', [{'reader': ['file']}],
             "Firmware source 1: reader must be one of esptool, file, stm32-programmer: ['file']")))

    def test_02_S1_a_wrong_an_unknown_or_a_missing_key_is_refused(self):
        file = self.file(b'firmware')
        size = ' must be hex text from 0x1 to 0x10000000: '
        a_file = ' must be the absolute path of a file that is there and not empty: '
        empty, missing = self.file(b'', 'empty.bin')['path'], str(self.root / 'missing.bin')
        self.refusals((
            ('a key of another reader', [{**ESP32, 'probe': 'A1'}], "Firmware source 1: esptool takes no key: 'probe'"),
            ('a missing port', [{'reader': 'esptool'}], 'Firmware source 1: port is missing and must be a serial port'),
            ('an empty port', [{**ESP32, 'port': ' '}], "Firmware source 1: port must be a serial port: ' '"),
            ('a size that is a number', [{**ESP32, 'size': 4096}], 'Firmware source 1: size' + size + '4096'),
            ('a size without its prefix', [{**STM32, 'size': '4096'}], 'Firmware source 1: size' + size + "'4096'"),
            ('no size at all', [{**STM32, 'size': '0x0'}], 'Firmware source 1: size' + size + "'0x0'"),
            ('a size above the bound', [{**STM32, 'size': '0x10000001'}],
             'Firmware source 1: size' + size + "'0x10000001'"),
            ('a probe that is no serial number', [{**STM32, 'probe': 'A-1'}],
             "Firmware source 1: probe must be 1 to 64 letters and digits: 'A-1'"),
            ('a missing path', [{'reader': 'file', 'origin': 'public_release'}],
             'Firmware source 1: path is missing and' + a_file[:-2]),
            ('a path without a file', [ESP32, {**file, 'path': missing}],
             'Firmware source 2: path' + a_file + repr(missing)),
            ('a folder', [{**file, 'path': str(self.root)}], 'Firmware source 1: path' + a_file + repr(str(self.root))),
            ('an empty file', [{**file, 'path': empty}], 'Firmware source 1: path' + a_file + repr(empty)),
            ('a missing origin', [{key: file[key] for key in ('reader', 'path')}],
             'Firmware source 1: origin is missing and must be device_dump, provided_binary or public_release'),
            ('an unknown origin', [{**file, 'origin': 'internet'}],
             "Firmware source 1: origin must be device_dump, provided_binary or public_release: 'internet'"),
            ('a hash that is none', [{**file, 'sha256': 'abc'}],
             "Firmware source 1: sha256 must be the SHA-256 of the file: 'abc'"),
            ('the hash of another file', [{**file, 'sha256': sha256(b'another')}],
             'Firmware source 1: sha256 must be the SHA-256 of the file: %r' % sha256(b'another'))))
        with contextlib.chdir(self.root):  # Where the relative path leads to the file.
            self.refusals((('a relative path', [{**file, 'path': 'firmware.bin'}],
                            'Firmware source 1: path' + a_file + "'firmware.bin'"),))

    def test_02_S1_a_file_that_is_cut_short_or_damaged_is_refused(self):
        cut, damaged = HEX_FILE[:HEX_FILE.index(b'\n') + 1], HEX_FILE.replace(b':10', b':11', 1)
        flash = flash_image([(FACTORY, 'factory'), (0x10, 'ota_0')], (ota_entry(1), b'\xff' * 32))
        self.refusals((
            ('cut short', [self.file(cut, 'cut.hex')], 'Firmware source 1: path: The intel-hex file cannot be read: it '
             'has no end record, so it is cut short'),
            ('damaged', [self.file(damaged, 'damaged.hex')], 'Firmware source 1: path: The intel-hex file cannot be '
             'read: line 1 is not an Intel HEX record'),
            ('a part of a flash', [ESP32, self.file(flash[:0x20000], 'flash.bin')], 'Firmware source 2: path: ota_0, '
             'the application that starts, lies beyond the end of the flash')))

    def test_02_S1_a_file_that_cannot_be_read_is_refused(self):
        read, held = Path.read_bytes, self.file(b'firmware')['path']

        def reading(path):
            if str(path) == held:  # As on Windows, while another program holds the file.
                raise PermissionError(13, 'Permission denied')
            return read(path)
        with patch.object(Path, 'read_bytes', reading):
            self.refusals((('held', [ESP32, self.file(b'firmware')],
                            'Firmware source 2: path: [Errno 13] Permission denied'),))

    def test_02_S1_two_sources_on_one_connection_are_refused(self):
        file, named = self.file(b'firmware'), {**STM32, 'probe': 'A1'}
        spelled = os.path.join(str(self.root), 'home', '..', 'firmware.bin')
        self.refusals((
            ('one port', [ESP32, STM32, {**ESP32, 'size': '0x400000'}],
             'Firmware source 3: port must differ from that of source 1: %r' % PORT),
            ('one port in two spellings', [ESP32, {**ESP32, 'port': '/dev/../dev/stand-in-controller'}],
             "Firmware source 2: port must differ from that of source 1: '/dev/../dev/stand-in-controller'"),
            ('one file', [file, {**file, 'origin': 'device_dump'}],
             'Firmware source 2: path must differ from that of source 1: %r' % file['path']),
            ('one file in two spellings', [file, {**file, 'path': spelled}],
             'Firmware source 2: path must differ from that of source 1: %r' % spelled),
            ('one probe', [named, named], "Firmware source 2: probe must differ from that of source 1: 'A1'"),
            ('a probe that is not named', [named, STM32],
             'Firmware source 2: probe must be named here and in source 1, and differ'),
            ('the first of two is not named', [STM32, named],
             'Firmware source 2: probe must be named here and in source 1, and differ')))
        with self.workers(self.controller):
            self.refused(self.controller, 'binding.debug_probe: probe must be named here and in source 1, and differ',
                         firmware_sources=[named], binding={'debug_probe': STLINK})

    def test_02_S1_an_stm32_needs_its_program_and_a_supplied_device_takes_no_sources(self):
        unconfigured = self.configurator(self.root / 'another home')
        with self.workers(unconfigured):
            self.refused(unconfigured, 'Firmware source 2: stm32-programmer needs STM32CubeProgrammer: run '
                         'generative-driver configure-program --program stm32-programmer --command PATH',
                         firmware_sources=[ESP32, STM32])
            self.refused(unconfigured, 'firmware_sources is for a run without a supplied device',
                         firmware_sources=[{'reader': 'jtag'}], device={}, firmware={}, mission={})

    def test_02_S1_a_start_with_right_sources_is_accepted_and_gives_its_request_back(self):
        listed = [{**ESP32, 'size': '0x10000000'}, {**STM32, 'probe': 'A1', 'size': '0x20000'},
                  self.file(HEX_FILE, 'pump.hex', sha256=sha256(HEX_FILE).upper()), {**STM32, 'probe': 'B2'}]
        with self.workers(self.controller):
            for sources in (listed, []):
                with self.subTest(sources=len(sources)):
                    started = self.start(self.controller, binding={'port': SERIAL_PORT}, firmware_sources=sources)
                    result = self.stopped(self.controller, started)
                    self.assertEqual(result['request']['firmware_sources'], sources)


class ClientTests(SourceCase):
    """The sources of a run go through the client's tool as they go through a request."""

    def test_02_S1_driver_start_takes_the_sources_of_a_run(self):
        home = self.root / 'home'
        configure('codex', ['no-such-agent-runtime'], home=home)
        call('ping', {}, home=home)
        self.addCleanup(call, 'shutdown', {}, home=home)
        asyncio.run(self.start_through_the_client(home))

    async def start_through_the_client(self, home):
        server = StdioServerParameters(command=sys.executable, args=['-m', 'generative_driver.mcp'], cwd=self.root,
                                       env=package_env(GENERATIVE_DRIVER_HOME=str(home)))
        request = {'goal': 'Read the pump', 'request_id': 'pump'}
        async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as session:
            await session.initialize()
            for sources, text in (([{'reader': 'esptool'}], 'Firmware source 1: port is missing'),
                                  ([self.file(HEX_FILE, 'pump.hex')], '"ok": true'), (None, 'different inputs')):
                with self.subTest(sources=sources):
                    listed = {} if sources is None else {'firmware_sources': sources}
                    reply = await session.call_tool('driver_start', {**request, **listed})
                    self.assertIn(text, reply.content[0].text)


class LeaseTests(SourceCase):
    """Each connection of a source is leased with the run's own."""

    def test_02_S3_a_connection_that_another_run_holds_is_refused_until_that_run_has_ended(self):
        home, seen = self.root / 'home', []
        self.configure(home=home)
        controller = self.configurator(home)
        held = 'The connection of firmware source %d is already owned by another run or session'
        bound, probe = ('Device binding is already owned by another run or session',
                        'The debug probe is already owned by another run')
        others = (('a source on its port', {'firmware_sources': [ESP32]}, held % 1),
                  ('a later source on its port', {'firmware_sources': [self.file(b'firmware'), ESP32]}, held % 2),
                  ('a binding on its port', {'binding': {'port': PORT}}, bound),
                  ('a source on the port of its binding',
                   {'firmware_sources': [{**ESP32, 'port': SERIAL_PORT}]}, held % 1),
                  ('a probe', {'firmware_sources': [{**STM32, 'probe': 'B2'}]}, probe),
                  ('a probe of a binding', {'binding': {'debug_probe': STLINK}}, probe),
                  ('another port and a file', {'firmware_sources': [{**ESP32, 'port': ANOTHER_PORT}]}, None))

        def begun(params):
            try:
                self.stopped(controller, self.start(controller, **params))
            except ValueError as refused:
                return str(refused)

        def acquire(worker):
            if not seen:  # The worker of the first run. The others start and end while it is on.
                seen.append(worker.identity['run_id'])
                seen.extend(begun(params) for _, params, _ in others)
        with self.workers(controller, {'acquire': acquire}):
            # A source on the run's own port needs no second lease.
            first = self.start(controller, binding={'port': SERIAL_PORT},
                               firmware_sources=[ESP32, {**STM32, 'probe': 'A1'}, {**ESP32, 'port': SERIAL_PORT}])
            self.stopped(controller, first)
            self.assertEqual(self.worker_errors, [])
            for (label, params, refusal), answer in zip(others, seen[1:], strict=True):
                with self.subTest(label):
                    self.assertEqual(answer, refusal)
                    self.assertIsNone(begun(params))  # The first run has ended.


class ReadingTests(SourceCase):
    """One source read by the kit's own tool, in the blocks of 256 KB that these tests set."""

    def setUp(self):
        super().setUp()
        blocks = patch.object(firmware_source, 'BLOCK', 0x40000)
        blocks.start()
        self.addCleanup(blocks.stop)
        self.flash = flash_image([(FACTORY, 'factory'), (0x10, 'ota_0'), (0x11, 'ota_1')],
                                 (ota_entry(1), ota_entry(2)))

    def read(self, source, folder='reading', allow_reset=True):
        """What the tool says of its reading of `source` into a folder of that name."""
        self.assertNotRegex(folder, r'[<>:"/\\|?*]')  # Windows has no such folder.
        return call_tool('read_firmware_source', {'run_dir': str(self.root / folder), 'source': source,
                                                  'allow_reset': allow_reset})

    def ready(self, data, name):
        """A source that is a file of these bytes, as the record of a run holds it."""
        return {**self.file(data, name), 'sha256': sha256(data), 'confirmed_by': 'second_reading'}

    def chip(self, flash=None, **scenario):
        esptool_stand_in.chip(self.esp32, flash, **scenario)

    def kinds(self, since=0):
        """The launches of `esptool` and `espefuse` since a number of them, each as its kind, and a reading as its
        address."""
        return [int(launch['arguments'][-3], 0) if launch['kind'] == 'read-flash' else launch['kind']
                for launch in esptool_stand_in.launches(self.esp32)[since:]]

    def record(self, result):
        path, = [path for path in result['files'] if path.endswith('provenance.json')]
        return json.loads(Path(path).read_text(encoding='utf-8'))

    def test_02_S4_a_source_that_stops_the_application_is_skipped_without_the_reset_grant(self):
        self.chip(self.flash)
        result = self.read(ESP32, allow_reset=False)
        self.assertEqual((result['state'], result['returned_to_application'], self.kinds()), ('skipped', None, []))
        self.assertIn('reset grant', result['reason'])

    def test_02_S4_what_keeps_a_chip_from_being_read_gives_its_state(self):
        locked, blank = {'SPI_BOOT_CRYPT_CNT': 'Enable', 'SECURE_BOOT_EN': 'False'}, b'\xff' * 0x100000
        for label, flash, scenario, state, launches in (
                ('no program', self.flash, {'installed': False}, 'skipped', []),
                ('esptool 4', self.flash, {'installed': 'old'}, 'skipped', []),
                ('no port', self.flash, {'port': False}, 'failed', ['flash-id']),
                ('encrypted', self.flash, {'fuses': locked}, 'protected', ['flash-id', 'summary', 'chip-id']),
                ('secure download', self.flash, {'secure_download': True}, 'protected',
                 ['flash-id', 'get-security-info']),
                ('unknown fuses', self.flash, {'fuses': {'SPI_BOOT_CRYPT_CNT': 'Disable'}}, 'refused',
                 ['flash-id', 'summary', 'chip-id']),
                ('fuses that cannot be read', self.flash, {'exit': {'summary': 2}}, 'failed',
                 ['flash-id', 'summary', 'chip-id']),
                ('no size', self.flash, {'flash_size': None}, 'skipped', ['flash-id', 'summary', 'chip-id']),
                ('blank', blank, {}, 'blank', ['flash-id', 'summary', 0, 0x40000, 0x80000, 0xc0000, 'chip-id']),
                ('no application', b'\0' + self.flash[1:0x10000] + blank[0x10000:], {}, 'refused',
                 ['flash-id', 'summary', 0, 0x40000, 0x80000, 0xc0000, 'chip-id'])):
            with self.subTest(label):
                done = len(esptool_stand_in.launches(self.esp32))
                self.chip(flash, **scenario)
                result = self.read(ESP32, label)
                self.assertEqual((result['state'], self.kinds(done)), (state, launches))
                self.assertNotIn(PORT, result['reason'])
                self.assertEqual(sorted(name for name in os.listdir(self.root / label) if 'input' in name), [])
                # A chip that answered is left in its application, and none is said to be left where none answered.
                answered = scenario.get('port', True) and scenario.get('installed', True) is True
                self.assertEqual(result['returned_to_application'], True if answered else None)
                self.assertIs(esptool_stand_in.runs(self.esp32), True)

    def test_02_S4_the_fuses_say_whether_a_chip_is_protected_whatever_its_name_is(self):
        # Names that esptool 5.7.0 prints: most also say what else is in the chip's package.
        first = {'FLASH_CRYPT_CNT': '0', 'ABS_DONE_0': 'False', 'ABS_DONE_1': 'False'}
        later = {'SPI_BOOT_CRYPT_CNT': 'Disable', 'SECURE_BOOT_EN': 'False'}
        for name, fuses, state in (
                ('ESP32-C6FH4 (QFN32) (revision v0.2)', later, 'complete'),
                ('ESP32-C5HF4 (revision v1.0)', {**later, 'SECURE_BOOT_EN': 'True'}, 'protected'),
                ('ESP8685 (QFN28) (revision v0.4)', {**later, 'SPI_BOOT_CRYPT_CNT': 'Enable'}, 'protected'),
                ('ESP32-D0WDQ6-V3 (revision v3.0)', {**first, 'FLASH_CRYPT_CNT': '3'}, 'complete'),
                ('ESP32-U4WDH (revision v3.0)', {**first, 'ABS_DONE_1': 'True'}, 'protected'),
                ('ESP32-E22 (revision v0.0)', {'SECURE_BOOT_EN': 'False'}, 'refused')):
            with self.subTest(name):
                self.chip(self.flash, name=name, fuses=fuses)
                result = self.read(ESP32, name.split()[0])
                self.assertEqual((result['state'], result['details']['chip']), (state, name))

    def test_02_S4_a_chip_that_could_not_be_started_again_is_reported_and_its_flash_is_used(self):
        self.chip(self.flash, exit={'chip-id': 2})
        result = self.read(ESP32)
        self.assertEqual((result['state'], result['returned_to_application'], esptool_stand_in.runs(self.esp32)),
                         ('complete', False, False))
        self.assertIs(self.record(result)['returned_to_application'], False)
        self.chip(self.flash, secure_download=True, exit={'get-security-info': 2})
        locked = self.read(ESP32, 'locked')
        self.assertEqual((locked['state'], locked['returned_to_application']), ('protected', False))
        self.chip(self.flash, reset_line=False)
        (self.esp32 / 'application').unlink()  # Somebody put the chip into its loader by hand.
        socket = self.read(ESP32, 'socket')
        self.assertEqual((socket['state'], socket['returned_to_application'], esptool_stand_in.runs(self.esp32)),
                         ('complete', False, False))
        self.chip(self.flash, exit={'flash-id': 2, 'chip-id': 2})
        silent = self.read(ESP32, 'silent')  # Nothing answered, so no chip is said to be stopped.
        self.assertEqual((silent['state'], silent['returned_to_application']), ('failed', None))

    def test_02_S4_a_chip_that_a_launch_without_an_end_may_have_stopped_is_reported(self):
        self.chip(self.flash, outlast={'flash-id': 30}, exit={'chip-id': 2})
        stm32_programmer_stand_in.steer(self.state, outlast={'identify': 30}, exit={'return': 1})
        with patch.object(firmware_readers, 'IDENTIFY_SECONDS', 1):
            for source in (ESP32, {**STM32, 'program': stm32_programmer_stand_in.COMMAND}):
                with self.subTest(source['reader']):
                    result = self.read(source, source['reader'])
                    self.assertEqual((result['state'], result['returned_to_application']), ('failed', False))

    def test_02_S4_a_size_that_the_source_gives_is_the_one_read(self):
        self.chip(self.flash, flash_size=None)
        result = self.read({**ESP32, 'size': '0x30040'})
        self.assertEqual(result['state'], 'refused')  # The image of the update that starts ends at 0x30090.
        self.assertEqual(self.kinds(), ['flash-id', 'summary', 0, 'chip-id'])
        self.assertEqual(result['details']['reported_size'], None)

    def test_02_S5_after_a_restart_only_the_missing_and_the_changed_blocks_are_read(self):
        self.chip(self.flash, exit={'read-flash': [0, 0, 2, 2]})
        broken = self.read(ESP32)
        self.assertEqual((broken['state'], broken['returned_to_application']), ('failed', True))
        self.assertEqual(self.kinds(), ['flash-id', 'summary', 0, 0x40000, 0x80000, 0x80000, 'chip-id'])
        self.assertEqual([launch['arguments'][launch['arguments'].index('-b') + 1]
                          for launch in esptool_stand_in.launches(self.esp32) if '-b' in launch['arguments']],
                         ['921600', '921600', '921600', '115200'])  # A failed launch is tried again slower.
        kept = self.root / 'reading' / 'blocks'
        changed = bytearray((kept / '0x00040000.bin').read_bytes())
        changed[7] ^= 1
        (kept / '0x00040000.bin').write_bytes(changed)
        self.chip(wrong=[], exit={})
        done = len(esptool_stand_in.launches(self.esp32))
        complete = self.read(ESP32)
        self.assertEqual(complete['state'], 'complete')
        self.assertEqual(self.kinds(done), ['flash-id', 'summary', 0x40000, 0x80000, 0xc0000, 'chip-id'])
        record = self.record(complete)
        self.assertEqual(record['regions'], [{'start': '0x00000000', 'size': 0x100000,
                                              'sha256': sha256(self.flash)}])
        self.assertEqual(record['confirmed_by'], 'device_checksum')
        done = len(esptool_stand_in.launches(self.esp32))
        self.chip(mac='80:45:6b:2d:2f:6d')
        self.assertEqual(self.read(ESP32)['state'], 'complete')
        self.assertEqual(self.kinds(done), ['flash-id', 'summary', 0, 0x40000, 0x80000, 0xc0000, 'chip-id'])

    def test_02_S7_a_block_is_read_until_two_readings_in_a_row_agree_five_times_at_most(self):
        # The chip's loader sends no checksum. The second block is wrong in its first reading, and the third never
        # comes out the same twice.
        self.chip(self.flash, stub=False, wrong=[(), (), (0x40001,), (), (), (0x80001,), (), (0x80002,), (),
                                                  (0x80003,)])
        result = self.read(ESP32)
        self.assertEqual((result['state'], result['returned_to_application']), ('unsettled', True))
        self.assertEqual(self.kinds()[2:-1], [0, 0, 0x40000, 0x40000, 0x40000] + [0x80000] * 5)
        self.assertEqual((result['details']['readings'], result['details']['first_difference'],
                          result['details']['last_difference']), (5, '0x00080003', '0x00080003'))
        self.assertEqual([path.name for path in (self.root / 'reading').glob('*input*')], [])
        self.chip()
        done = len(esptool_stand_in.launches(self.esp32))
        complete = self.read(ESP32)
        self.assertEqual(complete['state'], 'complete')
        self.assertEqual(self.kinds(done)[2:-1], [0x80000, 0xc0000])
        # The chip's checksum confirmed these two blocks only.
        self.assertEqual(self.record(complete)['confirmed_by'], 'second_reading')

    def test_02_S7_a_launch_that_failed_between_two_readings_does_not_part_them(self):
        self.chip(self.flash, stub=False, exit={'read-flash': [0, 2]})
        self.assertEqual(self.read(ESP32, 'agree')['state'], 'complete')
        self.assertEqual(self.kinds()[2:-1], [0, 0, 0] + [0x40000] * 2 + [0x80000] * 2 + [0xc0000] * 2)
        done = sum(kind == 0 or isinstance(kind, int) for kind in self.kinds())
        self.chip(self.flash, stub=False, exit={'read-flash': [0] * done + [2, 0, 2, 0, 2]},
                  wrong=[()] * (done + 1) + [(1,), (), (2,)])
        result = self.read(ESP32, 'differ')
        self.assertEqual((result['state'], result['details']['differing_bytes'], result['details']['first_difference'],
                          result['details']['last_difference']), ('unsettled', 2, '0x00000001', '0x00000002'))

    def test_02_S8_each_application_is_handed_on_and_the_one_that_starts_is_the_image(self):
        self.chip(self.flash, writes=0x1000)
        result = self.read(ESP32)
        self.assertEqual(result['state'], 'complete')
        names = {Path(path).name: digest for path, digest in result['files'].items()}
        self.assertEqual(sorted(names), ['interpret-input.elf', 'program-0x00010000.elf', 'program-0x00020000.elf',
                                         'provenance.json'])
        self.assertEqual({path: sha256(Path(path).read_bytes()) for path in result['files']}, result['files'])
        record = self.record(result)
        self.assertEqual([(program['name'], program['starts'], program['image']['sha256'])
                          for program in record['programs']],
                         [('factory', False, names['program-0x00010000.elf']),
                          ('ota_0', False, names['program-0x00020000.elf']),
                          ('ota_1', True, names['interpret-input.elf'])])
        self.assertEqual(record['image']['sha256'], names['interpret-input.elf'])
        self.assertEqual({program['image']['converted_from'] for program in record['programs']}, {'esp32-application'})
        self.assertEqual({program['image']['processor'] for program in record['programs']}, {'xtensa'})
        self.assertEqual(record['source'], {'reader': 'esptool', 'origin': 'device_dump', 'reset_granted': True,
                                            'origin_basis': 'serial_loader_read', 'mac': '80:45:6b:2d:2f:6c'})
        self.assertIs(record['returned_to_application'], True)
        self.assertEqual(record['device'], {'name': 'ESP32-S3 (QFN56) (revision v0.2)', 'protection': 'off'})
        self.assertEqual([path.name for path in (self.root / 'reading').rglob('*.part')], [])
        # The application was stopped while its flash was read, so its writes before the reading are the only ones.
        self.assertEqual(sha256(self.flash[:0x1000] + bytes([self.flash[0x1000] ^ 1]) + self.flash[0x1001:]),
                         record['regions'][0]['sha256'])

    def test_02_S8_an_application_that_is_damaged_or_not_whole_is_named_and_not_handed_on(self):
        flash = bytearray(flash_image([(FACTORY, 'factory'), (0x10, 'ota_0'), (0x11, 'ota_1')],
                                      (ota_entry(1), b'\xff' * 32)))
        flash[0x10000 + 32] ^= 1
        self.chip(bytes(flash))
        result = self.read({**ESP32, 'size': '0x30040'})  # It ends inside the last one.
        self.assertEqual(sorted(Path(path).name for path in result['files']),
                         ['interpret-input.elf', 'provenance.json'])
        self.assertEqual([(program['name'], 'image' in program, 'sha256' in program)
                          for program in self.record(result)['programs']],
                         [('factory', False, True), ('ota_0', True, True), ('ota_1', False, False)])

    def test_02_S9_a_flash_in_a_file_gives_the_programs_that_the_chip_gives(self):
        self.chip(self.flash)
        from_chip = self.read(ESP32, 'chip')
        file = self.file(self.flash, 'flash.bin')
        file.update(sha256=sha256(self.flash), confirmed_by='expected_sha256')
        from_file = self.read(file, 'file')
        self.assertEqual((from_chip['state'], from_file['state']), ('complete', 'complete'))
        chip, file = self.record(from_chip), self.record(from_file)
        self.assertEqual((file['programs'], file['regions'], file['image']),
                         (chip['programs'], chip['regions'], chip['image']))
        self.assertEqual(*(sorted(digest for path, digest in result['files'].items() if not path.endswith('.json'))
                           for result in (from_file, from_chip)))
        self.assertEqual((file['confirmed_by'], file['source']['path']),
                         ('expected_sha256', str(self.root / 'flash.bin')))

    def test_02_S4_a_launch_that_does_not_end_is_stopped_and_tried_once_more(self):
        self.chip(self.flash, outlast={'read-flash': [0, 30, 30]})
        with patch.object(firmware_readers, 'READ_SECONDS', 1):
            result = self.read(ESP32)
        self.assertEqual((result['state'], result['returned_to_application']), ('failed', True))
        self.assertIn('did not end in time', result['reason'])
        self.assertEqual(self.kinds(), ['flash-id', 'summary', 0, 0x40000, 0x40000, 'chip-id'])

    def test_02_S4_an_stm32_is_read_with_or_without_the_grant_and_returned_with_it(self):
        home = self.root / 'home'
        self.configure(home=home)
        source = {**STM32, 'program': stm32_programmer_stand_in.COMMAND}
        for label, allow_reset, connect, last in (('running', False, 'mode=HOTPLUG', 'read'),
                                                  ('halted', True, 'mode=NORMAL', 'return')):
            with self.subTest(label):
                done = len(stm32_programmer_stand_in.launches(self.state))
                stm32_programmer_stand_in.steer(self.state, wrong=[()] * sum(
                    launch['kind'] == 'read' for launch in stm32_programmer_stand_in.launches(self.state)) + [(5,)])
                result = self.read(source, label, allow_reset)
                launches = stm32_programmer_stand_in.launches(self.state)[done:]
                self.assertEqual((result['state'], result['returned_to_application']),
                                 ('complete', True if allow_reset else None))
                self.assertEqual([launch['kind'] for launch in launches],
                                 ['identify', 'read', 'read', 'read', *(['return'] if allow_reset else [])])
                self.assertIn(connect, launches[0]['arguments'])
                self.assertEqual(launches[-1]['kind'], last)
                record = self.record(result)
                self.assertEqual({key: record['image'][key] for key in ('load_address', 'processor', 'size')},
                                 {'load_address': '0x08000000', 'processor': 'cortex-m', 'size': 65536})
                self.assertEqual(record['device'], {'name': 'STM32F101/F102/F103 Medium-density', 'protection': 'off'})
                self.assertEqual(record['source'], {
                    'reader': 'stm32-programmer', 'origin': 'device_dump', 'origin_basis': 'debug_probe_read',
                    'program': Path(sys.executable).name, 'probe': 'stlink', 'reset_granted': allow_reset,
                    'connection': 'normal' if allow_reset else 'hotplug'})
        for label, scenario, state in (('locked', {'rdp': 'BB'}, 'protected'),
                                       ('no answer', {'exit': {'identify': 1}}, 'failed'),
                                       ('no size', {'flash_size': None}, 'skipped'),
                                       ('blank', {'write': 'blank'}, 'blank'), ('short', {'write': 'short'}, 'failed')):
            with self.subTest(label):
                stm32_programmer_stand_in.steer(self.state, **scenario)
                self.assertEqual(self.read(source, label, True)['state'], state)
        stm32_programmer_stand_in.steer(self.state, rdp_line=False)
        self.assertNotIn('protection', self.record(self.read(source, 'silent'))['device'])
        gone = {**source, 'program': [str(self.root / 'gone')]}
        self.assertEqual(self.read(gone, 'gone')['state'], 'skipped')

    def test_02_S4_launches_whose_text_cannot_be_kept_count_all_the_same(self):
        self.chip(self.flash)
        self.configure(home=self.root / 'home')
        for source in (ESP32, {**STM32, 'program': stm32_programmer_stand_in.COMMAND}):
            with self.subTest(source['reader']):
                (self.root / source['reader'] / 'launches.txt').mkdir(parents=True)
                result = self.read(source, source['reader'])
                self.assertEqual((result['state'], result['returned_to_application']), ('complete', True))

    def test_02_S5_an_stm32_is_read_anew_since_nothing_tells_one_chip_from_another(self):
        source = {**STM32, 'program': stm32_programmer_stand_in.COMMAND}
        with patch.object(firmware_source, 'BLOCK', 0x8000):
            # The second block never comes out the same twice.
            stm32_programmer_stand_in.steer(self.state, wrong=[(), (), (1,), (2,), (3,), (4,), (5,)])
            unsettled = self.read(source)
            self.assertEqual((unsettled['state'], unsettled['details']['first_difference']),
                             ('unsettled', '0x08008004'))
            stm32_programmer_stand_in.steer(self.state)
            complete = self.read(source)
        self.assertEqual([launch['arguments'][-3] for launch in stm32_programmer_stand_in.launches(self.state)
                          if launch['kind'] == 'read'],
                         ['0x08000000'] * 2 + ['0x08008000'] * 5 + ['0x08000000'] * 2 + ['0x08008000'] * 2)
        self.assertEqual(self.record(complete)['image']['sha256'], sha256(stm32_programmer_stand_in.image(0x10000)))

    def test_02_S9_a_file_gives_the_bytes_it_places_and_one_that_changed_is_not_used(self):
        hex_file = self.file(HEX_FILE, 'pump.hex')
        ready = {**hex_file, 'sha256': sha256(HEX_FILE), 'confirmed_by': 'second_reading'}
        result = self.read(ready, 'hex')
        record = self.record(result)
        self.assertEqual((result['state'], result['returned_to_application']), ('complete', None))
        self.assertEqual((record['image']['load_address'], record['image']['converted_from'], record['image']['size']),
                         ('0x00000000', 'intel-hex', 16))
        self.assertEqual((record['confirmed_by'], record['source']['origin_basis']),
                         ('second_reading', 'operator_declaration'))
        Path(hex_file['path']).write_bytes(HEX_FILE + b'\n')
        changed = self.read(ready, 'changed')
        self.assertEqual((changed['state'], changed['reason']),
                         ('failed', 'The file changed after the run was started'))
        Path(hex_file['path']).unlink()
        gone = self.read(ready, 'gone')
        self.assertEqual((gone['state'], gone['cause'].split(':')[0]), ('failed', 'FileNotFoundError'))

    def test_02_S9_a_file_that_leaves_parts_of_a_flash_out_gives_its_applications_too(self):
        # As `esptool merge-bin` writes one: it ends with the last image, and a UF2 or HEX file also leaves out what no
        # image fills. Here that is the flash up to the partition table, and 1.8 MB in front of the last application.
        flash = (self.flash[:0x30000] + b'\xff' * 0x1D0000 + self.flash[0x30000:0x40000]).replace(
            struct.pack('<II', 0x30000, 0x10000), struct.pack('<II', 0x200000, 0x10000))
        whole = self.read(self.ready(flash, 'whole.bin'), 'whole')
        filled = [at for at in range(0, len(flash), 256) if flash[at:at + 256].strip(b'\xff')]
        uf2 = b''.join(uf2_block(at, flash[at:at + 256], number, len(filled)) for number, at in enumerate(filled))
        for name, data, regions in (
                ('merged.bin', flash[:0x200090], [('0x00000000', 0x200090)]),
                ('merged.uf2', uf2, [('0x00008000', 0x20100 - 0x8000), ('0x00200000', 0x100)])):
            with self.subTest(name):
                result = self.read(self.ready(data, name), 'from ' + name)
                self.assertEqual(result['state'], 'complete', result)
                record = self.record(result)
                self.assertEqual([(region['start'], region['size']) for region in record['regions']], regions)
                self.assertEqual([(program['name'], program['offset'], program['starts'])
                                  for program in record['programs']],
                                 [('factory', '0x00010000', False), ('ota_0', '0x00020000', False),
                                  ('ota_1', '0x00200000', True)])
                self.assertEqual(*({Path(path).name: digest for path, digest in found['files'].items()
                                    if not path.endswith('.json')} for found in (result, whole)))

    def test_02_S9_a_converted_file_is_an_esp32s_flash_only_where_its_bytes_lie_as_one_does(self):
        flash, more = flash_image([(FACTORY, 'factory')])[:0x20000], bytes(range(256))
        for label, regions, named, address, files in (
                ('from address 0', [(0, flash)], ['factory'], None, ['interpret-input.elf']),
                ('from another one', [(0x08000000, flash)], [], '0x08000000', ['interpret-input.bin']),
                # No flash reaches that far, so what lies there would be lost if the rest counted as one.
                ('with bytes behind any flash', [(0, flash), (0x08000000, more)], [], '0x00000000',
                 ['interpret-input.bin', 'region-0x08000000.bin'])):
            with self.subTest(label):
                blocks = [(start + at, part[at:at + 256]) for start, part in regions for at in range(0, len(part), 256)]
                data = b''.join(uf2_block(*block, number, len(blocks)) for number, block in enumerate(blocks))
                result = self.read(self.ready(data, 'pump.uf2'), label)
                record = self.record(result)
                self.assertEqual((result['state'], [program['name'] for program in record['programs']],
                                  record['image'].get('load_address')), ('complete', named, address))
                self.assertEqual({Path(path).name for path in result['files']}, {*files, 'provenance.json'})
        self.assertEqual(self.read(self.ready(b'\xff' * 64, 'blank.bin'), 'blank')['state'], 'blank')

    def test_02_S9_a_few_bytes_at_a_high_address_are_read_without_memory_for_all_that_lies_below(self):
        data = '\n'.join((hex_line(0, 4, b'\x07\xff'), hex_line(0xff00, 0, bytes(range(16))), hex_line(0, 1, b'')))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(self.read(self.ready(data.encode(), 'pump.hex'))['state'], 'complete')
        self.assertLess(tracemalloc.get_traced_memory()[1], 1 << 24)


class RunTests(SourceCase):
    """Runs whose firmware sources the configurator reads before the acquire worker starts."""

    def setUp(self):
        super().setUp()
        # Two blocks: a second megabyte follows the partitions.
        self.flash = flash_image([(FACTORY, 'factory'), (0x10, 'ota_0'), (0x11, 'ota_1')],
                                 (ota_entry(1), ota_entry(2))) + b'\xff' * 0x100000
        self.seen = {}

    def chip(self, flash=None, **scenario):
        esptool_stand_in.chip(self.esp32, flash, flash_size='2MB', **scenario)

    def acquire(self, worker):
        self.seen['acquire'] = {**worker.task['context'], 'tools': worker.tools()}

    def interpret(self, worker):
        self.seen['interpret'] = {path.relative_to(worker.workspace).as_posix(): path.read_bytes()
                                  for path in worker.workspace.rglob('*') if path.is_file()}
        self.seen['prompt'] = worker.request.prompt

    def script(self):
        return {'acquire': self.acquire, 'interpret': self.interpret}

    def tasks(self):
        return json.loads(self.seen['interpret']['TASKS.json'])

    def record(self):
        """The record of the reading that the last run's acquire stage handed on."""
        path = next((self.controller.home / 'runs').rglob('accepted/*/acquire/*/*provenance.json'))
        return json.loads(path.read_text(encoding='utf-8'))

    def finished(self, controller=None, run=None):
        """The states in which the sources of the run ended, each as the event says it."""
        events = (controller or self.controller).call('events', run or self.run)['events']
        return [event['data'] for event in events if event['kind'] == 'firmware_source.finished']

    def reads(self):
        """The addresses that the launches of `esptool` read."""
        return [int(launch['arguments'][-3], 0) for launch in esptool_stand_in.launches(self.esp32)
                if launch['kind'] == 'read-flash']

    def test_02_S2_the_first_complete_reading_is_used_and_later_sources_are_not_contacted(self):
        self.configure()
        stm32_programmer_stand_in.steer(self.state, rdp='BB')
        self.chip(self.flash)
        image = bytes(range(16))
        self.run_with(self.script(), effects=['read', 'reset'],
                      firmware_sources=[{**STM32, 'probe': 'A1'}, self.file(HEX_FILE, 'pump.hex'), ESP32])
        self.assertEqual([(event['number'], event['reader'], event['state']) for event in self.finished()],
                         [(1, 'stm32-programmer', 'protected'), (2, 'file', 'complete')])
        self.assertEqual(self.finished()[0]['returned_to_application'], True)
        self.assertEqual(esptool_stand_in.launches(self.esp32), [])
        self.assertEqual(self.seen['interpret']['image.bin'], image)
        self.assertEqual(self.tasks()['acquisition']['image'], {'load_address': '0x00000000',
                                                                'converted_from': 'intel-hex'})
        self.assertEqual(self.record()['confirmed_by'], 'second_reading')  # At the start, and for the run.
        told = self.seen['acquire']['firmware']
        self.assertEqual([(source['number'], source['state']) for source in told['sources']],
                         [(1, 'protected'), (2, 'complete')])
        self.assertIn('do not look for it', told['meaning'])
        self.assertNotIn('acquire_firmware_artifact', self.seen['acquire']['tools'])
        self.assertNotIn('A1', json.dumps(told))

    def test_02_S2_a_hash_that_the_operator_gives_confirms_the_file(self):
        self.run_with(self.script(), firmware_sources=[self.file(HEX_FILE, 'pump.hex', sha256=sha256(HEX_FILE))])
        self.assertEqual(self.record()['confirmed_by'], 'expected_sha256')

    def test_02_S5_a_complete_reading_is_made_again_only_when_its_files_changed(self):
        controller = self.configurator(self.root / 'home')
        cancelled = []

        def acquire(worker):
            # The run is cancelled twice after its reading, before the stage has ended.
            if len(cancelled) < 2:
                cancelled.append(len(esptool_stand_in.launches(self.esp32)))
                controller.call('cancel', {'run_id': worker.identity['run_id']})
        self.chip(self.flash)
        with self.workers(controller, {'acquire': acquire, 'interpret': self.interpret}):
            run = self.start(controller, effects=['read', 'reset'], firmware_sources=[ESP32])
            self.stopped(controller, run)
            controller.call('resume', run)
            self.stopped(controller, run)
            image, = (controller.home / 'runs' / run['run_id'] / 'firmware').rglob('interpret-input.elf')
            image.write_bytes(b'changed')
            controller.call('resume', run)
            self.stopped(controller, run)
        self.assertEqual(cancelled[0], cancelled[1])
        # The blocks were kept, so only the chip is asked again what it is.
        self.assertEqual([launch['kind'] for launch in esptool_stand_in.launches(self.esp32)][cancelled[1]:],
                         ['flash-id', 'summary', 'chip-id'])
        self.assertTrue(self.seen['interpret']['image.bin'].startswith(b'\x7fELF'))

    def test_02_S2_a_reading_whose_files_change_while_the_acquire_worker_runs_stops_the_run(self):
        def tamper(worker):
            image, = (self.controller.home / 'runs').rglob('interpret-input.bin')
            image.write_bytes(b'another firmware')
        result = self.run_with({'acquire': tamper, 'interpret': self.interpret},
                               firmware_sources=[self.file(HEX_FILE, 'pump.hex')])
        self.assertEqual((result['status'], result['outcome_category']), ('blocked', 'integrity'), result['reason'])
        self.assertTrue(result['reason'].startswith('The firmware that the configurator read changed: '))
        self.assertNotIn('interpret', self.seen)

    def test_02_S4_a_cancel_between_two_sources_touches_no_further_chip(self):
        controller = self.configurator(self.root / 'home')
        self.chip(self.flash)
        record = controller.store.event

        def cancelling(run_id, kind, payload, db=None):
            record(run_id, kind, payload, db)
            if kind == 'firmware_source.finished' and db is None:  # Its transaction has ended.
                # The cancel waits for the run's thread, which is this one.
                cancel = threading.Thread(target=controller.call, args=('cancel', {'run_id': run_id}))
                self.addCleanup(cancel.join)
                cancel.start()
                self.wait(lambda: controller.call('status', {'run_id': run_id})['status'] == 'cancelled')
        with patch.object(controller.store, 'event', cancelling), self.workers(controller, self.script()):
            run = self.start(controller, effects=['read', 'reset'], firmware_sources=[self.file(bytes(4096)), ESP32])
            result = self.stopped(controller, run)
        self.assertEqual(result['status'], 'cancelled', result['reason'])
        self.assertEqual([event['state'] for event in self.finished(controller, run)], ['blank'])
        self.assertEqual(esptool_stand_in.launches(self.esp32), [])

    def test_02_S6_a_reading_that_outlasts_the_limit_of_a_tool_call_completes(self):
        home = self.root / 'home'
        controller = self.configurator(home, for_service=True)
        self.chip(self.flash, outlast={'read-flash': 1.5})
        with patch.object(tool_process, 'LIMIT_SECONDS', 1), self.workers(controller, self.script()):
            run = self.start(controller, effects=['read', 'reset'], firmware_sources=[ESP32])
            self.stopped(controller, run)
        self.assertEqual([event['state'] for event in self.finished(controller, run)], ['complete'])
        self.assertEqual(self.reads(), [0, 0x100000])
        self.assertTrue(self.seen['interpret']['image.bin'].startswith(b'\x7fELF'))

    def test_02_S6_a_reading_ends_with_the_time_of_its_run(self):
        self.chip(self.flash, outlast={'read-flash': 120})
        result = self.run_with(self.script(), effects=['read', 'reset'], firmware_sources=[ESP32], budget_seconds=4)
        self.assertEqual((result['status'], result['reason']), ('blocked', 'Run exhausted its wall-clock budget'))
        self.assertEqual([(event.get('stopped'), event['returned_to_application']) for event in self.finished()],
                         [('budget', True)])
        self.assertIs(esptool_stand_in.runs(self.esp32), True)
        self.assertNotIn('acquire', self.seen)

    def test_02_S5_a_reading_goes_on_where_a_stopped_service_left_it(self):
        home = self.root / 'home'
        controller = self.configurator(home, for_service=True)
        self.chip(self.flash, outlast={'read-flash': [0, 120]})
        with self.workers(controller, self.script()):
            run = self.start(controller, effects=['read', 'reset'], firmware_sources=[ESP32])
            self.wait(lambda: len(self.reads()) == 2)
            status = controller.call('status', run)
            self.assertEqual((status['status'], status['stage']), ('running', 'acquire'))
            controller.close()
        stopped = self.finished(controller, run)
        self.assertEqual([(event.get('stopped'), event['returned_to_application']) for event in stopped],
                         [('shutdown', True)])
        self.assertIs(esptool_stand_in.runs(self.esp32), True)
        self.chip()
        again = self.configurator(home, for_service=True)
        with self.workers(again, self.script()):
            again.call('resume', run)
            self.stopped(again, run)
        self.assertEqual(self.reads(), [0, 0x100000, 0x100000])
        self.assertEqual([event['state'] for event in self.finished(again, run) if 'state' in event], ['complete'])
        self.assertTrue(self.seen['interpret']['image.bin'].startswith(b'\x7fELF'))

    def wait(self, met, seconds=60):
        until = time.monotonic() + seconds
        while not met():
            self.assertLess(time.monotonic(), until)
            time.sleep(.05)

    def test_02_S8_interpretation_gets_every_application_and_the_one_that_starts_is_the_image(self):
        self.chip(self.flash)
        self.run_with(self.script(), effects=['read', 'reset'], firmware_sources=[ESP32])
        files = self.seen['interpret']
        told = self.tasks()['acquisition']
        self.assertEqual([(program['name'], program['starts'], program.get('file')) for program in told['programs']],
                         [('factory', False, 'program-0x00010000.bin'), ('ota_0', False, 'program-0x00020000.bin'),
                          ('ota_1', True, 'image.bin')])
        self.assertEqual([program for program in told['programs'] if 'image' in program], [])
        self.assertEqual({name for name in files if name.startswith('program-')},
                         {'program-0x00010000.bin', 'program-0x00020000.bin'})
        # Each application is an ELF of its own, and they differ.
        images = [files[program['file']] for program in told['programs']]
        self.assertEqual([image[:4] for image in images], [b'\x7fELF'] * 3)
        self.assertEqual(len(set(images)), 3)
        self.assertEqual(told['device'], {'name': 'ESP32-S3 (QFN56) (revision v0.2)', 'protection': 'off'})

    def test_02_S9_interpretation_gets_every_region_of_a_file(self):
        self.run_with(self.script(), firmware_sources=[self.file(TWO_REGIONS, 'pump.hex')])
        self.assertEqual(self.tasks()['acquisition']['regions'], [
            {'start': '0x08000000', 'size': 16, 'file': 'image.bin'},
            {'start': '0x90000000', 'size': 32, 'file': 'region-0x90000000.bin'}])
        self.assertEqual((self.seen['interpret']['image.bin'], self.seen['interpret']['region-0x90000000.bin']),
                         (bytes(range(16)), bytes(range(32, 64))))

    def test_02_S10_no_file_of_the_interpret_worker_names_a_source(self):
        self.configure()
        self.chip(self.flash)
        stm32_programmer_stand_in.steer(self.state, exit={'identify': 1})
        self.run_with(self.script(), effects=['read', 'reset'],
                      firmware_sources=[{**STM32, 'probe': 'SECRETPROBE'}, {**ESP32, 'port': '/dev/SECRETPORT'}])
        self.assertEqual([event['state'] for event in self.finished()], ['failed', 'complete'])
        secrets = (b'secretport', b'secretprobe', b'/dev/', b'80:45:6b', b'stand-in', b'device_dump',
                   b'provenance.json')
        for name, content in {**self.seen['interpret'], 'the prompt': self.seen['prompt'].encode()}.items():
            if '_toolkit' in name.split('/'):
                continue
            with self.subTest(file=name):
                self.assertEqual([secret for secret in secrets if secret in content.lower()], [])

    def test_02_S10_the_acquire_worker_learns_no_connection(self):
        self.configure()
        self.chip(self.flash, port=False)
        stm32_programmer_stand_in.steer(self.state, exit={'identify': 1})
        self.run_with(self.script(), effects=['read', 'reset'],
                      firmware_sources=[{**STM32, 'probe': 'SECRETPROBE'}, {**ESP32, 'port': '/dev/SECRETPORT'}])
        self.assertEqual([event['state'] for event in self.finished()], ['failed', 'failed'])
        self.assertNotIn('SECRET', json.dumps(self.seen['acquire']))

    def test_02_S11_a_debug_probe_of_the_binding_reads_as_the_same_probe_in_the_list_does(self):
        readings = []
        for label, params in (('binding', {'binding': {'port': SERIAL_PORT, 'debug_probe': {**STLINK, 'serial_number':
                                                                                          'A1'}}}),
                              ('list', {'binding': {'port': SERIAL_PORT},
                                        'firmware_sources': [{**STM32, 'probe': 'A1'}]})):
            with self.subTest(label):
                self.configure()
                stm32_programmer_stand_in.steer(self.state)
                done = len(stm32_programmer_stand_in.launches(self.state))
                self.run_with(self.script(), effects=['read', 'reset'], **params)
                record = self.record()
                launches = [[argument for argument in launch['arguments'] if 'block.part' not in argument]
                            for launch in stm32_programmer_stand_in.launches(self.state)[done:]]
                readings.append((launches, self.seen['interpret']['image.bin'], record['source'], record['image'],
                                 [event['state'] for event in self.finished()]))
        self.assertEqual(readings[0], readings[1])
        self.assertEqual(readings[0][4], ['complete'])
        self.assertEqual(readings[0][1], stm32_programmer_stand_in.image(65536))

    def test_02_S11_a_run_that_an_earlier_version_started_with_a_probe_reads_it_when_it_is_resumed(self):
        controller = self.configurator(self.root / 'home')

        def cancel(worker):
            controller.call('cancel', {'run_id': worker.identity['run_id']})
        with self.workers(controller, {'acquire': cancel}):
            run = self.start(controller, binding={'port': SERIAL_PORT})
            self.stopped(controller, run)
        with controller.store.db() as db:
            stored = json.loads(db.execute('SELECT spec FROM runs').fetchone()['spec'])
            # That version kept the probe and its program beside the binding.
            db.execute('UPDATE runs SET spec=?', (json.dumps({
                **stored, 'debug_probe': {**STLINK, 'serial_number': 'A1'},
                'debug_probe_program': stm32_programmer_stand_in.COMMAND}),))
        with self.workers(controller, self.script()):
            controller.call('resume', run)
            self.stopped(controller, run)
        self.assertEqual([(event['reader'], event['state']) for event in self.finished(controller, run)],
                         [('stm32-programmer', 'complete')])
        self.assertEqual({argument for launch in stm32_programmer_stand_in.launches(self.state)
                          for argument in launch['arguments'] if argument.startswith('sn=')}, {'sn=A1'})
        self.assertEqual(self.seen['interpret']['image.bin'], stm32_programmer_stand_in.image(65536))

    def test_02_S12_without_a_complete_reading_the_run_goes_on_as_without_a_firmware_image(self):
        self.chip(self.flash)
        self.configure()
        # Without the grant the ESP32 is skipped and nothing is launched. ST's program reads the STM32 and finds
        # nothing but one value.
        stm32_programmer_stand_in.steer(self.state, write='blank')
        self.run_with(self.script(), effects=['read'], firmware_sources=[ESP32, {**STM32, 'probe': 'A1'}])
        self.assertEqual([event['state'] for event in self.finished()], ['skipped', 'blank'])
        self.assertEqual(esptool_stand_in.launches(self.esp32), [])
        self.assertIn('acquire_firmware_artifact', self.seen['acquire']['tools'])
        told = self.seen['acquire']['firmware']
        self.assertEqual([source['state'] for source in told['sources']], ['skipped', 'blank'])
        self.assertIn('none gave a complete reading', told['meaning'])
        self.assertNotIn('interpret', self.seen)
        skipped = [event['data'] for event in self.controller.call('events', self.run)['events']
                   if event['kind'] == 'stage.skipped' and event['data'].get('stage') == 'interpret']
        self.assertEqual(len(skipped), 1)


class SuppliedFileTests(ProbeCase):
    """A client's file in Intel HEX, S-record or UF2 is interpreted as the bytes it places, as the owner decided."""

    def supplied(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return {'path': str(path), 'sha256': sha256(data)}

    def test_02_S13_a_damaged_file_of_a_supplied_device_is_refused_at_the_start(self):
        import copy
        from supplied_device import SuppliedDevice
        from test_supplied_runs import GAUGE, TOKEN_SHA256
        from test_supplied_stages import MISSION
        cut = HEX_FILE[:HEX_FILE.index(b'\n') + 1]
        firmware = self.supplied('pump.hex', cut)
        device = SuppliedDevice(self.root / 'device', replies=GAUGE, firmware_sha256=firmware['sha256'])
        self.addCleanup(device.close)
        controller = self.configurator(self.root / 'home')
        with self.workers(controller):
            self.refused(controller, 'Invalid firmware: The intel-hex file cannot be read: it has no end record, so it '
                         'is cut short', device=device.descriptor, firmware=firmware,
                         mission=copy.deepcopy(MISSION), evaluation_token_sha256=TOKEN_SHA256)

    def test_02_S13_interpretation_of_a_supplied_device_gets_the_converted_image_and_its_load_address(self):
        from generative_driver.supplied import stages
        from test_supplied_stages import MISSION
        placed = bytes(range(16))
        intel_hex = (hex_line(0, 4, b'\x08\x00'), hex_line(0x100, 0, placed), hex_line(0, 1, b''))
        s_records = (srec_line(3, 0x08000100, placed), srec_line(7, 0x08000100, b''))
        uf2 = uf2_block(0x10000000, placed.ljust(256, b'\xaa'), 0, 1)
        for name, data, address, image, beside in (
                ('pump.hex', '\n'.join(intel_hex).encode(), '0x08000100', placed, {}),
                ('pump.srec', '\n'.join(s_records).encode(), '0x08000100', placed, {}),
                ('pump.uf2', uf2, '0x10000000', placed.ljust(256, b'\xaa'), {}),
                ('pumps.hex', TWO_REGIONS, '0x08000000', placed, {'region-0x90000000.bin': bytes(range(32, 64))})):
            with self.subTest(name):
                handed = {}

                def interpret_run(tool, arguments, into=handed):
                    into.update(arguments['inputs'])
                    return {'ok': True, 'workspace': str(self.root / 'sealed'), 'prompt_for_agent': 'Scripted.',
                            'sealed_inputs': sorted(arguments['inputs'])}
                run_dir, workspace = self.root / ('of ' + name) / 'run', self.root / ('of ' + name) / 'interpret'
                (run_dir / 'supplied').mkdir(parents=True)
                (run_dir / 'supplied' / 'state.json').write_text('{}', encoding='utf-8')
                with patch('generative_driver.toolkit.call_tool', side_effect=interpret_run):
                    stages.prepare_stage('interpret', run_dir, workspace, [], {}, firmware=self.supplied(name, data),
                                         mission=MISSION)
                self.assertEqual(Path(handed['image.bin']).read_bytes(), image)
                tasks = json.loads(Path(handed['TASKS.json']).read_text(encoding='utf-8'))
                self.assertEqual(tasks['acquisition']['image']['load_address'], address)
                self.assertEqual([region['file'] for region in tasks['acquisition']['regions']],
                                 ['image.bin', *beside])
                self.assertEqual({name: Path(path).read_bytes() for name, path in handed.items()
                                  if name.startswith('region-')}, beside)
                self.assertNotIn('pump', json.dumps(tasks))
        # A file in none of these formats is interpreted as it is, and nothing is said of it.
        with patch('generative_driver.toolkit.call_tool', side_effect=interpret_run):
            stages.prepare_stage('interpret', run_dir, workspace, [], {}, mission=MISSION,
                                 firmware=self.supplied('pump.bin', placed))
        self.assertEqual(Path(handed['image.bin']).read_bytes(), placed)
        self.assertNotIn('acquisition', json.loads(Path(handed['TASKS.json']).read_text(encoding='utf-8')))


if __name__ == '__main__':
    unittest.main()
