"""What `acquire` hands on of a device's firmware, and what it says of it (`firmware-acquisition`, ADR 0020).

`esptool` is replaced where its command is launched, and the flash images are built here from the layouts Espressif
documents. So these tests show which bytes the tools hand on. They are no evidence of a physical device."""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from generative_driver import firmware_readout, tool_process
from generative_driver._toolchain import acquire, core, firmware_readers
from generative_driver.toolkit import call_tool
from interpret_task_fixtures import cortex_m_image, stand_in_ghidra
from test_acquisition_pipeline import acquisition, eventually
from test_esp_image import app_image
from test_firmware_formats import hex_line, srec_line, uf2_block

FACTORY, TEST = 0x00, 0x20
OTA_DATA = 0xD000
EMPTY = b'\xff' * 32


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def ota_entry(sequence, state=0xFFFFFFFF, crc=None):
    """One of the two entries of an ESP32's OTA data. The application numbered (sequence - 1) mod the slots was the
    last one selected when it was written. 0xFFFFFFFF is the state of a bootloader that keeps none."""
    number = struct.pack('<I', sequence)
    return number + b'\xff' * 20 + struct.pack('<II', state, zlib.crc32(number, 0xFFFFFFFF) if crc is None else crc)


def application(name, digest=True):
    """An application image for the ESP32-S3: one segment of flash-mapped data that holds `name` from byte 32 on. Its
    checksum is byte 111, and with `digest` its SHA-256 follows."""
    return app_image(9, [(0x3C000020, name.encode().ljust(64, b'.'))], 0x42000020, digest)


def flash_image(applications, ota=None, blank=(), digest=True):
    """A 1 MB flash with a partition for each of `applications`, pairs of a subtype and a name in the table's order.
    Each partition holds the image of its name, but the `blank` ones hold none. `ota` gives the two entries of the
    OTA data; with None the table has no such partition."""
    flash = bytearray(b'\xff' * 0x100000)
    table = [(1, 0x02, 0x9000, 0x4000, 'nvs')]
    if ota is not None:
        table.append((1, 0x00, OTA_DATA, 0x2000, 'otadata'))
        for number, entry in enumerate(ota):
            flash[OTA_DATA + 0x1000 * number:OTA_DATA + 0x1000 * number + 32] = entry
    table.append((1, 0x01, 0xF000, 0x1000, 'phy_init'))
    for number, (subtype, name) in enumerate(applications):
        offset = 0x10000 * (number + 1)
        table.append((0, subtype, offset, 0x10000, name))
        if name not in blank:
            image = application(name, digest)
            flash[offset:offset + len(image)] = image
    for number, (kind, subtype, offset, size, name) in enumerate(table):
        at = 0x8000 + 32 * number
        flash[at:at + 32] = (b'\xaa\x50' + struct.pack('<BBII', kind, subtype, offset, size)
                             + name.encode().ljust(16, b'\0') + bytes(4))
    return bytes(flash)


def esptool(*flashes, says='Running stub flasher...\nStub flasher running.\n', launches=None, takes=0):
    """Stands in for the launches of `esptool` and `espefuse` on an unprotected ESP32-S3, and keeps them in `launches`.
    Each reading finds the next of `flashes`, where None is one that leaves no file and a number the exit code of one
    that fails. It takes `takes` seconds and is stopped where its launch gives it less. Every launch of `esptool` prints
    `says`. The converter is the kit's own program and runs."""
    launch, flashes = core.sh, iter(flashes)

    def run(command, cwd=None, env=None, timeout=900):
        if '-p' not in command and not command[1].endswith('read_flash_chunked.py'):
            return launch(command, cwd=cwd, env=env, timeout=timeout)
        if launches is not None:
            launches.append(command)
        if 'chip-id' in command:
            return 0, says + 'Chip is ESP32-S3 (QFN56)\nMAC: 80:45:6b:2d:2f:6c\n', ''
        if 'summary' in command:
            return 0, 'SPI_BOOT_CRYPT_CNT = Disable\nSECURE_BOOT_EN = False\n', ''
        if takes > timeout:
            raise subprocess.TimeoutExpired(command, timeout)
        time.sleep(takes)
        flash = next(flashes)
        if isinstance(flash, int):
            return flash, says, 'A fatal error occurred: Failed to read flash block.'
        if flash is not None:
            Path(command[-1]).write_bytes(flash)
        return 0, says, ''
    return patch.object(core, 'sh', run)


def changed(flash, name, at):
    """The flash with another byte at `at` in the image of that name."""
    at += flash.index(name.encode().ljust(64, b'.')) - 32
    return flash[:at] + bytes([flash[at] ^ 0x40]) + flash[at + 1:]


def with_size(flash, name, size):
    """The flash with another size in the partition table's entry of that name."""
    at = flash.index(name.encode().ljust(16, b'\0'), 0x8000) - 4
    return flash[:at] + struct.pack('<I', size) + flash[at + 4:]


class AcquireCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='firmware acquisition ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.runs = 0

    def fresh(self):
        """A new run folder."""
        self.runs += 1
        self.run_dir = self.root / ('run-%d' % self.runs)
        return str(self.run_dir)

    def read_esp32(self, *flashes, asked=(), **launched):
        """The result of reading an ESP32 whose readings find `flashes`, one after the other. `asked` holds more
        arguments of the call."""
        with esptool(*flashes, **launched):
            return call_tool('acquire_flash', {'run_dir': self.fresh(), 'port': '/dev/cu.fake', 'backend': 'esp32',
                                               **dict(asked)})

    def import_file(self, name, data, **declared):
        """The result of importing a file of these bytes into the run folder in use."""
        source = self.root / name
        source.write_bytes(data)
        return call_tool('acquire_firmware_artifact', {
            'run_dir': str(self.run_dir), 'source_path': str(source), 'origin': 'public_release',
            'expected_sha256': sha256(data), **declared})


SLOTS = [(0x10, 'ota_0'), (0x11, 'ota_1')]
ALL = [(FACTORY, 'factory'), *SLOTS]


class StartedApplicationTests(AcquireCase):
    """An ESP32's flash holds several applications. The one handed on is the one the bootloader starts, by the rule of
    ESP-IDF v5.5 (`bootloader_utility.c`). Each expected name below is worked out from that rule by hand."""

    def started(self, flash):
        """The name in the application that was handed on, read from its bytes."""
        result = self.read_esp32(flash)
        self.assertIs(result.get('available'), True, result)
        carved = (self.run_dir / 'acquire' / 'app.bin').read_bytes()
        return carved[32:96].rstrip(b'.').decode('ascii', 'replace')

    def nothing_is_handed_on(self, flash, reason):
        """A reading of `flash` is kept, gives no image, and says `reason`."""
        result = self.read_esp32(flash)
        self.assertEqual((result.get('available'), result.get('_exit')), (False, 1), result)
        self.assertIn(reason, result['reason'])
        self.assertEqual(Path(result['raw_flash']).read_bytes(), flash)
        self.assertEqual(list(self.run_dir.glob('acquire/interpret-input*')), [])

    def test_01_A1_the_application_that_the_ota_data_selects_is_handed_on(self):
        cases = (
            ('updated once, then again', SLOTS, (ota_entry(1), ota_entry(2)), 'ota_1'),
            ('the newer entry stands first', SLOTS, (ota_entry(3), ota_entry(2)), 'ota_0'),
            ('updated once from the factory application', ALL, (ota_entry(1), EMPTY), 'ota_0'),
            ('updated twice from the factory application', ALL, (ota_entry(1), ota_entry(2)), 'ota_1'),
            ('more updates than slots', [*SLOTS, (0x12, 'ota_2')], (ota_entry(5), ota_entry(4)), 'ota_1'),
            ('the table lists the slots in another order', SLOTS[::-1], (ota_entry(1), EMPTY), 'ota_0'))
        for label, applications, ota, name in cases:
            with self.subTest(label):
                self.assertEqual(self.started(flash_image(applications, ota)), name)

    def test_01_A1_without_a_selected_slot_the_factory_application_or_else_slot_0_is_handed_on(self):
        cases = (('never updated', ALL, (EMPTY, EMPTY), 'factory'),
                 ('never updated, without a factory application', SLOTS, (EMPTY, EMPTY), 'ota_0'),
                 ('no OTA data in the table', ALL, None, 'factory'),
                 ('no update slots in the table', [(FACTORY, 'factory')], (ota_entry(1), EMPTY), 'factory'),
                 ('only a test application', [(TEST, 'test')], None, 'test'),
                 ('a test application beside the factory one', [(TEST, 'test'), *ALL], None, 'factory'))
        for label, applications, ota, name in cases:
            with self.subTest(label):
                self.assertEqual(self.started(flash_image(applications, ota)), name)

    def test_01_A1_an_update_that_failed_or_never_confirmed_itself_is_passed_over(self):
        # The states of ESP-IDF's `esp_ota_img_states_t`. A bootloader that finds `pending verify` at a start gives the
        # update up, so the next start leaves it as it leaves an invalid or an aborted one.
        states = (('new', 0, 'ota_1'), ('pending verify', 1, 'ota_0'), ('valid', 2, 'ota_1'),
                  ('invalid', 3, 'ota_0'), ('aborted', 4, 'ota_0'), ('undefined', 0xFFFFFFFF, 'ota_1'))
        for state, number, name in states:
            with self.subTest(state):
                self.assertEqual(self.started(flash_image(ALL, (ota_entry(1, state=2), ota_entry(2, state=number)))),
                                 name)
        with self.subTest('no update is left'):
            self.assertEqual(self.started(flash_image(ALL, (ota_entry(1, state=4), ota_entry(2, state=3)))), 'factory')

    def test_01_A1_an_entry_with_a_wrong_checksum_does_not_count(self):
        damaged = ota_entry(2, crc=0x12345678)
        for label, applications, ota, name in (
                ('the older entry is left', ALL, (ota_entry(1), damaged), 'ota_0'),
                ('no entry is left', ALL, (EMPTY, damaged), 'factory'),
                ('no entry and no factory application', SLOTS, (EMPTY, damaged), 'ota_0')):
            with self.subTest(label):
                self.assertEqual(self.started(flash_image(applications, ota)), name)

    def test_01_A1_where_the_selected_slot_holds_no_image_the_bootloaders_next_one_is_handed_on(self):
        three = [*ALL, (0x12, 'ota_2')]
        for label, applications, ota, blank, name in (
                ('down to the slot before it', ALL, (ota_entry(1), ota_entry(2)), ['ota_1'], 'ota_0'),
                ('down to the factory application', ALL, (ota_entry(1), EMPTY), ['ota_0'], 'factory'),
                ('up, when nothing is left below', three, (ota_entry(2), EMPTY), ['ota_1', 'ota_0', 'factory'],
                 'ota_2'),
                ('the test application last', [*SLOTS, (TEST, 'test')], (ota_entry(1), EMPTY), ['ota_0', 'ota_1'],
                 'test')):
            with self.subTest(label):
                self.assertEqual(self.started(flash_image(applications, ota, blank)), name)

    def test_01_A1_a_damaged_image_is_passed_over_as_one_that_is_not_there(self):
        # The bootloader tests the checksum of an image, and the SHA-256 behind it where the header announces one.
        for digest, places in ((True, {'the number of segments': 1, 'the length of a segment': 30, 'its data': 60,
                                       'the checksum': 111, 'the SHA-256': 120, 'the field for the chip': 13}),
                               (False, {'the number of segments': 1, 'the length of a segment': 30, 'its data': 60,
                                        'the checksum': 111})):
            flash = flash_image(ALL, (ota_entry(1), ota_entry(2)), digest=digest)
            self.assertEqual(self.started(flash), 'ota_1')
            for label, at in places.items():
                with self.subTest(label, digest=digest):
                    self.assertEqual(self.started(changed(flash, 'ota_1', at)), 'ota_0')
        for size in 1, 16, 96:
            with self.subTest('the table gives it less room than it takes', size=size):
                self.assertEqual(self.started(with_size(flash, 'ota_1', size)), 'ota_0')
        with self.subTest('no image is left'):
            flash = changed(changed(flash_image(SLOTS, (ota_entry(1), EMPTY)), 'ota_0', 60), 'ota_1', 60)
            self.nothing_is_handed_on(flash, 'shows no application that the bootloader starts')

    def test_01_A1_a_slot_counts_also_where_the_table_gives_it_no_room(self):
        # The fifth update of three slots goes to the second one, and that of two slots would go to the first.
        flash = flash_image([*SLOTS, (0x12, 'ota_2')], (ota_entry(5), EMPTY))
        self.assertEqual(self.started(with_size(flash, 'ota_2', 0)), 'ota_1')

    def test_01_A1_no_other_application_stands_in_for_one_that_was_not_read_whole(self):
        # The tool's reading in pieces ends after 8 MB, and update slots can lie behind them.
        flash = flash_image(ALL, (ota_entry(1), ota_entry(2)))
        for label, end in (('it begins behind the end', 0x30000), ('its image goes on behind the end', 0x30040)):
            with self.subTest(label):
                self.nothing_is_handed_on(flash[:end], 'ota_1, the application that starts, lies beyond its end')
        with self.subTest('only its partition goes on behind the end'):
            self.assertEqual(self.started(flash[:0x38000]), 'ota_1')
        with self.subTest('another one starts'):
            self.assertEqual(self.started(flash_image(ALL, (ota_entry(1), EMPTY))[:0x30000]), 'ota_0')
        with self.subTest('its first byte shows that no image is there'):
            blank = flash_image(ALL, (ota_entry(1), ota_entry(2)), blank=['ota_1'])
            self.assertEqual(self.started(blank[:0x38000]), 'ota_0')

    def test_01_A1_without_both_entries_of_the_ota_data_nothing_is_handed_on(self):
        # The bootloader stops too where the partition has no room for them.
        self.nothing_is_handed_on(with_size(flash_image(ALL, (ota_entry(1), EMPTY)), 'otadata', 0x1000),
                                  'shows no application that the bootloader starts')


