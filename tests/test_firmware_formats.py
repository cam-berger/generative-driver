"""Intel HEX, Motorola S-record and UF2 files become an image and its load address; files built here by hand."""
import struct
import unittest

from generative_driver._toolchain import firmware_formats
from generative_driver._toolchain.firmware_formats import Refused, convert


def hex_line(address, kind, data):
    body = bytes([len(data), address >> 8 & 0xFF, address & 0xFF, kind]) + data
    return ':' + (body + bytes([-sum(body) & 0xFF])).hex().upper()


def srec_line(kind, address, data):
    width = {0: 2, 1: 2, 2: 3, 3: 4, 5: 2, 6: 3, 7: 4, 9: 2}[kind]
    body = bytes([width + len(data) + 1]) + address.to_bytes(width, 'big') + data
    return 'S%d' % kind + (body + bytes([~sum(body) & 0xFF])).hex().upper()


def uf2_block(address, data, number, total, family=None, flags=0):
    head = struct.pack('<8I', 0x0A324655, 0x9E5D5157, flags | (0x2000 if family is not None else 0), address, len(data),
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
        self.assertEqual((made['entry'], made['evidence']), (0x08001001, None))

    def test_01_A5_the_start_address_is_read_as_each_format_writes_it(self):
        # GNU objcopy writes an address below 1 MB as a segment and an offset: 0x12345 is 1000:2345.
        for label, ends in (('a segment and an offset', hex_line(0, 3, bytes.fromhex('10002345'))),
                            ('a linear address', hex_line(0, 5, bytes.fromhex('00012345')))):
            with self.subTest(label):
                made = convert('\n'.join([hex_line(0x10, 0, b'\x01'), ends, hex_line(0, 1, b'')]).encode(), '.hex')
                self.assertEqual(made['entry'], 0x12345)
        made = convert('\n'.join([srec_line(1, 0x8000, b'\x01'), srec_line(9, 0x8002, b'')]).encode(), '.srec')
        self.assertEqual(made['entry'], 0x8002)

    def test_01_A5_a_start_address_of_zero_counts_in_intel_hex_and_not_in_an_s_record(self):
        # GNU objcopy ends every S-record file with a start address, and writes zero where it knows none.
        program, pictures = b'\x01' * 64, b'\x02' * 200
        written = {'intel-hex': [hex_line(0, 0, program), hex_line(0, 4, b'\x90\x00'), hex_line(0, 0, pictures),
                                 hex_line(0, 5, bytes(4)), hex_line(0, 1, b'')],
                   's-record': [srec_line(3, 0, program), srec_line(3, 0x90000000, pictures), srec_line(7, 0, b'')]}
        for kind, entry, load, image in (('intel-hex', 0, 0, program), ('s-record', None, 0x90000000, pictures)):
            with self.subTest(kind):
                made = convert('\n'.join(written[kind]).encode(), '')
                self.assertEqual((made['format'], made['entry'], made['load_address'], made['image']),
                                 (kind, entry, load, image))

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

    def test_03_F5_a_gap_larger_than_one_mebibyte_separates_two_regions(self):
        text = '\n'.join([srec_line(3, 0x1000, b'\x01'), srec_line(3, 0x1000 + (1 << 20) + 2, b'\x02\x03')])
        made = convert(text.encode(), '.srec')
        self.assertEqual(made['regions'], [(0x1000, b'\x01'), (0x101002, b'\x02\x03')])
        near = '\n'.join([srec_line(3, 0x1000, b'\x01'), srec_line(3, 0x1001 + (1 << 20), b'\x02')])
        [(address, filled)] = convert(near.encode(), '.srec')['regions']
        self.assertEqual((address, filled), (0x1000, b'\x01' + b'\xff' * (1 << 20) + b'\x02'))

    def test_01_A5_the_image_is_the_region_with_the_start_address_or_else_the_largest(self):
        program, pictures, settings = b'\x01' * 64, b'\x02' * 200, b'\x03' * 4
        holds = 'It holds the start address that the file names'
        largest = 'It is the largest of 2 regions, and the file names no start address in one'
        # The program is at 0x08000000. The second region is at `upper` times 65,536.
        for label, upper, second, entry, load, image, evidence in (
                ('the program is smaller than its pictures', 0x9000, pictures, 0x08000011, 0x08000000, program, holds),
                ('the start address is in neither', 0x9000, pictures, 0x20000011, 0x90000000, pictures, largest),
                ('no start address, pictures', 0x9000, pictures, None, 0x90000000, pictures, largest),
                ('no start address, chip settings', 0x1FFF, settings, None, 0x08000000, program, largest)):
            with self.subTest(label):
                lines = [hex_line(0, 4, b'\x08\x00'), hex_line(0, 0, program),
                         hex_line(0, 4, upper.to_bytes(2, 'big')), hex_line(0, 0, second),
                         *([hex_line(0, 5, entry.to_bytes(4, 'big'))] if entry else []), hex_line(0, 1, b'')]
                made = convert('\n'.join(lines).encode(), '.hex')
                self.assertEqual((made['load_address'], made['image'], made['evidence']), (load, image, evidence))
                self.assertEqual(made['regions'], [(0x08000000, program), (upper << 16, second)])

    def test_01_A5_a_block_of_a_file_container_is_no_flash(self):
        # Its address is an offset in the file it belongs to. Comments are no flash either.
        blocks = (uf2_block(0x10000000, b'\x11' * 256, 0, 3) + uf2_block(0, b'name', 1, 3, flags=0x1000)
                  + uf2_block(0x10000100, b'note', 2, 3, flags=0x1))
        made = convert(blocks, '.uf2')
        self.assertEqual((made['regions'], made['record']['blocks_not_main_flash']),
                         ([(0x10000000, b'\x11' * 256)], 2))

    def test_01_A5_the_first_line_or_block_shows_the_format_whatever_the_file_is_named(self):
        files = {'intel-hex': hex_line(0, 0, b'\x01\x02') + '\r\n' + hex_line(0, 1, b''),
                 's-record': '\n' + srec_line(0, 0, b'demo') + '\n' + srec_line(1, 0, b'\x01\x02')}
        files = {kind: text.encode() for kind, text in files.items()}
        files['uf2'] = uf2_block(0, b'\x01\x02', 0, 1)
        for kind, data in files.items():
            for suffix in ('.bin', '.txt', '', '.hex', '.uf2'):
                with self.subTest(kind=kind, suffix=suffix):
                    made = convert(data, suffix)
                    self.assertEqual((made['format'], made['image']), (kind, b'\x01\x02'))
        # A first line that is no record shows nothing, and then the suffix counts.
        for data in (b':0102', b'S1', b'\n \n', b'\x00' * 600, b':10 is the port\n', files['uf2'][:400]):
            with self.subTest(data=data[:12]):
                self.assertIsNone(convert(data, '.bin'))
                with self.assertRaises(Refused):
                    convert(data, '.hex')

    def test_01_A6_a_file_that_was_cut_short_is_refused(self):
        # A copy that broke off between two lines or two blocks holds only whole ones.
        program = hex_line(0, 0, b'\x01\x02')
        with self.assertRaisesRegex(Refused, 'no end record'):
            convert(program.encode(), '.hex')
        blocks = [uf2_block(0x10000000 + 256 * number, b'\x11' * 256, number, 3) for number in range(3)]
        for kept in ((0,), (0, 1), (1, 2)):
            with self.subTest(blocks=kept), self.assertRaisesRegex(Refused, '%d of 3 blocks' % len(kept)):
                convert(b''.join(blocks[number] for number in kept), '.uf2')
        self.assertEqual(len(convert(b''.join(blocks), '.uf2')['image']), 768)
        # An S-record file may come without a termination record.
        self.assertEqual(convert(srec_line(1, 0, b'\x01\x02').encode(), '.srec')['image'], b'\x01\x02')

    def test_01_A6_an_s_record_file_that_counts_more_data_records_than_it_holds_is_refused(self):
        # `srec_cat` and bincopy put the count behind the data of every file they write.
        def part(held, counted, kind=5, at=0x100):
            return [srec_line(1, at + number, b'\x11') for number in range(held)] + [srec_line(kind, counted, b'')]

        for label, lines, missing in (
                ('all are there', part(3, 3), None),
                ('one was lost', part(2, 3), '2 of 3'),
                ('one was lost, and the count has three bytes', part(2, 3, kind=6), '2 of 3'),
                ('two files in one, each with its own count', part(3, 3) + part(2, 2, at=0x200), None),
                ('two files in one, and the first has lost one', part(2, 3) + part(2, 2, at=0x200), '2 of 3')):
            with self.subTest(label):
                text = '\n'.join(lines).encode()
                if missing:
                    with self.assertRaisesRegex(Refused, 'it holds %s data records, so it is cut short' % missing):
                        convert(text, '.srec')
                else:
                    self.assertEqual(convert(text, '.srec')['image'][:3], b'\x11' * 3)

    def test_01_A6_the_blocks_that_a_device_of_each_uf2_family_takes_have_to_be_whole(self):
        def program(kept, total, family=0xE48BFF59, at=0x10000000):
            return b''.join(uf2_block(at + 256 * number, b'\x11' * 256, number, total, family) for number in kept)

        # `picotool` puts this block before an RP2350's program. It is number 0 of 2, and there is no number 1.
        marker = uf2_block(0x10FFFF00, b'\xef' * 256, 0, 2, family=0xE48BFF57)
        # A comment that names no family is taken by every device.
        comment = uf2_block(0, b'note', 2, 3, flags=0x1)
        for label, data, missing in (
                ('a comment without a family', program([0, 1], 3) + comment, None),
                ('a comment twice, and a block of the program missing', program([0], 3) + comment * 2, '2 of 3'),
                ('from picotool', marker + program([0], 1), None),
                ('from picotool, the last block missing', marker + program([0, 1], 3), '2 of 3'),
                ('from picotool, only its own block', marker, '1 of 2'),
                ('a program of two blocks in the family of that block', program([0, 1], 2, 0xE48BFF57), None),
                ('a program in the family of that block, the last one missing', program([0], 2, 0xE48BFF57), '1 of 2'),
                ('two files in one', program([0, 1, 2], 3) + program([0], 1, 0xADA52840, 0x26000), None),
                ('two files in one, the second cut short',
                 program([0, 1, 2], 3) + program([0, 1], 4, 0xADA52840, 0x26000), '2 of 4')):
            with self.subTest(label):
                if missing:
                    with self.assertRaisesRegex(Refused, 'it holds %s blocks, so it is cut short' % missing):
                        convert(data, '.uf2')
                else:
                    self.assertIn(b'\x11' * 256, convert(data, '.uf2')['image'])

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
