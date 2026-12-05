"""Intel HEX, Motorola S-record and UF2 firmware files as one image and the address it loads at. Standard library only.

These formats place bytes at addresses and do not name a processor."""
import struct

SUFFIXES = {'.hex': 'intel-hex', '.srec': 's-record', '.s19': 's-record', '.mot': 's-record', '.uf2': 'uf2'}
MAX_GAP = 1 << 20
FILL = 0xFF
_UF2_MAGIC = (0x0A324655, 0x9E5D5157, 0x0AB16F30)
_UF2_NOT_MAIN_FLASH, _UF2_FAMILY = 0x00000001, 0x00002000


class Refused(ValueError):
    """The file is not a well-formed file of its format, or cannot be one image."""


def convert(data, suffix):
    """{format, load_address, image, record} for the bytes of a file named with `suffix`, or None when the suffix is
    not one of SUFFIXES. `load_address` is the lowest address any record names; gaps between records are filled
    with 0xFF. Raises Refused for a malformed record, overlapping records, a gap above MAX_GAP or a file with no
    data. `record` holds what the format says beside the bytes."""
    kind = SUFFIXES.get(suffix.lower())
    if kind is None:
        return None
    chunks, record = {'intel-hex': _intel_hex, 's-record': _s_record, 'uf2': _uf2}[kind](data)
    load, image = _assemble(chunks)
    return {'format': kind, 'load_address': load, 'image': image, 'record': record}


def _assemble(chunks):
    chunks = sorted((address, bytes(part)) for address, part in chunks if part)
    if not chunks:
        raise Refused('the file holds no data records')
    image = bytearray()
    load = end = chunks[0][0]
    for address, part in chunks:
        if address < end:
            raise Refused('records overlap at 0x%08x' % address)
        if address - end > MAX_GAP:
            raise Refused('the gap between 0x%08x and 0x%08x is larger than %d bytes'
                          % (end, address, MAX_GAP))
        image += bytes([FILL]) * (address - end) + part
        end = address + len(part)
    return load, bytes(image)


def _lines(data, what):
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise Refused('the file is not text, as %s is' % what) from None
    return [(number, line.strip()) for number, line in enumerate(text.splitlines(), 1) if line.strip()]


def _intel_hex(data):
    chunks, record, upper = [], {}, 0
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
            break
        elif kind == 2 and count == 2:
            upper = int.from_bytes(payload, 'big') << 4
        elif kind == 4 and count == 2:
            upper = int.from_bytes(payload, 'big') << 16
        elif kind in (3, 5) and count == 4:
            record['start_address'] = '0x%08x' % int.from_bytes(payload, 'big')
        else:
            raise Refused('line %d has record type %d, which Intel HEX does not define at that length'
                          % (number, kind))
    return chunks, record


def _s_record(data):
    chunks, record = [], {}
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
        elif kind in '789':
            record['start_address'] = '0x%08x' % int.from_bytes(body[1:1 + widths[kind]], 'big')
    return chunks, record


def _uf2(data):
    if not data or len(data) % 512:
        raise Refused('a UF2 file is a whole number of 512-byte blocks')
    chunks, families, skipped = [], [], 0
    for index in range(len(data) // 512):
        block = data[index * 512:(index + 1) * 512]
        first, second, flags, address, size, _, _, family = struct.unpack_from('<8I', block)
        if (first, second, struct.unpack_from('<I', block, 508)[0]) != _UF2_MAGIC or size > 476:
            raise Refused('block %d is not a UF2 block' % index)
        if flags & _UF2_NOT_MAIN_FLASH:
            skipped += 1
            continue
        if flags & _UF2_FAMILY and '0x%08x' % family not in families:
            families.append('0x%08x' % family)
        chunks.append((address, block[32:32 + size]))
    return chunks, {'family_ids': families, 'blocks_not_main_flash': skipped}
