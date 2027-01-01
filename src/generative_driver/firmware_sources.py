"""The firmware sources that an operator lists with a run.

The operator knows where a device's firmware may be had: from a chip on a serial port, from one behind a debug probe, or
from a file. `firmware_sources` in the start request lists these places in the order in which they are tried, and no
port is tried that is not listed (ADR 0020, decision 1). The operator owns the connections: a worker learns how a source
ended and never what it was. `debug_probe` in a run's binding, an ST-LINK probe, is the last source
(`firmware-acquisition` ticket 02)."""
import hashlib
import re
from pathlib import Path

from ._toolchain.firmware_formats import Refused
from ._toolchain.firmware_readers import Ended
from ._toolchain.firmware_source import unpacked
from .device_access import binding_identity, lease_key
from .setup import STM32_PROGRAMMER, program_command

KEY = 'firmware_sources'
ESPTOOL, FILE = 'esptool', 'file'
_PROBE = 'debug_probe'
_PROBE_MALFORMED = 'binding.debug_probe must be an object with kind "stlink" and an optional serial_number'
_PROBE_SERIAL = 'binding.debug_probe.serial_number must be 1 to 64 letters and digits'
_PROBE_SUPPLIED = 'binding.debug_probe is for a run without a supplied device'
_NEEDS_PROGRAM = (' needs STM32CubeProgrammer: run generative-driver configure-program --program '
                  + STM32_PROGRAMMER + ' --command PATH')
_LARGEST = 0x10000000


def _matches(pattern):
    return lambda value: isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _file(value):
    return isinstance(value, str) and Path(value).is_absolute() and Path(value).is_file() \
        and Path(value).stat().st_size > 0


_SERIAL_NUMBER = _matches('[0-9A-Za-z]{1,64}')
_SIZE = (lambda value: _matches('0x[0-9a-fA-F]{1,8}')(value) and 0 < int(value, 16) <= _LARGEST,
         'hex text from 0x1 to 0x%x' % _LARGEST)
# What a source of each reader holds beside its reader: the test of each key, and what its value must be.
_READERS = {
    ESPTOOL: {'port': (_matches(r'.*\S.*'), 'a serial port'), 'size': _SIZE},
    FILE: {'path': (_file, 'the absolute path of a file that is there and not empty'),
           'origin': (lambda value: value in ('device_dump', 'provided_binary', 'public_release'),
                      'device_dump, provided_binary or public_release'),
           'sha256': (_matches('[0-9a-fA-F]{64}'), 'the SHA-256 of the file')},
    STM32_PROGRAMMER: {'probe': (_SERIAL_NUMBER, '1 to 64 letters and digits'), 'size': _SIZE}}
_NEEDED = ('port', 'path', 'origin')
# The runs that read through a debug probe share one lease, whichever probe they name. A lease of a port is a SHA-256 in
# hex, so this name is never one.
_PROBE_LEASE = 'debug-probe'


def settled(params, supplied, home):
    """What the record of a run holds of the firmware sources in `params`, its start request, or {} when it lists none:
    `firmware_sources`, each ready to be read, and a `binding` without the probe that it declares.

    A file has the hash that it has now, and an STM32 the command of the program that `home` has configured now: the run
    launches what it started with. Whatever is wrong is raised, with the number of the source and the key. `supplied`
    says whether the start names a supplied device, whose client gives the firmware."""
    listed, binding = params.get(KEY), params.get('binding')
    probe = isinstance(binding, dict) and _PROBE in binding
    if supplied and (probe or listed is not None):
        raise ValueError(_PROBE_SUPPLIED if probe else KEY + ' is for a run without a supplied device')
    if listed is not None and not isinstance(listed, list):
        raise ValueError('%s must be a list of sources: %s' % (KEY, repr(listed)[:60]))
    sources = []
    for number, source in enumerate(listed or (), 1):
        name = 'Firmware source %d' % number
        _check(name, source)
        sources.append(_ready(name, source, sources, name + ': ' + STM32_PROGRAMMER, home))
    if probe:
        source = {'reader': STM32_PROGRAMMER, **_declared(binding[_PROBE])}
        sources.append(_ready('binding.' + _PROBE, source, sources, 'binding.' + _PROBE, home))
        binding = {key: value for key, value in binding.items() if key != _PROBE}
    return {KEY: sources, **({'binding': binding} if probe else {})} if sources else {}


