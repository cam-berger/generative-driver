"""Public task semantics and sealed continuity for a candidate's own revisions, and the reader of a run's stage state
file, which the stage code shares. The tasks are those of the mission the stage code is given."""
import hashlib
import json
import tempfile
from pathlib import Path

from ._files import write_json as _write
from .. import unfinished_round
from ..device_answers import ANSWERED, REPAIRING
from ..warning_repair import MEANING, from_testers


def _state(run_dir):
    """The path of a run's stage state file and what it holds, {} before the first stage writes it."""
    path = Path(run_dir).resolve() / 'supplied' / 'state.json'
    return path, json.loads(path.read_text()) if path.exists() else {}


def task_contract(mission, effects):
    """The `TASKS.json` a worker gets: the tasks of `mission`, the granted `effects` and how to read them, with the
    mission's operating conditions when it has some."""
    contract = {'schema': 'candidate-task-contract/1', 'tasks': mission['tasks'],
            'effect_grants': list(effects),
            'instructions': 'These are requested observable behaviors, not protocol facts or hidden test values. '
                'Recover command bytes, operation composition, bounds and decoders from the supplied evidence. '
                'One canonical task can require several exchange steps in a model operation. '
                'Effect labels describe actual behavior: acquisition and configuration changes are writes; '
                'actuation controls a physical output. Read is implicit; other effects require the listed grants. '
                'Do not relabel unsafe operations merely to bypass a grant. Report unsupported behavior.'}
    if 'operating_conditions' in mission:
        contract['operating_conditions'] = mission['operating_conditions']
        contract['instructions'] += (' The operating_conditions are provided operating facts. '
            'The tasks remain requested observable behaviors, not protocol facts or hidden test values.')
    return contract


def worker_claim(report):
    report = report or {}
    unresolved = report.get('unresolved', [])
    return {'summary': str(report.get('summary', ''))[:2000],
            'unresolved': [item[:1000] for item in unresolved if isinstance(item, str)][:20]
                          if isinstance(unresolved, list) else []}


def require_evidence_path(source, roots):
    source = Path(source)
    if source.is_symlink() or not any(source.resolve().is_relative_to(Path(root).resolve()) for root in roots):
        raise ValueError('Repair input outside assigned evidence roots')


def remember(run_dir, stage, files, report=None, workspace=None):
    """Capture bounded candidate files and the device evidence of their runs; callers select files, never report
    paths. Nothing graded is kept: repair feedback is the device diff, supplied separately as DEFECTS.json."""
    path, state = _state(run_dir)
    parent = Path(run_dir)/'supplied/candidate-history'
    parent.mkdir(parents=True, exist_ok=True)
    content = {}
    roots = [Path(run_dir)] + ([Path(workspace)] if workspace else [])
    for name, source in files.items():
        source = Path(source)
        if source.is_file() or source.is_symlink():
            require_evidence_path(source, roots)
            content[name] = source.read_bytes()
    root = Path(tempfile.mkdtemp(prefix=f'{state.get("revision", 0)}-{stage}-', dir=parent))
    content['worker-report.json'] = (json.dumps(worker_claim(report), allow_nan=False)+'\n').encode()
    hashes = {}
    for name, raw in content.items():
        destination = root/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        hashes[name] = hashlib.sha256(raw).hexdigest()
    state.setdefault('candidate_history', []).append({'revision': state.get('revision', 0),
        'stage': stage, 'root': str(root.resolve()), 'hashes': hashes})
    _write(path, state)


def repair_sources(run_dir, workspace, feedback, *, readings=True, answers=(), accepted=()):
    """Reverify this run's saved evidence before interpretation seals its copy; `feedback` is the device diff, or what
    the testers of a finished driver doubt.
    `readings` says whether the device offers instrument readings, of which the journals then hold some. `answers`
    are the rejections and silences the behaviour table predicted in the revision under repair, given as context.
    `accepted` are the run's handoffs, of which the last round of interpretation may have left no model."""
    _, state = _state(run_dir)
    sources, history = {}, []
    for index, entry in enumerate(state.get('candidate_history', [])):
        files = {}
        for name, expected in entry['hashes'].items():
            source = Path(entry['root'])/name
            require_evidence_path(source, [Path(run_dir)/'supplied/candidate-history'])
            raw = source.read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError('Candidate repair evidence hash changed')
            relative = f'previous/{index}-{entry["stage"]}/{name}'
            # Copy verified bytes, so a later change cannot replace the sealed input.
            copied = Path(workspace)/relative
            copied.parent.mkdir(parents=True, exist_ok=True)
            copied.write_bytes(raw)
            sources[relative] = str(copied)
            files[name] = relative
        history.append({'revision': entry['revision'], 'stage': entry['stage'], 'files': files})
    models = [entry['files']['model.json'] for entry in history if 'model.json' in entry['files']]
    start = models[-1].removesuffix('model.json') if models else None
    unfinished = unfinished_round.notes(accepted, Path(workspace)/unfinished_round.NOTES)
    if unfinished:
        sources[unfinished_round.NOTES] = str(Path(workspace)/unfinished_round.NOTES)
    doubted = from_testers(feedback)
    what = ('DEFECTS.json holds what the testers of the latest candidate doubt. ' + MEANING if doubted else
            'DEFECTS.json is what the device did that the previous candidate did not predict, '
            'from the configurator\'s own record of the device connection it supplied, and defects its own '
            'validation of the candidate and check of its behaviour table found: device evidence, not a grade.')
    context = Path(workspace)/'REPAIR_CONTEXT.json'
    _write(context, {'schema': 'candidate-repair-context/1', 'mode': 'repair',
        'task_contract': 'TASKS.json', 'start': start, 'feedback': 'DEFECTS.json', 'history': history, **unfinished,
        **({'device_answers': list(answers)} if answers else {}),
        'evidence_policy': what + (' The history holds this run\'s '
            'previous candidates with their probe records and live journals'
            + ('; instrument readings in those journals are readings of the emulated device, device evidence like any '
               'other' if readings else '') + '.' if history else '')
            + ' ' + unfinished_round.start(start, accepted, doubted=doubted) + ' ' + REPAIRING + ' '
            + (ANSWERED + ' ' if answers else '')
            + 'Worker reports are claims; compare them '
            'with the observed '
            'records. Do not access other '
            'runs, evaluator passwords, plaintext oracle files or hidden final answers. Preserve sealed inputs; '
            'write corrected outputs at the workspace root and explain each correction in NOTES.md.'})
    sources['REPAIR_CONTEXT.json'] = str(context)
    defects = Path(workspace)/'DEFECTS.json'; _write(defects, feedback)
    sources['DEFECTS.json'] = str(defects)
    return sources
