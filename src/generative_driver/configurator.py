"""The configurator: it starts runs, takes each through its six stages, stops and resumes it, and answers its clients.

Worker statements, accepted evidence and verdicts stay distinct. What a start asks for, what a stage's worker is given,
what answers its tool calls, what the stage hands on and what the tool says of the driver are each decided in a module
of their own (`start_request`, `stage_preparation`, `worker_gateway`, `stage_check`, `verdict`), from the records in
`run_store`. What is left here is the life of a run: the order of its stages, its budget, its cancel and its leases
(split-configurator, in `.scratch/resolved.md`)."""
import hashlib
import hmac
import json
from pathlib import Path
import shutil
import threading
import time
import uuid
import sys
import copy
import math
import re
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

from .setup import SUPPORTED_EXECUTORS
from .agents import StageRequest, execute, reported_version
from . import (debug_probe, device_evidence, dispatch_record, handoffs, run_status, service_log, stage_check,
               stage_preparation, start_request, tool_process, unfinished_round, verdict, warning_repair)
from .service_log import LOG_NAME, ServiceLog
from .device_access import DeviceAccess, SafetyError, binding_identity, lease_key
from .integrity import IntegrityError, digest
from .verdict_labels import verdict_reason as _verdict_reason
# The client interface defines the protocol's label, the rules of a posted verdict and the driver it must name.
from .client_interface import PROTOCOL, frozen_driver, verdict_errors
from .run_store import (FINAL, STAGES, TERMINAL, RunStore, final_verdict, has_terminal_final_failure,
                        json_text)
from .worker_gateway import WorkerGateway


# A run on a supplied device is observed without truth: it completes awaiting its client's verdict after the run.
PENDING = 'Frozen driver awaits independent evaluation'