def carried_over(spec):
    """What the record `spec` of a run that an earlier version started with a debug probe has to hold beside it now, or
    {} for any other run: that version kept the probe and its program apart, and they are the run's source here."""
    program = spec.get('debug_probe_program')
    return {KEY: [{'reader': STM32_PROGRAMMER, **_declared(spec[_PROBE]), 'program': program}]} if program else {}


def leases(sources):
    """The lease of each of `sources` that has a connection: its key, and what a start is told while another run or
    session holds it."""
    for number, source in enumerate(sources, 1):
        if source['reader'] == ESPTOOL:
            yield (lease_key({'port': source['port']}),
                   'The connection of firmware source %d is already owned by another run or session' % number)
        elif source['reader'] == STM32_PROGRAMMER:
            yield _PROBE_LEASE, 'The debug probe is already owned by another run'


def _check(name, source):
    """Raise for the first key of `source` that is wrong, missing or none of its reader's. `name` is how the text calls
    the source."""
    if not isinstance(source, dict):
        raise ValueError('%s must be an object: %s' % (name, repr(source)[:60]))
    _check_key(name, source, 'reader', lambda value: value in list(_READERS), 'one of ' + ', '.join(_READERS))
    keys = _READERS[source['reader']]
    for key in source:
        if key not in ('reader', *keys):
            raise ValueError('%s: %s takes no key: %s' % (name, source['reader'], repr(key)[:60]))
    for key, (test, what) in keys.items():
        if key in source or key in _NEEDED:
            _check_key(name, source, key, test, what)


def _check_key(name, source, key, test, what):
    if key not in source:
        raise ValueError('%s: %s is missing and must be %s' % (name, key, what))
    if not test(source[key]):
        raise ValueError('%s: %s must be %s: %s' % (name, key, what, repr(source[key])[:200]))


def _declared(probe):
    """The keys of the source that a binding's `debug_probe` stands for."""
    if not isinstance(probe, dict) or set(probe) - {'kind', 'serial_number'} or probe.get('kind') != 'stlink':
        raise ValueError(_PROBE_MALFORMED)
    if 'serial_number' not in probe:
        return {}
    if not _SERIAL_NUMBER(probe['serial_number']):
        raise ValueError(_PROBE_SERIAL)
    return {'probe': probe['serial_number']}


def _ready(name, source, earlier, program_user, home):
    """The checked `source` with what its reading needs, when none of the sources `earlier` has its connection.
    `program_user` is what the text for an unconfigured program says needs it."""
    for number, other in enumerate(earlier, 1):
        if source['reader'] == other['reader']:
            _check_connection(name, source, number, other)
    if source['reader'] == FILE:
        try:
            data = Path(source['path']).read_bytes()
            found = hashlib.sha256(data).hexdigest()
            if source.get('sha256', found).lower() != found:
                raise ValueError('%s: sha256 must be the SHA-256 of the file: %r' % (name, source['sha256']))
            unpacked(data, Path(source['path']).suffix)
        except (OSError, Refused, Ended) as refused:
            raise ValueError('%s: path: %s' % (name, refused)) from None
        return {**source, 'sha256': found, 'confirmed_by': 'expected_sha256' if 'sha256' in source else
                'second_reading'}
    if source['reader'] == STM32_PROGRAMMER:
        command = program_command(home, STM32_PROGRAMMER)
        if command is None or not Path(command[0]).is_file():
            raise ValueError(program_user + _NEEDS_PROGRAM)
        return {**source, 'program': command}
    return source


def _check_connection(name, source, number, other):
    """Raise when `source` has the connection of `other`, an earlier source of the same reader and the list's entry
    `number`. Without a probe's serial number ST's program takes the probe it finds, so only two that are named
    differ."""
    if source['reader'] == STM32_PROGRAMMER and not ('probe' in source and 'probe' in other):
        raise ValueError('%s: probe must be named here and in source %d, and differ' % (name, number))
    key = {ESPTOOL: 'port', FILE: 'path', STM32_PROGRAMMER: 'probe'}[source['reader']]
    one, two = (binding_identity({'port': held[key]}) if key == 'port' else
                Path(held[key]).resolve() if key == 'path' else held[key] for held in (source, other))
    if one == two:
        raise ValueError('%s: %s must differ from that of source %d: %r' % (name, key, number, source[key]))
