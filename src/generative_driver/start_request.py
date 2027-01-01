"""What a `start` asks for, checked before anything of its run exists.

`settled` turns the params of a start into the spec of its run: the request as it came, beside the executor, budget,
grants and device the service settled from it. A fault in it is an error that names what to change, and leaves no run.
The checks that hold a run to what it started with stand here too: its firmware, its copy of a replay candidate and the
scope of its tool approval (docs/client-interface.md lists the keys; split-configurator, in `.scratch/resolved.md`)."""
import hashlib
import json
from pathlib import Path
import re
import shutil

from . import firmware_sources
from ._toolchain import firmware_formats
from .device_access import binding_identity
from .integrity import IntegrityError, digest
from .run_store import json_text
from .setup import resolve_executor

# The keys with which an earlier version started a run on a benchmark case. `start` takes none of them.
CASE_KEYS = ('case', 'case_options', 'case_pin', 'admission', 'public_inputs')
# The three things a client supplies for a run on its own device, which come together.
SUPPLIED_RUN = ('device', 'firmware', 'mission')
# The largest client record a run carries, in bytes as the service encodes it.
CLIENT_RECORD_BYTES = 262144
EARLIER_CASE_RUN = 'This run was started on a benchmark case by an earlier version; start a new run'


def settled(params, home):
    """The spec of the run `params` ask for, and the record of its device when a client supplies one, else None.

    The spec keeps the request as it came beside what the service settled from it. Whatever is wrong with the request is
    raised, before anything of the run exists."""
    goal = params.get('goal')
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError('start requires a nonempty goal')
    for key in CASE_KEYS:
        if key in params:
            raise ValueError('start takes no ' + key
                             + '; a client supplies the device, the firmware and the mission')
    _refuse_secrets(params)
    for key in ('ghidra_home', 'java_home'):
        value = params.get(key)
        if value is not None and (not isinstance(value, str) or not Path(value).is_absolute()):
            raise ValueError(key + ' must be an absolute path to the selected installation')
    tables = _vector_tables(params)
    if tables is not None:
        params = {**params, 'vector_tables': tables}
    from .interpret_tasks import MODES
    if params.get('interpretation') is not None and params['interpretation'] not in MODES:
        raise ValueError('interpretation must be single or tasks: ' + repr(params['interpretation'])[:60])
    executor = resolve_executor(params.get('executor'))
    budget = params.get('budget_seconds', 10800)
    if type(budget) not in (int, float) or not 0 < budget <= 7 * 86400:
        raise ValueError('budget_seconds must be positive and no more than seven days')
    effects = params.get('effects', ['read'])
    if not isinstance(effects, list) or not set(effects) <= {'read', 'write', 'actuate', 'reset'}:
        raise ValueError('effects must contain only read, write, actuate, reset')
    lacking = [key for key in SUPPLIED_RUN if key not in params]
    if 0 < len(lacking) < len(SUPPLIED_RUN):
        raise ValueError('A supplied run needs a device, a firmware and a mission together; this start lacks '
                         + ', '.join(lacking))
    supplied = not lacking
    sources = firmware_sources.settled(params, supplied, home)
    _client_record(params)
    # On a supplied run a given `executor_config` is the whole configuration: its client settled it, and what
    # the operator configured since is not laid under it.
    whole = supplied and 'executor_config' in params
    config = {} if whole else _configured_executors(home).get(executor, {})
    config = {**config, **params.get('executor_config', {}), 'runtime': executor}
    if executor == 'replay':
        config = _replay_config(params, config)
    # The spec keeps the request as it came beside what the service settled from it.
    spec = {**params, 'executor': executor, 'executor_config': config, 'budget_seconds': budget, 'effects': effects,
            **sources, '_submitted_intent': params}
    validate_scoped_approval(spec)
    device = _supplied_device(spec) if supplied else None
    return spec, device


def _configured_executors(home):
    path = home / 'config.json'
    return json.loads(path.read_text(encoding='utf-8')).get('executors', {}) if path.is_file() else {}


def _vector_tables(params):
    """The start's `vector_tables` as hexadecimal text, or None when it names none: the addresses of Cortex-M
    vector tables the operator wants the kit analysis to seed as later programs of a raw image."""
    named = params.get('vector_tables')
    if named is None:
        return None
    if not isinstance(named, list):
        raise ValueError('vector_tables must be a list of vector-table addresses')
    tables = []
    for entry in named:
        try:
            address = int(entry, 16) if isinstance(entry, str) else entry
        except ValueError:
            address = None
        if type(address) is not int or not 0 <= address < 1 << 32 or address % 4:
            raise ValueError('vector_tables holds a value that is not a 4-byte aligned 32-bit address: '
                             + repr(entry)[:60])
        tables.append('0x%08x' % address)
    return tables


def _replay_config(params, config):
    """A replay replays a saved candidate on a supplied device only: never a run without one, which would replay it on
    an operator's device. Its configuration names the candidate and the hash of its files."""
    from .replay import candidate_config
    if not params.get('device'):
        raise ValueError('The replay executor runs on a supplied device only; this start names none')
    return candidate_config(config)


