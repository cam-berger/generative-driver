"""Intel HEX, Motorola S-record and UF2 firmware files as the bytes they place and the addresses they load at.
Standard library only.

These formats place bytes at addresses and do not name a processor."""
import struct

SUFFIXES = {'.hex': 'intel-hex', '.srec': 's-record', '.s19': 's-record', '.mot': 's-record', '.uf2': 'uf2'}
MAX_GAP = 1 << 20
FILL = 0xFF
_UF2_MAGIC = (0x0A324655, 0x9E5D5157, 0x0AB16F30)
# Flags of a UF2 block: what it holds is no flash but a comment or a part of a file; and it names a family.
_UF2_NOT_MAIN_FLASH, _UF2_FILE_CONTAINER, _UF2_FAMILY = 0x00000001, 0x00001000, 0x00002000
# The family, number, total and bytes of a block that `picotool` puts before an RP2350's program. It has no number 1.
_UF2_MARKER = ('0xe48bff57', 0, 2, b'\xef' * 256)


class Refused(ValueError):
    """The file is not a well-formed file of its format, or places two bytes at one address."""


def convert(data, suffix):
    """{format, load_address, image, evidence, regions, entry, record} for the bytes of a firmware file, or None when
    they are in none of the formats.

    The first line or block shows the format, whatever the file is named; one that shows none is in the format that
    `suffix` stands for in SUFFIXES. `regions` are the stretches of memory that the file fills, in order, each as its
    address and its bytes: a gap is filled with 0xFF, and one above MAX_GAP separates two. Chip settings, or pictures
    in a second flash, are such a region of their own. `image` is the region that holds the start address the file
    names, otherwise the largest, `load_address` is where it begins, and `evidence` says which of the two it was, or is
    None for a single region. `entry` is that start address, or None. `record` holds what the format says beside the
    bytes. Raises Refused for a malformed record, for overlapping records, and for a file that is cut short or holds no
    data."""
    kind = _format(data, suffix)
    if kind is None:
        return None
    try:
        chunks, entry, record, cut_short = _PARSERS[kind](data)
        if cut_short:
            raise Refused(cut_short)
        regions = _regions(chunks)
    except Refused as refused:
        raise Refused('The %s file cannot be read: %s' % (kind, refused)) from None
    started = next((region for region in regions
                    if entry is not None and 0 <= entry - region[0] < len(region[1])), None)
    load, image = started or max(regions, key=lambda region: len(region[1]))
    evidence = (None if len(regions) == 1 else 'It holds the start address that the file names' if started else
                'It is the largest of %d regions, and the file names no start address in one' % len(regions))
    return {'format': kind, 'load_address': load, 'image': image, 'evidence': evidence, 'regions': regions,
            'entry': entry, 'record': record}


def _format(data, suffix):
    """The format that the first line or block of `data` is a record of, else the one `suffix` stands for, or None."""
    line = b''.join(data[:4096].lstrip().splitlines()[:1])
    for kind, first in (('intel-hex', line), ('s-record', line), ('uf2', data[:512])):
        try:
            if first and _PARSERS[kind](first):
                return kind
        except Refused:
            pass
    return SUFFIXES.get(suffix.lower())


def _regions(chunks):
    regions = []
    for address, part in sorted((address, bytes(part)) for address, part in chunks if part):
        gap = address - regions[-1][0] - len(regions[-1][1]) if regions else None
        if regions and gap < 0:
            raise Refused('records overlap at 0x%08x' % address)
        if regions and gap <= MAX_GAP:
            regions[-1][1].extend(bytes([FILL]) * gap + part)
        else:
            regions.append((address, bytearray(part)))
    if not regions:
        raise Refused('the file holds no data records')
    return [(address, bytes(part)) for address, part in regions]


def _lines(data, what):
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise Refused('the file is not text, as %s is' % what) from None
    return [(number, line.strip()) for number, line in enumerate(text.splitlines(), 1) if line.strip()]


