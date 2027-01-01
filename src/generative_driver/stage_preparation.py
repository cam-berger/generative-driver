"""What a stage's worker is given: its inputs, its tools and its context, or the reason no worker runs.

Each input comes from the accepted handoffs, copied or sealed into the attempt's own workspace, and an input that is
missing is a note, never a stop. A worker learns that a device exists and which effects are granted, never the device's
connection. Interpretation gets a sealed workspace whose helpers are files, and fresh reuse only the emitted package and
the tools generated from it. `supplied.stages` prepares a stage on a supplied device; the notes of earlier stages and
the generated tools are added here (split-configurator, in `.scratch/resolved.md`)."""
import json
from pathlib import Path
import re
import shutil
import tempfile
import time

from . import (device_answers, device_evidence, device_recovery, dispatch_record, firmware_reading, firmware_readout,
               handoffs, start_request, tool_process, unfinished_round, warning_repair)
from .device_access import SafetyError
from .emitted_package import packaged_record, packages_of
from .integrity import IntegrityError, digest
from .run_store import STAGES

# Generic stage inputs, each taken from the latest accepted handoff of its stage that has artifacts. Emit's are a model
# and a record it wrote (`_emit_inputs`).
STAGE_INPUTS = {'probe': (('interpret', 'interpreted model'),),
                'ground': (('interpret', 'interpreted model'), ('probe', 'probe records'))}
STAGE_TOOLS = {
    'acquire': ['acquire_serial_listen','acquire_firmware_artifact','acquire_datasheet','acquire_protocol_spec',
                'acquire_classify','acquire_document'],
    # Interpretation gets no tool of the kit: its helpers are files in its sealed workspace.
    'interpret': [],
    # Probe and ground workers get no model_validate: the configurator validates each assigned model itself, on a copy
    # of the bytes it has just hashed, and notes the result.
    # `behaviour_status` is the assigned model's behaviour ledger: the gateway names the model and adds its own marks.
    'probe': ['model_qualify','probe_run','probe_diff','interface_describe','interface_execute','behaviour_status'],
    'ground': ['probe_run','interface_execute','probe_diff','behaviour_status'],
    'emit': ['emit_package','emit_check'],
    # Fresh reuse gets no tool of the kit: its tools are the ones generated from the package it receives.
    'reuse': [],
}
GROUND_OBJECTIVE = ('Test the meanings the interpreted model gives the device: units, scaling and the effects of its '
                    'operations. Run the model on the device with probe_run and interface_execute through the '
                    'configurator-owned connection, compare the outputs with the probe records and with operator '
                    'observations where given, and report what the device did that the model did not predict. Goal: ')


