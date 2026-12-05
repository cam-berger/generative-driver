"""ESP app images are converted for the chip they were built for (.scratch/esp-riscv-images, ticket 01).

Tiny synthetic app images built here: a header and a few segments of filler bytes. No real firmware, no esptool and
no Ghidra run."""
import hashlib
import importlib.util
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import generative_driver

CONVERTER = Path(generative_driver.__file__).resolve().parent / 'resources' / 'tools' / 'esp_image_to_elf.py'


def app_image(chip_id, segments, entry=0x40080400):
    """An ESP app image: esp_image_header_t naming `chip_id`, then each (load address, data) segment."""
    out = bytearray(struct.pack('<BBBBI', 0xE9, len(segments), 2, 0x20, entry))
    out += bytes([0xEE, 0, 0, 0]) + struct.pack('<H', chip_id) + bytes(10)
    for address, data in segments:
        out += struct.pack('<II', address, len(data)) + data
    return bytes(out)


def convert(image, folder):
    """Run the converter on `image` as acquire_flash does: (exit code, stderr, ELF bytes or None, record or None)."""
    folder = Path(folder)
    (folder / 'app.bin').write_bytes(image)
    elf = folder / 'app.elf'
    done = subprocess.run([sys.executable, '-I', str(CONVERTER), str(folder / 'app.bin'), str(elf)],
                          capture_output=True, text=True, timeout=30)
    record = folder / 'app.elf.segments.json'
    return (done.returncode, done.stderr, elf.read_bytes() if elf.is_file() else None,
            json.loads(record.read_text(encoding='utf-8')) if record.is_file() else None)


def program_flags(elf):
    """{p_vaddr: p_flags} of the ELF's PT_LOAD entries."""
    phoff, = struct.unpack_from('<I', elf, 28)
    count, = struct.unpack_from('<H', elf, 44)
    flags = {}
    for index in range(count):
        kind, _, vaddr, _, _, _, p_flags, _ = struct.unpack_from('<IIIIIIII', elf, phoff + 32 * index)
        if kind == 1:
            flags[vaddr] = p_flags
    return flags


class ConvertTests(unittest.TestCase):
    def test_E1_a_chip_id_5_image_becomes_a_risc_v_elf(self):
        image = app_image(5, [(0x3C000020, b'\x11' * 64), (0x42000020, b'\x13\x00' * 32)], entry=0x42000020)
        with tempfile.TemporaryDirectory() as temp:
            code, err, elf, record = convert(image, temp)
        self.assertEqual(code, 0, err)
        self.assertEqual(struct.unpack_from('<H', elf, 18)[0], 243)
        self.assertEqual((record['chip_id'], record['chip'], record['arch'], record['isa']),
                         (5, 'ESP32-C3', 'riscv', 'rv32imc'))
        # The C3's flash data window is read-only and its code window is read and execute (soc.h, ESP-IDF v5.5).
        self.assertEqual(program_flags(elf), {0x3C000020: 4, 0x42000020: 5})

    def test_E2_a_chip_id_0_image_is_still_an_xtensa_elf_byte_for_byte(self):
        image = app_image(0, [(0x3F400020, b'\x11' * 0x120), (0x3FFB0000, b'\x22' * 16), (0x40080000, b'\x33' * 20),
                              (0x400D0018, b'\x44' * 32), (0x60000000, b'\x55' * 8)])
        with tempfile.TemporaryDirectory() as temp:
            code, err, elf, record = convert(image, temp)
        self.assertEqual(code, 0, err)
        self.assertEqual(struct.unpack_from('<H', elf, 18)[0], 94)
        # The digest of the converter's output for this image before chip ids were mapped (commit 95a3d5c).
        self.assertEqual(hashlib.sha256(elf).hexdigest(),
                         '48ba393b18a87e9c1ccc70b514e75f0961335f7606989c31b1a3410d372e2e47')
        self.assertEqual(record['arch'], 'xtensa')

    def test_E3_a_chip_id_the_table_does_not_know_is_refused_and_named(self):
        image = app_image(0x0042, [(0x42000020, b'\x00' * 16)])
        with tempfile.TemporaryDirectory() as temp:
            code, err, elf, record = convert(image, temp)
        self.assertNotEqual(code, 0)
        self.assertIn('chip id 66', err)
        self.assertIsNone(elf)
        self.assertIsNone(record)

    def test_E4_an_esp32_s2_drom_segment_is_mapped_read_only(self):
        image = app_image(2, [(0x3F000020, b'\x11' * 32), (0x40080020, b'\x22' * 32)], entry=0x40080020)
        with tempfile.TemporaryDirectory() as temp:
            code, err, elf, record = convert(image, temp)
        self.assertEqual(code, 0, err)
        self.assertEqual(struct.unpack_from('<H', elf, 18)[0], 94)
        self.assertEqual([(s['region'], s['perm']) for s in record['segments']], [('drom', 'r--'), ('irom', 'r-x')])
        self.assertEqual(program_flags(elf), {0x3F000020: 4, 0x40080020: 5})

    def test_every_chip_the_kit_accepts_has_a_map_and_an_architecture(self):
        # The chips acquire_flash accepts (_toolchain/acquire.py) and their esp_chip_id_t (ESP-IDF v5.5).
        spec = importlib.util.spec_from_file_location('esp_image_to_elf', CONVERTER)
        converter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(converter)
        expected = {0: 'xtensa', 2: 'xtensa', 9: 'xtensa', 5: 'riscv', 12: 'riscv', 13: 'riscv', 16: 'riscv',
                    18: 'riscv', 20: 'riscv', 23: 'riscv', 25: 'riscv', 28: 'riscv'}
        self.assertEqual({chip_id: chip['arch'] for chip_id, chip in converter.CHIPS.items()}, expected)
        for chip_id, chip in converter.CHIPS.items():
            with self.subTest(chip=chip['name']):
                self.assertTrue(chip['map'])
                self.assertTrue(all(lo < hi for lo, hi, _, _ in chip['map']))


