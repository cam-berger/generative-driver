"""Which packages an emit hands on, and what a package's own bytes say of its driver.

A package is data (docs/adr/0010-a-package-is-data-in-one-format.md), so everything here is read from its files with the
runtime's own check, or from the configurator's record of the tools that built and probed it: the one probe record it
holds, how `emit_check` verified it, and which of its operations are functions, that is, ask the device something the
identity does not. The verdict rests on these facts and is given in `verdict.py` (split-configurator, in
`.scratch/resolved.md`)."""
import hashlib
import json
from pathlib import Path

from . import dispatch_outcome
from .device_evidence import result_of
from .integrity import digest

# How emit_check verified a handed-off package (the emit check's `verified_by`); only REPLAYED meets Ruling 7. A
# replay passes from whatever exchanges the package bundles; it replays device exchanges only when the package's probe
# evidence was recorded live from the device, not from a replay the worker supplied.
REPLAYED, SUPPLIED = 'replay of the recorded device exchanges', 'replay of supplied exchanges, not recorded from the device'


def packages_of(handoff):
    """The emitted packages among a handoff's artifacts: directories that hold a manifest."""
    return [a for a in handoff['artifacts'] if Path(a['path']).is_dir() and (Path(a['path']) / 'manifest.json').is_file()]


def emit_check_failure(result):
    """Why emit_check did not pass a package, in the tool's own terms."""
    if isinstance(result.get('error'), str):
        return result['error']
    if result.get('integrity_ok') is False:
        return 'package integrity failed'
    if result.get('replay_status') not in (None, 'passed'):
        return 'replay ' + str(result['replay_status'])
    return 'emit_check reported failure'


def emit_builds(events):
    """{path: sha256} of each package_dir a successful emit_package built, as the configurator hashed it when the tool
    returned, oldest first: its own record of one assignment's tools (tool.finished payloads), never a worker's claim."""
    built = {}
    for event in events:
        raw = (result_of(event).get('package_dir')
               if event.get('ok') and event.get('name') == 'emit_package' else None)
        path = str(Path(raw).resolve()) if isinstance(raw, str) else None
        if path in (event.get('artifacts') or {}):
            built.pop(path, None)
            built[path] = event['artifacts'][path]
    return built


def observed_packages(named, built, given, unseen):
    """The packages an emit may hand on: those the worker's report names (a directory with a manifest.json), else the
    newest emit_package build, each only while its bytes are ones the configurator observed (`given`: digests it
    recorded itself). A report names which package, never its hash. Returns (packages, not_handed_off, dropped); a
    package is not handed off as `unseen`, or as changed when it is a build whose bytes changed after the tool returned."""
    packages = [p for p in dict.fromkeys(named) if p.is_dir() and (p / 'manifest.json').is_file()]
    packages = packages or [Path(path) for path in list(built)[-1:]]
    observed, not_handed_off, dropped = [], [], []
    for package in packages:
        try:
            current = digest(package)
        except (OSError, ValueError):
            current = None
        if current is not None and current in given:
            observed.append(package)
            continue
        why = 'changed after emit_package returned' if str(package) in built else unseen
        not_handed_off.append({'package': package.name, 'reason': why})
        dropped.append({'path': str(package), 'reason': 'Package not handed off: ' + why})
    return observed, not_handed_off, dropped


def recorded_live_probes(events):
    """SHA-256 digests of the records successful live calls of a model left (`dispatch_outcome.RECORDING_TOOLS`), as
    the configurator itself recorded them on its owned connection (`tool.finished` payloads). Only a package whose
    bundled probe bytes match one of these digests replays device exchanges recorded by the configurator."""
    shas = set()
    for event in events:
        if event.get('name') not in dispatch_outcome.RECORDING_TOOLS or event.get('connected') is not True:
            continue
        result = result_of(event)
        if result.get('evidence_kind', 'live') != 'live':
            continue
        if not dispatch_outcome.read(event['name'], event.get('result')).succeeded:
            continue
        probe = result.get('probe')
        if isinstance(probe, str):
            sha = (event.get('artifacts') or {}).get(str(Path(probe).resolve()))
            if isinstance(sha, str):
                shas.add(sha)
    return shas


