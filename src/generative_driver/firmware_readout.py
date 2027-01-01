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
                 'regions are the stretches of memory that were read. programs are the applications found in the first '
                 'region, by their offset in it, and image.bin is the one that starts. Where the code contradicts an '
                 'entry, go by the code and say so in NOTES.md.')


def write(path, image, *, source, confirmed_by, regions=(), programs=(), device=None, load_address=None, entry=None,
          **facts):
    """Write the record of a complete reading to `path` and return the record's SHA-256.

    `image` is the bytes handed on. `load_address` is where their first byte loads and `entry` where the program
    starts; `facts` are what else is known of the image, such as its `processor`. `regions` are the stretches of
    memory that were read, each as its address and its bytes, and `programs` the applications found in the first of
    them, with `offset` counted from its start. `confirmed_by` is the one of `CONFIRMATIONS` that showed that the bytes
    are right. What is not known is left out."""
    if confirmed_by not in CONFIRMATIONS:
        raise ValueError('The record of a complete reading says what confirmed it: ' + ', '.join(CONFIRMATIONS))

    def described(data):
        return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

    def known(entries):
        return {key: value for key, value in entries.items() if value is not None}

    addresses = {key: _hex(value) for key, value in known({'load_address': load_address, 'entry': entry}).items()}
    record = {'schema': SCHEMA, 'state': 'complete', 'source': known(source), 'confirmed_by': confirmed_by,
              'device': known(device or {}),
              'regions': [{'start': _hex(start), **described(data)} for start, data in regions],
              'programs': [{**known(program), 'offset': _hex(program['offset'])} for program in programs],
              'image': {**described(image), **addresses, **known(facts)}}
    text = (json.dumps(record, indent=2) + '\n').encode('utf-8')
    Path(path).write_bytes(text)
    return hashlib.sha256(text).hexdigest()


def of(image, artifacts):
    """The record of the reading that gave the file `image`, from the files `artifacts` of its acquisition, or None.
    Of several records of the same bytes, one that names a load address comes first."""
    digest, found = hashlib.sha256(Path(image).read_bytes()).hexdigest(), []
    for path in artifacts:
        if path.suffix.lower() == '.json':
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(record, dict) and record.get('schema') == SCHEMA and record['image']['sha256'] == digest:
                found.append(record)
    return next((record for record in found if 'load_address' in record['image']), found[0] if found else None)


def task_entry(record):
    """TASKS.json's `acquisition` entry, which tells an interpret worker what the reading knew of the device and of
    image.bin, or None when it knew nothing. Where the firmware is from, the record's `source`, stays out of it."""
    def told(facts, *hidden):
        return {key: value for key, value in facts.items() if key not in ('sha256', *hidden)}

    known = {'device': record['device'], 'image': told(record['image'], 'size'),
             'regions': [told(region) for region in record['regions']],
             'programs': [told(program) for program in record['programs']]}
    known = {key: value for key, value in known.items() if value}
    return {**known, 'instructions': _INSTRUCTIONS} if known else None


def _hex(address):
    return '0x%08x' % address
