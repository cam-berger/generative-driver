"""A round of interpretation that ended without a usable model, and where the repair after it starts (run-faults ticket
08).

The worker of such a round ran and left no model behind an intact seal (`device_evidence.absent_model`). The repair
after it starts from the newest model that names operations, and is told what the device did against that model. In a
run that has none it starts from the firmware, or from the device where there is no firmware. `REPAIR_CONTEXT.json` in
the next workspace is the one place that says which, on both paths: the worker's prompt and brief send it there. The
notes the round left go on as claims. They are no artifact of its handoff, because a later stage takes the model of the
latest interpretation that handed anything on."""
import hashlib
from pathlib import Path

from . import device_answers, device_evidence, handoffs
from .integrity import IntegrityError, digest
from .warning_repair import CHECKING, from_testers

# Where the next workspace holds the notes of the round.
NOTES = 'unfinished-round/NOTES.md'
_ENDED = 'The previous round ended without a usable model. '
_CLAIMS = ('The notes of the previous round, which ended without a usable model. They are the claims of a worker that '
           'did not finish. They are not evidence, and they can be wrong.')


def observed(folder):
    """What the check of an interpretation finds when its worker left no model in `folder`: the difference that starts
    a repair, the file that is not handed on, and the notes of the round by path and hash. None when it left one."""
    absent = device_evidence.absent_model(folder)
    if absent is None:
        return None
    model, notes = Path(folder) / 'model.json', Path(folder) / 'NOTES.md'
    [defect] = absent[0]['defects']
    return {'device_diff': absent,
            'dropped': [{'path': str(model), 'reason': defect['what']}] if model.is_file() else [],
            'notes': {'unfinished_notes': {'path': str(notes), 'sha256': digest(notes)}} if notes.is_file() else {}}


def lost(accepted):
    """The rounds of interpretation since the newest model, newest first: each ended without a usable one."""
    rounds = []
    for handoff in reversed(accepted or ()):
        if handoff['stage'] == 'interpret':
            if not handoffs.configurator_notes(handoff).get('device_diff'):
                break
            rounds.append(handoff)
    return rounds


def feedback(diff, before):
    """What the repair after such a round is told: `diff`, which says that the round left no model, beside what the
    device did against the model that is the start. The round itself was told that, in its own feedback `before`. The
    claims of testers go on alone, since no repair gets both (`warning_repair.from_testers`)."""
    if from_testers(before):
        return before
    # The entry of an earlier round that left no model names the hash of none.
    lost_too = lambda entry: entry.get('source') == 'model_contract' and entry['model']['sha256'] is None
    return [*diff, *(entry for entry in before or () if not lost_too(entry))]


def answers(accepted, revision):
    """The device's answers that the repair `revision` is given as context: those to the model it starts from, so of the
    revision before any round that left none."""
    return device_answers.listed(accepted, revision - 1 - len(lost(accepted)))


def start(folder, accepted, *, doubted=False, source='the firmware'):
    """The sentence that goes with `start` in a repair's context: `folder` holds the newest model that names operations,
    or is None. `doubted` says that testers doubt the model, and `source` names what else there is to start from."""
    if folder is None:
        return _ENDED + 'Start from ' + source + '.'
    return ((_ENDED + folder + ' holds the newest model that names operations. ' if lost(accepted) else '')
            + 'Start from ' + folder + ('. ' + CHECKING if doubted else ' and change what the evidence contradicts.'))


def notes(accepted, target):
    """Writes the notes of the last round to the file `target` when that round ended without a usable model, and gives
    what a repair's context says of them, or {} when there are none. Notes that are no longer the bytes the
    configurator hashed stop the run."""
    rounds = lost(accepted)
    found = handoffs.configurator_notes(rounds[0]).get('unfinished_notes') if rounds else None
    if not found:
        return {}
    try:
        content = Path(found['path']).read_bytes()
    except OSError:
        content = None
    if content is None or hashlib.sha256(content).hexdigest() != found['sha256']:
        raise IntegrityError('The notes of the unfinished round differ from their recorded hash: ' + found['path'])
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return {'unfinished_notes': NOTES, 'unfinished_notes_meaning': _CLAIMS}