class RecordCase(AcquireCase):
    def record(self, result):
        """The record of the reading that gave `result`, held to what every record says."""
        self.assertIs(result.get('available'), True, result)
        content = Path(result['provenance']).read_bytes()
        event = json.loads((self.run_dir / 'events.jsonl').read_text(encoding='utf-8').splitlines()[-1])
        self.assertEqual(event['files'][result['provenance']], sha256(content))
        record = json.loads(content)
        self.assertEqual((record['schema'], record['state']), ('firmware-readout/2', 'complete'))
        image = Path(result['artifact']).read_bytes()
        self.assertEqual((record['image']['sha256'], record['image']['size']), (sha256(image), len(image)))
        return record


class RecordTests(RecordCase):
    """Each reading leaves one `firmware-readout/2` record, which says what was read, how it was confirmed and what
    the image handed on is. Where it came from stands under `source` alone."""

    def test_01_A2_the_record_of_an_esp32_names_every_application_and_why_one_of_them_starts(self):
        flash = flash_image(ALL, (ota_entry(5), ota_entry(6)))
        record = self.record(self.read_esp32(flash))
        self.assertEqual(record['regions'], [{'start': '0x00000000', 'size': len(flash), 'sha256': sha256(flash)}])
        self.assertEqual(record['confirmed_by'], 'device_checksum')
        self.assertEqual(record['device'], {'name': 'ESP32-S3 (QFN56)', 'protection': 'off'})
        self.assertEqual([(program['name'], program['offset'], program['size'], program['starts'])
                          for program in record['programs']],
                         [('factory', '0x00010000', 0x10000, False), ('ota_0', '0x00020000', 0x10000, False),
                          ('ota_1', '0x00030000', 0x10000, True)])
        for program in record['programs']:
            at = int(program['offset'], 16)
            self.assertEqual(program['sha256'], sha256(flash[at:at + 0x10000]))
        evidence, = [program['evidence'] for program in record['programs'] if 'evidence' in program]
        self.assertIn('number 6', evidence)
        self.assertIn('ota_1', evidence)
        # The image is the ELF made of that application, so its addresses stand in the file itself.
        self.assertEqual((record['image']['converted_from'], record['image']['processor']),
                         ('esp32-application', 'xtensa'))
        self.assertNotIn('load_address', record['image'])
        self.assertEqual((record['source']['reader'], record['source']['origin']), ('esptool', 'device_dump'))

    def test_01_A2_only_the_applications_of_the_table_are_named(self):
        # The OTA data has the subtype of a factory application, and behind the table's end stands one more entry.
        flash = flash_image(SLOTS, (EMPTY, EMPTY))
        behind = b'\xaa\x50' + struct.pack('<BBII', 0, FACTORY, 0x10000, 0x10000) + b'factory'.ljust(20, b'\0')
        record = self.record(self.read_esp32(flash[:0x8800] + behind + flash[0x8800 + len(behind):]))
        self.assertEqual([program['name'] for program in record['programs']], ['ota_0', 'ota_1'])

    def test_01_A2_an_application_that_was_not_read_whole_is_named_without_a_hash(self):
        flash = flash_image(ALL, (ota_entry(1), EMPTY))
        # The image of ota_1 ends 144 bytes behind 0x30000. Behind it nothing of its partition is missed.
        for end, size, digest in ((0x30040, 0x10000, None), (0x30090, 0x90, sha256(flash[0x30000:0x30090]))):
            with self.subTest(end=hex(end)):
                record = self.record(self.read_esp32(flash[:end]))
                self.assertEqual([(program['name'], program['size'], program.get('sha256'))
                                  for program in record['programs']][1:],
                                 [('ota_0', 0x10000, sha256(flash[0x20000:0x30000])), ('ota_1', size, digest)])

    def test_01_A2_the_evidence_says_what_the_bootloader_passed_over(self):
        for label, ota, blank, name, said in (
                ('an update that was given up', (ota_entry(1), ota_entry(2, state=4)), (), 'ota_0',
                 'Number 2 does not count'),
                ('a slot without an image', (ota_entry(1), ota_entry(2)), ['ota_1'], 'ota_0',
                 'no intact image in ota_1, so a bootloader that checks images goes on to ota_0')):
            with self.subTest(label):
                record = self.record(self.read_esp32(flash_image(ALL, ota, blank)))
                started, = [program for program in record['programs'] if program['starts']]
                self.assertEqual(started['name'], name)
                self.assertIn(said, started['evidence'])


