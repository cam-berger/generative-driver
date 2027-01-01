"""What a finished stage hands on, as the configurator observed it.

A worker's report is a claim. A file it names counts only with the bytes the configurator hashed itself, a package only
when a tool call of the stage built or checked those bytes, and a probe record only when the run's record of its tool
calls holds it. A check that fails is a note, and the stage hands on what was observed. The run stops only when recorded
bytes have changed, a supplied device was lost or a check could not run. A stage on a supplied device is read by
`supplied.stages`, and the evidence its device gave is added here (split-configurator, in `.scratch/resolved.md`)."""
import json
from pathlib import Path
import re

from . import device_evidence, dispatch_outcome, firmware_reading, tool_process, unfinished_round, verdict
from .emitted_package import (emit_builds, emit_check_failure, frozen_package, observed_packages, recorded_live_probes,
                              verified_by)
from .integrity import digest


def check_stage(store, kit, spec, stage, run_dir, workspace, report, accepted, assignment):
    """The files a finished stage hands on, with the checks and notes on them, or a `stop` that names its category
    and reason. `spec` is the run's, with what the run loop added for the stage, `report` is what its worker returned
    and `accepted` are the handoffs before it. A check the host could not run raises."""
    if spec.get('device'):
        # Truth-free observation of a supplied run: the stage package's evidence and notes, and for probe and
        # ground the configurator's own device evidence and diff. No evaluator runs and nothing is graded.
        from .supplied.stages import observe_stage, stage_options
        options = stage_options(spec)
        lost = _device_lost(store, run_dir.name, assignment)
        if lost:
            return lost
        device = {}
        mine = []
        if stage in ('probe', 'ground'):
            mine = store.finished(run_dir.name, assignment)
            device = device_evidence.observe_device(kit, stage, assignment, mine, accepted,
                                                    run_dir, workspace)
            if device.get('stop'):
                return device
        options.update(assignment_id=assignment['id'], observed_records=device.get('artifacts', []))
        if stage == 'emit':
            # The packages it saw emit_package build in this assignment, by the hash it recorded when the tool
            # returned: the only bytes the emit of a supplied run may hand on. With them, the live probe records
            # of the run, against which the emit check says how it verified one.
            options.update(emit_builds=emit_builds(store.finished(run_dir.name, assignment)),
                           live_probes=recorded_live_probes(store.finished(run_dir.name)))
        checked = observe_stage(stage, run_dir, workspace, report, accepted, options,
                                firmware=spec['firmware'], mission=spec['mission'])
        if checked.get('stop') or not device:
            return checked
        from .supplied.instrument_evidence import discrepancies
        device['device_diff'].extend(discrepancies(spec['mission'], assignment, mine))
        checks, notes = [*checked['checks'], *device['checks']], checked.get('notes') or {}
        return {**checked, 'artifacts': list(dict.fromkeys([*checked['artifacts'], *device['artifacts']])),
                'checks': checks, 'notes': {'checks': checks, 'records': device['records'], **device['notes'],
                                            'dropped_artifacts': [*notes.get('dropped_artifacts', []), *device['dropped']]},
                **({'device_diff': device['device_diff']} if device['device_diff'] else {})}
    # Generic checks use only run evidence. Failures become notes and the stage hands off what was
    # observed; only a recorded or observed hash that changed stops the run.
    def handed(selected, checks, dropped=(), scope='Observed tool outputs and executable artifact contracts; '
               'physical meaning requires independent ground evidence', diff=None, records=(), notes=None):
        return {'ok':True,'artifacts':list(dict.fromkeys(selected)),'checks':checks,
                'notes':{'checks':checks,'dropped_artifacts':list(dropped),'records':list(records),**(notes or {})},
                'validation_scope':scope, **({'device_diff':diff} if diff else {})}
    def changed(reason):
        return {'stop':{'category':'integrity','reason':reason}}
    if stage == 'interpret':
        # A model that names an operation behind an intact seal is handed off whether or not it validates; its
        # validation is a note. Only a changed or unverifiable seal stops.
        from .toolkit import call_tool
        prepared = assignment.get('collection')
        if not prepared:
            return handed([], [{'name':'sealed_model_collection','passed':False,'reason':'No pinned interpretation preparation record'}])
        result = kit.check(call_tool, run_dir.name, stage, 'interpret_collect', {
            'run_dir':prepared['run_dir'],'expected_seal_sha256':prepared['expected_seal_sha256']})
        reason = result.get('reason') or result.get('error')
        if not result.get('ok') and re.search(r'(?i)seal|changed|differ', str(result.get('reason') or '')):
            return changed('Sealed interpretation evidence changed or is unverifiable: ' + str(reason))
        model = Path(prepared['model_dir'])
        intact = bool(result.get('ok') or result.get('sealed_inputs_unchanged') is True)
        left = (unfinished_round.observed(model) if intact else None) or {}
        present = intact and not left
        validation = kit.check(call_tool, run_dir.name, stage, 'model_validate',
                               {'run_dir':str(workspace/'checks'),'model_dir':str(model)}) if present else {}
        return handed([str(model)] if present else [], [
            {'name':'sealed_model_collection','passed':bool(result.get('ok')),**({} if result.get('ok') else {'reason':reason})},
            {'name':'executable_model_contract','passed':bool(validation.get('ok')),
             **({'defects':validation['defects']} if validation.get('defects') else {}),
             **({'reason':validation['error']} if validation.get('unfinished') else {}),
             **({} if present else {'reason':'model.json names no operation' if left.get('dropped') else
                                    'No model.json to validate'})}],
            left.get('dropped', ()), diff=left.get('device_diff'), notes=left.get('notes'),
            scope='Sealed-input integrity and executable model contract; meaning requires probe and independent ground evidence')
    report = report if isinstance(report, dict) else {}
    paths, dropped, named = [], [], []
    for artifact in report.get('artifacts') if isinstance(report.get('artifacts'), list) else []:
        # Worker artifacts are claims: the configurator hashes the bytes itself and drops mismatches.
        raw = artifact.get('path') if isinstance(artifact, dict) else None
        if not isinstance(raw, str):
            continue
        path = Path(raw) if Path(raw).is_absolute() else workspace / raw
        if not path.resolve().is_relative_to(workspace):
            dropped.append({'path':raw,'reason':'Reported artifact is outside the assigned workspace'})
            continue
        if stage == 'emit':
            # An emit report names which package it means; the configurator's own record supplies its hash.
            named.append(path.resolve())
            continue
        try:
            observed_hash = digest(path)
        except (OSError, ValueError) as error:
            dropped.append({'path':raw,'reason':'Reported artifact is unreadable: '+str(error)})
            continue
        if observed_hash != artifact.get('sha256'):
            dropped.append({'path':raw,'reason':'Worker artifact hash disagrees with observed bytes'})
            continue
        paths.append(path.resolve())
    mine = store.finished(run_dir.name, assignment)
    observed = [event for event in mine if event.get('ok')]
    def unchanged(raw, expected):
        path = Path(raw).resolve()
        try:
            return path.is_relative_to(workspace) and digest(path) == expected
        except (OSError, ValueError):
            return False
    checks, selected = [], []
    def check(name, reason, **evidence):
        checks.append({'name':name,'passed':bool(selected),**({'evidence':selected} if selected else {'reason':reason}),**evidence})
    if stage == 'acquire':
        # The firmware that the configurator read before the worker started (`firmware_reading`).
        firmware = assignment.get('firmware') or {'files': {}}
        moved = firmware_reading.changed(firmware)
        if moved:
            return changed('The firmware that the configurator read changed: ' + moved[0])
        selected.extend(firmware['files'])
        calls = [e for e in observed if e['name'].startswith('acquire_') and e.get('result',{}).get('available')]
        for call in calls:
            for raw, expected in call.get('artifacts',{}).items():
                if not unchanged(raw, expected):
                    return changed('Observed acquisition artifact changed after the tool returned')
                selected.append(str(Path(raw).resolve()))
        check('observed_acquisition_hashes', 'No observed acquisition with verifiable output artifacts',
              **({} if selected else {'unobserved':[str(p) for p in paths]}))
    elif stage in ('probe', 'ground'):
        device = device_evidence.observe_device(kit, stage, assignment, mine, accepted, run_dir, workspace)
        if device.get('stop'):
            return device
        return handed(device['artifacts'], device['checks'], [*dropped, *device['dropped']], diff=device['device_diff'],
                      records=device['records'], notes=device['notes'], **({} if stage == 'probe' else {'scope': 'Observed device tests of the '
                      'model and their differences from it; physical meaning rests on operator observations where given'}))
    elif stage == 'emit':
        from .toolkit import call_tool
        # A package is bytes the configurator observed, as probe records are: those of a package_dir an
        # emit_package of this assignment built, hashed when the tool returned, or of a package an emit_check of
        # this assignment was given, hashed before dispatch. The report may name which (a copy of those bytes
        # elsewhere in the workspace too); without a named package the newest emit_package build is taken. A
        # worker's claimed hash is never used.
        built = emit_builds(observed)
        given = ({(e.get('argument_sha256') or {}).get('package_dir') for e in mine if e['name'] == 'emit_check'}
                 | set(built.values())) - {None}
        candidates, unobserved, gone = observed_packages(
            named, built, given, 'not built by emit_package or given to emit_check through the configurator')
        dropped += gone
        live_probes = recorded_live_probes(store.finished(run_dir.name))
        verified, rejected = [], []
        for package in candidates:
            # The check's own records go outside the worker's workspace, so nothing the worker leaves there can
            # make the configurator's check fail for the host.
            result = kit.check(call_tool, run_dir.name, stage, 'emit_check',
                               {'package_dir':str(package),'run_dir':str(run_dir/'checks'/assignment['id'])})
            # Decision D1: budget exhaustion stops for the operator; timeout, a process ending without a result,
            # or a host fault stops for the host (resumable); MemoryError rejects the package.
            unfinished = result.get('unfinished')
            if unfinished in ('budget', 'cancelled', 'shutdown'):
                return {'stop': {'category': 'operator', 'reason': str(result.get('error'))}}
            if unfinished == 'timeout' or (unfinished == 'raised' and (
                    result.get('unfinished_kind') == tool_process._EXITED
                    or (result.get('unfinished_kind') and dispatch_outcome.read('emit_check', {
                        'ok': False, 'error': str(result['unfinished_kind']) + ': ' + str(result.get('error')),
                        '_exit': 1}).host_fault))):
                raise RuntimeError('emit_check could not run on this host for ' + package.name + ': '
                                   + str(result.get('error')))
            if not unfinished and dispatch_outcome.read('emit_check', result).host_fault:
                # The host could not run the check, which says nothing about the package: stop for the host
                # (resumable) rather than reject the package.
                raise RuntimeError('emit_check could not run on this host for ' + package.name + ': '
                                   + str(result.get('error')))
            replayed=result.get('replay_status')=='passed'
            if result.get('ok') and result.get('_exit',0)==0 and result.get('integrity_ok') and replayed:
                selected.append(str(package))
                verified.append(verified_by(package, result, live_probes))
            else:
                why = emit_check_failure(result)
                rejected.append({'package': package.name, 'reason': why})
                dropped.append({'path': str(package), 'reason': 'emit_check did not pass: ' + why})
        check('package_integrity_and_replay', 'No independently checked emitted package', candidates=len(candidates),
              **({'verified_by': verified} if verified else {}), **({'rejected': rejected} if rejected else {}),
              **({'not_handed_off': unobserved} if unobserved else {}))
    elif stage == 'reuse':
        # This attempt's live operations, judged by the final verdict's rule for the package it received.
        package = next(({'path':raw,'sha256':sha} for raw, sha in (assignment.get('inputs') or {}).items()
                        if (Path(raw) / 'manifest.json').is_file()), None)
        operations, live = verdict.fresh_reuse(
            frozen_package(package) if package else None, mine, store.started(run_dir.name, assignment),
            spec.get('effects'),
            verdict.why_unreachable(assignment.get('binding'), store.binding_state(run_dir.name),
                                    spec.get('effects')))
        executed = operations['passed'] is True
        selected = [str(p) for p in paths] if executed else []
        checks.append({'name':'fresh_package_execution','passed':operations['passed'],
                       'operations':operations['operations'],
                       'basis':"The final verdict's rule for fresh reuse, over this attempt's live operations",
                       **({'evidence':selected} if executed else
                          {'reason':'; '.join(d['reason'] for d in live) or 'No live operation of the package'})})
    return handed(selected, checks, dropped)


def _device_lost(store, run_id, assignment):
    """A stop for the operator when the supplied device failed this assignment's live calls: before a call (it was
    refused, nothing was dispatched) or after one (its result stands)."""
    with store.db() as db:
        rows = db.execute("SELECT payload FROM events WHERE run_id=? AND kind='device.unavailable' ORDER BY seq", (run_id,)).fetchall()
    lost = [event for event in (json.loads(row['payload']) for row in rows) if event.get('assignment_id') == assignment['id']]
    if not lost:
        return None
    first = lost[0]
    return {'stop': {'category': 'operator', 'reason': 'Device control lost after a dispatched call: ' + first['reason']
                     if first['phase'] == 'after' else first['reason'] + '; nothing was dispatched'}}
