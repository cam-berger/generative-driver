"""What a stage hands on: the notes the configurator writes on it, and the check that nothing it handed on has changed.

A handoff is files and notes, each recorded with its hash. The notes keep what the stage's worker claimed apart from
what the configurator checked, name the questions left open and say how the stage ended, so that a later stage, the
final verdict and a client's `status` all read one record of it. They judge no driver (split-configurator, in
`.scratch/resolved.md`)."""
import hashlib
import json

from .integrity import IntegrityError, digest
from .run_store import STAGES


def take_notes(result, checked, outcome, *, refusals=(), missing=(), undocumented=(), interpretation=None):
    """stage-notes/1: worker claims, truth-free configurator checks, open questions and the outcome.

    `missing` names stage inputs that were absent; `refusals` are the gateway's refusals of this worker's tool calls.
    The configurator's `records` bind each probe record a stage hands on to the digest of the model that wrote it, and
    its `undocumented` list names each operation, parameter and output without a description in the model a generic
    emit worker is given; the key is left out when the list is empty. A generic interpret stage's `interpretation`
    says whether the kit analysis was made, or why not, and whether the stage interpreted as tasks, with the hashes of
    the records they kept. A probe or ground stage's `behaviour` is the ledger of the assigned model's behaviour table
    (`behaviour_ledger`), `behaviour_changes` the rows a repaired table added, removed and changed, and `device_answers`
    the rejections and silences the table predicts (`device_evidence`); each is left out when there is none, and the
    emit handoff carries the run's final ledger (`device_evidence.emitted_ledger`). An interpretation that left no
    model has the path and hash of what its worker noted as `unfinished_notes` (`unfinished_round`).
    """
    report = result.get('report') if isinstance(result.get('report'), dict) else {}
    listed = lambda key: report[key] if isinstance(report.get(key), list) else []
    observed = checked.get('notes') or {}
    unresolved = [item for item in listed('unresolved') if isinstance(item, str)]
    questions = list(missing) + unresolved + list(observed.get('questions', ()))
    if result.get('status') not in ('completed', 'skipped'):
        questions.append('Worker runtime produced no usable report: ' + str(result.get('reason')))
    elif report.get('status') in ('needs_revision', 'blocked', 'failed'):
        questions.append('Worker reported ' + report['status'] + ': ' + str(report.get('summary', '')))
    return {'schema': 'stage-notes/1',
            'worker': {'runtime_status': result.get('status'), 'runtime_reason': result.get('reason'),
                       'status': report.get('status'), 'summary': report.get('summary'),
                       'checks': listed('checks'), 'unresolved': unresolved},
            'configurator': {'checks': observed.get('checks', []), 'dropped_artifacts': observed.get('dropped_artifacts', []),
                             'records': observed.get('records', []),
                             'tool_refusals': list(refusals), 'device_diff': checked.get('device_diff'),
                             **{key: observed[key] for key in ('behaviour', 'behaviour_changes', 'device_answers',
                                                               'unfinished_notes') if observed.get(key)},
                             **({'undocumented': list(undocumented)} if undocumented else {}),
                             **({'interpretation': interpretation} if interpretation else {})},
            'open_questions': questions, 'outcome': {'kind': outcome.kind, 'reason': outcome.reason}}


def notes_bytes(notes):
    """The exact bytes of notes.json; its sha256 is recorded with the handoff and re-derivable from the inline copy."""
    return (json.dumps(notes, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=1) + '\n').encode('utf-8')


def configurator_notes(handoff):
    """What the configurator itself noted on a handoff; empty when it holds no notes."""
    notes = (handoff.get('notes') or {}).get('inline')
    configurator = notes.get('configurator') if isinstance(notes, dict) else None
    return configurator if isinstance(configurator, dict) else {}


def prior_notes(accepted, revision):
    """Notes of the handoffs that make up the current revision: acquire is shared, later stages are per revision."""
    return [{'stage': h['stage'], 'revision': h.get('revision', 0), 'notes': h['notes']['inline']} for h in accepted
            if (h.get('notes') or {}).get('inline') and (h.get('revision', 0) == revision or h['stage'] == STAGES[0])]


def _notes_summary(handoff):
    """One handoff's notes in a few fields for status and the dashboard; free text is shortened."""
    notes = (handoff.get('notes') or {}).get('inline')
    if not isinstance(notes, dict):
        return None
    clip = lambda text: text[:300] if isinstance(text, str) else None
    worker, configurator, outcome = (notes.get(key) if isinstance(notes.get(key), dict) else {}
                                     for key in ('worker', 'configurator', 'outcome'))
    return {'stage': handoff.get('stage'), 'revision': handoff.get('revision', 0), 'outcome': outcome.get('kind'),
            'reason': clip(outcome.get('reason')), 'worker_status': worker.get('status'), 'summary': clip(worker.get('summary')),
            'open_questions': [clip(q) for q in notes.get('open_questions') or [] if isinstance(q, str)][:5],
            'failed_checks': [c.get('name') for c in configurator.get('checks') or [] if isinstance(c, dict) and c.get('passed') is False],
            'device_diff_entries': len(configurator.get('device_diff') or []),
            **({'behaviour': configurator['behaviour'].get('counts')} if isinstance(configurator.get('behaviour'), dict)
               else {})}


def stage_notes(accepted):
    """The notes summary of each stage's latest handoff, in stage order; a stage without notes is left out."""
    latest = {h['stage']: h for h in accepted}
    return [summary for summary in (_notes_summary(latest[stage]) for stage in STAGES if stage in latest) if summary]


def verify_inputs(inputs):
    """Hold each path of `inputs` to the hash recorded for it."""
    for path, expected in inputs.items():
        try:
            observed = digest(path)
        except (OSError, ValueError):
            observed = None
        if observed != expected:
            raise IntegrityError('Stale handoff: an assigned input was altered: ' + path)


def verify_handoff(handoff):
    """Re-hash an accepted handoff: its artifacts, its notes.json and the inline notes recorded with it."""
    hashes = {a['path']: a['sha256'] for a in handoff['artifacts']}
    notes = handoff.get('notes') or {}
    if 'path' in notes:
        if hashlib.sha256(notes_bytes(notes.get('inline'))).hexdigest() != notes.get('sha256'):
            raise IntegrityError('Stale handoff: recorded notes differ from their accepted hash: ' + notes['path'])
        hashes[notes['path']] = notes['sha256']
    verify_inputs(hashes)
