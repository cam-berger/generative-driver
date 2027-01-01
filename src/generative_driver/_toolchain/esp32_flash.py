"""The applications in an ESP32's flash, and the one its bootloader starts.

The partition table names the applications, and the OTA data holds the number of the last update. The rule that picks
one is the bootloader's own, as ESP-IDF v5.5 has it in `bootloader_utility.c`
(`bootloader_utility_get_selected_boot_partition`, `bootloader_utility_load_boot_image`), except that an image counts
here by its first byte. The bootloader also tests the checksums of an image and passes over a damaged one. A byte that
was read wrong looks the same, so that test waits until every reading is confirmed (`firmware-acquisition`, ticket 03).

Two things can change the choice that the flash does not hold: a pin that selects the factory or the test application,
and the fuses that a bootloader with anti-rollback compares versions with."""
import hashlib
import struct
import zlib

_TABLE, _SECTOR = 0x8000, 0x1000
_PARTITION = struct.Struct('<2sBBII20x')
_OTA_ENTRY = struct.Struct('<I20xII')
_EMPTY = 0xFFFFFFFF
# The states of an entry that does not count: its application was started once and has not confirmed itself, reported
# itself unusable, or was given up. Only a bootloader with rollback writes the first, and at the next start it makes it
# the last. One without rollback would count such an entry.
_LEFT_OUT = (1, 3, 4)
_IMAGE = b'\xe9'  # an application image begins with this byte
# The places of applications in the bootloader's order; an update slot's is its number.
_FACTORY, _TEST = -1, -2


def applications(flash):
    """The applications that the partition table of `flash` names, in its order: each {name, offset, size, sha256,
    starts}. The one the bootloader starts also has `evidence`, which says why. `flash` can be the first part of a
    device's memory: one that goes on behind its end has `sha256` None and counts as an application that can start, and
    none starts when the OTA data does. The list is empty when there is no table, or when it names none."""
    found, slots, ota = {}, 0, None
    for at in range(_TABLE, len(flash) - _PARTITION.size + 1, _PARTITION.size):
        magic, kind, subtype, offset, size = _PARTITION.unpack_from(flash, at)
        if magic != b'\xaa\x50':
            break
        if (kind, subtype) == (1, 0):
            ota = flash[offset:offset + size]
        place = {0x00: _FACTORY, 0x20: _TEST}.get(subtype, subtype - 0x10 if 0x10 <= subtype < 0x20 else None)
        if kind != 0 or place is None:
            continue
        slots += place >= 0  # The bootloader counts a slot also where there is nothing to load.
        if size:
            data = flash[offset:offset + size]
            found[place] = {'name': _name(place), 'offset': offset, 'size': size, 'starts': False,
                            'sha256': hashlib.sha256(data).hexdigest() if len(data) == size else None}
    if ota is not None and len(ota) < 2 * _SECTOR:
        return list(found.values())  # The bootloader stops too where there is no room for both entries.
    first, evidence = _selected(ota, slots)
    # Without an image in the first it goes down to the factory application, then up, and tries the test one last.
    order = [place for place in (*range(first, _FACTORY - 1, -1), *range(first + 1, slots), _TEST) if place in found]
    if order:
        started = next((place for place in order if found[place]['sha256'] is None
                        or flash.startswith(_IMAGE, found[place]['offset'])), order[0])
        if started != first:
            evidence += ' There is no application image in %s, so it goes on to %s.' % (_name(first), _name(started))
        found[started].update(starts=True, evidence=evidence)
    return list(found.values())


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
