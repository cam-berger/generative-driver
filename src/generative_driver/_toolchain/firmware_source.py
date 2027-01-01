"""One firmware source of a run: its flash read in blocks that are kept, and the programs found in it.

The configurator reads the sources that an operator lists before the acquire worker starts (ADR 0020, decision 3), each
with one call of the tool `read_firmware_source` in a process of its own. A chip is read through its reader in
`firmware_readers`, and a file is read as it is. What either gives is unpacked in one way, so that a flash read from the
chip and the same flash in a file give the same programs (`firmware-acquisition` ticket 02)."""
import hashlib
import json
import math
import os
import shutil
import time
from itertools import starmap, zip_longest
from operator import ne
from pathlib import Path

from .. import firmware_readout
from ..service_log import caught
from . import core, esp32_flash, firmware_formats
from .firmware_readers import (BLANK, CHIPS, COMPLETE, FAILED, REFUSED, UNSETTLED, Ended, Stm32, esp_image_identity)

# The size of the blocks that a flash is read in. One that is confirmed is kept, so a restart loses at most this much.
BLOCK = 1 << 20
# The readings after which a block counts as unsettled: two, and three more.
READINGS = 5
# No byte of an ESP32's flash has this address in a file, since it has 128 MB at most. An STM32's flash begins here.
_ESP32_END = 0x08000000


def confirmed(read, path, *, size=None, start=0, seconds=math.inf, failures=1):
    """The bytes that readings into the file `path` agree on, and what confirmed them: `device_checksum` or
    `second_reading`.

    `read(number, seconds)` makes one reading into `path`, in `seconds` at most, and returns whether the device
    computed a checksum that the reading was compared with; it raises `Ended` when the reading failed. Without that
    checksum the bytes are read until two readings in a row agree, READINGS at most. All readings share `seconds`,
    and none is begun for which less is left than the last one took. `size` is how many bytes a reading has, when it is
    known, and `start` the address of the first one. A reading that failed between two others does not part them. Raises
    `Ended` when `failures` readings in a row failed, and when no two in a row agree."""
    ends, took, failed, before, last = time.monotonic() + seconds, 0.0, 0, None, None
    for number in range(1, READINGS + 1):
        if os.path.lexists(path):
            os.remove(path)  # What an earlier call or the last reading left behind is not this reading.
        began = time.monotonic()
        if ends - began < took:
            raise Ended(FAILED, 'dump failed', 'no time is left for reading %d, and no two in a row agree yet' % number)
        try:
            checked = read(number, ends - began)
            if not os.path.isfile(path):
                raise Ended(FAILED, 'dump failed', 'the read launch left no file')
            with open(path, 'rb') as stream:
                data = stream.read()
            if size is not None and len(data) != size:
                raise Ended(FAILED, 'dump failed', 'the file is not the size asked for')
        except Ended:
            took, failed = time.monotonic() - began, failed + 1
            if failed == failures:
                raise
            continue
        took, failed = time.monotonic() - began, 0
        if checked or last == data:
            return data, 'device_checksum' if checked else 'second_reading'
        before, last = last, data
    # A 1 for each byte that the last two readings differ in, also where one of them is shorter.
    differ = bytes(starmap(ne, zip_longest(before or b'', last or b'')))
    raise Ended(UNSETTLED, 'no two readings in a row agree', readings=READINGS,
                differing_bytes=differ.count(1), first_difference='0x%08x' % (start + differ.index(1)),
                last_difference='0x%08x' % (start + differ.rindex(1)))


@core.tool('read_firmware_source')
def read_firmware_source(run_dir, source, allow_reset=False, **_):
    """Read `source`, one of a run's firmware sources as its record holds it, into the folder `run_dir`, and say how
    that ended: `state` with its `reason`, `cause` and `details`, `files` to hand on by their SHA-256 when it is
    complete, and `returned_to_application`, which says whether a chip that a launch stopped runs its application
    again. Without `allow_reset` no launch stops one. Blocks that an earlier reading of the same chip kept in the
    folder are not read again."""
    folder = Path(core.resolve_run(run_dir))
    folder.mkdir(parents=True, exist_ok=True)
    reader = CHIPS[source['reader']](source, folder, allow_reset) if source['reader'] in CHIPS else None
    ended, returned, files = None, None, {}
    try:
        try:
            found = _chip(reader, folder) if reader else _file(source)
        finally:
            returned = reader.leave() if reader else None
            if reader and returned is False and not reader.answered:
                returned = None  # No chip answered, so none was stopped.
        files = _handed_on(folder, returned_to_application=returned, **found)
    except Ended as error:
        ended = error
    except Exception as error:  # Whatever ends a reading, it ends as a failed one does.
        caught(error, tool='read_firmware_source')
        ended = Ended(FAILED, 'The reading could not be finished', type(error).__name__ + ': ' + str(error))
    details = reader.details if reader else {}
    if ended:
        return {'state': ended.state, 'reason': ended.reason, 'cause': ended.cause,
                'details': {**details, **ended.details}, 'returned_to_application': returned}
    return {'state': COMPLETE, 'reason': 'Every block of the flash was confirmed' if reader else 'The file was read',
            'cause': None, 'details': details, 'returned_to_application': returned, 'files': files, '_files': files}


