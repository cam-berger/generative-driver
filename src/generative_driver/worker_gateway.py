"""What answers the tool calls of a run's worker.

A worker names a tool of its assignment and gives the tool's arguments. The connection to the device, the effect grants,
the output directory and the copy of the model that runs are the configurator's: a call that names one of them, or that
needs a grant the operator did not give, is refused before anything is dispatched. A call that goes on is recorded when
it starts and when it ends (`dispatch_record`), so one whose outcome is unknown leaves its effect uncertain. Calls of
the tools generated from a package go on to `device_access` (split-configurator, in `.scratch/resolved.md`)."""
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile

from . import device_evidence, device_recovery, dispatch_record, service_log, tool_process
from .device_access import is_serial_binding
from .emitted_package import request_digest
from .integrity import digest

# Tools whose `address` and `serial_number` select a USB device (vid:pid and serial). The configurator owns that
# selection as it owns the serial port: a worker names a transport, and only the operator's bound identity is read.
USB_SELECTING = ('acquire_classify', 'acquire_selfdescription')
# The tool that imports a document passed with the run reads only the acquire workspace's inputs folder, which the
# configurator names: a worker names a file in it (07-B1).
DOCUMENT_IMPORT = 'acquire_document'
BEHAVIOUR_STATUS = 'behaviour_status'


