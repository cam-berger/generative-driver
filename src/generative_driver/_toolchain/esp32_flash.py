"""The applications in an ESP32's flash, and the one its bootloader starts.

The partition table names the applications, and the OTA data holds the number of the last update. The rule that picks
one is the bootloader's own, as ESP-IDF v5.5 has it in `bootloader_utility.c`
(`bootloader_utility_get_selected_boot_partition`, `bootloader_utility_load_boot_image`). It passes over an image whose
checksum or SHA-256 is wrong (`image_load` in `esp_image_format.c`).

Four things can change the choice that the flash does not show: a pin that selects the factory or the test
application, the fuses that a bootloader with anti-rollback compares versions with, the kind and the revision of the
chip, which the bootloader compares with the image, and a bootloader that was built to start images unchecked
(`CONFIG_BOOTLOADER_SKIP_VALIDATE_ALWAYS`)."""
import functools
import hashlib
import operator
import struct
import zlib

TABLE, _SECTOR = 0x8000, 0x1000  # Where the partition table begins, and the size of a sector.
_PARTITION = struct.Struct('<2sBBII20x')
_OTA_ENTRY = struct.Struct('<I20xII')
_EMPTY = 0xFFFFFFFF
# The states of an entry that does not count: its application was started once and has not confirmed itself, reported
# itself unusable, or was given up. Only a bootloader with rollback writes the first, and at the next start it makes it
# the last. One without rollback would count such an entry.
_LEFT_OUT = (1, 3, 4)
_IMAGE = b'\xe9'  # an application image begins with this byte
_HEADER = 24  # the size of an image's header, whose last byte says whether a SHA-256 stands behind the checksum
# The places of applications in the bootloader's order; an update slot's is its number.
_FACTORY, _TEST = -1, -2


def applications(flash):
    """The applications that the partition table of `flash` names, in its order: each {name, offset, size, sha256,
    starts}. The one the bootloader starts also has `evidence`, which says why.

    `flash` can be the first part of a device's memory, or a file that ends with its last image. Where a partition goes
    on behind its end, the bytes that are there count when they hold an intact image, and `size` is then their number.
    Otherwise `sha256` is None, and it counts as an application that can start, unless its first byte shows that no
    image is there. None starts when no intact image is left, or when the OTA data was not read whole. The list is
    empty when there is no table, or when it names none."""
    found, slots, ota = {}, 0, None
    for at in range(TABLE, len(flash) - _PARTITION.size + 1, _PARTITION.size):
        magic, kind, subtype, offset, size = _PARTITION.unpack_from(flash, at)
        if magic != b'\xaa\x50':
            break
        if (kind, subtype) == (1, 0):
            ota = flash[offset:offset + size]
        place = {0x00: _FACTORY, 0x20: _TEST}.get(subtype, subtype - 0x10 if 0x10 <= subtype < 0x20 else None)
        if kind != 0 or place is None:
            continue
        slots += place >= 0
        data = flash[offset:offset + size]
        there = len(data) == size or intact(data)
        found[place] = {'name': _name(place), 'offset': offset, 'size': len(data) if there else size, 'starts': False,
                        'sha256': hashlib.sha256(data).hexdigest() if there else None}
    if ota is not None and len(ota) < 2 * _SECTOR:
        return list(found.values())  # The bootloader stops too where there is no room for both entries.
    first, evidence = _selected(ota, slots)
    # Without an intact image in the first it goes down to the factory application, then up. The test one comes last.
    order = [place for place in (*range(first, _FACTORY - 1, -1), *range(first + 1, slots), _TEST) if place in found]
    for place in order:
        row = found[place]
        image = flash[row['offset']:row['offset'] + row['size']]
        if image and not image.startswith(_IMAGE) or row['sha256'] and not intact(image):
            continue
        if place != first:
            evidence += (' There is no intact image in %s, so a bootloader that checks images goes on to %s.'
                         % (_name(first), _name(place)))
        row.update(starts=True, evidence=evidence)
        break
    return list(found.values())


def intact(image):
    """Whether the checksum of an application image is right, and so is the SHA-256 behind it where the header announces
    one."""
    if len(image) < _HEADER:
        return False
    at, checksum = _HEADER, 0xEF
    for _ in range(image[1]):  # the number of segments, each its load address, its length and its data
        length = int.from_bytes(image[at + 4:at + 8], 'little')
        checksum = functools.reduce(operator.xor, image[at + 8:at + 8 + length], checksum)
        at += 8 + length
    end = (at // 16 + 1) * 16  # The checksum is the last byte of a block of 16.
    return image[end - 1:end] == bytes([checksum]) and (
        not image[_HEADER - 1] or image[end:end + 32] == hashlib.sha256(image[:end]).digest())


def _name(place):
    return {_FACTORY: 'factory', _TEST: 'test'}.get(place, 'ota_%d' % place)


def _selected(ota, slots):
    """The place of the application that the bootloader tries first, and why: the slot that the newest valid entry of
    the OTA data selects, otherwise the factory application. `ota` is the OTA data or None, and `slots` the number of
    update slots."""
    entries = [_OTA_ENTRY.unpack((ota or b'')[at:at + _OTA_ENTRY.size].ljust(_OTA_ENTRY.size, b'\xff'))
               for at in (0, _SECTOR)]
    valid = [number for number, state, check in entries if number != _EMPTY and state not in _LEFT_OUT
             and check == zlib.crc32(struct.pack('<I', number), 0xFFFFFFFF)]
    newest = max(valid, default=0)
    if valid and slots:
        place = ((newest - 1) & _EMPTY) % slots
        evidence = ('The newest valid entry of the OTA data is number %d, which selects %s of %d update slots.'
                    % (newest, _name(place), slots))
    else:
        place = _FACTORY
        evidence = '%s, so the bootloader begins with %s.' % (
            'The partition table has no OTA data' if ota is None else 'The OTA data has no valid entry' if slots
            else 'The partition table has no update slots', _name(place))
    given_up = max((number for number, state, _ in entries if number != _EMPTY and state in _LEFT_OUT), default=0)
    if given_up > newest:
        evidence += ' Number %d does not count: its application failed or has not confirmed itself.' % given_up
    return place, evidence