class ConfirmedReadingTests(RecordCase):
    """A reading of an ESP32 counts once something confirmed it. While esptool's own program, the stub, runs on the
    chip, it sends a checksum of what it read, and esptool compares it. The loader in the chip's ROM sends none, and
    then the flash is read until two readings in a row agree."""
    FLASH = flash_image([(FACTORY, 'factory')])
    NO_STUB = 'Stub flasher is not yet supported on ESP32-X, it has been disabled.\n'

    def misread(self, *places):
        """Readings of the flash with a wrong byte at each of `places` in its image."""
        return [changed(self.FLASH, 'factory', at) for at in places]

    def read_again(self, *flashes, **launched):
        """The result of reading a chip on which the stub does not run, and how many readings were made."""
        launches = []
        result = self.read_esp32(*flashes, says=self.NO_STUB, launches=launches, **launched)
        return result, sum('chip-id' not in launch and 'summary' not in launch for launch in launches)

    def refused(self, result, *said):
        """The call gave nothing, says why, and left nothing of the readings."""
        self.assertEqual((result.get('available'), result.get('_exit')), (False, 1), result)
        self.assertEqual((result['reason'], *([result['cause']] if 'cause' in result else [])), said)
        self.assertEqual([path.name for path in (self.run_dir / 'acquire').iterdir()], ['efuse.txt'])

    def test_01_A3_one_reading_of_an_esp32_is_enough_when_the_chip_confirms_it(self):
        for says in 'Stub running...\n', 'Stub flasher is already running. No upload is necessary.\n':
            with self.subTest(says=says):
                self.assertEqual(self.record(self.read_esp32(self.FLASH, says=says))['confirmed_by'], 'device_checksum')

    def test_01_A3_an_esp32_that_sends_no_checksum_is_read_until_two_readings_in_a_row_agree(self):
        for label, wrong, readings in (('the second confirms the first', [], 2), ('the first is wrong', [60], 3),
                                       ('the first three are wrong', [60, 61, 62], 5)):
            with self.subTest(label):
                result, made = self.read_again(*self.misread(*wrong), self.FLASH, self.FLASH)
                self.assertEqual((self.record(result)['confirmed_by'], made), ('second_reading', readings))
                self.assertEqual(Path(result['artifacts'][0]).read_bytes(), self.FLASH)

    def test_01_A4_an_esp32_whose_readings_never_agree_hands_on_nothing(self):
        result, made = self.read_again(*self.misread(60, 61, 62, 63), self.FLASH)
        self.refused(result, 'no two readings in a row agree')
        self.assertEqual((made, result['readings']), (5, 5))
        # The last two differ in the one byte that the fourth got wrong.
        place = '0x%08x' % (0x10000 + 63)
        self.assertEqual((result['differing_bytes'], result['first_difference'], result['last_difference']),
                         (1, place, place))
        with self.subTest('a reading that ends early'):
            short = self.FLASH[:-4096]
            result, _ = self.read_again(*[short, self.FLASH] * 2, short)
            self.refused(result, 'no two readings in a row agree')
            self.assertEqual((result['differing_bytes'], result['first_difference']), (4096, '0x%08x' % len(short)))
        with self.subTest('a launch that leaves no file'):
            result, _ = self.read_again(self.FLASH, None)
            self.refused(result, 'dump failed', 'the read launch left no file')

    def test_01_A3_a_reading_of_an_esp32_that_does_not_fit_into_the_call_is_not_begun(self):
        self.assertLessEqual(acquire.ESP32_READ_SECONDS + 60, tool_process.LIMIT_SECONDS)
        with patch.object(acquire, 'ESP32_READ_SECONDS', 1):
            result, made = self.read_again(self.FLASH, self.FLASH, takes=.6)
            self.refused(result, 'dump failed', 'no time is left for reading 2, and no two in a row agree yet')
            self.assertEqual(made, 1)
            with self.subTest('one that the chip confirmed needs no other'):
                self.assertIs(self.read_esp32(self.FLASH, takes=.6).get('available'), True)

    def test_01_A3_an_esp32_whose_reading_fails_is_returned_to_its_application(self):
        # The launch that fails would have restarted the chip at its end, so one more has to.
        for label, flash, limit, takes, said in (
                ('the launch fails', 2, 480, 0, []),
                ('the launch takes too long', self.FLASH, .1, .2,
                 ['the read launch took longer than the 0 seconds left'])):
            with self.subTest(label), patch.object(acquire, 'ESP32_READ_SECONDS', limit):
                launches = []
                result = self.read_esp32(flash, takes=takes, launches=launches, asked={'allow_reset': True})
                self.refused(result, 'dump failed', *said)
                self.assertIs(result['returned_to_application'], True)
                self.assertEqual([('chip-id' in launch, 'hard-reset' in launch) for launch in launches[-2:]],
                                 [(False, True), (True, True)])

    def test_01_A3_an_esp32s_application_does_not_run_between_two_readings(self):
        # It could write the flash, so the one launch that restarts the chip is the last.
        for says in 'Stub flasher running.\n', self.NO_STUB:
            for asked in {}, {'allow_reset': True}, {'allow_reset': True, 'chunked': True}:
                with self.subTest(says=says, asked=asked):
                    launches = []
                    result = self.read_esp32(self.FLASH, self.FLASH, says=says, launches=launches, asked=asked)
                    self.assertIs(result.get('available'), True, result)
                    self.assertEqual([number for number, launch in enumerate(launches, 1) if 'hard-reset' in launch],
                                     [len(launches)] if asked else [])
                    self.assertIs(result.get('returned_to_application'), True if asked else None)

    def test_01_A3_a_reading_in_pieces_is_confirmed_by_the_chip_only_when_every_piece_is(self):
        # A stand-in for the module `esptool`, which reads the piece that its arguments name.
        (self.root / 'esptool.py').write_text(
            'import os, sys\n'
            'offset, size, path = sys.argv[-3:]\n'
            'open(path, "wb").write(bytes([int(offset) >> 20]) * int(size, 16))\n'
            'print("Stub flasher running." if offset not in os.environ["WITHOUT_STUB"].split() else "No stub.")\n',
            encoding='utf-8')
        script, whole = Path(core.BENCH) / 'tools' / 'read_flash_chunked.py', self.root / 'flash.bin'
        # Windows removes a variable that is set to an empty text, so the first case names no offset in words.
        for without, confirmed in (('none', True), ('0', False), ('1048576', False)):
            with self.subTest(without=without), \
                    patch.dict(os.environ, {'PYTHONPATH': str(self.root), 'WITHOUT_STUB': without}):
                code, said, error = core.sh([sys.executable, str(script), 'port', '2', str(whole)])
                self.assertEqual(code, 0, said + error)
                self.assertEqual(whole.read_bytes(), b'\0' * 0x100000 + b'\1' * 0x100000)
                self.assertEqual(bool(firmware_readers.ESP_STUB_RUNS.search(said)), confirmed, said)

    def test_01_A3_no_record_is_written_of_a_reading_that_nothing_confirmed(self):
        path = self.root / 'provenance.json'
        for confirmed_by in (None, 'a guess'):
            with self.subTest(confirmed_by=confirmed_by), self.assertRaisesRegex(ValueError, 'what confirmed'):
                firmware_readout.write(path, b'image', source={}, confirmed_by=confirmed_by)
        self.assertFalse(path.exists())


