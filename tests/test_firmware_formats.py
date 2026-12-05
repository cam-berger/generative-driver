"""Intel HEX, Motorola S-record and UF2 files become one image and its load address; files built here by hand."""
import struct
import unittest

from generative_driver._toolchain import firmware_formats
from generative_driver._toolchain.firmware_formats import Refused, convert


def hex_line(address, kind, data):
    body = bytes([len(data), address >> 8 & 0xFF, address & 0xFF, kind]) + data
    return ':' + (body + bytes([-sum(body) & 0xFF])).hex().upper()


def srec_line(kind, address, data):
    width = {0: 2, 1: 2, 2: 3, 3: 4, 9: 2}[kind]
    body = bytes([width + len(data) + 1]) + address.to_bytes(width, 'big') + data
    return 'S%d' % kind + (body + bytes([~sum(body) & 0xFF])).hex().upper()


def uf2_block(address, data, number, total, family=None):
    head = struct.pack('<8I', 0x0A324655, 0x9E5D5157, 0x2000 if family is not None else 0, address, len(data),
                       number, total, family or 0)
    return head + data.ljust(476, b'\0') + struct.pack('<I', 0x0AB16F30)


class FormatTests(unittest.TestCase):
    def test_03_F1_intel_hex_with_extended_linear_addresses_becomes_bytes_at_the_lowest_address(self):
        text = '\n'.join([hex_line(0, 4, b'\x08\x00'), hex_line(0x1000, 0, b'\x01\x02\x03\x04'),
                          hex_line(0x1004, 0, b'\x05\x06'), hex_line(0, 4, b'\x08\x01'),
                          hex_line(0x0000, 0, b'\xAA'), hex_line(0, 5, b'\x08\x00\x10\x01'), hex_line(0, 1, b'')])
        made = convert(text.encode(), '.hex')
        self.assertEqual((made['format'], made['load_address']), ('intel-hex', 0x08001000))
        self.assertEqual(made['image'], bytes([1, 2, 3, 4, 5, 6]) + b'\xff' * (0xF000 - 6) + b'\xaa')
        self.assertEqual(made['record']['start_address'], '0x08001001')

    def test_03_F2_a_wrong_checksum_is_refused_naming_the_line(self):
        good = hex_line(0x10, 0, b'\x01\x02')
        text = '\n'.join([hex_line(0, 0, b'\x00'), good[:-2] + '00', hex_line(0, 1, b'')])
        with self.assertRaisesRegex(Refused, 'line 2'):
            convert(text.encode(), '.hex')
        with self.assertRaisesRegex(Refused, 'line 1'):
            convert((srec_line(1, 0, b'\x01')[:-2] + '00\n').encode(), '.srec')

    def test_03_F3_s_records_of_each_address_width_and_the_header_is_kept(self):
        text = '\r\n'.join([srec_line(0, 0, b'demo'), srec_line(1, 0x8000, b'\x11\x22'),
                            srec_line(2, 0x008002, b'\x33'), srec_line(3, 0x00008003, b'\x44\x55'),
                            srec_line(9, 0x8000, b'')])
        for suffix in ('.srec', '.s19', '.mot'):
            with self.subTest(suffix=suffix):
                made = convert(text.encode(), suffix)
                self.assertEqual((made['format'], made['load_address'], made['image']),
                                 ('s-record', 0x8000, b'\x11\x22\x33\x44\x55'))
                self.assertEqual(made['record']['header'], b'demo'.hex())

    def test_03_F4_uf2_blocks_out_of_order_are_assembled_and_the_family_is_recorded(self):
        first, second = bytes(range(256)), bytes(range(255, -1, -1))
        blocks = uf2_block(0x10000100, second, 1, 2, family=0xE48BFF56) + uf2_block(0x10000000, first, 0, 2,
                                                                                  family=0xE48BFF56)
        made = convert(blocks, '.uf2')
        self.assertEqual((made['format'], made['load_address'], made['image']), ('uf2', 0x10000000, first + second))
        self.assertEqual(made['record']['family_ids'], ['0xe48bff56'])

    def test_03_F5_a_gap_larger_than_one_mebibyte_is_refused_naming_both_addresses(self):
        text = '\n'.join([srec_line(3, 0x1000, b'\x01'), srec_line(3, 0x1000 + (1 << 20) + 2, b'\x02')])
        with self.assertRaisesRegex(Refused, '0x00001001.*0x00101002'):
            convert(text.encode(), '.srec')
        near = '\n'.join([srec_line(3, 0x1000, b'\x01'), srec_line(3, 0x1001 + (1 << 20), b'\x02')])
        self.assertEqual(len(convert(near.encode(), '.srec')['image']), (1 << 20) + 2)

    def test_03_overlapping_records_are_refused(self):
        text = '\n'.join([srec_line(1, 0x100, b'\x01\x02'), srec_line(1, 0x101, b'\x03')])
        with self.assertRaisesRegex(Refused, 'overlap.*0x00000101'):
            convert(text.encode(), '.srec')

    def test_03_a_file_of_another_kind_is_not_converted(self):
        self.assertIsNone(convert(b'\x7fELF', '.elf'))
        self.assertEqual(firmware_formats.SUFFIXES, {'.hex': 'intel-hex', '.srec': 's-record', '.s19': 's-record',
                                                     '.mot': 's-record', '.uf2': 'uf2'})
        with self.assertRaisesRegex(Refused, 'no data'):
            convert(hex_line(0, 1, b'').encode(), '.hex')


if __name__ == '__main__':
    unittest.main()
