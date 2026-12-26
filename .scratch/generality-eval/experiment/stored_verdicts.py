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

from generative_driver.configurator import Controller
from generative_driver.verdict import REPLAY_IDENTITY_ONLY, own_verdict

GRADES = {True: 'equivalent', False: 'not equivalent', None: 'unknown'}
CLAIMS = ('equivalent', 'not equivalent', 'identity alone', 'unscored', 'could not be asked')


def claim(own):
    """The name of an own verdict in the table. `identity alone` is a "not equivalent" given because the one probe
    record in the package is of the identity, which tells nothing of the driver: its worker recorded no function, or
    the run is of an earlier version, whose emit stage could take the identity's record although there was a function's.
    A rule that could not be asked did not leave a run unscored."""
    if any(row['id'] == 'own_verdict' for row in own['diff']):
        return 'could not be asked'
    if any(row['reason'] == REPLAY_IDENTITY_ONLY for row in own['diff']):
        return 'identity alone'
    return 'unscored' if own['equivalent'] is None else GRADES[own['equivalent']]


def copied(home, folder):
    """Copy the records of the service at `home`, as they were at one moment, into `folder`.

    Two readings of its files that agree show them as they were between the two. A service that stopped there would have
    left the same, so SQLite recovers the records from the copy, and it leaves no file of its own in the home. When the
    readings differ, a service is writing, and the records are copied under SQLite's lock."""
    stored = Path(home).expanduser().resolve() / 'runs.sqlite3'

    def read():
        files = {stored.name: stored.read_bytes()}
        # A service that has the records open keeps its last writes in this file.
        log = stored.with_name(stored.name + '-wal')
        with contextlib.suppress(FileNotFoundError):
            files[log.name] = log.read_bytes()
        return files

    files = read()
    if files == read():
        for name, content in files.items():
            (Path(folder) / name).write_bytes(content)
        return
    with contextlib.closing(sqlite3.connect(stored.as_uri() + '?mode=ro', uri=True)) as source:
        with contextlib.closing(sqlite3.connect(Path(folder) / stored.name)) as copy:
            source.backup(copy)


def graded_runs(home):
    """(the kit's claim, the grader's verdict, the firmware's hash) of each run on a supplied device in `home` whose
    client posted a verdict."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copied(home, folder)
        with contextlib.closing(Controller(folder)) as controller:
            with controller.store.db() as db:
                rows = db.execute('SELECT runs.id, spec, payload FROM runs '
                                  "JOIN verdicts ON verdicts.id = runs.id || ':final'").fetchall()
            for row in rows:
                spec, posted = json.loads(row['spec']), json.loads(row['payload'])['equivalence']
                if spec.get('device') and posted['basis'] == 'evaluator':
                    own = own_verdict(controller.store, controller.log, row['id'])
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