def _intel_hex(data):
    chunks, entry, upper, cut_short = [], None, 0, 'it has no end record, so it is cut short'
    for number, line in _lines(data, 'Intel HEX'):
        try:
            if not line.startswith(':'):
                raise ValueError
            body = bytes.fromhex(line[1:])
            count, address, kind = body[0], int.from_bytes(body[1:3], 'big'), body[3]
            payload = body[4:-1]
            if len(payload) != count:
                raise ValueError
        except (ValueError, IndexError):
            raise Refused('line %d is not an Intel HEX record' % number) from None
        if sum(body) & 0xFF:
            raise Refused('line %d has a wrong checksum' % number)
        if kind == 0:
            chunks.append((upper + address, payload))
        elif kind == 1:
            cut_short = None
            break
        elif kind == 2 and count == 2:
            upper = int.from_bytes(payload, 'big') << 4
        elif kind == 4 and count == 2:
            upper = int.from_bytes(payload, 'big') << 16
        elif kind == 3 and count == 4:
            # A segment and an offset, as GNU objcopy writes every start address below 1 MB.
            entry = (int.from_bytes(payload[:2], 'big') << 4) + int.from_bytes(payload[2:], 'big')
        elif kind == 5 and count == 4:
            entry = int.from_bytes(payload, 'big')
        else:
            raise Refused('line %d has record type %d, which Intel HEX does not define at that length'
                          % (number, kind))
    return chunks, entry, {}, cut_short


def _s_record(data):
    chunks, entry, record, cut_short = [], None, {}, None
    widths = {'1': 2, '2': 3, '3': 4, '7': 4, '8': 3, '9': 2}
    for number, line in _lines(data, 'an S-record file'):
        try:
            if line[0] != 'S' or line[1] not in '0123456789':
                raise ValueError
            kind, body = line[1], bytes.fromhex(line[2:])
            if body[0] != len(body) - 1:
                raise ValueError
        except (ValueError, IndexError):
            raise Refused('line %d is not an S-record' % number) from None
        if (sum(body) & 0xFF) != 0xFF:
            raise Refused('line %d has a wrong checksum' % number)
        if kind == '0':
            record['header'] = body[3:-1].hex()
        elif kind in '123':
            width = widths[kind]
            chunks.append((int.from_bytes(body[1:1 + width], 'big'), body[1 + width:-1]))
        elif kind in '56':
            # How many data records stand before this one. A lower number shows nothing, since two files joined into
            # one each count their own.
            counted = int.from_bytes(body[1:-1], 'big')
            if counted > len(chunks):
                cut_short = 'it holds %d of %d data records, so it is cut short' % (len(chunks), counted)
        elif kind in '789':
            # A zero names none: GNU objcopy writes this record into every file, and zero where it knows no address.
            entry = int.from_bytes(body[1:1 + widths[kind]], 'big') or None
    return chunks, entry, record, cut_short  # The format demands no last record, so its absence shows nothing.


def _uf2(data):
    if not data or len(data) % 512:
        raise Refused('a UF2 file is a whole number of 512-byte blocks')
    chunks, families, skipped, counted = [], [], 0, []
    for index in range(len(data) // 512):
        block = data[index * 512:(index + 1) * 512]
        first, second, flags, address, size, number, total, family = struct.unpack_from('<8I', block)
        if (first, second, struct.unpack_from('<I', block, 508)[0]) != _UF2_MAGIC or size > 476:
            raise Refused('block %d is not a UF2 block' % index)
        family, payload = '0x%08x' % family if flags & _UF2_FAMILY else None, block[32:32 + size]
        counted.append((family, number, total, payload))
        if flags & (_UF2_NOT_MAIN_FLASH | _UF2_FILE_CONTAINER):
            skipped += 1
            continue
        if family and family not in families:
            families.append(family)
        chunks.append((address, payload))
    return chunks, None, {'family_ids': families, 'blocks_not_main_flash': skipped}, _missing_blocks(counted)


def _missing_blocks(counted):
    """What shows that a UF2 file is cut short, or None. `counted` is the family, or None, the number, the total and
    the bytes of each of its blocks. A device passes over the blocks of other families, their numbers and totals too,
    so those that it takes have to be whole for each family."""
    counted = [block for block in counted if block != _UF2_MARKER] or counted
    for family in dict.fromkeys(block[0] for block in counted if block[0]) or [None]:
        taken = [(number, total) for named, number, total, _ in counted if named in (family, None)]
        held, whole = len({number for number, _ in taken}), max(total for _, total in taken)
        if held < whole:
            return 'it holds %d of %d blocks, so it is cut short' % (held, whole)
    return None


# Each parser gives the bytes that are placed, as pairs of an address and bytes; the start address or None; what else
# the format says; and what shows that the file is cut short, or None.
_PARSERS = {'intel-hex': _intel_hex, 's-record': _s_record, 'uf2': _uf2}