PROGRAM = b'\x00\x40\x00\x20\x11\x00\x00\x08' + bytes(range(56))


def lines(*records):
    return ('\r\n'.join(records) + '\r\n').encode()


# A program of 16 bytes in an STM32's flash, which the start address names, and 32 bytes in a second flash chip.
TWO_REGIONS = lines(hex_line(0, 4, b'\x08\x00'), hex_line(0, 0, bytes(range(16))), hex_line(0, 4, b'\x90\x00'),
                    hex_line(0, 0, bytes(range(32, 64))), hex_line(0, 5, b'\x08\x00\x00\x01'), hex_line(0, 1, b''))


class FileTests(RecordCase):
    """A firmware file in Intel HEX, S-record or UF2 is handed on as the bytes it places, with the address they load
    at. `test_firmware_formats.py` tests what the parsers read."""

    def test_01_A5_the_image_of_a_firmware_file_is_the_bytes_it_places_and_the_record_says_where(self):
        family = '0xe48bff59'
        cases = (
            ('pump.hex', lines(hex_line(0, 4, b'\x08\x00'), hex_line(0, 0, PROGRAM),
                               hex_line(0, 5, b'\x08\x00\x00\x11'), hex_line(0, 1, b'')), 'original.hex',
             {'load_address': '0x08000000', 'entry': '0x08000011', 'converted_from': 'intel-hex'}, {}, {}),
            # The header of an S-record file often holds a file's name, so it stands with the source.
            ('pump.s19', lines(srec_line(0, 0, b'pump 3.1'), srec_line(1, 0x8000, PROGRAM), srec_line(9, 0, b'')),
             'original.srec', {'load_address': '0x00008000', 'converted_from': 's-record'}, {},
             {'header': b'pump 3.1'.hex()}),
            ('pump.uf2', uf2_block(0x10000000, PROGRAM, 0, 1, family=0xE48BFF59), 'original.uf2',
             {'load_address': '0x10000000', 'converted_from': 'uf2'}, {'uf2_family_ids': [family]}, {}))
        for name, data, original, image, device, source in cases:
            with self.subTest(name):
                self.fresh()
                result = self.import_file(name, data)
                record = self.record(result)
                self.assertEqual(Path(result['artifact']).read_bytes(), PROGRAM)
                self.assertEqual({key: value for key, value in record['image'].items()
                                  if key not in ('size', 'sha256')}, image)
                self.assertEqual(record['regions'], [{'start': image['load_address'], 'size': len(PROGRAM),
                                                      'sha256': sha256(PROGRAM)}])
                self.assertEqual((record['device'], record['confirmed_by']), (device, 'expected_sha256'))
                self.assertEqual(record['source'], {
                    'reader': 'file', 'origin': 'public_release', 'origin_basis': 'caller_declaration',
                    'path': str(self.root / name), 'sha256': sha256(data), 'size': len(data), **source})
                # The file itself is kept and handed on beside the image, under a name that says nothing of it.
                kept = Path(result['artifact']).with_name(original)
                self.assertEqual(kept.read_bytes(), data)
                self.assertEqual(result['artifacts'], [result['artifact'], str(kept), result['provenance']])
                self.assertEqual((result['sha256'], result['size'], result['load_address'], result['converted_from']),
                                 (sha256(PROGRAM), len(PROGRAM), image['load_address'], image['converted_from']))

    def test_01_A5_a_file_of_another_kind_is_handed_on_byte_for_byte(self):
        self.fresh()
        data = b'\x7fELF' + bytes(60)
        result = self.import_file('pump.elf', data, source_url='https://example.org/pump.elf', reported_version='3.1',
                                  artifact_version='3.1.0')
        record = self.record(result)
        self.assertEqual(Path(result['artifact']).read_bytes(), data)
        self.assertEqual(sorted(path.name for path in Path(result['artifact']).parent.iterdir()),
                         ['image.bin', 'provenance.json'])
        self.assertEqual(record['source'], {
            'reader': 'file', 'origin': 'public_release', 'origin_basis': 'caller_declaration',
            'path': str(self.root / 'pump.elf'), 'url': 'https://example.org/pump.elf', 'reported_version': '3.1',
            'artifact_version': '3.1.0', 'sha256': sha256(data), 'size': len(data)})
        # Nothing is known of such a file but its bytes.
        self.assertEqual((record['device'], record['regions'], record['programs'], sorted(record['image'])),
                         ({}, [], [], ['sha256', 'size']))

    def test_01_A5_a_file_with_several_regions_names_each_and_hands_on_the_program(self):
        # As `picotool` writes a file for an RP2350: its first block goes to the end of the flash, for erratum E10.
        self.fresh()
        filler = b'\xef' * 256
        result = self.import_file('pico2.uf2', uf2_block(0x10FFFF00, filler, 0, 2, family=0xE48BFF57)
                                  + uf2_block(0x10000000, PROGRAM * 4, 0, 2, family=0xE48BFF59)
                                  + uf2_block(0x10000100, PROGRAM, 1, 2, family=0xE48BFF59))
        record = self.record(result)
        self.assertEqual(Path(result['artifact']).read_bytes(), PROGRAM * 5)
        self.assertEqual([(region['start'], region['sha256']) for region in record['regions']],
                         [('0x10000000', sha256(PROGRAM * 5)), ('0x10ffff00', sha256(filler))])
        self.assertEqual((record['image']['load_address'], record['image']['evidence']),
                         ('0x10000000', 'It is the largest of 2 regions, and the file names no start address in one'))

    def test_01_A6_a_malformed_file_is_refused_with_the_reason_and_nothing_is_written(self):
        self.fresh()
        good = lines(hex_line(0, 0, PROGRAM), hex_line(0, 1, b''))
        damaged = good.replace(b'1100', b'1200')
        for name, data, reason in (
                ('a wrong byte.hex', damaged, 'line 1 has a wrong checksum'),
                ('two bytes at one address.hex', good[:-13] + good, 'records overlap at 0x00000000'),
                ('no data.srec', lines(srec_line(9, 0, b'')), 'the file holds no data records'),
                ('cut short.uf2', uf2_block(0, PROGRAM, 0, 1) + b'UF2', 'whole number of 512-byte blocks')):
            with self.subTest(name):
                result = self.import_file(name, data)
                self.assertEqual((result['available'], result['_exit'], result['sha256']), (False, 1, sha256(data)))
                self.assertIn(reason, result['reason'])
                self.assertIn('no artifact was imported', result['reason'])
                self.assertEqual(list(self.run_dir.rglob('firmware_artifact')), [])
        # So the same run can import the right file afterwards.
        self.assertEqual(Path(self.import_file('a right one.hex', good)['artifact']).read_bytes(), PROGRAM)


