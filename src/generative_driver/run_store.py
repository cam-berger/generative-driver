"""What is recorded about a run, and how it is read and written.

The service keeps its runs in one SQLite file of its home: each run's status and progress, its events, assignments,
worker reports, accepted handoffs and verdicts. Everything the configurator decides rests on these records, so the
parts that prepare a stage, check it, answer its worker's calls and judge the driver all take the store, and none of
them holds state of its own (split-configurator, in `.scratch/resolved.md`)."""
import json
import sqlite3
import time
from contextlib import contextmanager, nullcontext

from .client_interface import PROTOCOL

STAGES = ('acquire', 'interpret', 'probe', 'ground', 'emit', 'reuse')
TERMINAL = {'completed', 'failed', 'cancelled', 'blocked'}
# The run's one final verdict is stored in verdicts under this id suffix; it is not an evaluator stage verdict.
FINAL = ':final'


def json_text(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def final_verdict(db, run_id):
    row = db.execute('SELECT payload FROM verdicts WHERE id=?', (run_id + FINAL,)).fetchone()
    return json.loads(row['payload']) if row else None


def has_terminal_final_failure(db, run_id):
    """Only the gated protocol's terminal shapes, which no stage produces any more and runs recorded before keep: the
    progress flag, or a frozen final evaluation that failed for the model inside reuse. The final verdict
    (`<run_id>:final`) ends a completed run whatever it says, so it is never one of them."""
    saved = db.execute('SELECT payload FROM progress WHERE run_id=?', (run_id,)).fetchone()
    if saved and json.loads(saved['payload']).get('terminal_final_failure'):
        return True
    # Also recognize verdicts saved by versions that could lose the progress
    # marker to cancellation, or by a process that stopped after saving a verdict.
    verdicts = db.execute("SELECT payload FROM verdicts WHERE run_id=? AND stage!='finalize'", (run_id,)).fetchall()
    return any(value.get('final_evaluation') is True and value.get('fault') == 'model'
               and value.get('verdict') == 'failed' and not value.get('route')
               for value in (json.loads(row['payload']) for row in verdicts))


class RunStore:
    """The records of the runs of one home, in the SQLite file at `path`. `db()` gives a connection that commits when
    its block ends, and a method given a `db` writes in the caller's transaction."""

    def __init__(self, path):
        self.path = path
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, request_id TEXT UNIQUE, spec TEXT NOT NULL,
                    status TEXT NOT NULL, stage TEXT, reason TEXT, created REAL NOT NULL,
                    updated REAL NOT NULL, cancelled INTEGER DEFAULT 0, uncertain INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                    kind TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, stage TEXT NOT NULL,
                    payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS handoffs (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, stage TEXT NOT NULL,
                    payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS verdicts (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, stage TEXT NOT NULL,
                    payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS assignments (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, stage TEXT NOT NULL,
                    state TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS bindings (
                    identity TEXT PRIMARY KEY, run_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS progress (
                    run_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            ''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(runs)')}
            if 'outcome_category' not in columns:
                db.execute("ALTER TABLE runs ADD COLUMN outcome_category TEXT NOT NULL DEFAULT 'unknown'")
            if 'sealed' not in columns:
                db.execute('ALTER TABLE runs ADD COLUMN sealed INTEGER NOT NULL DEFAULT 0')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=20)
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA busy_timeout=20000')
            with db:
                yield db
        finally:
            db.close()

    def event(self, run_id, kind, payload, db=None):
        if db is None:
            with self.db() as own:
                return self.event(run_id, kind, payload, own)
        cursor = db.execute('INSERT INTO events(run_id,kind,payload,created) VALUES(?,?,?,?)',
                   (run_id, kind, json_text(payload), time.time()))
        return cursor.lastrowid

    def state(self, run_id, status, reason=None, stage=None, *, outcome_category=None, from_verdict=False, db=None):
        """Change a run's status unless it was cancelled. Cancellation never replaces the completed status of a run
        with a final verdict.

        `from_verdict` completes the run from its recorded final verdict, even when a cancellation arrived after the
        verdict was committed: the verdict ends the run whatever happens next. Given `db`, the change commits with the
        caller's transaction."""
        category = status if status in ('completed', 'cancelled') else outcome_category or 'unknown'
        if category not in ('completed','safety','integrity','operator','host','model','cancelled','unknown'):
            raise ValueError('Invalid owner outcome category')
        if from_verdict and status != 'completed':
            raise ValueError('Only completion follows from a final verdict')
        with self.db() if db is None else nullcontext(db) as db:
            if from_verdict:
                changed = db.execute('UPDATE runs SET status=?,reason=?,stage=COALESCE(?,stage),updated=?,outcome_category=?,cancelled=0 '
                                     'WHERE id=? AND EXISTS(SELECT 1 FROM verdicts WHERE id=?)',
                                     (status, reason, stage, time.time(), category, run_id, run_id + FINAL))
            else:
                changed = db.execute('UPDATE runs SET status=?,reason=?,stage=COALESCE(?,stage),updated=?,outcome_category=? WHERE id=? '
                                     "AND (cancelled=0 OR ?='cancelled') AND NOT (?='cancelled' AND status='completed' "
                                     'AND EXISTS(SELECT 1 FROM verdicts WHERE id=?))',
                                     (status, reason, stage, time.time(), category, run_id, status, status, run_id + FINAL))
            if changed.rowcount:
                if status in TERMINAL:
                    db.execute("UPDATE assignments SET state=? WHERE run_id=? AND state='active'",(status,run_id))
                self.event(run_id, 'run.' + status,
                           {'stage': stage, 'reason': reason, 'outcome_category': category}, db)

    def row(self, run_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None:
            raise ValueError('Unknown run_id')
        return row

    def run_of_request(self, request_id):
        """The id of the run that was started with `request_id`: a client that never got its `start`'s reply finds
        its run by the id it chose, and starts nothing by asking."""
        found = None
        if isinstance(request_id, str):
            with self.db() as db:
                found = db.execute('SELECT id FROM runs WHERE request_id=?', (request_id,)).fetchone()
        if found is None:
            raise ValueError('Unknown request_id')
        return found['id']

    def progress(self, run_id, db=None):
        if db is None:
            with self.db() as own:
                return self.progress(run_id, own)
        saved = db.execute('SELECT payload FROM progress WHERE run_id=?', (run_id,)).fetchone()
        progress = json.loads(saved['payload']) if saved else None
        if (not isinstance(progress, dict) or 'maintenance_cycles' in progress
                or not {'revision', 'next_stage', 'repairs', 'feedback'} <= progress.keys()
                or progress['next_stage'] not in (*STAGES, 'finalize', None) or progress.get('protocol', PROTOCOL) != PROTOCOL):
            raise ValueError('Unsupported saved workflow progress; start a new six-stage run')
        if 'protocol' not in progress:
            # Its quality gates and evaluator feedback are never replayed under the assistive protocol.
            raise ValueError('Run was created under the earlier gated protocol; start a new run')
        return progress

    def accepted(self, run_id, db=None):
        """The handoffs the run has accepted, in the order it accepted them."""
        if db is None:
            with self.db() as own:
                return self.accepted(run_id, own)
        return [json.loads(row['payload']) for row in
                db.execute('SELECT payload FROM handoffs WHERE run_id=? ORDER BY rowid', (run_id,))]

    def assignment(self, assignment_id):
        """What the worker of one assignment was given, as it was recorded when the stage began."""
        with self.db() as db:
            row = db.execute('SELECT payload FROM assignments WHERE id=?', (assignment_id,)).fetchone()
        return json.loads(row['payload'])

    def finished(self, run_id, assignment=None):
        """The configurator's tool.finished records of one assignment, or of the whole run without one, in order."""
        with self.db() as db:
            rows = db.execute("SELECT payload FROM events WHERE run_id=? AND kind='tool.finished' ORDER BY seq", (run_id,)).fetchall()
        events = [json.loads(row['payload']) for row in rows]
        return [event for event in events if assignment is None or event.get('assignment_id') == assignment['id']]

    def recorded(self, run_id, assignment, kinds):
        """The events of one assignment that are of these `kinds`, in order, each as its kind and its data."""
        with self.db() as db:
            rows = db.execute('SELECT kind, payload FROM events WHERE run_id=? AND kind IN ('
                              + ','.join('?' * len(kinds)) + ') ORDER BY seq', (run_id, *kinds)).fetchall()
        return [(row['kind'], event) for row in rows for event in [json.loads(row['payload'])]
                if event.get('assignment_id') == assignment['id']]

    def started(self, run_id, assignment):
        """The configurator's tool.started records of one assignment, in order, each with its dispatch id."""
        with self.db() as db:
            rows = db.execute("SELECT seq, payload FROM events WHERE run_id=? AND kind='tool.started' ORDER BY seq",
                              (run_id,)).fetchall()
        return [{**event, 'dispatch_id': str(row['seq'])} for row in rows for event in [json.loads(row['payload'])]
                if event.get('assignment_id') == assignment['id']]

    def binding_state(self, run_id, until=None):
        """Per-run serial facts, from the run's events up to sequence number `until` when given: whether the device was
        listened to, whether opening it resets it, and whether, with no listen succeeding, one failed outside the
        worker's own arguments (`unheard`): it was dispatched and never recorded a result, ended in an error or a
        declared fault, or the gateway refused it for an operator or host fault (no port matches the bound device). The
        listen tool's refusal of the worker's own seconds or baudrate declares neither, so it is the worker's to fix."""
        listened = resets = overridden = failed = False
        pending = set()
        with self.db() as db:
            rows = db.execute("SELECT seq,kind,payload FROM events WHERE run_id=? AND kind IN "
                              "('tool.started','tool.finished','tool.refused','operator.response')"
                              + (' AND seq<=?' if until is not None else '') + ' ORDER BY seq',
                              (run_id,) + ((until,) if until is not None else ())).fetchall()
        for row in rows:
            data = json.loads(row['payload'])
            listen = data.get('name') == 'acquire_serial_listen'
            if row['kind'] == 'tool.started' and listen:
                pending.add(str(row['seq']))
            elif row['kind'] == 'tool.finished' and listen:
                pending.discard(str(data.get('dispatch_id')))
                result = data.get('result') if isinstance(data.get('result'), dict) else {}
                if data.get('ok'):
                    listened = True
                    resets = resets or (not overridden and bool(result.get('unsolicited_output')))
                elif 'error' in result or result.get('fault') in ('operator', 'host'):
                    failed = True
            elif row['kind'] == 'tool.refused' and listen and data.get('fault') in ('operator', 'host'):
                failed = True
            elif row['kind'] == 'operator.response':
                observed = data.get('observation') or {}
                if observed.get('binding_property') == 'resets_on_open' and observed.get('value') is False:
                    resets, overridden = False, True
        return {'listened': listened, 'resets_on_open': resets, 'unheard': not listened and (failed or bool(pending))}