class WorkerGateway:
    """Answers the calls of the workers of every run. The controller holds a run's operation lock around each call, so a
    run has one call at a time in here."""
    def __init__(self, store, kit, record, device_access, stage_workers, log, home):
        self.store, self.kit, self.dispatch_record, self.device_access = store, kit, record, device_access
        self._stage_workers, self.log, self.home = stage_workers, log, home

    def call(self, method, params, run, expires=None):
        """The reply to one call of a worker: `tools` and `mcp_tools` list the tools of its assignment, `tool` and
        `mcp_tool` run one. `run` is the row of its run, and `expires` when the call must have been answered. A refusal
        before dispatch is recorded so that stage's notes can name it."""
        marker = {'expires': expires}
        calling = method in ('tool', 'mcp_tool')
        try:
            with service_log.running(self.log, run['id'], run['stage']):
                return self._dispatch(method, params, run, marker)
        except Exception as error:
            if calling and 'assignment' in marker and 'dispatched' not in marker:
                # A refusal the runtime owns (no port matches the bound device) names its fault.
                fault = getattr(error, 'fault', None)
                self.store.event(run['id'], 'tool.refused', {'stage': marker['assignment']['stage'],
                    'assignment_id': marker['assignment']['id'], 'name': params.get('name'), 'reason': str(error),
                    **({'fault': fault} if fault in ('operator', 'host') else {}), 'actor': 'worker'})
                self.log.replied(error, method=method, run_id=run['id'], stage=marker['assignment']['stage'],
                                 tool=params.get('name'))
            elif calling and 'dispatched' in marker:
                reply = self._abandoned(run, marker, params.get('name'), error)
                if self.kit.for_service:
                    # Only the service answers a worker. Any other caller gets the exception, as it always did.
                    return reply
            raise
        finally:
            if calling:
                # The call's end is a sign of life too, as its arrival was.
                self._stage_workers.called(run['id'], params.get('assignment_id'))
            if 'snapshot' in marker:
                shutil.rmtree(marker['snapshot'], ignore_errors=True)

    def _dispatch(self, method, params, run, marker):
        from .toolkit import list_tools, call_tool
        if self.kit.closing():
            raise ValueError('Configurator is stopping; no new tools may be dispatched')
        with self.store.db() as db:
            assigned = db.execute('SELECT * FROM assignments WHERE id=? AND run_id=?',
                                  (params.get('assignment_id'), run['id'])).fetchone()
        if not assigned or assigned['state'] != 'active' or run['status'] != 'running' or run['cancelled']:
            raise ValueError('Worker assignment is inactive or unknown')
        assignment = json.loads(assigned['payload'])
        with self.store.db() as db:
            saved=db.execute('SELECT payload FROM progress WHERE run_id=?',(run['id'],)).fetchone()
        progress=json.loads(saved['payload']) if saved else {}
        if assignment['stage'] != run['stage'] or assignment.get('revision',0) != progress.get('revision',0):
            raise ValueError('Worker assignment is inactive after stage or revision change')
        marker['assignment'] = assignment
        spec = json.loads(run['spec'])
        if assignment.get('device_mcp'):
            return self.device_access.worker_tool(method, params, run, assignment, marker=marker)
        if method in ('mcp_tool', 'mcp_tools'):
            raise ValueError('No generated MCP gateway assigned')
        conditions = ((spec.get('device') or {}).get('development_conditions') or {}).get('conditions', []) \
            if assignment['stage'] in ('probe', 'ground') else []
        condition_ids = [condition['id'] for condition in conditions]
        allowed=assignment['allowed_tools']
        contracts = [copy.deepcopy(t) for t in list_tools() if t['name'] in allowed]
        for contract in contracts:
            schema = contract['inputSchema']
            if condition_ids and contract['name'] in ('interface_execute', 'probe_run'):
                schema['properties']['condition_id'] = {'type': 'string', 'enum': condition_ids,
                    'description': 'Select a fixed public development source before this live call. It does not '
                                   'acquire a sample. Compare a new acquisition with its instrument observation; '
                                   'omit to retain the current source.'}
            owned = ('run_dir','binding','allow_effects','bus_url','port','allow_reset')
            if contract['name'] in USB_SELECTING:
                owned += ('address', 'serial_number')
            if contract['name'] == DOCUMENT_IMPORT:
                owned += ('inputs_dir',)
            if contract['name'] == 'acquire_classify' and assignment.get('firmware'):
                owned += ('flash_backend',)
            if contract['name'] == BEHAVIOUR_STATUS:
                owned += ('model_dir',)
            for bound in owned:
                schema.get('properties', {}).pop(bound, None)
                if bound in schema.get('required', []):
                    schema['required'].remove(bound)
        replaceable = device_recovery.TOOL in allowed
        if replaceable:
            # The configurator's own tool: no tool of the kit stands behind it.
            contracts.append(device_recovery.definition())
        if method == 'tools':
            return {'ok': True, 'tools': contracts}
        name = params.get('name')
        if name not in [c['name'] for c in contracts]:
            raise ValueError('Tool is not assigned to this worker')
        arguments = dict(params.get('arguments', {}))
        if name == device_recovery.TOOL:
            return self.device_access.replace_device(run, assignment, arguments, marker)
        condition_requested = 'condition_id' in arguments
        condition_id = arguments.pop('condition_id', None)
        if condition_requested and (name not in ('interface_execute', 'probe_run') or arguments.get('replay')
                or not isinstance(condition_id, str) or condition_id not in condition_ids):
            raise ValueError('Select a catalog condition only for a live sampled-sensor probe or ground call')
        if {'run_dir','binding','allow_effects','bus_url','allow_reset','port'} & arguments.keys():
            raise ValueError('Connection, output directory and effect grants are configurator-owned')
        if name in USB_SELECTING and {'address', 'serial_number'} & arguments.keys():
            raise ValueError('USB device selection is configurator-owned: a worker names a transport, never a device')
        if name == DOCUMENT_IMPORT and 'inputs_dir' in arguments:
            raise ValueError('The inputs folder is configurator-owned: a worker names a file in it, never a folder')
        # The configurator read the firmware sources that the run lists, so this tool reads no flash of its own.
        reads_flash = name == 'acquire_classify' and not assignment.get('firmware')
        if name == 'acquire_classify' and not reads_flash and arguments.get('flash_backend') is not None:
            raise ValueError('The configurator read the firmware sources of this run; acquire_classify reads no flash')
        if name == BEHAVIOUR_STATUS:
            # The ledger is of the assigned model, as the configurator hashed it: a worker names no other.
            if arguments:
                raise ValueError('behaviour_status takes no arguments: the configurator names the assigned model')
            arguments['model_dir'] = next((raw for raw in assignment.get('inputs') or {}
                                           if (Path(raw) / 'model.json').is_file()), None)
            if arguments['model_dir'] is None:
                raise ValueError('No model is assigned to this stage, so there is no behaviour ledger')
        workspace = Path(assignment['workspace'])
        from .toolkit import _PATH_ARGUMENTS
        for key in _PATH_ARGUMENTS & arguments.keys():
            value = arguments[key]
            if value is None:
                continue
            # A worker runs in its stage workspace, so a relative path names a place there, never one under the
            # configurator's working directory; the tool is given the absolute path.
            relative = not Path(value).is_absolute()
            path = (workspace / value if relative else Path(value)).resolve()
            if not path.is_relative_to(workspace):
                raise ValueError('Tool path is outside this stage workspace: ' + key)
            if relative:
                arguments[key] = str(path)
        if 'inputs' in arguments:
            if not isinstance(arguments['inputs'],dict) or any(not isinstance(p,str) or not Path(p).is_absolute() or not Path(p).resolve().is_relative_to(workspace) for p in arguments['inputs'].values()):
                raise ValueError('Every tool input must be inside this stage workspace')
        status = name == BEHAVIOUR_STATUS
        if (status or (name in ('probe_run', 'interface_execute') and not arguments.get('replay'))) \
                and arguments.get('model_dir') is not None:
            # The gateway reads the model to classify, validate and hash the dispatch, and the tool reads it again. Both
            # read the configurator's copy, outside the workspace, so a model the worker rewrites meanwhile never runs.
            snapshots = self.home / 'runs' / run['id'] / 'snapshots'; snapshots.mkdir(parents=True, exist_ok=True)
            marker['snapshot'] = Path(tempfile.mkdtemp(dir=snapshots))
            copied, source = marker['snapshot'] / 'model', arguments['model_dir']
            try:
                _copy_model(source, copied)
            except OSError as error:
                raise ValueError('The configurator cannot copy model_dir to dispatch it; nothing was dispatched: '
                                 + type(error).__name__ + ': ' + str(error)) from None
            if status:
                # The marks are of the bytes the configurator hashed, so the ledger is read from a copy that is still
                # those bytes: a row edited in the workspace, before or during the call, has no mark.
                try:
                    assigned = digest(copied) == assignment['inputs'][source]
                except (OSError, ValueError):
                    assigned = False
                if not assigned:
                    raise ValueError('The model in the workspace is not the one assigned, so it has no ledger. '
                                     'Restore the assigned model.json and behaviour.json')
            arguments['model_dir'] = str(copied)
        binding = assignment.get('binding') or {}
        selfdescribing = name == 'acquire_selfdescription' or (name == 'acquire_classify' and arguments.get('transports') is not None)
        if selfdescribing:
            # A USB transport reads only the device the operator bound, by its vendor/product identity.
            if not (type(binding.get('vendor_id')) is int and type(binding.get('product_id')) is int):
                raise ValueError('No operator-owned USB device identity is bound to this stage; a USB transport reads '
                                 'only the bound device')
            arguments['address'] = '%04x:%04x' % (binding['vendor_id'], binding['product_id'])
            if isinstance(binding.get('serial_number'), str) and binding['serial_number']:
                arguments['serial_number'] = binding['serial_number']
        serial_binding = is_serial_binding(binding)
        # A USB identity can also identify a serial adapter, but an explicit descriptor request never opens its port.
        serial_tool = name in ('acquire_serial_listen','acquire_flash') or (
            reads_flash and serial_binding and not selfdescribing)
        model_tool = name in ('probe_run','interface_execute') and not arguments.get('replay')
        if model_tool and arguments.get('model_dir') is not None:
            # Before anything is read from the model: its channel, its effects or the grants they need.
            _refuse_unknown_format(device_evidence.model_json(Path(arguments['model_dir']) / 'model.json'))
        if name in ('acquire_serial_listen','acquire_flash') and not serial_binding:
            raise ValueError('No operator-owned serial binding for this stage')
        if serial_binding and (serial_tool or model_tool):
            model_channel = _model_channel(arguments) if model_tool else None
            granted = 'reset' in assignment['effects']
            state = self.store.binding_state(run['id'])
            # A USB identity may name a native USB device whose transport never opens a serial port.
            # Keep any reset already observed on this binding subject to the grant checks below.
            usb_connection = (isinstance(model_channel, dict) and model_channel.get('type') == 'usb'
                              and 'port' not in binding)
            if name != 'acquire_serial_listen' and not usb_connection and not state['listened'] and not granted:
                raise ValueError('Listen to the bound serial device first, or supply a reset grant')
            if state['resets_on_open'] and not granted:
                raise ValueError('The bound device resets when opened; this connection requires a reset grant')
            if model_channel is not None and state['resets_on_open'] and not model_channel.get('resets_on_open'):
                if model_channel.get('type') == 'uart':
                    raise ValueError('The model omits resets_on_open although this run observed the device reset on open')
                raise ValueError('The model channel is not declared as resetting although this run observed the device reset on open')
            if serial_tool:
                from interface_runtime.transports import resolve_serial_port
                arguments['port'] = resolve_serial_port(binding)
                if name != 'acquire_serial_listen':
                    arguments['allow_reset'] = granted
        # A device-first worker's records stay outside its workspace, so they never enter the model it hands on.
        records = Path(assignment['device_first']['records']) if assignment.get('device_first') else None
        arguments['run_dir'] = str(records or workspace / 'tools')
        if name == DOCUMENT_IMPORT:
            arguments['inputs_dir'] = str(workspace / 'inputs')
        if name == 'acquire_classify' and isinstance(binding.get('url'), str) and binding['url'].lower().startswith('ftdi://'):
            # The operator's bridge is the only bus a worker's acquisition walks, as the bound port is the only serial
            # endpoint: a worker's own bus_url is refused above.
            arguments['bus_url'] = binding['url']
        connected = name in ('probe_run', 'interface_execute') and not arguments.get('replay')
        if connected:
            if not assignment.get('binding'):
                raise ValueError('No operator-owned device binding for this stage')
            arguments['binding'] = assignment['binding']
            arguments['allow_effects'] = assignment['effects']
        effects=operation_effects(arguments) if connected else set()
        if connected and records:
            # Device-first interpretation runs only operations declared read, whatever the run's grants (07-B7).
            from . import device_first
            refused = device_first.refusal(device_evidence.model_json(Path(arguments['model_dir']) / 'model.json'),
                                           arguments.get('operation'), effects)
            if refused:
                raise ValueError(refused)
        if effects-{'read'}-set(assignment['effects']):
            raise ValueError('Operation requires an effect grant the operator has not supplied')
        request = None
        if dispatch_record.marks(effects) and name in ('probe_run','interface_execute'):
            # Refused here, never marked uncertain: the runtime would refuse it before opening the device.
            _refuse_invalid_model(arguments['model_dir'])
            model = device_evidence.model_json(Path(arguments['model_dir']) / 'model.json')
            request = request_digest(model['operations'][arguments['operation']], arguments.get('parameters'))
        device = invoke = None
        if connected and spec.get('device'):
            # A device the client supplies. Everything refusable is checked before the dispatch is marked: the
            # binding is the one the run recorded.
            from .device_client import open_device
            if arguments['binding'] != (progress.get('device') or {}).get('binding'):
                raise ValueError('Assigned binding differs from the supplied device')
            invoke = lambda: call_tool(name, arguments)
            device = open_device(spec['device'])
        # Facts the device diff rests on, recorded by the configurator, never taken from the worker: whether it
        # supplied the device connection (a replay gets none), and the content of every evidence path the tool reads.
        facts = {'connected': connected, 'argument_sha256': device_evidence.argument_digests(arguments),
                 **({'device_session_id': (progress.get('device') or {}).get('session_id'),
                     'operation': arguments.get('operation'), 'parameters': copy.deepcopy(arguments.get('parameters', {}))}
                    if device is not None else {}),
                 **({'condition_id': condition_id} if condition_requested else {})}
        # A generic run's kit tool runs in a child process within the call's limits, when the service turned that on.
        kit_tool = device is None
        limits = self.kit.limits(run['id'], spec, run['created'], marker['expires']) if kit_tool else None
        def in_time(db):
            passed = limits.passed() if limits is not None else None
            if passed:
                # Refused, never started: nothing is marked, so the call leaves no uncertain effect.
                late = "The run's budget ran out" if passed == 'budget' else "The call's deadline passed"
                raise ValueError(late + ' before it was dispatched; nothing was dispatched')
        # The record checks the assignment again where the dispatch is marked: one whose stage was accepted, superseded
        # or left since the call arrived dispatches nothing, so no call runs outside the stage that observes it.
        # The facts go on the start too: a dispatch that raises before it finishes is still known to the verdict.
        dispatch_id = self.dispatch_record.begin(run['id'], kind='run', name=name, actor='worker', effects=effects,
            stage=assignment['stage'], assignment_id=assignment['id'], facts=facts, condition=condition_requested,
            request=request, before_mark=in_time,
            resolves=device_recovery.resolves(self.dispatch_record, run['id'], assignment) if replaceable else None)
        marker.update(dispatched=dispatch_id)
        undispatched = False
        if device is not None:
            result, undispatched = self.device_access.device_call(run, assignment, name, arguments, device, invoke,
                condition_id=condition_id, expected_session_id=(progress.get('device') or {}).get('session_id'))
        else:
            result = self.kit.call(call_tool, name, arguments, run_id=run['id'], stage=assignment['stage'],
                                   limits=limits)
        if name == BEHAVIOUR_STATUS and isinstance(result.get('behaviour'), dict):
            # The marks are the configurator's: those the latest handoff left for this model and table, then those of
            # this assignment's device calls so far.
            accepted = self.store.accepted(run['id'])
            result = {**result, 'behaviour': device_evidence.marked(
                result['behaviour'], self.store.finished(run['id'], assignment), assignment, accepted)}
        observed_artifacts = {}
        kept = [workspace, *([records.resolve()] if records else [])]
        for key in ('artifact','provenance','pages','pages_dir','manifest','package_dir','probe','model_dir','transcript'):
            raw = result.get(key)
            if isinstance(raw,str) and Path(raw).is_absolute():
                path = Path(raw).resolve()
                if any(path.is_relative_to(folder) for folder in kept) and path.exists():
                    observed_artifacts[str(path)] = digest(path)
        for raw in result.get('artifacts', []) if isinstance(result.get('artifacts'), list) else []:
            if isinstance(raw, str) and Path(raw).is_absolute():
                path = Path(raw).resolve()
                if any(path.is_relative_to(folder) for folder in kept) and path.exists():
                    observed_artifacts[str(path)] = digest(path)
        self.dispatch_record.finish(run['id'], dispatch_id, result, kind='run', name=name, actor='worker',
            undispatched=undispatched, stage=assignment['stage'], assignment_id=assignment['id'], facts=facts,
            request=request, artifacts=observed_artifacts)
        return result

    def _abandoned(self, run, marker, name, error):
        """Record a dispatched gateway call that ended without a result as `tool.abandoned`, never as finished, and
        return the reply its worker gets. `error` is what ended it: `tool_process.Unfinished` when the service stopped
        its process or the process returned nothing, or the exception it raised inside the configurator. Its outcome is
        unknown, so the effect recorded as pending when it was dispatched stays uncertain until the operator confirms
        it."""
        assignment = marker['assignment']
        unfinished = error if isinstance(error, tool_process.Unfinished) else tool_process.Unfinished(
            name, 'raised', type(error).__name__, str(error))
        if unfinished is error:
            self.log.abandoned(unfinished, run_id=run['id'], stage=assignment['stage'])
        else:
            self.log.error(error, tool=name, run_id=run['id'], stage=assignment['stage'])
        pending = self.dispatch_record.abandon(
            run['id'], marker['dispatched'], name=name, actor='worker', reason=unfinished.reason,
            stage=assignment['stage'], assignment_id=assignment['id'],
            error=(unfinished.kind, unfinished.message) if unfinished.reason == 'raised' else None)
        return {'ok': False, 'abandoned': unfinished.reason, 'reason': str(unfinished),
                **({'uncertain_effect': True} if pending else {})}