class InterpretationTests(AcquireCase):
    """Interpretation is told what a reading recorded of the device and of the image, and never where the firmware is
    from: it works blind."""

    def interpreted(self, active, name, **arguments):
        """(the call's result, the interpret worker's workspace) of a run whose acquire worker calls one tool."""
        controller, run, assignment, release = active
        result = controller.call('tool', {**run, 'assignment_id': assignment['id'], 'name': name,
                                          'arguments': arguments})
        self.assertIs(result.get('available'), True, result)
        release.touch()
        assigned = eventually(lambda: next((event['data'] for event in controller.call('events', run)['events']
            if event['kind'] == 'stage.assigned' and event['data']['stage'] == 'interpret'), None), seconds=60)
        return result, Path(assigned['workspace'])

    def imported(self, name, data, **options):
        """The interpret worker's workspace of a run that imports a file of these bytes."""
        source = self.root / name
        source.write_bytes(data)
        declared = options.pop('declared', {})
        active = self.enterContext(acquisition(None, inputs={'firmware': str(source)}, **options))
        return self.interpreted(active, 'acquire_firmware_artifact', source_path=next(iter(active[2]['inputs'])),
                                origin='public_release', expected_sha256=sha256(data), **declared)[1]

    def tasks(self, workspace):
        return json.loads((workspace / 'TASKS.json').read_text(encoding='utf-8'))

    def test_01_A9_the_load_address_of_a_file_reaches_the_kit_analysis_and_the_worker(self):
        # An image without its strings: nothing in it shows where it loads.
        image = cortex_m_image()[:0x400]
        records = [srec_line(0, 0, b'zenith pump'),
                   *(srec_line(3, 0x08000000 + at, image[at:at + 32]) for at in range(0, len(image), 32))]
        ghidra, java = stand_in_ghidra(self.root)
        workspace = self.imported('zenith-pump.s19', lines(*records), ghidra_home=ghidra, java_home=java,
                                  declared={'source_url': 'https://example.org/zenith-pump.s19',
                                            'reported_version': 'zenith 3.1', 'artifact_version': 'zenith 3.1.0'})
        self.assertEqual((workspace / 'image.bin').read_bytes(), image)
        tasks = self.tasks(workspace)
        told = dict(tasks['acquisition'])
        self.assertIn('load_address', told.pop('instructions'))
        self.assertEqual(told, {'image': {'load_address': '0x08000000', 'converted_from': 's-record'},
                                'regions': [{'start': '0x08000000', 'size': len(image), 'file': 'image.bin'}]})
        self.assertEqual(tasks['kit_analysis']['loading']['load_address'], '0x08000000')
        # No file the worker gets says where the firmware is from: not its name, its address, a version or the header
        # that holds its name, and not what the acquire worker declared.
        secrets = (b'zenith', b'zenith'.hex().encode(), b'example.org', b'public_release', b'caller_declaration',
                   b'provenance.json', b's19')
        for path in workspace.rglob('*'):
            if path.is_file() and '_toolkit' not in path.parts:
                content = path.read_bytes().lower()
                self.assertEqual([secret for secret in secrets if secret in content], [], path)

    def test_02_S9_the_worker_gets_every_region_of_an_imported_file(self):
        workspace = self.imported('pump.hex', TWO_REGIONS)
        self.assertEqual(self.tasks(workspace)['acquisition']['regions'], [
            {'start': '0x08000000', 'size': 16, 'file': 'image.bin'},
            {'start': '0x90000000', 'size': 32, 'file': 'region-0x90000000.bin'}])
        self.assertEqual([(workspace / name).read_bytes() for name in ('image.bin', 'region-0x90000000.bin')],
                         [bytes(range(16)), bytes(range(32, 64))])

    def test_01_A9_the_record_of_an_image_is_found_by_its_bytes(self):
        self.fresh()
        placed = self.import_file('pump.hex', lines(hex_line(0, 4, b'\x08\x00'), hex_line(0, 0, PROGRAM),
                                                    hex_line(0, 1, b'')))
        files = [Path(placed['artifact']), Path(placed['provenance'])]
        self.assertEqual(firmware_readout.of(files[0], files)['image']['load_address'], '0x08000000')
        other = self.root / 'other.bin'
        other.write_bytes(PROGRAM[::-1])
        self.assertIsNone(firmware_readout.of(other, files))

    def test_01_A9_a_file_of_which_nothing_is_known_adds_nothing(self):
        workspace = self.imported('pump.bin', bytes(range(256)))
        self.assertNotIn('acquisition', self.tasks(workspace))

    def test_01_A9_the_worker_learns_the_chip_and_the_applications_that_an_esp32s_flash_held(self):
        flash = flash_image(ALL, (ota_entry(1), ota_entry(2)))
        with esptool(flash), acquisition({'port': '/dev/cu.fake', 'baudrate': 115200}, ['read', 'reset']) as active:
            result, workspace = self.interpreted(active, 'acquire_classify', flash_backend='esp32')
            told = self.tasks(workspace)['acquisition']
            self.assertEqual((workspace / 'image.bin').read_bytes(), Path(result['artifact']).read_bytes())
        self.assertEqual(told['device'], {'name': 'ESP32-S3 (QFN56)', 'protection': 'off'})
        self.assertEqual(told['image'], {'converted_from': 'esp32-application', 'processor': 'xtensa'})
        self.assertEqual(told['regions'], [{'start': '0x00000000', 'size': len(flash)}])
        self.assertEqual([(program['name'], program['offset'], program['starts']) for program in told['programs']],
                         [('factory', '0x00010000', False), ('ota_0', '0x00020000', False),
                          ('ota_1', '0x00030000', True)])
        self.assertNotIn('source', told)
        self.assertNotIn('80:45:6b:2d:2f:6c', json.dumps(told))


if __name__ == '__main__':
    unittest.main()