class AcquireFlashTests(unittest.TestCase):
    @staticmethod
    def flash_dump(app):
        """A flash dump with one factory app partition at 0x10000 holding `app`."""
        dump = bytearray(b'\xff' * 0x20000)
        dump[0x8000:0x8020] = b'\xaa\x50' + struct.pack('<BBII', 0, 0, 0x10000, len(app)) + b'factory'.ljust(16, b'\0') \
            + bytes(4)
        dump[0x10000:0x10000 + len(app)] = app
        return bytes(dump)

    def acquire(self, app, chip_line):
        """acquire_flash against a stand-in esptool that answers `chip_line` and dumps a flash holding `app`; the
        real converter runs."""
        from generative_driver.toolkit import call_tool
        from generative_driver._toolchain import core
        dump = self.flash_dump(app)

        def stand_in(cmd, cwd=None, env=None, timeout=900):
            if 'chip-id' in cmd:
                return 0, chip_line + '\nMAC: 80:45:6b:2d:2f:6c\n', ''
            if 'summary' in cmd:
                return 0, 'SPI_BOOT_CRYPT_CNT = Disable\nSECURE_BOOT_EN = False\n', ''
            if 'read-flash' in cmd:
                Path(cmd[-1]).write_bytes(dump)
                return 0, '', ''
            if any(str(c).endswith('esp_image_to_elf.py') for c in cmd):
                done = subprocess.run([sys.executable, '-I', str(CONVERTER), *cmd[2:]], capture_output=True, text=True,
                                      timeout=30)
                return done.returncode, done.stdout, done.stderr
            return 0, '', ''
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.object(core, 'sh', stand_in):
            return call_tool('acquire_flash', {'run_dir': temp.name, 'port': '/dev/cu.fake', 'backend': 'esp32'})

    def test_E5_acquire_flash_reports_the_chip_id_and_architecture(self):
        result = self.acquire(app_image(5, [(0x42000020, b'\x13\x00' * 32)], entry=0x42000020),
                              'Chip is ESP32-C3 (QFN32) (revision v0.4)')
        self.assertTrue(result['available'], result)
        self.assertEqual((result['chip_id'], result['arch']), (5, 'riscv'))
        handoff = Path(result['interpret_input'])
        self.assertEqual(struct.unpack_from('<H', handoff.read_bytes(), 18)[0], 243)
        # The converter's record travels beside the handed-off ELF, so the kit analysis can name the chip.
        record = Path(str(handoff) + '.segments.json')
        self.assertIn(str(record), result['artifacts'])
        self.assertEqual(json.loads(record.read_text(encoding='utf-8'))['chip'], 'ESP32-C3')

    def test_E5_an_unknown_chip_id_is_reported_with_no_architecture_and_the_refusal(self):
        result = self.acquire(app_image(0x0042, [(0x42000020, b'\x00' * 16)]), 'Chip type: ESP32-C5 (revision v1.0)')
        self.assertTrue(result['available'], result)
        self.assertEqual((result['chip_id'], result['arch']), (0x42, None))
        self.assertTrue(result['interpret_input'].endswith('interpret-input.bin'), result)
        self.assertIn('chip id 66', result['conversion_error'])


if __name__ == '__main__':
    unittest.main()