def _chip(reader, folder):
    """What a chip's flash holds, read whole, with what its record says of where it is from."""
    device = reader.identify()
    flash, confirmed_by = _blocks(reader, device, folder)
    if flash.count(flash[:1]) == len(flash):
        raise Ended(BLANK, 'Every byte of the flash has the same value')
    esp32 = not isinstance(reader, Stm32)
    source = {'reader': reader.source['reader'], 'origin': 'device_dump', 'reset_granted': reader.allow_reset}
    if esp32:
        source.update(origin_basis='serial_loader_read', mac=device['id'])
    else:
        source.update(origin_basis='debug_probe_read', program=os.path.basename(reader.source['program'][0]),
                      probe='stlink', probe_serial_number=reader.source.get('probe'),
                      connection=reader.connection)
    return {'contents': unpacked(flash, start=device['start'], esp32=esp32), 'source': source,
            'confirmed_by': confirmed_by, 'device': {'name': device['name'], 'protection': device['protection']}}


def _file(source):
    """What a file holds, with what its record says of where it is from."""
    path = Path(source['path'])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != source['sha256']:
        raise Ended(FAILED, 'The file changed after the run was started')
    if data.count(data[:1]) == len(data):
        raise Ended(BLANK, 'Every byte of the file has the same value')
    contents = unpacked(data, path.suffix)
    header = contents.pop('header', None)
    return {'contents': contents, 'confirmed_by': source['confirmed_by'],
            'source': {'reader': source['reader'], 'origin': source['origin'], 'origin_basis': 'operator_declaration',
                       'path': source['path'], 'sha256': source['sha256'], 'size': len(data), 'header': header},
            'device': contents.pop('device')}


def unpacked(data, suffix='', *, start=None, esp32=False):
    """What `data` holds, a chip's flash from the address `start` on or the bytes of a firmware file named with
    `suffix`: {image, regions, programs, load_address, entry, evidence, converted_from, processor, device, header}.

    A file in Intel HEX, S-record or UF2 becomes the bytes it places. Where they are an ESP32's `flash`, `programs` are
    its applications, and `image` is None: each application becomes an image of its own (`_handed_on`). Raises `Ended`
    for a flash of an ESP32 that shows no application the bootloader starts, or whose starting application lies beyond
    its end, and `firmware_formats.Refused` for a damaged file. `esp32` says that the data is such a flash."""
    made = None if start is not None else firmware_formats.convert(data, suffix)
    contents = {'image': data, 'regions': [] if start is None else [(start, data)], 'programs': [],
                'load_address': start, 'entry': None, 'evidence': None, 'converted_from': None, 'processor': None,
                'device': None}
    if made:
        contents.update({key: made[key] for key in ('image', 'regions', 'load_address', 'entry', 'evidence')},
                        converted_from=made['format'], header=made['record'].get('header'),
                        device={'uf2_family_ids': made['record'].get('family_ids')})
    elif start is not None and not esp32:
        contents['processor'] = 'cortex-m'
    regions = contents['regions'] or [(0, data)]  # A file of bare bytes names no address.
    flash = _flash(regions)
    programs = _applications(flash, esp32)
    if programs:
        contents.update(image=None, flash=flash, programs=programs, regions=regions, load_address=None, entry=None,
                        evidence=None, processor=None)
    return contents


def _flash(regions):
    """The ESP32's flash that `regions` are parts of, from its first byte on, with 0xff for what a file leaves out. It
    is empty when they are no such parts: none holds the place of the partition table, or one lies behind the end of
    the largest flash."""
    table = any(start <= esp32_flash.TABLE < start + len(part) for start, part in regions)
    if not table or regions[-1][0] >= _ESP32_END:
        return b''
    flash = bytearray()
    for start, part in regions:
        flash += bytes([firmware_formats.FILL]) * (start - len(flash)) + part
    return bytes(flash)


def _applications(flash, esp32):
    """The applications of an ESP32's flash, as `esp32_flash.applications` gives them, or [] when `flash` shows none
    that its bootloader starts and is not said to be one's. Raises `Ended` where the one that starts was not read."""
    applications = esp32_flash.applications(flash)
    started = next((found for found in applications if found['starts']), None)
    if started is None:
        if esp32:
            raise Ended(REFUSED, 'The flash shows no application that the bootloader starts')
        return []
    if started['sha256'] is None:
        raise Ended(REFUSED, '%s, the application that starts, lies beyond the end of the flash' % started['name'])
    return applications


