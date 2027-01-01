"""The reading of a run's firmware sources, which the configurator makes before the acquire worker starts.

No worker takes part in it, so no tool call cuts it off, and the worker learns how each source ended and never what it
was (ADR 0020, decision 3). Each source is read in a process of its own, as the kit's analysis is, and a cancel, a
shutdown or the end of the run's budget stops that process. Blocks that were confirmed stay in the run's folder, so a
restarted run reads only what is missing, and a chip that was stopped is returned to its application even then
(`firmware-acquisition` ticket 02)."""
import json
import math
import time
from pathlib import Path

from . import tool_process
from ._toolchain.firmware_readers import CHIPS, COMPLETE, FAILED
from .firmware_sources import KEY
from .integrity import digest

_TOOL = 'read_firmware_source'
_FOLDER = 'firmware'
_OUTCOME = 'outcome.json'
_READ = ('The configurator read the firmware of this device before this stage and gives it to interpretation, so do '
         'not look for it. sources says how each source that the operator listed ended.')
_NOT_READ = ('The operator listed firmware sources, and none gave a complete reading. sources says how each ended. Go '
             'on without them: a firmware file among the inputs can be imported with acquire_firmware_artifact.')


def read(store, kit, spec, run_dir):
    """What reading the run's firmware sources gave, or None when the run lists none: `files` to hand on by their
    SHA-256, and `sources`, how each one that was tried ended, as a worker may read it.

    The sources are tried in order, and the first complete reading ends the attempt. One that an earlier attempt of
    the run completed is used while its files are unchanged. Raises `tool_process.Unfinished` when the run's limits
    stop a reading."""
    if not spec.get(KEY):
        return None
    kept = _kept(run_dir / _FOLDER / _OUTCOME)
    if kept:
        return kept
    run_id, cancel = run_dir.name, kit.cancel_of(run_dir.name)
    limits = tool_process.Limits(expires=math.inf, budget_ends=store.row(run_id)['created'] + spec['budget_seconds'],
                                 cancelled=lambda: cancel is not None and cancel.is_set(), closing=kit.closing)
    # A reading can take minutes, and the run's status shows the stage it belongs to meanwhile.
    store.state(run_id, 'running', stage='acquire')
    ended, files = [], {}
    for number, source in enumerate(spec[KEY], 1):
        result = _one(store, kit, run_dir, number, source, 'reset' in spec['effects'], limits)
        ended.append({'number': number, 'reader': source['reader'], 'state': result['state'],
                      'reason': result['reason']})
        if result['state'] == COMPLETE:
            files = result['files']
            outcome = {'files': files, 'sources': ended}
            (run_dir / _FOLDER / _OUTCOME).write_text(json.dumps(outcome, indent=1), encoding='utf-8')
            break
    return {'files': files, 'sources': ended}


def told(outcome):
    """What the acquire worker learns of a reading's `outcome`."""
    return {'meaning': _READ if outcome['files'] else _NOT_READ, 'sources': outcome['sources']}


def changed(outcome):
    """The files of a reading's `outcome` whose bytes are no longer those it handed on."""
    return [path for path, expected in outcome['files'].items() if not _holds(path, expected)]


def _kept(path):
    """The outcome of a complete reading that an earlier attempt left in `path`, while its files are unchanged, or
    None."""
    try:
        outcome = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return outcome if not changed(outcome) else None


def _holds(path, expected):
    try:
        return digest(path) == expected
    except (OSError, ValueError):
        return False


def _one(store, kit, run_dir, number, source, allow_reset, limits):
    """The result of `read_firmware_source` for the source of this number, as an event of the run tells it. A reading
    that raised counts as failed. One that the run's limits stopped is recorded and raised again."""
    run_id, folder = run_dir.name, run_dir / _FOLDER / ('%d-%s' % (number, source['reader']))
    told_of = {'number': number, 'reader': source['reader']}
    began = time.monotonic()

    def finished(**facts):
        store.event(run_id, 'firmware_source.finished',
                    {**told_of, **facts, 'seconds': round(time.monotonic() - began, 1)})

    reason = limits.stop()
    if reason is not None:
        raise tool_process.Unfinished(_TOOL, reason)  # Not begun, so nothing was stopped for it.
    store.event(run_id, 'firmware_source.started', told_of)
    try:
        result = tool_process.run(
            _TOOL, {'run_dir': str(folder), 'source': source, 'allow_reset': allow_reset},
            directory=run_dir / 'tool-calls', stop=limits.stop,
            context={'log': str(kit.log.path), 'run_id': run_id, 'stage': 'acquire'})
        if 'error' not in result:
            finished(**{key: result[key] for key in ('state', 'reason', 'cause', 'details',
                                                     'returned_to_application')})
            return result
        failed = {'cause': result['error'], 'returned_to_application': None}
    except tool_process.Unfinished as unfinished:
        returned = _returned(source, folder, allow_reset)
        if unfinished.reason != 'raised':
            finished(stopped=unfinished.reason, returned_to_application=returned)
            raise
        failed = {'cause': str(unfinished), 'returned_to_application': returned}
    result = {'state': FAILED, 'reason': 'The reading ended without a result', 'details': {}, **failed}
    finished(**result)
    return result


def _returned(source, folder, allow_reset):
    """Return a chip whose reading ended without saying so to its application, and whether that worked. None for a
    source that no launch stops, a file or a chip without the reset grant."""
    if not allow_reset or source['reader'] not in CHIPS:
        return None
    Path(folder).mkdir(parents=True, exist_ok=True)
    reader = CHIPS[source['reader']](source, folder, allow_reset)
    reader.entered = True
    return reader.leave()