def prepare(store, kit, spec, stage, run_dir, workspace, accepted):
    """What the worker of `stage` is given in `workspace`: its objective or prompt, `inputs`, `allowed_tools` and
    context; or `skip`, with the reason no worker runs, or `blocked`, with what the operator must supply first. `spec`
    is the run's, with what the run loop added for the stage, and `accepted` are the handoffs before it."""
    start_request.verify_firmware(spec)
    if stage in ('interpret', 'probe'):
        # The stages a repair's feedback reaches: a tester's claim goes there beside the record of its device calls.
        spec = {**spec, '_feedback': warning_repair.with_calls(store, run_dir.name, spec.get('_feedback'))}
    changed = warning_repair.changed_operations(spec, accepted) if stage in ('probe', 'ground') else None
    if spec.get('device'):
        from .supplied.stages import prepare_stage, stage_options
        prepared = prepare_stage(stage, run_dir, workspace, accepted, stage_options(spec),
                                 firmware=spec['firmware'], mission=spec['mission'])
        if prepared.get('binding') and not prepared.get('skip'):
            # The stage runs on the supplied device as the durable record holds it, and only while it answers.
            if prepared['binding'] != (spec.get('_device') or {}).get('binding'):
                raise SafetyError('Prepared stage binding differs from the supplied device')
            device_ready(spec)
        if prepared.get('unwired_model'):
            prepared = {**prepared, **_unwired_model(kit, run_dir, workspace.name, prepared['unwired_model'])}
        # Stages observed without truth pass their earlier, truth-free notes forward, as generic stages do. Fresh
        # reuse never receives notes.
        prior = handoffs.prior_notes(accepted, spec.get('_revision', 0)) if stage != 'reuse' else []
        if prior and not prepared.get('skip') and 'prompt' not in prepared:
            prepared = {**prepared, 'context': {**(prepared.get('context') or {}), 'prior_notes': prior,
                                                **({'changed_operations': changed} if changed else {})}}
        return _replaceable(spec, stage, _generated_reuse(prepared) if stage == 'reuse' else prepared)
    if stage == 'interpret':
        # Interpretation that cannot start hands off empty with the reason; it never stops the run.
        from .toolkit import call_tool
        acquisition = next((h for h in reversed(accepted) if h['stage']=='acquire'),None)
        artifacts = [Path(a['path']) for a in acquisition['artifacts']] if acquisition else []
        named = [p for p in artifacts if re.fullmatch(r'(?:\d+-)?interpret-input\.(?:elf|bin)', p.name)]
        # The regions that an import hands on beside its image (`firmware_readout.beside`) are no images of their own.
        images = named if len(named) == 1 else [p for p in artifacts if p.suffix.lower() in ('.bin', '.elf')
                                                and not re.match(r'(?:\d+-)?region-0x', p.name)]
        if spec.get('front_end','interpret-interface') != 'interpret-interface':
            return {'skip':'Interpretation skipped: generic blind interpretation supports only front_end=interpret-interface'}
        # With no single image but a device binding, the worker interprets the device first (07-B5).
        from . import device_first, kit_analysis
        device = device_first.applies(spec, images)
        if len(images) != 1 and not device:
            return {'skip':'Interpretation skipped: no single acquired binary to interpret (' + str(len(images)) + ' candidates)'}
        analysis, acquired, inputs = None, None, {}
        if not device:
            # What the acquisition recorded of the image, without where it is from.
            record = firmware_readout.of(images[0], artifacts)
            others = firmware_readout.others(record, artifacts) if record else {}
            acquired = firmware_readout.task_entry(record, others) if record else None
            analysis = _kit_analysis(store, kit, spec, run_dir, images[0],
                                     record['image'].get('load_address') if record else None)
            # A repair keeps the sealed workspace and adds the device diff and the candidate it contradicts.
            from .analysis import firmware_analysis_inputs
            inputs = {'image.bin':str(images[0]), **others,
                      **firmware_analysis_inputs(run_dir / 'preparation' / workspace.name / 'context', spec),
                      **kit_analysis.sealed_inputs(analysis)}
        # A successful passive listen records transport settings and boot/reset evidence.
        # Keep that observed acquisition evidence in the sealed interpretation inputs.
        for artifact in artifacts:
            if artifact.suffix.lower() != '.json':
                continue
            try:
                evidence = json.loads(artifact.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(evidence, dict) and evidence.get('schema') == 'serial-listen/1':
                key = 'serial-listen.json' if 'serial-listen.json' not in inputs else artifact.name
                inputs[key] = str(artifact)
                if key == 'serial-listen.json' and type(evidence.get('baudrate')) is int:
                    binding_context = run_dir / 'preparation' / workspace.name / 'context' / 'BINDING_CONTEXT.json'
                    binding_context.parent.mkdir(parents=True, exist_ok=True)
                    binding_context.write_text(json.dumps({
                        'runtime_channel': {'type': 'uart', 'baudrate': evidence['baudrate'],
                            'resets_on_open': evidence.get('unsolicited_output') is True},
                        'source': 'Observed acquisition in serial-listen.json; no physical endpoint is supplied.',
                        'instructions': 'Use runtime_channel for the executable model. resets_on_open declares '
                            'the reset property the configurator observed; startup synchronization still requires '
                            'an evidence-backed exchange. The configurator supplies the endpoint separately.'
                    }, indent=1), encoding='utf-8')
                    inputs['BINDING_CONTEXT.json'] = str(binding_context)
        # The supplementary documents the acquire handoff carries (07-B3), from the calls that wrote them.
        from . import supplementary_documents
        calls = [call for call in store.finished(run_dir.name, {'id': acquisition['assignment_id']})
                 if call.get('ok')] if acquisition and acquisition.get('assignment_id') else []
        documents = supplementary_documents.sealed_inputs(run_dir / 'preparation' / workspace.name / 'context',
                                                          acquisition, calls)
        inputs.update(documents)
        tasks = run_dir / 'preparation' / workspace.name / 'context' / 'TASKS.json'
        tasks.parent.mkdir(parents=True, exist_ok=True)
        # A device-first worker has its own TASKS.json and instructions (07-B6).
        tasks.write_text(json.dumps({**device_first.tasks(spec['goal'], spec.get('effects', ['read'])),
            **({'documents': supplementary_documents.task_entry(device_first=True)} if documents else {})},
            indent=1) if device else json.dumps({'schema': 'candidate-task-contract/1',
            'tasks': {'requested': {'meaning': spec['goal']}}, 'effect_grants': spec.get('effects', ['read']),
            'instructions': 'The objective describes requested behavior, not protocol evidence. Recover bytes, '
                'decoders and units from supplied evidence. Report unsupported behavior. Do not execute or '
                'relabel effects outside the grants.',
            **({'acquisition': acquired} if acquired else {}),
            **({'kit_analysis': kit_analysis.task_entry(analysis)} if analysis and analysis['made'] else {}),
            **({'documents': supplementary_documents.task_entry()} if documents else {})}, indent=1),
            encoding='utf-8')
        inputs['TASKS.json'] = str(tasks)
        if device:
            inputs.update(device_first.sealed_inputs())
        previous = next((a['path'] for h in reversed(accepted) if h['stage'] == 'interpret' for a in h['artifacts']
                         if (Path(a['path']) / 'model.json').is_file()), None)
        if previous:
            inputs['previous-model'] = previous
        defects = spec.get('_feedback') if spec.get('_revision') else None
        answered = unfinished_round.answers(accepted, spec.get('_revision', 0)) if defects else []
        doubted = warning_repair.from_testers(defects)
        tool_run = run_dir / 'preparation' / workspace.name
        if previous or defects:
            # Say where the repair starts and what each repair input is, and that every repair input is sealed: the
            # configurator re-hashes them after the agent, and a change stops the run.
            start = 'previous-model/' if previous else None
            unfinished = unfinished_round.notes(accepted, tool_run / 'repair' / 'NOTES.md')
            if unfinished:
                inputs[unfinished_round.NOTES] = str(tool_run / 'repair' / 'NOTES.md')
            sealed = [*(key + ('/' if Path(inputs[key]).is_dir() else '') for key in inputs),
                      *(['defects.json'] if defects else []), 'REPAIR_CONTEXT.json']
            context = tool_run / 'repair' / 'REPAIR_CONTEXT.json'
            context.parent.mkdir(parents=True, exist_ok=True)
            context.write_text(json.dumps({'schema': 'device-repair-context/1', 'mode': 'repair', 'start': start,
                **({'previous_candidate': start} if previous else {}),
                **({'feedback': 'defects.json', 'feedback_meaning': warning_repair.MEANING} if doubted else
                   {'feedback': 'defects.json', 'feedback_meaning': 'What the previous candidate got wrong, from '
                    'the configurator\'s own record: what the device did that the candidate did not predict, in '
                    'tool results it observed through its own connection, and, in entries with source '
                    'model_contract, defects the configurator\'s own validation found in the candidate (for an '
                    'interface model, the runtime refuses such a model before it opens the device) and, in entries '
                    'with source behaviour, defects its own check found in the candidate\'s behaviour table. It is '
                    'evidence, not a grade.'} if defects else {}),
                **unfinished,
                **({'device_answers': answered, 'device_answers_meaning': device_answers.ANSWERED}
                   if answered else {}),
                'sealed_inputs': sealed,
                'instructions': unfinished_round.start(start, accepted, doubted=doubted, source='the device' if device
                                                       else 'the firmware') + ' ' +
                                device_answers.REPAIRING + ' ' +
                                (device_answers.ANSWERED + ' ' if answered else '') +
                                ', '.join(sealed[:-1]) + ' and ' + sealed[-1] + ' are sealed inputs, like every file '
                                'supplied in this workspace: read them and leave them unchanged; changing any sealed '
                                'input stops the run. Write the revised model.json, and replies.json when BRIEF.md '
                                'asks for it, at the workspace root, and record which evidence each correction '
                                'addresses in NOTES.md.'}, indent=1), encoding='utf-8')
            inputs['REPAIR_CONTEXT.json'] = str(context)
        prepared = call_tool('interpret_run',{'run_dir':str(tool_run),'front_end':'interpret-interface','inputs':inputs,
            **({'defects':defects} if defects else {}),'workspace_root':tempfile.mkdtemp(prefix='gd-candidate-')})
        if not prepared.get('ok'):
            return {'skip':'Could not prepare a sealed interpretation workspace: '+
                    str(prepared.get('reason',prepared.get('error','unknown preparation error')))}
        from . import interpret_tasks
        if device:
            return {'work_dir':prepared['workspace'],'prompt':device_first.prompt(Path(prepared['workspace'])),
                'report_required':False,
                'inputs':[str(Path(prepared['workspace'])/name) for name in prepared['sealed_inputs']],
                'allowed_tools':list(device_first.TOOLS),
                'collection':{'run_dir':str(tool_run),'expected_seal_sha256':prepared['seal_sha256'],
                              'model_dir':prepared['model_dir']},
                # Its calls run with these effects and keep their records outside its workspace (07-B7).
                'device_first':{'effects':device_first.effects(spec.get('effects', ['read'])),
                                'records':str(run_dir / device_first.FOLDER / workspace.name)},
                'interpretation': device_first.interpretation(
                    spec.get('interpretation') or interpret_tasks.MODES[0], len(images))}
        # A run that asked for tasks runs this attempt as tasks (`interpret_tasks`), which leave their output in
        # the sealed workspace prepared here for the single worker; it is collected and checked the same way.
        mode, notes, repairs = interpret_tasks.choose(spec, analysis, accepted)
        interpretation = {'requested': spec.get('interpretation') or interpret_tasks.MODES[0], 'mode': mode,
                          'kit_analysis': kit_analysis.note(analysis), 'notes': notes}
        return {'work_dir':prepared['workspace'],'prompt':prepared['prompt_for_agent'],'report_required':False,
            'inputs':[str(Path(prepared['workspace'])/name) for name in prepared['sealed_inputs']], 'allowed_tools':[],
            'collection':{'run_dir':str(tool_run),'expected_seal_sha256':prepared['seal_sha256'],
                          'model_dir':prepared['model_dir']},
            'interpretation': interpretation,
            **({'tasks': {'run_dir': str(run_dir), 'revision': spec.get('_revision', 0), 'attempt': workspace.name,
                          'workspace': prepared['workspace'], 'index': analysis['index'],
                          'export': analysis['export'], 'interpretation': interpretation, 'previous': repairs,
                          'differences': defects}} if mode == 'tasks' else {})}
    # Reuse receives only the emitted package and never earlier notes. Acquire receives the operator inputs;
    # later stages receive what they need from the latest handoff that has it, and earlier notes.
    # Neither receives the prior conversation.
    missing = []
    # The firmware that the operator's sources hold, read before the worker starts.
    firmware = firmware_reading.read(store, kit, spec, run_dir) if stage == STAGES[0] else None
    if stage == 'reuse':
        source = next(([a['path'] for a in packages_of(h)] for h in reversed(accepted)
                       if h['stage'] == 'emit' and packages_of(h)), [])
        if len(source) != 1:
            return {'skip': 'Fresh reuse skipped: no single accepted emitted package to reuse'}
    elif stage == STAGES[0]:
        source = list(spec.get('inputs', {}).values())
    elif stage == 'emit':
        source, missing = _emit_inputs(accepted)
    else:
        source, missing = _stage_inputs(stage, accepted)
    inputs = []
    for index, raw in enumerate(source):
        path = Path(raw).expanduser().resolve()
        digest(path)
        target = workspace / 'inputs' / (str(index) + '-' + path.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(path, target) if path.is_dir() else shutil.copy2(path, target)
        inputs.append(str(target))
    # What the model given to a generic emit worker leaves undocumented, for the stage's notes.
    undocumented = _undocumented(inputs) if stage == 'emit' else []
    context = {'stage': stage, 'acceptance': ('Report evidence and checks for this stage honestly. Observed tool '
               'evidence is handed on; every report is kept as notes and the run continues.')}
    if spec.get('binding'):
        # Workers learn that a device exists, never its connection.
        context['device'] = ('An operator-owned device binding is attached. The configurator supplies its '
                             'connection to device tools; do not pass a port or binding.')
    if stage == 'acquire' and inputs:
        context['documents'] = ('Import each document among the inputs (a PDF, .txt or .md file) with '
                                'acquire_document, naming its file as the inputs list it, so interpretation '
                                'reads it as a supplementary document.')
    if stage in ('probe', 'ground'):
        context['behaviour'] = device_answers.TESTING
    if changed:
        context['changed_operations'] = changed
    if spec.get('binding') and stage == 'acquire':
        context['serial'] = ('Listen first with acquire_serial_listen. If it reports unsolicited output the device '
                             'resets on open, and every later connection needs the operator reset grant. '
                             'Granted effects: ' + ', '.join(spec.get('effects', [])) + '.')
    if firmware:
        context['firmware'] = firmware_reading.told(firmware)
    if spec.get('_operator_observations'):
        context['operator_observations'] = spec['_operator_observations']
    if missing:
        context['input_notes'] = missing
    prior = handoffs.prior_notes(accepted, spec.get('_revision', 0)) if stage != 'reuse' else []
    if prior:
        context['prior_notes'] = prior
    prepared = {'objective': GROUND_OBJECTIVE + spec['goal'] if stage == 'ground' else spec['goal'], 'inputs': inputs,
            'allowed_tools': [tool for tool in STAGE_TOOLS[stage] if not (
                # The configurator read the firmware, so the worker imports none.
                firmware and firmware['files'] and tool == 'acquire_firmware_artifact')],
            'context': context,
            **({'firmware': firmware} if firmware else {}),
            **({'input_notes': missing} if missing else {}),
            **({'undocumented': undocumented} if undocumented else {})}
    return _generated_reuse(prepared) if stage == 'reuse' else prepared


def _stage_inputs(stage, accepted):
    """Each input comes from the latest accepted handoff of its stage that has artifacts; absence is a note."""
    selected, missing = [], []
    for source, label in STAGE_INPUTS.get(stage, ()):
        found = next(([a['path'] for a in h['artifacts']] for h in reversed(accepted) if h['stage'] == source and h['artifacts']), None)
        if found:
            selected += found
        else:
            missing.append('No ' + label + ' available')
    return selected, missing


def _emit_inputs(accepted):
    """Generic emit's inputs: an interpreted model and the one of its successful probe records that its package
    holds (`packaged_record`), from a probe or ground handoff, as the configurator bound each record to the digest
    of its writer in that handoff's notes. The latest model is preferred; when it wrote no successful record, the
    newest model that did is taken, so the model and its record always belong together. Without one, the latest
    model alone, with a note."""
    models = [a for h in reversed(accepted) if h['stage'] == 'interpret' for a in h['artifacts']
              if (Path(a['path']) / 'model.json').is_file()]
    if not models:
        return [], ['No interpreted model available']
    def called(path):
        """The operation and parameters of the successful record at `path`, or None for any other file."""
        try:
            record = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return ({key: record.get(key) for key in ('operation', 'parameters')}
                if isinstance(record, dict) and record.get('ok') is True else None)
    written = []  # (record path, what it called, digests of the models that wrote it), newest first
    for handoff in reversed(accepted):
        if handoff['stage'] not in ('probe', 'ground'):
            continue
        writers = device_evidence.record_writers([handoff])
        for artifact in reversed(handoff['artifacts']):
            call = called(artifact['path']) if artifact['sha256'] in writers else None
            if call is not None:
                written.append((artifact['path'], call, writers[artifact['sha256']]))
    for rank, model in enumerate(models):
        records = [(path, call) for path, call, writers in written if model['sha256'] in writers]
        if records:
            record = packaged_record(device_evidence.model_json(Path(model['path']) / 'model.json'), records)
            return [model['path'], record], ([] if rank == 0 else [
                'No successful probe record of the latest interpreted model; emitting the latest model that wrote one'])
    return [models[0]['path']], ['No successful probe record of an interpreted model available']


def _undocumented(inputs):
    """The path of each operation, parameter and output without a description in the interpreted model among an emit
    stage's copied `inputs`, such as `operations.measure.outputs.temperature`. A stage with no model, or with a model
    the runtime does not validate, lists nothing: emit refuses that model."""
    from interface_runtime import meanings
    from interface_runtime.engine import validate_model
    from interface_runtime.evidence import read_json
    folder = next((Path(path) for path in inputs if (Path(path) / 'model.json').is_file()), None)
    if folder is None:
        return []
    try:
        model = read_json(folder / 'model.json', 1048576)
        return meanings.undocumented(model) if validate_model(model)['ok'] else []
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return []


def _kit_analysis(store, kit, spec, run_dir, image, load_address):
    """The run's kit analysis of its acquired `image` (`kit_analysis.prepare`), stopped at once by a cancel or a
    shutdown and when the run's budget runs out, as a gateway call is. `load_address` is where the acquisition recorded
    that the image loads, or None."""
    from . import kit_analysis
    run_id = run_dir.name
    cancel = kit.cancel_of(run_id)
    limits = []

    def stop():
        # The limits start when the helper is about to start: an analysis kept or not made needs none.
        if not limits:
            limits.append(tool_process.Limits(
                expires=time.monotonic() + kit_analysis.HELPER_TIMEOUT_SECONDS + kit_analysis.GRACE_SECONDS,
                budget_ends=store.row(run_id)['created'] + spec['budget_seconds'],
                cancelled=lambda: cancel is not None and cancel.is_set(), closing=kit.closing))
        return limits[0].stop()
    return kit_analysis.prepare(run_dir, image, spec, load_address=load_address, stop=stop,
                                event=lambda kind, payload: store.event(run_id, kind, payload),
                                context={'log': str(kit.log.path), 'run_id': run_id, 'stage': 'interpret'})


def _generated_reuse(prepared):
    """The preparation of fresh reuse with the tools generated from the package among its inputs: the worker is
    assigned those tools alone, and its objective names them and the package's documentation."""
    from interface_runtime.catalog import render_mcp, tools_digest
    from interface_runtime.package import verify_package
    for raw in prepared.get('inputs', []):
        package = Path(raw)
        manifest_path = package / 'manifest.json'
        if not manifest_path.is_file():
            continue
        checked = verify_package(package)
        if not checked['ok']:
            raise IntegrityError('Generated reuse package is invalid: ' + str(checked['defects']))
        catalog = render_mcp(checked['drivers'])
        configured = {'package_dir': str(package), 'manifest_sha256': checked['manifest_sha256'],
                      'catalog_sha256': tools_digest(catalog['tools'])}
        tools = [t['name'] for t in catalog['tools']]
        return {**prepared, 'device_mcp': configured, 'allowed_tools': tools,
                'objective': prepared['objective'] + ' Operate the device only with the generated tools '
                             + ', '.join(tools) + '. README.md in the package says what each operation means, '
                             'what it takes and gives, and what was tested.'}
    return prepared


def _replaceable(spec, stage, prepared):
    """The preparation of a stage of a run on a supplied device. A worker that uses the device also gets the tool that
    has it replaced (`device_recovery`), when the run grants an effect that can become uncertain. A generated tool of
    the same name keeps the name. Fresh reuse is told to use the generated tools alone, so its objective names this one
    too."""
    tools = prepared.get('allowed_tools')
    if (not tools or stage not in ('probe', 'ground', 'reuse') or not dispatch_record.marks(spec['effects'])
            or device_recovery.TOOL in tools):
        return prepared
    told = (' When a write or an actuation leaves an uncertain effect, ' + device_recovery.TOOL + ' has the device '
            'replaced with a new one.') if stage == 'reuse' else ''
    return {**prepared, 'allowed_tools': [*tools, device_recovery.TOOL], 'objective': prepared['objective'] + told}


def _unwired_model(kit, run_dir, attempt, unwired):
    """The configurator's own finding about an interpreted model the device binding cannot carry, so that no device
    runs it: its validation of a copy of the model, as `device_evidence.observe_device` validates an assigned
    model, and the wiring error, as one `model_contract` device-diff entry, with their checks. Nothing here touched
    the device."""
    from .toolkit import call_tool
    source, expected = Path(unwired['path']), unwired['sha256']
    scratch = run_dir / 'checks' / attempt; scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as copied:
        model = Path(copied) / 'model'; model.mkdir()
        shutil.copyfile(source, model / 'model.json')
        if digest(model / 'model.json') != expected:
            raise IntegrityError('Accepted interpretation bytes changed: ' + source.name)
        validation = device_evidence.substituted(kit.check(call_tool, run_dir.name, None, 'model_validate',
                                                           {'run_dir': str(scratch), 'model_dir': str(model)}),
                                                 [(str(model), 'model')])
    defects = validation.get('defects') if validation.get('ok') is not True and isinstance(validation.get('defects'), list) else []
    found = {'name': 'model.json', 'sha256': expected, 'passed': validation.get('ok') is True,
             **({'defects': defects} if defects else {}),
             **({'reason': 'Validation did not run: ' + str(validation['error'])} if validation.get('error') else {})}
    wiring = {'where': 'channel', 'what': unwired['reason']}
    return {'checks': [{'name': 'executable_model_contract', 'passed': found['passed'], 'models': [found]},
                       {'name': 'emulator_wiring', 'passed': False, 'reason': unwired['reason']}],
            'device_diff': [{'source': 'model_contract', 'model': {'name': 'model.json', 'sha256': expected},
                             'defects': [*defects, wiring]}]}


def device_ready(spec):
    """The supplied device answers, healthy, with the session and binding the run recorded; otherwise the stage
    stops for the operator before any worker or dispatch."""
    from .device_client import open_device, DeviceUnavailable
    held = spec.get('_device') or {}
    status = open_device(spec['device']).status()
    if not isinstance(status, dict) or status.get('session_id') != held.get('session_id') or status.get('binding') != held.get('binding'):
        raise DeviceUnavailable('Device session changed; attach a verified device')
    if status.get('healthy') is not True:
        raise DeviceUnavailable('Device provider unavailable: the supplied device is not healthy')