def _blocks(reader, device, folder):
    """The flash of `device`, and what confirmed all of it. Each block is read until it is confirmed, and is kept in
    `folder` at once. A block that an earlier reading of the same chip kept is used when its file is unchanged."""
    kept, whole, by = _Kept(folder / 'blocks', device), [], set()
    for start in range(device['start'], device['start'] + device['size'], BLOCK):
        size = min(BLOCK, device['start'] + device['size'] - start)
        data, confirmed_by = kept.block(start, size)
        if data is None:
            part = folder / 'block.part'
            try:
                # One failed launch is tried again, a slower one for an ESP32, since a cable or an adapter can fail.
                data, confirmed_by = confirmed(
                    lambda _, seconds, at=start, count=size: reader.read(at, count, part, seconds), part, size=size,
                    start=start, failures=2)
            finally:
                part.unlink(missing_ok=True)
            kept.keep(start, data, confirmed_by)
        whole.append(data)
        by.add(confirmed_by)
    return b''.join(whole), 'device_checksum' if by == {'device_checksum'} else 'second_reading'


class _Kept:
    """The confirmed blocks of one chip's flash, kept in `folder` beside an index that names the chip and the hash of
    each block. What another chip left there, or a chip that no id names, is removed."""

    def __init__(self, folder, device):
        self.folder, self.index = folder, folder / 'blocks.json'
        self.chip = {key: device[key] for key in ('id', 'start', 'size')}
        try:
            index = json.loads(self.index.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            index = {}
        self.blocks = index['blocks'] if device['id'] and index.get('chip') == self.chip else {}
        if not self.blocks and folder.is_dir():
            shutil.rmtree(folder)
        folder.mkdir(parents=True, exist_ok=True)

    def _path(self, start):
        return self.folder / ('0x%08x.bin' % start)

    def block(self, start, size):
        """The block that begins at `start`, and what confirmed it, or (None, None) when it has to be read."""
        kept = self.blocks.get('0x%08x' % start)
        try:
            data = self._path(start).read_bytes()
        except OSError:
            return None, None
        if kept is None or len(data) != size or hashlib.sha256(data).hexdigest() != kept['sha256']:
            return None, None
        return data, kept['confirmed_by']

    def keep(self, start, data, confirmed_by):
        """Keep a confirmed block. Each file is written beside its place and moved there, so a stop leaves no half of
        one."""
        _write(self._path(start), data)
        self.blocks['0x%08x' % start] = {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                                         'confirmed_by': confirmed_by}
        _write(self.index, json.dumps({'chip': self.chip, 'blocks': self.blocks}, indent=1).encode('utf-8'))


def _write(path, data):
    beside = path.with_name(path.name + '.new')
    beside.write_bytes(data)
    os.replace(beside, path)


def _handed_on(folder, contents, source, confirmed_by, device, returned_to_application):
    """Write what a reading gives the interpretation into `folder`, and return its files by their SHA-256: the image,
    each other application of an ESP32 or each other region of a file, and the record of the reading. Every application
    that is whole becomes an ELF, when the converter can make one, and the record says what each is."""
    programs, image = contents['programs'], contents['image']
    handed = {}
    facts = {key: contents[key] for key in ('processor', 'converted_from', 'evidence') if contents[key]}
    if image is None:
        for row in programs:
            application = contents['flash'][row['offset']:row['offset'] + row['size']]
            if row['sha256'] is None or not esp32_flash.intact(application):
                continue
            path, row['image'] = _converted(folder, 'program-0x%08x' % row['offset'], application)
            if not row['starts']:
                handed[path] = row['image']['sha256']
                continue
            image = path.read_bytes()
            main = folder / ('interpret-input' + path.suffix)
            shutil.copyfile(path, main)
            handed[main] = row['image']['sha256']
            facts = {key: value for key, value in row['image'].items() if key not in ('size', 'sha256')}
    else:
        for name, data in {'interpret-input.bin': image,
                           **firmware_readout.beside(image, contents['regions'])}.items():
            (folder / name).write_bytes(data)
            handed[folder / name] = hashlib.sha256(data).hexdigest()
    record = folder / 'provenance.json'
    written = firmware_readout.write(
        record, image, source=source, confirmed_by=confirmed_by, regions=contents['regions'], programs=programs,
        device=device, load_address=contents['load_address'], entry=contents['entry'],
        returned_to_application=returned_to_application, **facts)
    return {**{str(path): digest for path, digest in handed.items()}, str(record): written}


def _converted(folder, name, application):
    """The file that interpretation gets of an ESP32's `application`, an ELF when the converter makes one and its own
    bytes otherwise, and what the record says of it."""
    raw, elf = folder / (name + '.bin'), folder / (name + '.elf')
    raw.write_bytes(application)
    code, _, _ = core.sh([core.VENV_PY, os.path.join(core.BENCH, 'tools', 'esp_image_to_elf.py'), str(raw), str(elf)])
    made = elf if code == 0 and elf.is_file() else raw
    data = made.read_bytes()
    return made, {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                  'processor': esp_image_identity(str(raw), str(elf) if made is elf else None)['arch'],
                  **({'converted_from': 'esp32-application'} if made is elf else {})}