def _refuse_secrets(request):
    """The configurator never holds a password, a password file, an emulator executable or a set's root: the client
    does. The request's own keys are checked, since the run keeps all of the request as its spec."""
    if any('password' in str(key).lower() or str(key).lower() in ('renode', 'set_root') for key in request):
        raise ValueError('The configurator takes no password, password file, emulator executable or set root; the '
                         'client holds them')


def _client_record(params):
    """Refuse a `client_record` that is not a JSON object within `CLIENT_RECORD_BYTES`. The service stores the record
    and gives it back with `result`; it reads none of it."""
    if 'client_record' not in params:
        return
    record = params['client_record']
    if not isinstance(record, dict) or len(json_text(record).encode('utf-8')) > CLIENT_RECORD_BYTES:
        raise ValueError('client_record must be a JSON object of at most ' + str(CLIENT_RECORD_BYTES) + ' bytes')


def _supplied_device(params):
    """The device record of a supplied run, from what its client sends: the session and the binding of the descriptor,
    with no receipt yet. It refuses a start without the hash of the client's token, a descriptor, a firmware or a
    mission with a fault, a firmware whose file is missing or hashes otherwise or is a damaged file of its format, and
    a device that runs another firmware. The configurator admits nothing itself and holds no truth."""
    from .client_interface import firmware_errors, mission_errors
    from .device_client import descriptor_errors
    token = params.get('evaluation_token_sha256')
    if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{64}', token):
        raise ValueError('A run on a supplied device requires evaluation_token_sha256, the sha256 of the client\'s '
                         'token')
    device, firmware = params['device'], params['firmware']
    errors = descriptor_errors(device)
    if errors:
        raise ValueError('Invalid device descriptor: ' + '; '.join(errors))
    errors = firmware_errors(firmware)
    data = None if errors else _firmware_bytes(firmware)
    if not errors and data is None:
        errors = ['no file at path']
    if errors:
        raise ValueError('Invalid firmware: ' + '; '.join(errors))
    errors = mission_errors(params['mission'])
    if errors:
        raise ValueError('Invalid mission: ' + '; '.join(errors))
    if hashlib.sha256(data).hexdigest() != firmware['sha256']:
        raise IntegrityError('The supplied firmware\'s bytes do not hash to its sha256')
    if device['firmware_sha256'] != firmware['sha256']:
        raise IntegrityError('The supplied device runs another firmware than the one supplied')
    try:
        firmware_formats.convert(data, Path(firmware['path']).suffix)
    except firmware_formats.Refused as refused:
        raise ValueError('Invalid firmware: ' + str(refused)) from None
    binding_identity(device['binding'])
    return {'session_id': device['session_id'], 'binding': dict(device['binding']), 'receipts': []}


def _firmware_bytes(firmware):
    """The bytes of the supplied firmware's file, or None when there is no file to read."""
    try:
        return Path(firmware['path']).read_bytes()
    except OSError:
        return None


def verify_firmware(spec):
    """Hold a supplied run to the firmware it was started with: its file still has the hash the start gave. A run
    without a supplied device has none to check."""
    if spec.get('device'):
        data = _firmware_bytes(spec['firmware'])
        if data is None or hashlib.sha256(data).hexdigest() != spec['firmware']['sha256']:
            raise IntegrityError('The supplied firmware changed after the run started')


def copy_candidate(config, run_dir):
    """The run's own copy of the replay candidate, taken at start in its run directory: every stage replays these bytes,
    whatever happens to the saved candidate since."""
    target = Path(run_dir) / 'replay-candidate'
    shutil.copytree(config['candidate'], target)
    if digest(target) != config['candidate_sha256']:
        shutil.rmtree(target, ignore_errors=True)
        raise ValueError('The replay candidate changed while the run copied it: ' + config['candidate'])
    return {**config, 'candidate': str(target)}


def verify_candidate(config):
    """Every replay stage runs the run's copy of the candidate, whose hash the run recorded: a copy that changed or
    cannot be read, before the stage's worker starts or by the time it returns, stops the run for integrity."""
    try:
        current = digest(Path(config['candidate']))
    except (OSError, ValueError):
        current = None
    if current != config['candidate_sha256']:
        raise IntegrityError('The replay candidate changed since the run recorded its hash: ' + config['candidate'])


def validate_scoped_approval(spec):
    scope=spec.get('scoped_tool_approval')
    if scope is None:
        return
    if scope=='bound-device':
        if not spec.get('binding'):
            raise ValueError('Bound-device approval requires an explicit operator binding')
        binding_identity(spec['binding'])
        if not spec.get('effects'):
            raise ValueError('Bound-device approval requires nonempty operator effect grants')
        return
    if scope!='emulator':
        raise ValueError('Unsupported scoped_tool_approval')
    if not spec.get('device'):
        raise ValueError('Emulator approval requires a supplied device')
    if 'binding' in spec:
        raise ValueError('Emulator tool approval cannot authorize an operator-supplied device binding')


def earlier_case_run(spec):
    """Whether an earlier version started the stored run of `spec` on a benchmark case. The service knows no case,
    so such a run is neither resumed nor graded."""
    return bool(spec.get('case'))
