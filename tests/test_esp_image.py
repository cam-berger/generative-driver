"""An ESP app image is converted for the chip it was built for; synthetic images, no esptool and no Ghidra."""
import functools
import hashlib
import importlib.util
import json
import operator
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOL = (Path(__import__("generative_driver").__file__).resolve().parent / "resources" / "tools"
        / "esp_image_to_elf.py")
EM_XTENSA, EM_RISCV = 94, 243


def converter():
    spec = importlib.util.spec_from_file_location("esp_image_to_elf", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def app_image(chip_id, segments, entry=0x40080000, digest=True):
    """A minimal ESP-IDF app image: the 24-byte header naming `chip_id`, each (load address, bytes), and the checksum at
    the end of a block of 16 bytes. With `digest` its SHA-256 follows, and the header says so."""
    header = bytearray(24)
    struct.pack_into("<BBBBI", header, 0, 0xE9, len(segments), 2, 0x20, entry)
    struct.pack_into("<H", header, 12, chip_id)
    header[23] = digest
    body = b"".join(struct.pack("<II", load, len(data)) + data for load, data in segments)
    checksum = functools.reduce(operator.xor, b"".join(data for _, data in segments), 0xEF)
    image = bytes(header) + body
    image += bytes(15 - len(image) % 16) + bytes([checksum])
    return image + hashlib.sha256(image).digest() if digest else image


def converted(image):
    """(ELF bytes, parsed record) for `image`, through the converter's own two steps."""
    tool = converter()
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "app.elf"
        info = tool.parse(image)
        tool.write_elf(image, info, str(out))
        return out.read_bytes(), info


def program_headers(elf):
    offset, = struct.unpack_from("<I", elf, 28)
    size, count = struct.unpack_from("<HH", elf, 42)
    return [struct.unpack_from("<IIIIIIII", elf, offset + index * size) for index in range(count)]


class ConvertTests(unittest.TestCase):
    def test_01_E1_an_esp32_c3_image_becomes_a_riscv_elf(self):
        elf, info = converted(app_image(5, [(0x42000020, b"\x13" * 16)], entry=0x42000020))
        self.assertEqual(struct.unpack_from("<H", elf, 18)[0], EM_RISCV)
        self.assertEqual((info["chip_id"], info["arch"]), (5, "riscv"))

    def test_01_E2_an_esp32_image_is_the_same_xtensa_elf_as_before(self):
        image = app_image(0, [(0x3F400020, b"\x01" * 12), (0x400D0018, b"\x02" * 20)])
        elf, info = converted(image)
        self.assertEqual(struct.unpack_from("<H", elf, 18)[0], EM_XTENSA)
        self.assertEqual(info["arch"], "xtensa")
        # Built here from the layout alone: ELF header, two program headers, the data, names, section headers.
        names = b"\0.drom\0.irom\0.shstrtab\0"
        data_off = 52 + 2 * 32
        shoff = (data_off + 32 + len(names) + 3) & ~3
        expected = (b"\x7fELF\x01\x01\x01\x00" + bytes(8)
                    + struct.pack("<HHIIIIIHHHHHH", 2, 94, 1, 0x40080000, 52, shoff, 0, 52, 32, 2, 40, 4, 3)
                    + struct.pack("<IIIIIIII", 1, data_off, 0x3F400020, 0x3F400020, 12, 12, 4, 4)
                    + struct.pack("<IIIIIIII", 1, data_off + 12, 0x400D0018, 0x400D0018, 20, 20, 5, 4)
                    + b"\x01" * 12 + b"\x02" * 20 + names + bytes(shoff - (data_off + 32 + len(names)))
                    + bytes(40)
                    + struct.pack("<IIIIIIIIII", 1, 1, 2, 0x3F400020, data_off, 12, 0, 0, 4, 0)
                    + struct.pack("<IIIIIIIIII", 7, 1, 6, 0x400D0018, data_off + 12, 20, 0, 0, 4, 0)
                    + struct.pack("<IIIIIIIIII", 13, 3, 0, 0, data_off + 32, len(names), 0, 0, 1, 0))
        self.assertEqual(elf, expected)

    def test_01_E3_an_unknown_chip_id_is_refused_by_name(self):
        tool = converter()
        with self.assertRaises(SystemExit) as refused:
            tool.parse(app_image(0x7E57, [(0x3F400020, b"\x00" * 8)]))
        self.assertIn("0x7e57", str(refused.exception).lower())

    def test_01_E4_an_esp32_s2_drom_segment_is_read_only(self):
        elf, info = converted(app_image(2, [(0x3F000020, b"\x05" * 8)]))
        segment, = info["segments"]
        self.assertEqual((segment["region"], segment["perm"]), ("drom", "r--"))
        self.assertEqual(program_headers(elf)[0][6], 4)  # p_flags: PF_R only
        self.assertEqual(info["arch"], "xtensa")

    def test_01_every_accepted_chip_has_an_architecture_and_a_map(self):
        # esp_chip_id_t in ESP-IDF v6.1.1 (051e4c4e), architectures from that revision's Kconfig.
        expected = {0: "xtensa", 2: "xtensa", 9: "xtensa", 5: "riscv", 12: "riscv", 13: "riscv", 16: "riscv",
                    18: "riscv", 20: "riscv", 23: "riscv", 25: "riscv", 28: "riscv", 32: "riscv"}
        tool = converter()
        for chip_id, arch in expected.items():
            with self.subTest(chip_id=chip_id):
                self.assertEqual(tool.parse(app_image(chip_id, []))["arch"], arch)
                self.assertTrue(tool.MAPS[chip_id])

    def test_01_a_unified_flash_window_is_never_writable(self):
        # ESP32-C6 maps code and data through one window, so a segment there is readable and executable.
        _, info = converted(app_image(13, [(0x42000020, b"\x00" * 8), (0x40800000, b"\x00" * 8)]))
        self.assertEqual([s["perm"] for s in info["segments"]], ["r-x", "rwx"])


class AcquireTests(unittest.TestCase):
    def test_01_E5_acquire_flash_reports_the_chip_id_and_architecture(self):
        from generative_driver._toolchain import core
        from generative_driver.toolkit import call_tool
        real_sh = core.sh
        for chip_id, arch in ((5, "riscv"), (9, "xtensa")):
            app = app_image(chip_id, [(0x42000020, b"\x13" * 16)], entry=0x42000020)
            flash = bytearray(b"\xff" * 0x30000)
            flash[0x8000:0x8020] = (b"\xaa\x50" + struct.pack("<BBII", 0, 0x00, 0x10000, len(app))
                                    + b"factory".ljust(16, b"\0") + bytes(4))
            flash[0x10000:0x10000 + len(app)] = app

            def stand_in(cmd, cwd=None, env=None, timeout=900):
                if "chip-id" in cmd:
                    return 0, "Chip is ESP32-C3 (QFN32)\nMAC: 80:45:6b:2d:2f:6c\n", ""
                if "summary" in cmd:
                    return 0, "SPI_BOOT_CRYPT_CNT = Disable\nSECURE_BOOT_EN = False\n", ""
                if "read-flash" in cmd:
                    Path(cmd[-1]).write_bytes(bytes(flash))
                    return 0, "", ""
                return real_sh(cmd, cwd=cwd, env=env, timeout=timeout)  # the converter itself

            with self.subTest(chip_id=chip_id), tempfile.TemporaryDirectory() as temp, \
                    patch.object(core, "sh", stand_in):
                result = call_tool("acquire_flash", {"run_dir": temp, "port": "/dev/cu.fake", "backend": "esp32"})
                self.assertTrue(result["available"], result)
                self.assertEqual((result["chip_id"], result["arch"]), (chip_id, arch))
                self.assertTrue(result["interpret_input"].endswith(".elf"))

    def test_01_E3_acquire_flash_says_why_an_image_was_not_converted(self):
        from generative_driver._toolchain import core
        from generative_driver.toolkit import call_tool
        real_sh = core.sh
        app = app_image(0x7E57, [(0x42000020, b"\x13" * 16)])
        flash = bytearray(b"\xff" * 0x30000)
        flash[0x8000:0x8020] = (b"\xaa\x50" + struct.pack("<BBII", 0, 0x00, 0x10000, len(app))
                                + b"factory".ljust(16, b"\0") + bytes(4))
        flash[0x10000:0x10000 + len(app)] = app

        def stand_in(cmd, cwd=None, env=None, timeout=900):
            if "chip-id" in cmd:
                return 0, "Chip is ESP32-C3 (QFN32)\nMAC: 80:45:6b:2d:2f:6c\n", ""
            if "summary" in cmd:
                return 0, "SPI_BOOT_CRYPT_CNT = Disable\nSECURE_BOOT_EN = False\n", ""
            if "read-flash" in cmd:
                Path(cmd[-1]).write_bytes(bytes(flash))
                return 0, "", ""
            return real_sh(cmd, cwd=cwd, env=env, timeout=timeout)

        with tempfile.TemporaryDirectory() as temp, patch.object(core, "sh", stand_in):
            result = call_tool("acquire_flash", {"run_dir": temp, "port": "/dev/cu.fake", "backend": "esp32"})
        self.assertTrue(result["interpret_input"].endswith(".bin"), result)
        self.assertIn("0x7e57", result["not_converted"].lower())
        self.assertEqual((result["chip_id"], result["arch"]), (0x7E57, None))


if __name__ == "__main__":
    unittest.main()
