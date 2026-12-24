"""How often the kit's own "equivalent" was false over the graded runs a service holds (generality-eval ticket 06).

    PYTHONPATH=src python .scratch/generality-eval/experiment/stored_verdicts.py HOME [HOME ...]

HOME is the home of a service whose clients posted verdicts on runs on supplied devices. The kit's rule judges each of
those runs again from its records. No model runs, no device is reached and a home is only read: the script works on a
copy of `runs.sqlite3` and reads each driver where its run left it. It asks the rule of the kit it runs with, so a
checkout with a stricter rule shows what that rule would have said of the same runs.

It prints counts alone, and names no run, device or path. The grader's verdict is taken as the truth. A run whose files
are gone, or whose driver this version of the kit does not read, could not be asked. No interval is printed: runs on one
device are not independent (ADR 0013, decision 3), and the records do not say which devices are.
"""
import contextlib
import json
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

from generative_driver.configurator import REPLAY_IDENTITY_ONLY, Controller

GRADES = {True: 'equivalent', False: 'not equivalent', None: 'unknown'}
CLAIMS = ('equivalent', 'not equivalent', 'identity alone', 'unscored', 'could not be asked')


def claim(own):
    """The name of an own verdict in the table. `identity alone` is a "not equivalent" given because the one probe
    record in the package is of the identity: that tells which record the emit stage took, and nothing of the driver.
    A rule that could not be asked did not leave a run unscored."""
    if any(row['id'] == 'own_verdict' for row in own['diff']):
        return 'could not be asked'
    if any(row['reason'] == REPLAY_IDENTITY_ONLY for row in own['diff']):
        return 'identity alone'
    return 'unscored' if own['equivalent'] is None else GRADES[own['equivalent']]


def copied(home, folder):
    """Copy the records of the service at `home`, as they were at one moment, into `folder`.

    A copy under SQLite's lock is of one moment, but SQLite then leaves files of its own in a home whose records no one
    has open. A `-wal` file beside them shows that a service has. Without one they are read as unchanging, with no lock,
    and that copy counts only when nothing wrote to them meanwhile."""
    stored = Path(home).expanduser().resolve() / 'runs.sqlite3'

    def state():
        return Path(f'{stored}-wal').exists(), stored.stat().st_mtime_ns

    def copy(how):
        with contextlib.closing(sqlite3.connect(stored.as_uri() + how, uri=True)) as source:
            with contextlib.closing(sqlite3.connect(Path(folder) / stored.name)) as target:
                source.backup(target)

    before = state()
    if not before[0]:
        with contextlib.suppress(sqlite3.DatabaseError):
            copy('?immutable=1')
            if state() == before:
                return
    copy('?mode=ro')


def graded_runs(home):
    """(the kit's claim, the grader's verdict, the firmware's hash) of each run on a supplied device in `home` whose
    client posted a verdict."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copied(home, folder)
        with contextlib.closing(Controller(folder)) as controller:
            with controller._db() as db:
                rows = db.execute('SELECT runs.id, spec, payload FROM runs '
                                  "JOIN verdicts ON verdicts.id = runs.id || ':final'").fetchall()
            for row in rows:
                spec, posted = json.loads(row['spec']), json.loads(row['payload'])['equivalence']
                if spec.get('device') and posted['basis'] == 'evaluator':
                    own = controller._own_verdict(row['id'])
                    yield claim(own), GRADES[posted['equivalent']], spec['firmware']['sha256']


def report(homes):
    runs = [run for home in homes for run in graded_runs(home)]
    counts = Counter((own, grade) for own, grade, _ in runs)
    print(f'{len(runs)} graded runs, on {len({firmware for _, _, firmware in runs})} firmware images')
    print(f'{"the kit says":<20}' + ''.join(f'{"grader: " + grade:>24}' for grade in GRADES.values()))
    for own in CLAIMS:
        print(f'{own:<20}' + ''.join(f'{counts[own, grade]:>24}' for grade in GRADES.values()))
    false = counts['equivalent', 'not equivalent']
    print(f'false claims: {false} of {false + counts["equivalent", "equivalent"]} "equivalent" of the kit that the '
          'grader decided')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    report(sys.argv[1:])