def verified_by(package, result, live_probes):
    """How emit_check verified the package in the folder `package`, which it passed with `result`: REPLAYED only when
    the probe record the package holds is, byte for byte, one of `live_probes` (`recorded_live_probes`), never a
    relabelled probe file, else SUPPLIED. The emit check of every run states it."""
    evidence_sha = result.get('evidence_sha256')
    if evidence_sha is None:
        evidence_sha = frozen_package({'path': str(package), 'sha256': digest(package)}).get('evidence_sha256')
    recorded_live = (result.get('source_evidence_kind') == 'live'
                     and isinstance(evidence_sha, str) and evidence_sha in live_probes)
    return REPLAYED if recorded_live else SUPPLIED


def _fixed_parameters(op):
    """Parameter values for any parameter of `op` whose schema admits only one value."""
    params = op.get('parameters') if isinstance(op, dict) else None
    if not isinstance(params, dict):
        return {}
    fixed = {}
    for pname, spec in params.items():
        if not isinstance(spec, dict):
            continue
        kind = spec.get('type')
        if kind == 'string' and isinstance(spec.get('enum'), list) and len(spec['enum']) == 1:
            fixed[pname] = spec['enum'][0]
        elif kind == 'bytes' and spec.get('min_length') == 0 and spec.get('max_length') == 0:
            fixed[pname] = ''
        elif (kind in ('integer', 'number') and 'minimum' in spec and 'maximum' in spec
              and spec['minimum'] == spec['maximum']):
            fixed[pname] = spec['minimum']
    return fixed


def operation_requests(op, parameters=None):
    """What each non-delay step of `op` sends to the device, compared by encoded device bytes when every referenced
    argument is known (`parameters`, or single-valued parameters when `parameters` is None). Steps that depend on
    multi-valued parameters stay as canonical templates so they remain distinct from constant identity requests."""
    return set(_sent(op, parameters))


def _sent(op, parameters):
    """The entries of `operation_requests` in the order in which the steps send them."""
    from interface_runtime.engine import _encode
    steps = op.get('steps') if isinstance(op, dict) else None
    if not isinstance(steps, list):
        return []
    known = parameters if parameters is not None else _fixed_parameters(op)
    out = []
    for step in steps:
        if not isinstance(step, dict) or step.get('op') == 'delay':
            continue
        op_kind = step.get('op')
        tx = step.get('tx')
        setup = step.get('setup') if op_kind == 'usb_control' else None
        tx_args = ({part['arg'] for part in tx if isinstance(part, dict) and 'arg' in part}
                   if isinstance(tx, list) else set())
        setup_args = ({val['arg'] for val in setup.values() if isinstance(val, dict) and 'arg' in val}
                      if isinstance(setup, dict) else set())
        if isinstance(tx, list) and (tx_args | setup_args) <= known.keys():
            try:
                tx_hex = _encode(tx, known).hex()
                resolved_setup = ({k: known[v['arg']] if isinstance(v, dict) and 'arg' in v else v
                                   for k, v in setup.items()} if isinstance(setup, dict) else None)
            except (ValueError, TypeError, KeyError):
                tx_hex = None
            if tx_hex is not None:
                entry = {'kind': 'encoded', 'op': op_kind, 'tx_hex': tx_hex}
                if op_kind == 'usb_control':
                    entry.update(setup=resolved_setup, rx=step.get('rx'))
                out.append(json.dumps(entry, sort_keys=True))
                continue
        entry = {'kind': 'template', 'op': op_kind, 'tx': tx}
        if op_kind == 'usb_control':
            entry.update(setup=setup, rx=step.get('rx'))
        out.append(json.dumps(entry, sort_keys=True))
    return out


def request_digest(op, parameters):
    """One hash of what a call of `op` with these `parameters` sends, in its order, the same whatever the operation is
    called."""
    given = parameters if isinstance(parameters, dict) else {}
    return hashlib.sha256(json.dumps(_sent(op, given)).encode('utf-8')).hexdigest()


def _functions(model):
    """The identity operation of an interface model, what its steps ask the device (`operation_requests`) and the
    model's functions, by name: the operations beyond identity with a step that reaches the device (an exchange or a
    USB control transfer) asking something identity's own steps do not. An operation of delays alone sends nothing,
    and one that repeats identity's requests asks nothing identity does not, however it reads or checks the reply, so
    running either is no evidence of function. A step is compared by what reaches the device: its op and tx, and for
    a USB control transfer its setup and its rx, whose length the transfer requests. What a step accepts back (its
    receive mode or bound on a stream, expect and match), its capture name and timeout ask the device nothing. The last
    two are None for a model that lists no operations or names no identity."""
    identity = model.get('identity') if isinstance(model, dict) else None
    identity = identity.get('operation') if isinstance(identity, dict) else None
    operations = model.get('operations') if isinstance(model, dict) else None
    if not isinstance(operations, dict) or identity is None:
        return identity, None, None
    own = operation_requests(operations.get(identity), {})
    return identity, own, sorted(name for name, op in operations.items()
                                 if name != identity and operation_requests(op) - own)