class _RuntimeAsked:
    """A run's worker command asked for `--version` in a thread of its own, beside the first worker the run launches,
    so that no worker is held back for the answer. `record` gets the version and the reason there is none. With no
    configuration nothing is asked and there is no version."""

    def __init__(self, config, record):
        self._stop, self._version, self._thread = threading.Event(), None, None
        if config is not None:
            self._thread = threading.Thread(target=self._ask, args=(config, record), daemon=True)
            self._thread.start()

    def _ask(self, config, record):
        try:
            version, reason = reported_version(config, self._stop)
        except OSError as error:
            version, reason = None, 'The configured command could not be asked for its version: ' + type(error).__name__
        if not self._stop.is_set():
            self._version = version
            record(version, reason)

    def version(self, cancel):
        """The version the command reported, or None. An answer still to come is waited for, within the bound the
        asking has, so that a worker which ended first is recorded with it. Once `cancel` is set, before the wait or
        during it, the asking is ended instead and a command that had not answered has no version."""
        if self._thread is not None:
            while self._thread.is_alive() and not cancel.is_set():
                self._thread.join(.05)
            if self._thread.is_alive():
                self.stop()
        return self._version

    def stop(self):
        """End an asking that is still going, without an answer."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()


@dataclass(frozen=True)
class Outcome:
    """The decision after one worker: advance, revise or stop. Stops name safety, integrity, operator or host."""
    kind: str
    reason: str | None = None
    category: str | None = None
    diff: object = None


_REPORT_FAULTS = ('no_report', 'invalid_report', 'output_limit')
_CHANGED = re.compile(r'(?i)stale|changed|altered|hash')


def _runtime_stop(result):
    """A runtime that could not run, ran out of time or crashed stops; one that ran and reported badly does not."""
    status, cause = result.get('status', 'completed'), result.get('cause')
    if status == 'completed' or cause in _REPORT_FAULTS:
        return None
    host = cause == 'exit_error' or (cause is None and status == 'failed')
    return {'category': 'host' if host else 'operator', 'reason': result.get('reason') or 'Configured runtime ' + str(status)}


def _outcome(stage, result, checked, *, uncertain, repairs, max_repairs):
    """Decide one stage. Worker report status, failed or not_run checks and missing artifacts never stop, and neither
    does anything a stage observation reports beyond its stop: no adapter grades a stage. A difference revises while
    repairs remain: what the device did at probe or ground, or a model that interpretation did not leave."""
    stop = _runtime_stop(result) or checked.get('stop') or (uncertain and {'category': 'safety', 'reason':
        checked.get('reason') or 'Outstanding effect is uncertain; operator reconciliation is required before further execution'})
    if stop:
        return Outcome('stop', stop['reason'], stop['category'])
    diff = checked.get('device_diff') if stage in ('interpret', 'probe', 'ground') else None
    if diff and repairs < max_repairs:
        return Outcome('revise', 'Interpretation left no model' if stage == 'interpret' else
                       'Run evidence contradicts the model', diff=diff)
    return Outcome('advance', 'Repair budget exhausted; continuing with best revision' if diff else None)


UNCERTAIN_AFTER_VERDICT = 'Outstanding effect is uncertain after the final verdict; operator reconciliation is required'
UNCERTAIN_AWAITING = ('Outstanding effect is uncertain after fresh reuse; reconcile it, then resume, and the frozen driver '
                      'awaits its grade')


@contextmanager
def _integrity_checked():
    """Adapter and toolchain ValueErrors about changed bytes or stale evidence are integrity stops."""
    try:
        yield
    except ValueError as error:
        if not isinstance(error, (IntegrityError, SafetyError)) and _CHANGED.search(str(error)):
            raise IntegrityError(str(error)) from error
        raise


class Controller:
    """Public request interface; the daemon owns this object, clients do not.

    The service builds it with `for_service` on. It then runs a generic run's kit tools in child processes with a
    deadline (`tool_process`), and answers a gateway call that ended without a result with the worker's reply. Built
    any other way, as a test builds one, it runs every tool inline, so that a replacement for `toolkit.call_tool`
    takes effect, and what such a call raises still reaches its caller once the call is on record as abandoned."""
    def __init__(self, home, *, for_service=False):
        self.home = Path(home).expanduser().resolve()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.store = RunStore(self.home / 'runs.sqlite3')
        self.log = ServiceLog(self.home / LOG_NAME)
        self._stage_workers = run_status.Workers()
        self._lock = threading.RLock()
        self._workers = {}
        self._operations = {}
        self._inflight = set()
        self._closing = False
        self.kit = tool_process.KitTools(self.store, self.home, self.log, for_service=for_service,
                                         cancel_of=self._cancel_of, closing=lambda: self._closing)
        # What the run loop asks of a stage, with the store and the kit's tools bound once: a test replaces it on one
        # controller and leaves the others alone.
        self._prepare = partial(stage_preparation.prepare, self.store, self.kit)
        self._check = partial(stage_check.check_stage, self.store, self.kit)
        # The record looks `db` and `event` up at each call: a replacement of either on the store takes effect.
        self.dispatch_record = dispatch_record.DispatchRecord(lambda: self.store.db(), self._lock,
                                                              lambda *event: self.store.event(*event))
        with self.store.db() as db:
            for row in db.execute("SELECT * FROM runs WHERE status IN ('queued','running')").fetchall():
                final = final_verdict(db, row['id'])
                if final:
                    # A recorded verdict is never graded again: the run completes from it unless an effect is uncertain.
                    held = bool(row['uncertain'])
                    db.execute('UPDATE runs SET status=?,outcome_category=?,reason=?,updated=? WHERE id=?',
                               ('blocked' if held else 'completed', 'safety' if held else 'completed',
                                UNCERTAIN_AFTER_VERDICT if held else _verdict_reason(final['equivalence']), time.time(), row['id']))
                    db.execute("UPDATE assignments SET state='interrupted' WHERE run_id=? AND state='active'", (row['id'],))
                    self.store.event(row['id'], 'run.recovered', {'final_verdict': True, 'uncertain_effect': held}, db)
                    continue
                if has_terminal_final_failure(db, row['id']):
                    db.execute("UPDATE runs SET status='failed',outcome_category='model',reason=?,updated=? WHERE id=?",
                               ('Frozen final evaluation failed', time.time(), row['id']))
                    db.execute("UPDATE assignments SET state='failed' WHERE run_id=? AND state='active'", (row['id'],))
                    self.store.event(row['id'], 'run.recovered', {'terminal_final_failure': True}, db)
                    continue
                spec = json.loads(row['spec'])
                uncertain = row['uncertain']
                reason = 'Configurator restarted; explicit resume required'
                try:
                    progress = self.store.progress(row['id'], db)
                except ValueError as error:
                    self.log.error(error, step='recover', run_id=row['id'], stage=row['stage'])
                    reason = str(error)
                else:
                    if progress['next_stage'] in ('finalize', None):
                        if spec.get('device') and not uncertain:
                            # A supplied run's finalize only records the tool's own verdict and that the frozen
                            # driver awaits its client's.
                            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)', (row['id'], json_text(
                                {**progress, 'next_stage': None, 'equivalence': 'pending',
                                 'own_verdict': verdict.own_verdict(self.store, self.log, row['id'])})))
                            db.execute("UPDATE runs SET status='completed',outcome_category='completed',reason=?,updated=? WHERE id=?",
                                       (PENDING, time.time(), row['id']))
                            db.execute("UPDATE assignments SET state='interrupted' WHERE run_id=? AND state='active'", (row['id'],))
                            self.store.event(row['id'], 'run.recovered',
                                             {'awaiting_evaluation': True, 'uncertain_effect': False}, db)
                            continue
                db.execute("UPDATE runs SET status='blocked',reason=?,updated=? WHERE id=?",
                           (reason, time.time(),row['id']))
                db.execute("UPDATE assignments SET state='interrupted' WHERE run_id=? AND state='active'", (row['id'],))
                self.store.event(row['id'],'run.recovered',{'uncertain_effect':bool(uncertain)},db)

        self.device_access = DeviceAccess(self)
        self.gateway = WorkerGateway(self.store, self.kit, self.dispatch_record, self.device_access,
                                     self._stage_workers, self.log, self.home)

    def call(self, method, params=None):
        params = params or {}
        if method == 'mcp_cancel':
            return self.device_access.cancel_invocation(params, assignment=True)
        if method.startswith('device_'):
            return self.device_access.control(method, params)
        if method == 'start':
            return self.start(params)
        run_id = params.get('run_id')
        if method == 'status' and run_id is None and 'request_id' in params:
            run_id = self.store.run_of_request(params['request_id'])
        row = self.store.row(run_id)
        if method in ('tool', 'tools', 'mcp_tool', 'mcp_tools'):
            # A call's time counts from here, where its request arrives, through any wait behind another call of its
            # run; its arrival is also a sign of life of the worker that makes it (`status`).
            expires = time.monotonic() + tool_process.LIMIT_SECONDS
            if method in ('tool', 'mcp_tool'):
                self._stage_workers.called(run_id, params.get('assignment_id'))
            with self._lock:
                operation_lock = self._operations.setdefault(run_id,threading.RLock())
            with operation_lock:
                if method in ('tools', 'mcp_tools'):
                    return self.gateway.call(method, params, self.store.row(run_id))
                with self._active_operation(run_id):
                    return self.gateway.call(method, params, self.store.row(run_id), expires)
        if method == 'status':
            with self._lock:
                # Cleanup updates the durable outcome and worker ownership under
                # this lock. Read both together, so that no client takes a run for
                # ended while a worker of it still stops.
                row = self.store.row(run_id)
                stopping = row['status'] in TERMINAL and (run_id in self._workers or run_id in self._inflight)
                out = {'ok': True, **{k: row[k] for k in ('status', 'stage', 'reason', 'created', 'updated', 'outcome_category')},
                       'run_id': run_id, 'uncertain_effect': bool(row['uncertain']), 'stopping': stopping,
                       **({'sealed': True} if row['sealed'] else {})}
            with self.store.db() as db:
                final = final_verdict(db, run_id)
                accepted = self.store.accepted(run_id, db)
                saved = db.execute('SELECT payload FROM progress WHERE run_id=?', (run_id,)).fetchone()
            # The final verdict and the latest notes of each stage; neither is an evaluator stage verdict.
            return {**out, 'equivalence': final['equivalence'] if final else None,
                    'stage_notes': handoffs.stage_notes(accepted),
                    **run_status.added(row, saved['payload'] if saved else None, self._stage_workers.of(run_id),
                                       self.log.path)}
        if method == 'events':
            with self.store.db() as db:
                events = db.execute('SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 500',
                                    (run_id, int(params.get('after', 0)))).fetchall()
            return {'ok': True, 'run_id': run_id,
                    'events': [{'id': e['seq'], 'kind': e['kind'], 'data': json.loads(e['payload']), 'time': e['created']} for e in events],
                    'cursor': events[-1]['seq'] if events else int(params.get('after', 0))}
        if method == 'result':
            out = self.call('status', {'run_id': run_id})
            spec=json.loads(row['spec'])
            config=spec['executor_config']
            with self.store.db() as db:
                seen = db.execute("SELECT payload FROM events WHERE run_id=? AND kind='runtime.observed' "
                                  'ORDER BY seq DESC LIMIT 1', (run_id,)).fetchone()
            seen = json.loads(seen['payload']) if seen else {}
            out.update(scoped_tool_approval=spec.get('scoped_tool_approval'),
                budget_seconds=spec['budget_seconds'],limits={'max_model_repairs':spec.get('max_revisions',2)},
                agent={'runtime':spec['executor'],'model':config.get('model'),
                    'provider':config.get('provider') or ('openai' if spec['executor']=='codex' else None),
                    # `version` is what the start stated; `version_observed` is what the command last reported.
                    'version':config.get('version'),'version_observed':seen.get('version'),
                    'version_reason':seen.get('reason'),
                    'settings':{k:config[k] for k in ('reasoning_effort','max_turns') if k in config}})
            if 'client_record' in spec:
                # Given back as the client sent it; the service reads none of it.
                out['client_record'] = spec['client_record']
            if '_submitted_intent' in spec:
                # The params of the run's `start` as the service received them. A run an earlier version stored
                # without them gives none.
                out['request'] = spec['_submitted_intent']
            with self.store.db() as db:
                for table, key in (('reports', 'worker_reports'), ('handoffs', 'accepted_handoffs'), ('verdicts', 'evaluator_verdicts')):
                    # The final verdict is `equivalence`, apart from evaluator stage verdicts.
                    out[key] = [json.loads(r['payload']) for r in db.execute('SELECT payload FROM ' + table + ' WHERE run_id=?' +
                                (" AND stage!='finalize'" if table == 'verdicts' else '') + ' ORDER BY rowid', (run_id,))]
                recoveries = db.execute("SELECT payload FROM events WHERE run_id=? AND kind='emulator.recovered' ORDER BY seq",(run_id,)).fetchall()
                out['emulator_recoveries'] = [json.loads(r['payload']) for r in recoveries]
                out['emulator_recovery_count'] = len(recoveries)
                saved = db.execute('SELECT payload FROM progress WHERE run_id=?',(run_id,)).fetchone()
                out['progress'] = {key: value for key, value in json.loads(saved['payload']).items()
                    if key != 'maintenance_cycles'} if saved else None
            return out
        if method == 'cancel':
            with self._lock:
                with self.store.db() as db:
                    # A run completed from its final verdict, or completed awaiting the independent evaluation after it,
                    # keeps that status; there is nothing left to cancel.
                    saved = db.execute('SELECT payload FROM progress WHERE run_id=?', (run_id,)).fetchone()
                    awaiting = (db.execute('SELECT status FROM runs WHERE id=?', (run_id,)).fetchone()['status'] == 'completed'
                                and saved is not None and json.loads(saved['payload']).get('equivalence') == 'pending')
                    requested = 0 if awaiting else db.execute("UPDATE runs SET cancelled=1 WHERE id=? AND NOT (status='completed' "
                                           'AND EXISTS(SELECT 1 FROM verdicts WHERE id=?))', (run_id, run_id + FINAL)).rowcount
                if not requested:
                    return self.call('status', {'run_id': run_id})
                worker = self._workers.get(run_id)
                if worker:
                    worker[0].set()
                wait_for_worker = worker is not None and run_id not in self._inflight
                self.store.state(run_id, 'cancelled', 'Cancellation requested; retain outstanding-effect uncertainty')
                if worker is None and run_id not in self._inflight:
                    with self.store.db() as db:
                        current = db.execute('SELECT uncertain FROM runs WHERE id=?', (run_id,)).fetchone()
                        if current and not current['uncertain']:
                            db.execute('DELETE FROM bindings WHERE run_id=?', (run_id,))
            # Worker cleanup acquires _lock. Never join while holding it, and
            # keep cancellation responsive when a device/tool call is in flight.
            if wait_for_worker:
                worker[1].join(timeout=10)
            return self.call('status', {'run_id': run_id})
        if method == 'seal':
            # The mark alone: `status` and `result` show it, and `resume` and `attach_device` refuse the run from
            # here on. Nothing else of the run changes, so the same call again answers the same.
            with self.store.db() as db:
                db.execute('UPDATE runs SET sealed=1 WHERE id=?', (run_id,))
            return {'ok': True, 'run_id': run_id, 'sealed': True}
        if method == 'respond':
            observation = params.get('observation')
            message = params.get('message') or (json_text(observation) if isinstance(observation,dict) and observation
                                                else None)
            resolution = params.get('effect_resolution') or (observation.get('effect_resolution') if isinstance(observation,dict) else None)
            if not isinstance(message,str) or not message.strip():
                raise ValueError('respond requires an operator message')
            with self._lock:
                row = self.store.row(run_id)
                if row['status'] not in TERMINAL or row['status'] == 'completed':
                    raise ValueError('Respond only while the run is stopped')
                if resolution is not None and (run_id in self._inflight or run_id in self._workers):
                    raise ValueError('Previous worker or operation is still stopping; reconcile after it finishes')
                with self.store.db() as db:
                    resolved = {}
                    if resolution is not None:
                        resolved = {'resolved_dispatch_ids': self.dispatch_record.resolve_by_operator(
                            run_id, kind='run', effect_resolution=resolution, observation=observation, db=db)}
                    self.store.event(run_id,'operator.response',{'message':message,'observation':observation,
                                                                 'effect_resolution':resolution,**resolved},db)
            return self.call('status', {'run_id': run_id})
        if method in ('attach_device', 'resume') and self.store.row(run_id)['sealed']:
            # Before anything asks the device, so a stray resume cannot turn a fault into an integrity failure.
            raise ValueError('A sealed run does not resume or take a device: ' + run_id)
        if (method in ('attach_device', 'record_evaluation', 'resume')
                and start_request.earlier_case_run(json.loads(row['spec']))):
            raise ValueError(start_request.EARLIER_CASE_RUN)
        if method == 'attach_device':
            return self._attach_device(run_id, params)
        if method == 'record_evaluation':
            return self._record_evaluation(run_id, params)
        if method == 'resume':
            if row['status'] in ('blocked', 'failed', 'cancelled') and not row['uncertain']:
                saved_executor = json.loads(row['spec']).get('executor', 'codex')
                if saved_executor not in SUPPORTED_EXECUTORS and self.store.progress(run_id)['next_stage'] in STAGES:
                    raise ValueError('The saved run uses an unsupported executor. Start a new run with Codex.')
            self._end_spent_repair(run_id, params)
            self._resume_device(run_id)
            with self._lock:
                row=self.store.row(run_id)
                if self._closing:
                    raise ValueError('Configurator is stopping')
                if run_id in self._workers or run_id in self._inflight:
                    raise ValueError('Previous worker is still stopping')
                if row['status'] not in ('blocked','failed','cancelled'):
                    raise ValueError('Only a stopped incomplete run can resume')
                with self.store.db() as db:
                    if has_terminal_final_failure(db, run_id):
                        raise ValueError('Frozen final evaluation failure is terminal; start a new trial')
                if row['uncertain']:
                    raise ValueError('Outstanding effect is uncertain; operator must respond with confirmed_safe after reconciliation')
                with self.store.db() as db:
                    final = final_verdict(db, run_id)
                if final is not None:
                    # The recorded verdict is never graded again, and completing from it runs no stage and touches no
                    # device: no budget, binding claim or worker. The run's own lease is released as a finished run's is.
                    with self.store.db() as db:
                        db.execute('DELETE FROM bindings WHERE run_id=?', (run_id,))
                        db.execute("UPDATE assignments SET state='superseded' WHERE run_id=? AND state='active'", (run_id,))
                        self.store.event(run_id, 'run.resumed', {'final_verdict': True}, db)
                    self.store.state(run_id, 'completed', _verdict_reason(final['equivalence']), from_verdict=True)
                    return self.call('status', {'run_id': run_id})
                progress = self.store.progress(run_id)
                original_spec=json.loads(row['spec'])
                spec = dict(original_spec)
                # A run stopped after fresh reuse only finalizes: a run without a supplied device computes its verdict
                # from the configurator's records and a supplied run records that its driver awaits its client's
                # verdict. Neither runs a stage or contacts a device, so neither the budget nor the device lease
                # applies.
                finalizing = progress.get('next_stage') in ('finalize', None)
                try:
                    with _integrity_checked():
                        start_request.verify_firmware(spec)
                        # Accepted artifacts, notes.json and the recorded inline notes are all re-hashed.
                        for handoff in self.store.accepted(run_id):
                            handoffs.verify_handoff(handoff)
                except IntegrityError as error:
                    self.log.error(error, method='resume', run_id=run_id)
                    self.store.state(run_id, 'blocked', str(error), outcome_category='integrity')
                    raise
                budget_change=None
                if params.get('budget_seconds') is not None:
                    budget=params['budget_seconds']
                    reason=params.get('budget_reason')
                    if type(budget) not in (int,float) or not 0<budget<=7*86400 or not math.isfinite(budget):
                        raise ValueError('budget_seconds must be finite, positive and no more than seven days')
                    if not isinstance(reason,str) or not reason.strip():
                        raise ValueError('An explicit budget_reason is required when setting a resume budget')
                    if budget<spec['budget_seconds']:
                        raise ValueError('Resume budget_seconds cannot decrease the saved total budget')
                    if budget>spec['budget_seconds']:
                        budget_change={'old_budget_seconds':spec['budget_seconds'],'new_budget_seconds':budget,
                            'extension_seconds':budget-spec['budget_seconds'],'reason':reason.strip(),
                            'old_deadline':row['created']+spec['budget_seconds'],'new_deadline':row['created']+budget}
                        spec['budget_seconds']=budget
                if params.get('scoped_tool_approval') is not None:
                    spec['scoped_tool_approval']=params['scoped_tool_approval']
                    start_request.validate_scoped_approval(spec)
                if not finalizing and time.time() >= row['created'] + spec['budget_seconds']:
                    raise ValueError('Run budget exhausted; supply an explicitly approved larger budget or start a new run')
                with self.store.db() as db:
                    if not finalizing:
                        self._claim_binding(spec.get('binding'),run_id,db)
                        self._claim_probe(spec, run_id, db)
                        # A supplied device is leased again under the binding the run's durable record holds now.
                        self._claim_binding((progress.get('device') or {}).get('binding') if spec.get('device') else None,
                                            run_id, db)
                    if spec!=original_spec:
                        db.execute('UPDATE runs SET spec=? WHERE id=?',(json_text(spec),run_id))
                    if budget_change:
                        self.store.event(run_id,'run.budget_extended',budget_change,db)
                    if spec.get('scoped_tool_approval')!=original_spec.get('scoped_tool_approval'):
                        self.store.event(run_id,'run.authorization',{
                            'scoped_tool_approval':spec['scoped_tool_approval'],
                            'scope':'Assigned tools only; saved binding and effect grants apply'},db)
                    db.execute("UPDATE assignments SET state='superseded' WHERE run_id=? AND state='active'",(run_id,))
                    db.execute("UPDATE runs SET cancelled=0,status='queued',outcome_category='unknown',reason=NULL,updated=? WHERE id=?",(time.time(),run_id))
                    self.store.event(run_id,'run.resumed',{},db)
                self._spawn(run_id)
            return self.call('status',{'run_id':run_id})
        raise ValueError('Unknown method: ' + str(method))

    def start(self, params):
        """Start a run of `params`, or find the run an earlier `start` with the same `request_id` and inputs
        started. The run keeps the params as the request it was started with, which `result` gives back."""
        # The request is compared before reading mutable defaults or resources.
        params = json.loads(json_text(params))
        with self._lock:
            if params.get('request_id'):
                with self.store.db() as db:
                    found = db.execute('SELECT id,spec FROM runs WHERE request_id=?', (params['request_id'],)).fetchone()
                if found:
                    saved = json.loads(found['spec'])
                    if '_submitted_intent' in saved:
                        if json_text(saved['_submitted_intent']) != json_text(params):
                            raise ValueError('request_id was already used with different inputs')
                        return {'ok': True, 'run_id': found['id'], 'duplicate': True}
            return self._start_new(params)

    def _start_new(self, params):
        spec, device = start_request.settled(params, self.home)
        executor, config = spec['executor'], spec['executor_config']
        encoded = json_text(spec)
        with self._lock:
            if self._closing:
                raise ValueError('Configurator is stopping')
            with self.store.db() as db:
                if params.get('request_id'):
                    found = db.execute('SELECT id,spec FROM runs WHERE request_id=?', (params['request_id'],)).fetchone()
                    if found:
                        if {k:v for k,v in json.loads(found['spec']).items() if k != '_submitted_intent'} != {k:v for k,v in spec.items() if k != '_submitted_intent'}:
                            raise ValueError('request_id was already used with different inputs')
                        return {'ok': True, 'run_id': found['id'], 'duplicate': True}
                run_id = 'run-' + uuid.uuid4().hex[:16]
                if executor == 'codex' and not config.get('command'):
                    # Never fall back to whatever program of that name is on PATH: it may be something else entirely.
                    raise ValueError('codex is not configured. Run '
                                     '`generative-driver configure --executor codex --command <path>`.')
                if device and executor == 'replay':
                    config = spec['executor_config'] = start_request.copy_candidate(config, self.home / 'runs' / run_id)
                    encoded = json_text(spec)
                self._claim_binding(spec.get('binding'),run_id,db)
                self._claim_probe(spec, run_id, db)
                if device:
                    self._claim_binding(device['binding'],run_id,db)
                now = time.time()
                db.execute('INSERT INTO runs(id,request_id,spec,status,stage,created,updated) VALUES(?,?,?,?,?,?,?)',
                           (run_id, params.get('request_id'), encoded, 'queued', 'acquire', now, now))
                db.execute('INSERT INTO progress VALUES(?,?)',(run_id,json_text({'revision':0,'next_stage':'acquire',
                    'repairs':0,'feedback':None,'protocol':PROTOCOL,**({'device':device} if device else {})})))
                self.store.event(run_id, 'run.started', {
                    'goal': spec['goal'], 'executor': executor, 'budget_seconds': spec['budget_seconds']}, db)
            self._spawn(run_id)
        return {'ok': True, 'run_id': run_id, 'duplicate': False}

    def _ask_runtime(self, run_id, spec):
        """The run's Codex command, asked for its version now: the answer becomes the run's `runtime.observed` event.
        A run on another runtime asks nothing and records nothing."""
        def record(version, reason):
            try:
                self.store.event(run_id, 'runtime.observed', {'runtime': 'codex', 'version': version, 'reason': reason})
            except Exception as error:
                self.log.error(error, step='runtime_version', run_id=run_id)
        return _RuntimeAsked(spec['executor_config'] if spec['executor'] == 'codex' else None, record)

    def _spawn(self, run_id):
        cancel = threading.Event()
        thread = threading.Thread(target=self._run, args=(run_id, cancel), daemon=True)
        self._workers[run_id] = (cancel, thread)
        try:
            thread.start()
        except BaseException as error:
            self._workers.pop(run_id, None)
            with self.store.db() as db:
                self.store.state(run_id, 'failed', 'Could not start run worker: ' + type(error).__name__ + ': '
                                 + str(error), outcome_category='host', db=db)
                row = db.execute('SELECT uncertain FROM runs WHERE id=?', (run_id,)).fetchone()
                if row and not row['uncertain'] and run_id not in self._inflight:
                    db.execute('DELETE FROM bindings WHERE run_id=?', (run_id,))
            raise

    def _cancel_of(self, run_id):
        """The event that cancels the run's thread, or None while it has none."""
        with self._lock:
            worker = self._workers.get(run_id)
        return worker[0] if worker else None

    def _run(self, run_id, cancel):
        spec = stage = asked = None
        run_dir = self.home / 'runs' / run_id
        # This thread runs nothing but this run: what a kit tool catches in its checks is logged with the run.
        running = service_log.here(self.log, run_id)
        try:
            row = self.store.row(run_id)
            spec = json.loads(row['spec'])
            progress = self.store.progress(run_id)
            accepted, revision, queue = self._position(run_id, progress)
            completion = 'Fresh reuse accepted'
            while queue:
                stage = running.stage = queue.pop(0)
                if cancel.is_set():
                    return
                remaining = row['created'] + spec['budget_seconds'] - time.time()
                if remaining <= 0:
                    if self._keep_finished(run_id, progress):
                        break
                    self.store.state(run_id, 'blocked', 'Run exhausted its wall-clock budget',
                                     outcome_category='operator')
                    return
                attempt = uuid.uuid4().hex
                workspace = run_dir / 'work' / stage / attempt
                workspace.mkdir(parents=True, exist_ok=True)
                for prior in accepted:
                    handoffs.verify_handoff(prior)
                current_spec = {**spec, '_revision':revision, '_feedback':progress.get('feedback'), '_device':progress.get('device')}
                with self.store.db() as db:
                    responses=db.execute("SELECT payload FROM events WHERE run_id=? AND kind='operator.response' ORDER BY seq",(run_id,)).fetchall()
                current_spec['_operator_observations']=[value.get('observation') or {'message':value['message']} for value in (json.loads(r['payload']) for r in responses)]
                try:
                    with _integrity_checked():
                        prepared = self._prepare(current_spec, stage, run_dir, workspace, accepted)
                except tool_process.Unfinished as unfinished:
                    # The kit analysis was stopped (`stage_preparation`): a cancel or a shutdown ends the run as it ends
                    # a worker, and a spent budget blocks it as it blocks a stage.
                    if unfinished.reason == 'budget':
                        self.store.state(run_id, 'blocked', 'Run exhausted its wall-clock budget', stage,
                                         outcome_category='operator')
                    return
                if prepared.get('blocked'):
                    # Preparation waits for the operator: a binding, a grant, a reference or the device a client
                    # supplies.
                    self.store.state(run_id,'blocked',prepared['blocked'],stage,outcome_category='operator')
                    return
                if prepared.get('skip'):
                    # No worker runs. A difference preparation found in the model (one the device binding cannot carry)
                    # is decided like any other device diff: it revises within the budget, then the run advances.
                    diff = prepared.get('device_diff')
                    outcome = (_outcome(stage, {}, {'device_diff': diff},
                                        uncertain=bool(self.store.row(run_id)['uncertain']),
                                        repairs=progress['repairs'], max_repairs=int(spec.get('max_revisions', 2)))
                               if diff else Outcome('advance', prepared['skip']))
                    if outcome.kind == 'stop':
                        self.store.state(run_id, 'blocked', outcome.reason, stage, outcome_category=outcome.category)
                        return
                    if outcome.kind == 'revise':
                        progress.update(revision=revision+1, next_stage='interpret', repairs=progress['repairs']+1, feedback=outcome.diff)
                    else:
                        progress['next_stage'] = queue[0] if queue else 'finalize'
                    self._skip(run_id, stage, attempt, revision, run_dir, workspace.resolve(), progress,
                               prepared['skip'], checks=prepared.get('checks', ()), device_diff=diff, outcome=outcome)
                    if stage == STAGES[-1] and progress['revision'] == revision:
                        completion = prepared['skip']
                    accepted, revision, queue = self._position(run_id, progress)
                    continue
                workspace = Path(prepared.get('work_dir', workspace)).resolve()
                workspace.mkdir(parents=True, exist_ok=True)
                if spec['executor'] == 'replay':
                    start_request.verify_candidate(spec['executor_config'])
                input_hashes = {str(Path(p).resolve()): digest(p) for p in prepared.get('inputs', [])}
                assignment = {'id': attempt, 'stage': stage, 'workspace': str(workspace), 'inputs': input_hashes,
                              'allowed_tools': prepared.get('allowed_tools', []), 'report_required': prepared.get('report_required', True),
                              'binding': prepared.get('binding', spec.get('binding')), 'effects': spec['effects'], 'revision': revision}
                if spec.get('scoped_tool_approval')=='bound-device' and assignment['binding']!=spec['binding']:
                    raise SafetyError('Prepared stage changed the explicitly approved device binding')
                if prepared.get('device_mcp'):
                    assignment['device_mcp'] = prepared['device_mcp']
                if prepared.get('collection'):
                    assignment['collection'] = prepared['collection']
                if prepared.get('device_first'):
                    assignment.update(device_first=prepared['device_first'],
                                      effects=prepared['device_first']['effects'])
                if asked is None:
                    # Once for each time the run is set going, beside its first worker: the command can change between.
                    asked = self._ask_runtime(run_id, spec)
                began = time.time()
                with self.store.db() as db:
                    self._claim_binding(assignment.get('binding'),run_id,db)
                    self._claim_probe(spec, run_id, db)
                    db.execute('INSERT INTO assignments VALUES(?,?,?,?,?,?)',
                               (attempt, run_id, stage, 'active', json_text(assignment), began))
                    self.store.event(run_id, 'stage.assigned', assignment, db)
                    # One transaction, so whoever sees the stage assigned also reads it as the run's stage.
                    self.store.state(run_id, 'running', stage=stage, db=db)
                prompt = prepared.get('prompt')
                if prompt is None:
                    prompt = ('Execute exactly the assigned stage. Do not start another stage. Return a JSON stage report. '
                              'Write report.json and include artifact paths and actual SHA-256 hashes. '
                              'Report status and checks honestly: pass, fail or not_run. Use needs_revision for a candidate '
                              'protocol, decoder, unit or capability discrepancy and blocked for missing host tools, operator '
                              'input or permission. Every report is kept as notes and the run continues; preserve partial '
                              'artifacts and observations.\n' + json_text({
                                  'stage': stage, 'objective': prepared.get('objective', spec['goal']),
                                  'inputs': list(input_hashes), 'context': prepared.get('context', {}),
                                  'allowed_tools': assignment['allowed_tools'], 'effect_grants': spec['effects'],
                                  'report_schema': __import__('generative_driver.agents', fromlist=['REPORT_SCHEMA']).REPORT_SCHEMA}))
                gateway = {'command': sys.executable, 'args': ['-c',
                    'import sys; sys.path.insert(0,' + repr(str(Path(__file__).resolve().parents[1])) + '); from generative_driver.worker_tools import main; main()',
                    '--home',str(self.home),'--run',run_id,'--assignment',attempt]}
                if assignment.get('device_mcp'):
                    gateway['args'][1] = gateway['args'][1].replace('generative_driver.worker_tools', 'generative_driver.device_mcp')
                    if assignment['allowed_tools']:
                        # Fresh reuse reaches the generated tools over Streamable HTTP, the transport `serve` offers,
                        # so the verdict it earns covers that server (serve-over-http, in .scratch/resolved.md).
                        gateway['transport'] = 'streamable-http'
                # `status` shows the worker's signs of life while it runs; the launch reports each line it prints.
                self._stage_workers.began(run_id, attempt, stage, began)
                try:
                    ran = None
                    if prepared.get('tasks'):
                        # Interpretation as tasks: each task is a fresh worker recorded under this one assignment.
                        from . import interpret_tasks
                        ran = interpret_tasks.run(prepared['tasks'], launch=lambda task, where, words: self._task(
                            run_id, assignment, task, where, words, row['created'] + spec['budget_seconds'],
                            spec['executor_config'], cancel, asked))
                        prepared['interpretation'] = ran['interpretation']
                        result = ran.get('result')
                    if ran is None or ran.get('fallback'):
                        result = execute(StageRequest(
                            stage=stage, workspace=workspace, prompt=prompt,
                            budget_seconds=max(0.01, row['created'] + spec['budget_seconds'] - time.time()),
                            report_required=assignment['report_required'], allowed_tools=assignment['allowed_tools'],
                            gateway=gateway if assignment['allowed_tools'] else None,
                            approve_scoped_tools=spec.get('scoped_tool_approval') in ('emulator','bound-device'),
                            on_event=lambda event: self._stage_workers.printed(run_id)),
                            spec['executor_config'], cancel)
                        result = {**result, 'runtime_version': asked.version(cancel)}
                finally:
                    self._stage_workers.ended(run_id)
                record = {'assignment_id': attempt, 'stage': stage, 'revision':revision,'workspace': str(workspace),
                          **result}
                with self.store.db() as db:
                    if not (ran and ran.get('result')):  # Tasks that ran to the end or stopped have rows of their own.
                        db.execute('INSERT INTO reports VALUES(?,?,?,?,?)',
                                   (attempt, run_id, stage, json_text(record), time.time()))
                    self.store.event(run_id, 'worker.finished', {
                        'stage':stage, 'runtime':result['runtime'], 'status':result['status'],
                        'usage':result.get('usage')}, db)
                if cancel.is_set():
                    return
                # The stage is observed and committed under the run's operation lock: a call of this worker still in the
                # gateway (it gave up waiting, or its process group was killed) finishes first, and one queued behind it
                # finds the assignment closed.
                with self._lock:
                    operation_lock = self._operations.setdefault(run_id, threading.RLock())
                operation_lock.acquire()
                report = result.get('report') if isinstance(result.get('report'), dict) else {}
                checked, recovery, settled = {}, None, False
                def abandon(reason):
                    # A verified replacement that did not commit with this stage's handoff: the write it replaced stays
                    # uncertain and is never re-executed, and the recovery that started is recorded as failed, once.
                    nonlocal settled
                    if recovery and not settled:
                        settled = True
                        self.store.event(run_id, 'emulator.recovery_failed',
                                         {'assignment_id': attempt, 'reason': reason})
                try:
                    if _runtime_stop(result) is None:
                        handoffs.verify_inputs(input_hashes)
                        if spec['executor'] == 'replay':
                            start_request.verify_candidate(spec['executor_config'])
                        with _integrity_checked():
                            if self.store.row(run_id)['uncertain']:
                                from .device_recovery import reconcile
                                checked = reconcile(self, run_id, current_spec, assignment, run_dir, progress)
                                recovery = checked.get('recovery')
                                if recovery:
                                    # The verified replacement commits with this stage's handoff; until then the effect
                                    # stays uncertain, and every exit before that commit records the recovery as failed.
                                    checked = {**self._check(current_spec, stage, run_dir, workspace, report, accepted, assignment),
                                               'recovery': recovery}
                            else:
                                checked = self._check(current_spec, stage, run_dir, workspace, report, accepted, assignment)
                        # Stages are observed without truth: nothing a check returns is a grade, a stage verdict or a
                        # final. The client of a supplied run grades the frozen driver once, after the run.
                        if cancel.is_set():
                            abandon('Recovery cancelled before durable reconciliation')
                            return
                        handoffs.verify_inputs(input_hashes)
                    if recovery and time.time() >= row['created'] + spec['budget_seconds']:
                        abandon('Recovery cancelled before durable reconciliation: the run budget ended')
                        self.store.state(run_id, 'blocked', 'Emulator recovery unverified: the run budget ended', stage,
                                         outcome_category='safety')
                        return
                    outcome = _outcome(stage, result, checked,
                                       uncertain=bool(self.store.row(run_id)['uncertain']) and not recovery,
                                       repairs=progress['repairs'], max_repairs=int(spec.get('max_revisions',2)))
                    if outcome.kind == 'stop':
                        # A stop of the stage's own observation (integrity when bytes it observed changed) keeps its category.
                        abandon(outcome.reason)
                        spent = (result.get('cause') == 'run_budget'
                                 or time.time() >= row['created'] + spec['budget_seconds'])
                        if spent and outcome.category == 'operator' and self._keep_finished(run_id, progress):
                            break
                        self.store.state(run_id, result['status'] if _runtime_stop(result) else 'blocked',
                                         outcome.reason, stage, outcome_category=outcome.category)
                        return
                    with self.store.db() as db:
                        rows = db.execute("SELECT payload FROM events WHERE run_id=? AND kind='tool.refused' ORDER BY seq", (run_id,)).fetchall()
                    refusals = [{'name': event.get('name'), 'reason': event.get('reason')} for event in (json.loads(r['payload']) for r in rows)
                                if event.get('assignment_id') == attempt and event.get('actor') == 'worker']
                    if assignment.get('device_first'):
                        from . import device_first
                        prepared['interpretation'] = {**prepared['interpretation'], 'device_calls': device_first.calls(
                            self.store.started(run_id, assignment), self.store.finished(run_id, assignment))}
                    final = device_evidence.emitted_ledger(accepted, input_hashes) if stage == 'emit' else None
                    if final:
                        # The emit handoff holds the run's final behaviour ledger: the one of the model it was given.
                        checked = {**checked, 'notes': {**(checked.get('notes') or {}), 'behaviour': final}}
                    notes = handoffs.take_notes(result, checked, outcome, refusals=refusals,
                                                missing=prepared.get('input_notes', ()),
                                                undocumented=prepared.get('undocumented', ()),
                                                interpretation=prepared.get('interpretation'))
                    if outcome.kind == 'revise':
                        # The partial handoff, the new revision and the route to interpret commit together.
                        progress.update(revision=revision+1, next_stage='interpret', repairs=progress['repairs']+1,
                                        feedback=outcome.diff if stage != 'interpret' else
                                        unfinished_round.feedback(outcome.diff, progress['feedback']))
                    else:
                        progress['next_stage'] = queue[0] if queue else 'finalize'
                    self._accept(run_id, assignment, checked, run_dir, workspace, progress, notes,
                                 revise=outcome.reason if outcome.kind == 'revise' else None, recovery=recovery)
                    settled = True
                except Exception as error:
                    if not recovery:
                        raise
                    # Nothing of the recovery committed, whether the stage's observation or the commit failed: the write
                    # stays uncertain and is never re-executed, and the run stops for safety (integrity when a hash changed).
                    self.log.error(error, step='emulator-recovery', run_id=run_id, stage=stage)
                    abandon(type(error).__name__ + ': ' + str(error))
                    if isinstance(error, IntegrityError):
                        raise
                    self.store.state(run_id, 'blocked', 'Emulator recovery unverified: ' + str(error), stage,
                                     outcome_category='safety')
                    return
                finally:
                    abandon('The stage ended before the emulator recovery committed')
                    operation_lock.release()
                accepted, revision, queue = self._position(run_id, progress)
            if cancel.is_set():
                return
            stage = running.stage = 'finalize'
            final = self._finalize(run_id, spec, self.store.accepted(run_id))
            if final:
                # Once recorded, the verdict completes the run even if a cancellation landed after it.
                self.store.state(run_id, 'completed', _verdict_reason(final['equivalence']), from_verdict=True)
            elif spec.get('device'):
                self.store.state(run_id, 'completed', PENDING if completion == 'Fresh reuse accepted'
                                 else completion + '; the run awaits independent evaluation')
            else:
                self.store.state(run_id, 'completed', completion)
        except Exception as exc:
            from .device_client import DeviceUnavailable
            # A supplied device that cannot be reached or verified is the operator's to restore: nothing was dispatched.
            category = ('integrity' if isinstance(exc, IntegrityError) else 'safety' if isinstance(exc, SafetyError)
                        else 'operator' if isinstance(exc, DeviceUnavailable) else 'host')
            self.log.error(exc, step='run', run_id=run_id, stage=stage)
            self.store.state(run_id, 'failed' if category == 'host' else 'blocked',
                             type(exc).__name__ + ': ' + str(exc), outcome_category=category)
        finally:
            if asked is not None:
                asked.stop()
            try:
                if spec:
                    try:
                        failures = self._release(run_id, spec, run_dir)
                    except Exception as exc:
                        self.log.error(exc, step='release', run_id=run_id, stage=stage)
                        failures = [('cleanup.failed', type(exc).__name__ + ': ' + str(exc), None)]
                    try:
                        self._settle_release(run_id, failures)
                    except Exception as exc:
                        self.log.error(exc, step='release', run_id=run_id, stage=stage)
                with self._lock:
                    with self.store.db() as db:
                        row = db.execute('SELECT uncertain FROM runs WHERE id=?', (run_id,)).fetchone()
                        if row and not row['uncertain'] and run_id not in self._inflight:
                            db.execute('DELETE FROM bindings WHERE run_id=?', (run_id,))
            finally:
                with self._lock:
                    self._workers.pop(run_id, None)

    def _position(self, run_id, progress):
        """Where the run goes on by its `progress`: the handoffs it has accepted, its revision and the stages left. None
        is left after reuse, while next_stage is 'finalize' until the final verdict is recorded."""
        stage = progress['next_stage']
        return (self.store.accepted(run_id), progress['revision'],
                list(STAGES[STAGES.index(stage):]) if stage in STAGES else [])

    def _keep_finished(self, run_id, progress):
        """Whether a run whose budget ended can end with a driver all the same: one it had finished before the repair
        it is in, which is put back, so that only the verdict is left. A run with an uncertain effect stays stopped."""
        step = warning_repair.put_back(self.store.accepted(run_id), progress['revision'],
                                       'The run budget ended before the repair did')
        if step is None or progress['next_stage'] not in STAGES or self.store.row(run_id)['uncertain']:
            return False
        progress.update(step.progress)
        with self.store.db() as db:
            self._take(run_id, step, progress, db)
        return True

    def _end_spent_repair(self, run_id, params):
        """A stopped run whose budget has ended keeps the driver it had finished before its repair, when a resume gives
        it no more time: it then has only its verdict left, which needs neither time nor the device."""
        with self._lock:
            row = self.store.row(run_id)
            if (params.get('budget_seconds') is not None or row['status'] not in ('blocked', 'failed', 'cancelled')
                    or run_id in self._workers or run_id in self._inflight
                    or time.time() < row['created'] + json.loads(row['spec'])['budget_seconds']):
                return
            try:
                progress = self.store.progress(run_id)
            except ValueError:
                return  # The resume gives the reason.
            self._keep_finished(run_id, progress)

    def _finalize(self, run_id, spec, accepted):
        """Record the run's one final verdict after reuse, as `<run_id>:final`, and end the queue in the same
        transaction. A recorded verdict is returned as it is and never graded again.

        The verdict of a run without a supplied device is self-evidence. No evaluator is called here for a run on a
        supplied device, whose stages were observed without truth: it records `progress.equivalence = 'pending'` for
        the independent grade after the run, which its client posts with record_evaluation, and beside it what the
        tool itself would have said, as `progress.own_verdict` (`verdict.own_verdict`)."""
        with self.store.db() as db:
            final = final_verdict(db, run_id)
        if final is not None:
            return final
        equivalence, awaiting = None, {}
        if spec.get('device'):
            awaiting = {'equivalence': 'pending', 'own_verdict': verdict.own_verdict(self.store, self.log, run_id)}
        else:
            self.store.state(run_id, 'running', stage='finalize')
            equivalence = verdict.of_run(self.store, run_id, spec, accepted)
        with self.store.db() as db:
            if db.execute('SELECT cancelled FROM runs WHERE id=?', (run_id,)).fetchone()['cancelled']:
                return None
            progress = {**self.store.progress(run_id, db), 'next_stage': None, **awaiting}
            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)', (run_id, json_text(progress)))
            if equivalence is None:
                return None
            frozen = next((c.get('package') for c in equivalence['checks'] if c['id'] == 'emitted_package_replay'), None)
            final = {'stage': 'finalize', 'equivalence': equivalence, 'protocol': PROTOCOL,
                     'frozen_artifact_sha256': (frozen or {}).get('sha256')}
            db.execute('INSERT INTO verdicts VALUES(?,?,?,?,?)',
                       (run_id + FINAL, run_id, 'finalize', json_text(final), time.time()))
            self.store.event(run_id, 'run.finalized',
                             {key: equivalence[key] for key in ('equivalent', 'basis', 'diff')}, db)
        return final

    def _release(self, run_id, spec, run_dir):
        """Give up what the run holds. A supplied device is released, never stopped or sealed here: the client owns the
        device and the evidence. Returns the failures in the order they happened as (event kind, reason, event
        detail). A run without a supplied device owns nothing: the configurator never holds a device itself, and the
        operator owns a bound device."""
        failures = []
        if spec.get('device'):
            from .device_client import open_device
            with self._lock:
                operation_lock = self._operations.setdefault(run_id, threading.RLock())
            try:
                # Live calls hold this lock across the device's window. A cancelled worker's call may still be inside
                # it: the run lets go of the device only after that call's window has closed and its reading is taken.
                with operation_lock:
                    with self.store.db() as db:
                        saved = db.execute('SELECT payload FROM progress WHERE run_id=?', (run_id,)).fetchone()
                    held = (json.loads(saved['payload']) if saved else {}).get('device') or {}
                    open_device(spec['device']).release(held.get('session_id'))
            except Exception as error:
                self.log.error(error, step='release', run_id=run_id)
                failures.append(('device.release_failed', type(error).__name__ + ': ' + str(error), None))
        return failures

    def _settle_release(self, run_id, failures):
        """Each failure of the release is an event of the run and nothing more: a failed cleanup (`cleanup.failed`:
        giving up what the run holds raised) changes neither the run's status nor its flag, so the run keeps what its
        stage left. An effect that is uncertain after the final verdict blocks the run for safety. So does an uncertain
        effect on a run that completed awaiting its independent grade, which an uncertain run cannot record. The
        configurator owns no device resource itself: a run without a supplied device owns nothing, and the client, not
        the configurator, stops and seals a supplied device."""
        with self.store.db() as db:
            final = final_verdict(db, run_id)
            saved = db.execute('SELECT payload FROM progress WHERE run_id=?', (run_id,)).fetchone()
        awaiting = final is None and saved is not None and json.loads(saved['payload']).get('equivalence') == 'pending'
        for kind, reason, detail in failures:
            self.store.event(run_id, kind, {'reason': reason})
        if (final is not None or awaiting) and self.store.row(run_id)['uncertain']:
            # The operator's reconciliation and resume complete a run awaiting its grade again.
            self.store.state(run_id, 'blocked', UNCERTAIN_AFTER_VERDICT if final is not None else UNCERTAIN_AWAITING,
                             outcome_category='safety')

    @contextmanager
    def _active_operation(self,run_id):
        with self._lock:
            self._inflight.add(run_id)
        try:
            yield
        finally:
            with self._lock:
                self._inflight.discard(run_id)
                with self.store.db() as db:
                    row=db.execute('SELECT status,uncertain FROM runs WHERE id=?',(run_id,)).fetchone()
                    if row and row['status'] in TERMINAL and not row['uncertain'] and run_id not in self._workers:
                        db.execute('DELETE FROM bindings WHERE run_id=?',(run_id,))

    def _claim_binding(self, binding, run_id, db):
        return self.device_access.claim_binding(binding, run_id, db)

    def _claim_probe(self, spec, run_id, db):
        """Claim the lease of the debug probe for a run whose record `spec` declares one. It is claimed wherever the
        binding's lease is, and is released with the run's other leases."""
        if debug_probe.KEY in spec:
            self.device_access.claim_probe(run_id, db)

    def _task(self, run_id, assignment, task, workspace, prompt, deadline, config, cancel, asked):
        """The runtime result of one interpret task's fresh worker, recorded under the stage attempt's one assignment:
        an event when it starts and when it ends, a reports row of its own and, while it runs, `status.worker.task`
        (06-B10). The worker is bounded by the run's budget (`deadline`) and stopped by a cancel as a stage worker
        is."""
        named = {'assignment_id': assignment['id'], 'stage': assignment['stage'], **task, 'workspace': str(workspace)}
        self.store.event(run_id, 'task.started', named)
        self._stage_workers.task(run_id, task)
        try:
            result = execute(StageRequest(stage=assignment['stage'], workspace=workspace, prompt=prompt,
                                          budget_seconds=max(0.01, deadline - time.time()), report_required=False,
                                          allowed_tools=[], on_event=lambda event: self._stage_workers.printed(run_id)),
                             config, cancel)
            result = {**result, 'runtime_version': asked.version(cancel)}
        finally:
            self._stage_workers.task(run_id, None)
        record = {'assignment_id': assignment['id'], 'stage': assignment['stage'], 'revision': assignment['revision'],
                  'workspace': str(workspace), 'task': task, **result}
        with self.store.db() as db:
            db.execute('INSERT INTO reports VALUES(?,?,?,?,?)',
                       (uuid.uuid4().hex, run_id, assignment['stage'], json_text(record), time.time()))
            finished = {**named, 'status': result['status'], 'usage': result.get('usage')}
            self.store.event(run_id, 'task.finished', finished, db)
        return result

    def _resume_device(self, run_id):
        """A stopped run on a supplied device resumes a stage only on that device as the run recorded it: the device
        must answer, healthy, with the recorded session and binding. A device the client stopped, replaced or withdrew
        stops the run for the operator, who has the client attach a verified one (`attach_device`). Only the device's
        status is asked, outside the controller lock; everything else about the resume is checked under it
        afterwards."""
        from .device_client import DeviceUnavailable
        with self._lock:
            row = self.store.row(run_id)
            spec = json.loads(row['spec'])
            if (not spec.get('device') or row['status'] not in ('blocked', 'failed', 'cancelled') or row['uncertain']
                    or run_id in self._workers or run_id in self._inflight):
                return
            try:
                progress = self.store.progress(run_id)
            except ValueError:
                return
            if progress['next_stage'] not in STAGES:
                return
            checked_device = copy.deepcopy(progress.get('device'))
        try:
            stage_preparation.device_ready({**spec, '_device': checked_device})
        except DeviceUnavailable as error:
            reason = str(error) if str(error).endswith('attach a verified device') else str(error) + '; attach a verified device'
            with self._lock:
                current = self.store.row(run_id)
                try:
                    current_progress = self.store.progress(run_id)
                except ValueError:
                    current_progress = {}
                still_stopped = (current['status'] in ('blocked', 'failed', 'cancelled')
                                 and run_id not in self._workers and run_id not in self._inflight)
                if still_stopped and current_progress.get('device') == checked_device:
                    self.log.error(error, method='resume', run_id=run_id)
                    self.store.state(run_id, 'blocked', reason, outcome_category='operator')
            refusal = ValueError(reason)
            self.log.written(refusal)  # The stop's entry above is the refusal's entry too.
            raise refusal from None

    def _attach_device(self, run_id, params):
        """The client of a supplied run attaches a device it supplies anew to its stopped run, after the device the run
        recorded was stopped or replaced outside the run. Only the run's client may (the sha256 of its evaluation
        token), only while the run is stopped with nothing uncertain, and only a device that runs the run's firmware
        and answers, healthy, with the session and binding its descriptor names. The run keeps its recovery receipts;
        its resume leases the new binding. Nothing reaches the device but its status."""
        from .device_client import descriptor_errors, open_device
        spec = json.loads(self.store.row(run_id)['spec'])
        if not spec.get('device') or not spec.get('evaluation_token_sha256'):
            raise ValueError('Only a run started on a supplied device can attach one')
        token, device = params.get('token'), params.get('device')
        if not isinstance(token, str) or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),
                                                                 spec['evaluation_token_sha256']):
            raise ValueError('attach_device requires the run\'s evaluation token')
        errors = descriptor_errors(device)
        if errors:
            raise ValueError('Invalid device descriptor: ' + '; '.join(errors))
        binding_identity(device['binding'])
        if device['firmware_sha256'] != spec['firmware']['sha256']:
            raise IntegrityError('The supplied device runs another firmware than the one supplied')
        status = open_device(device).status()
        if (not isinstance(status, dict) or status.get('healthy') is not True or status.get('session_id') != device['session_id']
                or status.get('binding') != device['binding']):
            raise ValueError('The supplied device does not answer, healthy, with the session and binding its '
                             'descriptor names')
        with self._lock:
            row = self.store.row(run_id)
            if row['status'] not in ('blocked', 'failed', 'cancelled') or run_id in self._workers or run_id in self._inflight:
                raise ValueError('attach_device only while the run is stopped')
            if row['uncertain']:
                raise ValueError('Outstanding effect is uncertain; operator must respond with confirmed_safe after reconciliation')
            with self.store.db() as db:
                progress = self.store.progress(run_id, db)
                held = progress.get('device') or {}
                progress['device'] = {'session_id': device['session_id'], 'binding': dict(device['binding']),
                                      'receipts': list(held.get('receipts', []))}
                saved = {**json.loads(row['spec']), 'device': device}
                db.execute('UPDATE runs SET spec=? WHERE id=?', (json_text(saved), run_id))
                db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)', (run_id, json_text(progress)))
                self.dispatch_record.forget_refusals(run_id, db)
                self.store.event(run_id, 'device.attached', {
                    'session_id': device['session_id'], 'binding': device['binding'],
                    'previous': {'session_id': held.get('session_id'), 'binding': held.get('binding')}}, db)
        return self.call('status', {'run_id': run_id})

    def _record_evaluation(self, run_id, params):
        """The client of a run posts the independent evaluation of the completed run's frozen driver, graded after the
        run. Only the run's client may (the sha256 of its evaluation token), only for a completed run with nothing
        uncertain that awaits its evaluation, and only about the run's accepted emitted package: the first artifact of
        its latest emit handoff that handed one on, or none. A graded, no-driver or unknown record becomes the run's
        one final verdict; an identical repeat changes nothing and any other is refused. An unscored one is an event,
        and the run still awaits."""
        spec = json.loads(self.store.row(run_id)['spec'])
        if not spec.get('evaluation_token_sha256'):
            raise ValueError('Only a run started with an evaluation token can record an evaluation')
        token, record = params.get('token'), params.get('equivalence')
        if not isinstance(token, str) or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),
                                                                 spec['evaluation_token_sha256']):
            raise ValueError('record_evaluation requires the run\'s evaluation token')
        errors = verdict_errors(record)
        if errors:
            raise ValueError('Invalid evaluation record: ' + '; '.join(errors))
        with self._lock:
            row = self.store.row(run_id)
            if row['status'] != 'completed' or run_id in self._workers or run_id in self._inflight:
                raise ValueError('record_evaluation only for a completed run')
            if row['uncertain']:
                raise ValueError('Outstanding effect is uncertain; operator must respond with confirmed_safe after reconciliation')
            with self.store.db() as db:
                final = final_verdict(db, run_id)
                if final is not None:
                    if final.get('equivalence') != record:
                        raise ValueError('A different evaluation is already recorded for this run')
                    return self.call('status', {'run_id': run_id})
                progress = self.store.progress(run_id, db)
                if progress.get('equivalence') != 'pending':
                    raise ValueError('The run awaits no independent evaluation')
                accepted = self.store.accepted(run_id, db)
                frozen = (frozen_driver(accepted) or {}).get('sha256')
                if record['frozen_artifact_sha256'] != frozen:
                    raise IntegrityError('The evaluated package is not the run\'s accepted emitted package')
                if record['status'] == 'unscored':
                    self.store.event(run_id, 'evaluation.unscored',
                                     {'diff': record['diff'], 'frozen_artifact_sha256': frozen}, db)
                else:
                    db.execute('INSERT INTO verdicts VALUES(?,?,?,?,?)', (run_id + FINAL, run_id, 'finalize', json_text(
                        {'stage': 'finalize', 'equivalence': record, 'protocol': PROTOCOL, 'frozen_artifact_sha256': frozen}), time.time()))
                    db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)',
                               (run_id, json_text({**progress, 'equivalence': record['status']})))
                    db.execute('UPDATE runs SET reason=?,updated=? WHERE id=?', (_verdict_reason(record), time.time(), run_id))
                    self.store.event(run_id, 'run.finalized',
                                     {key: record[key] for key in ('equivalent', 'basis', 'diff')}, db)
        return self.call('status', {'run_id': run_id})

    def _accept(self, run_id, assignment, checked, run_dir, workspace, progress, notes=None, *, revise=None, recovery=None):
        """Accept what the stage observed, even nothing, with hashed notes. A revise (its reason) commits the
        new revision, the route to interpret and the run.revision event in the same transaction, and so does a repair
        that a tester's doubt starts or a finished driver that is put back (`warning_repair`). A verified emulator
        `recovery` of the supplied device commits there too: the run's device becomes the replacement (its session,
        binding and receipt), the lease moves from the stopped emulator's binding to the replacement's, and the
        outstanding effect it replaced is cleared."""
        accepted_dir = run_dir / 'accepted' / str(assignment.get('revision',0)) / assignment['stage'] / assignment['id']
        artifacts = []
        for index, raw in enumerate(checked.get('artifacts', [])):
            source = Path(raw).resolve()
            if not source.is_relative_to(workspace) and not source.is_relative_to(run_dir):
                raise ValueError('Artifact is outside the assigned workspace and run directory')
            expected = digest(source)
            target = accepted_dir / (str(index) + '-' + source.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, target) if source.is_dir() else shutil.copy2(source, target)
            if digest(target) != expected:
                raise IntegrityError('Artifact changed while copying accepted evidence')
            artifacts.append({'path': str(target), 'sha256': expected, 'kind': 'directory' if target.is_dir() else 'file'})
        handoff = {'stage': assignment['stage'], 'assignment_id': assignment['id'], 'revision':assignment.get('revision',0),
                   'route':'interpret' if revise else checked.get('route'), 'artifacts': artifacts,
                   'checks': checked.get('checks', []), 'validation_scope': checked.get('validation_scope', 'Case evaluator'),
                   'accepted_at': time.time()}
        if notes is not None:
            notes = json.loads(json_text(notes))
            encoded = handoffs.notes_bytes(notes)
            path = accepted_dir / 'notes.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(encoded)
            recorded = hashlib.sha256(encoded).hexdigest()
            if digest(path) != recorded:
                raise IntegrityError('Notes changed while recording accepted evidence')
            handoff['notes'] = {'path': str(path), 'sha256': recorded, 'inline': notes}
        saved = progress
        if recovery:
            if not progress.get('device'):
                raise SafetyError('An emulator recovery commits only on a device the client provides')
            # The replacement is the run's device from this commit on: its session, its binding and the receipt.
            receipt = recovery['receipt']
            saved = {**progress, 'device': {'session_id': receipt['new_session_id'], 'binding': receipt['binding'],
                                            'receipts': [*progress['device'].get('receipts', []), receipt]}}
        step = (warning_repair.Step(revise, {}) if revise else
                warning_repair.next_step(self.store, run_id, [*self.store.accepted(run_id), handoff], progress))
        if step:
            saved = {**saved, **step.progress}
        with self.store.db() as db:
            active = db.execute('SELECT state FROM assignments WHERE id=? AND run_id=?', (assignment['id'],run_id)).fetchone()
            prior = db.execute('SELECT payload FROM handoffs WHERE run_id=? AND stage=?', (run_id,assignment['stage'])).fetchall()
            duplicate = any(json.loads(p['payload']).get('revision',0)==assignment.get('revision',0) for p in prior)
            if not active or active['state'] != 'active' or duplicate:
                raise IntegrityError('Stale or duplicate handoff rejected')
            if db.execute('SELECT cancelled FROM runs WHERE id=?',(run_id,)).fetchone()['cancelled']:
                raise ValueError('Cancelled assignment cannot produce an accepted handoff')
            if recovery:
                if self._closing:
                    raise RuntimeError('Recovery cancelled before durable reconciliation')
                if progress['device'].get('binding'):
                    db.execute('DELETE FROM bindings WHERE identity=? AND run_id=?',
                               (lease_key(progress['device']['binding']), run_id))
                self._claim_binding(recovery['receipt']['binding'], run_id, db)
                self.dispatch_record.resolve_by_replacement(run_id, db)
            db.execute('INSERT INTO handoffs VALUES(?,?,?,?,?)',
                       (assignment['id'],run_id,assignment['stage'],json_text(handoff),time.time()))
            db.execute('UPDATE assignments SET state=? WHERE id=?', ('accepted', assignment['id']))
            db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)',(run_id,json_text(saved)))
            self.store.event(run_id, 'stage.accepted', handoff, db)
            if recovery:
                self.store.event(run_id, 'emulator.recovered', {**recovery, 'revision': progress['revision'],
                                                                'repairs': progress['repairs']}, db)
            if step:
                self._take(run_id, step, saved, db)
        progress.update(saved)
        return handoff

    def _take(self, run_id, step, saved, db):
        """Commit with the caller's transaction a step out of the order of the stages (`warning_repair.Step`), after
        which the run's progress is `saved`: back to interpretation for a repair, or to where the run was after the
        fresh reuse of a finished driver, whose handoffs become its latest."""
        db.execute("UPDATE assignments SET state='superseded' WHERE run_id=? AND state='active'", (run_id,))
        db.execute('UPDATE runs SET stage=? WHERE id=?', (STAGES[-1] if step.restored else saved['next_stage'], run_id))
        for handoff in step.restored:
            db.execute('INSERT INTO handoffs VALUES(?,?,?,?,?)',
                       (uuid.uuid4().hex, run_id, handoff['stage'], json_text(handoff), time.time()))
        db.execute('INSERT OR REPLACE INTO progress VALUES(?,?)', (run_id, json_text(saved)))
        self.store.event(run_id, 'run.restored' if step.restored else 'run.revision',
                         {**saved, 'reason': step.reason}, db)

    def _skip(self, run_id, stage, attempt, revision, run_dir, workspace, progress, reason, *, checks=(), device_diff=None,
              outcome=None):
        """A stage with nothing to work on runs no worker; it hands off empty with the reason as a note. The checks and
        device diff its preparation found are notes too, and a revise its outcome takes commits with the handoff."""
        outcome = outcome or Outcome('advance', reason)
        assignment = {'id': attempt, 'stage': stage, 'workspace': str(workspace), 'inputs': {}, 'allowed_tools': [],
                      'report_required': False, 'binding': None, 'effects': [], 'revision': revision, 'skipped': reason}
        with self.store.db() as db:
            db.execute('INSERT INTO assignments VALUES(?,?,?,?,?,?)',
                       (attempt, run_id, stage, 'active', json_text(assignment), time.time()))
            self.store.event(run_id, 'stage.skipped',
                             {'stage': stage, 'assignment_id': attempt, 'revision': revision, 'reason': reason}, db)
            self.store.state(run_id, 'running', stage=stage, db=db)
        checked = {'artifacts': [], 'checks': list(checks), 'validation_scope': 'No worker ran: ' + reason,
                   'notes': {'checks': list(checks)}, **({'device_diff': device_diff} if device_diff else {})}
        notes = handoffs.take_notes({'status': 'skipped', 'reason': reason}, checked, outcome, missing=[reason])
        return self._accept(run_id, assignment, checked, run_dir, workspace, progress, notes,
                            revise=outcome.reason if outcome.kind == 'revise' else None)

    def close(self, timeout=10):
        with self._lock:
            self._closing = True
            workers = list(self._workers.values())
        deadline = time.monotonic() + timeout
        for cancel, thread in workers:
            cancel.set()
        for cancel, thread in workers:
            thread.join(max(0, deadline - time.monotonic()))
        return not any(thread.is_alive() for _, thread in workers)
