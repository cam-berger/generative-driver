"""The record of one firmware reading, `firmware-readout/2`, and what interpretation learns from it.

Whatever gives the acquire stage its firmware, a chip or a file, one record stands beside the image it hands on
(`firmware-acquisition`, ADR 0020). `source` says where the bytes came from: the reader, the probe, a file's name and
address, a claimed version. Interpretation works blind and never gets that part. It gets what the reading knew of the
device and of the image, such as the address the image loads at, so that none of it is guessed again."""
import hashlib
import json
from pathlib import Path

SCHEMA = 'firmware-readout/2'
# What can show that the bytes of a reading are right. A reading without any of it is not complete.
CONFIRMATIONS = ('second_reading', 'device_checksum', 'expected_sha256')
_INSTRUCTIONS = ('What the acquisition recorded beside the bytes of image.bin. Where image names a load_address, the '
                 'first byte of image.bin stands at that address of the device: use it instead of searching for one. '
                 'regions are the stretches of memory that were read. programs are the applications found in them, by '
                 'their offset from address 0, and image.bin is the one that starts. The file that an entry names is a '
                 'sealed input that holds that region or application. Where the code contradicts an entry, go by the '
                 'code and say so in NOTES.md.')


def write(path, image, **facts):
    """Write the record of a complete reading of `image`, made as `described` makes it, to `path`, and return its
    SHA-256."""
    text = (json.dumps(described(image, **facts), indent=2) + '\n').encode('utf-8')
    Path(path).write_bytes(text)
    return hashlib.sha256(text).hexdigest()


def described(image, *, source, confirmed_by, regions=(), programs=(), device=None, load_address=None, entry=None,
              returned_to_application=None, **facts):
    """The record of a complete reading of `image`, the bytes handed on.

    `load_address` is where their first byte loads and `entry` where the program starts; `facts` are what else is known
    of the image, such as its `processor`. `regions` are the stretches of memory that were read, each as its address
    and its bytes, and `programs` the applications found in them, with `offset` counted from address 0. An application
    that is handed on too has an `image` of its own, whose SHA-256 names its file (`others`).
    `confirmed_by` is the one of `CONFIRMATIONS` that showed that the bytes are right, and `returned_to_application`
    says whether a device that the reading stopped runs its application again. What is not known is left out."""
    if confirmed_by not in CONFIRMATIONS:
        raise ValueError('The record of a complete reading says what confirmed it: ' + ', '.join(CONFIRMATIONS))

    def measured(data):
        return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

    def known(entries):
        return {key: value for key, value in entries.items() if value is not None}

    addresses = {key: _hex(value) for key, value in known({'load_address': load_address, 'entry': entry}).items()}
    return {'schema': SCHEMA, 'state': 'complete', 'source': known(source), 'confirmed_by': confirmed_by,
            **known({'returned_to_application': returned_to_application}), 'device': known(device or {}),
            'regions': [{'start': _hex(start), **measured(data)} for start, data in regions],
            'programs': [{**known(program), 'offset': _hex(program['offset'])} for program in programs],
            'image': {**measured(image), **addresses, **known(facts)}}


def of(image, artifacts):
    """The record of the reading that gave the file `image`, from the files `artifacts` of its acquisition, or None.
    There is one at most: a worker imports a single file, and none once the configurator has read the firmware."""
    digest = hashlib.sha256(Path(image).read_bytes()).hexdigest()
    for path in artifacts:
        if path.suffix.lower() == '.json':
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(record, dict) and record.get('schema') == SCHEMA and record['image']['sha256'] == digest:
                return record
    return None


def beside(image, regions):
    """The files for the `regions` that are not `image`, each by its name and with its bytes. A converted file that
    fills several stretches of memory has them, and one is its image."""
    return {'region-%s.bin' % _hex(start): data for start, data in regions if data != image}


def others(record, artifacts):
    """The files of `artifacts` that hold an application or a region of the record's device beside its image, each
    under the name that interpretation gets it: `program-0x00010000.bin` for the application at that offset, and
    `region-0x90000000.bin` for the region that begins there. A flash that holds applications is no such region."""
    found = {}
    for entry in record['programs'] or record['regions']:
        name, digest = _held(entry)
        if digest and digest != record['image']['sha256']:
            path = next((path for path in artifacts if path.suffix.lower() in ('.elf', '.bin') and path.is_file()
                         and hashlib.sha256(path.read_bytes()).hexdigest() == digest), None)
            if path:
                found[name] = str(path)
    return found


def task_entry(record, files=()):
    """TASKS.json's `acquisition` entry, which tells an interpret worker what the reading knew of the device and of
    image.bin, or None when it knew nothing. `files` are the names of the files that it gets beside it (`others`).
    Where the firmware is from, the record's `source`, stays out of it."""
    def told(facts, *hidden):
        return {key: value for key, value in facts.items() if key not in ('sha256', *hidden)}

    def named(entry):
        name, digest = _held(entry)
        file = 'image.bin' if digest == record['image']['sha256'] else name if name in files else None
        return {**told(entry, 'image'), **({'file': file} if file else {})}

    known = {'device': record['device'], 'image': told(record['image'], 'size'),
             **{key: [named(entry) for entry in record[key]] for key in ('regions', 'programs')}}
    known = {key: value for key, value in known.items() if value}
    return {**known, 'instructions': _INSTRUCTIONS} if known else None


def _held(entry):
    """The name under which interpretation gets the file of `entry`, a region or a program of a record, and the
    SHA-256 of that file, or None when it is not handed on."""
    if 'start' in entry:
        return 'region-%s.bin' % entry['start'], entry['sha256']
    return 'program-%s.bin' % entry['offset'], entry.get('image', {}).get('sha256')


def _hex(address):
    return '0x%08x' % address