def _ran_function(model, record):
    """Whether a probe record is of a function of `model` (`_functions`), called with parameters for which it asks the
    device something identity's own steps do not."""
    _, own, functions = _functions(model)
    operation = record.get('operation') if isinstance(record, dict) else None
    if functions is None or operation not in functions:
        return False
    parameters = record.get('parameters') if isinstance(record.get('parameters'), dict) else None
    return bool(operation_requests(model['operations'][operation], parameters) - own)


def packaged_record(model, records):
    """The probe record a package of `model` holds, of the successful ones that model wrote: the newest of a function
    beyond the identity (`_ran_function`), else the newest, or None without one. `records` gives them newest first,
    each as what the caller hands on and the record's content; it is read only until a function is found.

    A package holds one record and the verdict on its driver rests on it (`verdict.self_evidence`). So an identity read
    before or after the functions must not take their place: the verdict would follow the order in which a worker
    probed. Nothing is lost, since each call of a function reads the identity first."""
    newest = None
    for handed, record in records:
        if _ran_function(model, record):
            return handed
        newest = handed if newest is None else newest
    return newest


def frozen_package(package, strict=False):
    """What judging a run of a frozen package needs, read from its bytes through the runtime's check of the package
    (`interface_runtime.package`): its content digest, its manifest's digest (which the proof of a generated call
    names), its tools, each with its operation, as the runtime renders them from its driver, its identity operation,
    each operation's declared effect (absent is actuate, as the gateway reads it), whether its channel declares that
    opening it resets the device (the runtime then needs the reset grant for every operation), its functions
    (`_functions`), and whether its probe record is of one (`_ran_function`).

    A package the check refuses, such as one whose driver is absent or does not parse, has none of these but the
    digests: its tools, identity, effects and functions are None, and its manifest's digest is None when the manifest
    was not read. The check reports a file the host cannot read as a refusal too. So when `strict`, every file is
    read first and the host's error raises: the final verdict reads a package whose digest it has just verified, so
    a host failure there says nothing about the driver and stops the run for the host instead of grading it."""
    from interface_runtime.catalog import render_mcp
    from interface_runtime.package import digest as file_digest, package_files, the_driver, verify_package
    root = Path(package['path'])
    if strict:
        try:
            package_files(root)
            file_digest(root / 'manifest.json')
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError, ValueError):
            # What a package lacks, or holds that a package may not, is its own defect, which the check names.
            pass
    checked = verify_package(root)
    entry, model = the_driver(checked) if checked['ok'] else (None, None)
    tools = ({name: tool['operation'] for name, tool in render_mcp(checked['drivers'])['operations'].items()}
             if checked['ok'] else None)
    identity, own, functions = _functions(model)
    operations = model.get('operations') if isinstance(model, dict) else None
    named = isinstance(operations, dict)
    effects = ({name: op.get('effect', 'actuate') if isinstance(op, dict) else None for name, op in operations.items()}
               if named else None)
    evidence = None
    evidence_sha256 = None
    if checked['ok'] and entry is not None:
        evidence_sha256 = (checked.get('manifest') or {}).get('files', {}).get(entry['evidence'])
        from interface_runtime.evidence import read_json
        try:
            evidence = read_json(root / entry['evidence'])
        except ((ValueError, TypeError, RecursionError) if strict else (OSError, ValueError, TypeError, RecursionError)):
            pass
    probed = evidence.get('operation') if isinstance(evidence, dict) else None
    channel = model.get('channel') if isinstance(model, dict) else None
    return {'sha256': package['sha256'], 'manifest_sha256': checked['manifest_sha256'], 'tools': tools,
            'identity': identity, 'effects': effects, 'operations': operations if named else None,
            'identity_requests': own,
            'resets_on_open': isinstance(channel, dict) and channel.get('resets_on_open') is True,
            'functions': functions, 'probed_operation': probed if isinstance(probed, str) else None,
            'replayed_function': _ran_function(model, evidence), 'evidence_sha256': evidence_sha256}