def _model_channel(arguments):
    return device_evidence.model_json(Path(arguments['model_dir']) / 'model.json').get('channel', {})


def operation_effects(arguments):
    """Read the declared effects of the operation before opening an operator-owned binding."""
    operations = device_evidence.model_json(Path(arguments['model_dir']) / 'model.json').get('operations', {})
    if arguments.get('operation') not in operations:
        raise ValueError('Select existing named operations before device dispatch')
    return {operations[arguments['operation']].get('effect', 'actuate')}


def _copy_model(source, target):
    """Copy a model directory for one dispatch, so its digest still names the source. A symlink would read the worker's
    file again, so it is refused, as `digest` refuses one."""
    shutil.copytree(source, target, symlinks=True)
    for folder, folders, files in os.walk(target):
        if any(os.path.islink(os.path.join(folder, item)) for item in (*folders, *files)):
            raise ValueError('model_dir holds a symlink, which the configurator does not copy; nothing was dispatched')


def _refuse_unknown_format(model):
    """Refuse a device call whose model has a schema the installed runtime does not know, naming the schema found.

    A model is data the runtime executes (docs/adr/0010-a-package-is-data-in-one-format.md). The gateway asks this
    before it classifies the call by the model's effects, so a model of another format is refused whatever the run
    grants: the tool never starts, and nothing is marked uncertain.
    """
    from interface_runtime.engine import READS, format_refusal
    if format_refusal(model) is not None:
        found = model.get('schema') if isinstance(model, dict) else None
        raise ValueError('The model format is not one the runtime knows (it reads ' + READS + '), so it would refuse '
                         'it before opening the device; nothing was dispatched: ' + repr(found)[:120])


def _refuse_invalid_model(model_dir):
    """Refuse unreadable, structurally invalid or contradictory candidates before managed dispatch.

    Use the runtime's strict bounded reader, then candidate response checks. The gateway
    does this before marking a write uncertain, so a refusal leaves no effect to reconcile.
    Raw bounded execution remains separate from candidate admission.
    """
    from interface_runtime.engine import validate_model
    try:
        model = device_evidence.model_json(Path(model_dir) / 'model.json')
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError('The runtime cannot load model.json, so it would refuse it before opening the device; nothing '
                         'was dispatched: ' + type(error).__name__ + ': ' + str(error)) from None
    checked = validate_model(model)
    if not checked['ok']:
        raise ValueError('The model fails validation, so the runtime would refuse it before opening the device; '
                         'nothing was dispatched: ' + str(checked['defects']))
