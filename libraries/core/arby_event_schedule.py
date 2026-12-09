"""Persistent event start times, processed by the portal independently of browsers."""
from contextlib import closing
from datetime import datetime
import json
import logging
import sqlite3
import threading
import time
import uuid

from libraries.core.arby_ambient import DEFAULT_DATABASE
from libraries.core.arby_content import default_content, validate_profile
from libraries.core.arby_visits import BOGOTA


def connection(database):
    db = sqlite3.connect(database, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def initialize(database=DEFAULT_DATABASE):
    from libraries.core.arby_support import initialize as support_initialize
    support_initialize(database)
    with closing(connection(database)) as db, db:
        # ends_at and restore remain only for compatibility with existing databases.
        db.execute('''CREATE TABLE IF NOT EXISTS event_schedules (
            id TEXT PRIMARY KEY, profile TEXT NOT NULL, starts_at REAL NOT NULL,
            ends_at REAL NOT NULL, restore INTEGER NOT NULL, state TEXT NOT NULL,
            previous TEXT, error TEXT NOT NULL DEFAULT '', next_retry REAL NOT NULL DEFAULT 0,
            cancelled INTEGER NOT NULL DEFAULT 0)''')
        db.execute('CREATE TABLE IF NOT EXISTS support_content (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)')


def list_schedules(database=DEFAULT_DATABASE):
    initialize(database)
    with closing(connection(database)) as db:
        rows = db.execute('SELECT * FROM event_schedules ORDER BY starts_at DESC').fetchall()
    return [{'id': row['id'], 'event_id': json.loads(row['profile'])['id'],
             'name': json.loads(row['profile'])['name'],
             'starts_at': datetime.fromtimestamp(row['starts_at'], BOGOTA).isoformat(),
             'state': row['state'], 'error': row['error']}
            for row in rows]


def create_schedule(value, database=DEFAULT_DATABASE, *, now=None):
    initialize(database)
    if not isinstance(value, dict) or set(value) != {'event_id', 'start'}:
        raise ValueError('Selecciona un evento y su fecha de inicio.')
    try:
        date = datetime.fromisoformat(value['start'])
        start = (date.replace(tzinfo=BOGOTA) if date.tzinfo is None else date).timestamp()
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('Introduce fechas y horas válidas.') from exc
    now = time.time() if now is None else now
    if not now < start:
        raise ValueError('El inicio debe ser futuro.')
    with closing(connection(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT value FROM support_content WHERE id=1').fetchone()
        content = json.loads(row[0]) if row else default_content()
        profile = next((p for p in content['profiles'] if p['id'] == value['event_id']), None)
        if profile is None:
            raise ValueError('Guarda el perfil antes de programarlo.')
        if db.execute("SELECT 1 FROM event_schedules WHERE state IN ('pending','starting','running','ending') AND starts_at = ?", (start,)).fetchone():
            raise ValueError('Ya hay otro evento programado para ese inicio.')
        db.execute('INSERT INTO event_schedules(id,profile,starts_at,ends_at,restore,state) VALUES(?,?,?,?,?,?)',
                   (uuid.uuid4().hex, json.dumps(validate_profile(profile), ensure_ascii=False), start, 0, 0, 'pending'))
    return list_schedules(database)


def cancel_schedule(identifier, database=DEFAULT_DATABASE, *, now=None):
    initialize(database)
    with closing(connection(database)) as db, db:
        row = db.execute('SELECT state FROM event_schedules WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise ValueError('No se encontró la programación.')
        if row['state'] == 'pending':
            db.execute("UPDATE event_schedules SET state='cancelled',cancelled=1 WHERE id=?", (identifier,))
        elif row['state'] in ('starting', 'running', 'ending'):
            db.execute("UPDATE event_schedules SET cancelled=1,next_retry=CASE WHEN state='running' THEN 0 ELSE next_retry END WHERE id=?", (identifier,))
    return list_schedules(database)


class EventScheduler:
    def __init__(self, database, system):
        self.database, self.system = database, system
        self.stop_event = threading.Event()
        self.thread = None

    def tick(self, now=None):
        now = time.time() if now is None else now
        initialize(self.database)
        restart = None
        with closing(connection(self.database)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            stored = db.execute('SELECT value FROM support_content WHERE id=1').fetchone()
            current = json.loads(stored[0]) if stored else default_content()
            mode = db.execute('SELECT mode FROM arby_ambient_settings WHERE id=1').fetchone()[0]
            for active in db.execute("SELECT id,profile FROM event_schedules WHERE state='running'").fetchall():
                if current['active'] != json.loads(active['profile']) or mode != 'evento':
                    db.execute("UPDATE event_schedules SET state='completed',error='El evento se cerró o se cambió manualmente.' WHERE id=?", (active['id'],))
            row = db.execute("""SELECT * FROM event_schedules WHERE
                (state='pending' AND starts_at<=?) OR
                (state='running' AND cancelled=1) OR
                (state IN ('starting','ending') AND next_retry<=?)
                ORDER BY CASE WHEN state='pending' THEN 1 ELSE 0 END,starts_at DESC LIMIT 1""", (now, now)).fetchone()
            if row is None:
                return
            identifier, state = row['id'], row['state']
            stored = db.execute('SELECT value FROM support_content WHERE id=1').fetchone()
            content = json.loads(stored[0]) if stored else default_content()
            if state == 'pending':
                mode = db.execute('SELECT mode FROM arby_ambient_settings WHERE id=1').fetchone()[0]
                previous = json.dumps({'profile': content['active'], 'mode': mode})
                content['active'] = json.loads(row['profile'])
                db.execute("UPDATE event_schedules SET state='starting',previous=? WHERE id=?", (previous, identifier))
                db.execute("UPDATE arby_ambient_settings SET mode='evento' WHERE id=1")
                state = 'starting'
                # After downtime apply only the latest due start, never replay older events.
                db.execute("UPDATE event_schedules SET state='missed',error='Sustituido por un inicio posterior.' WHERE state='pending' AND starts_at<=? AND id<>?", (now, identifier))
                db.execute("UPDATE event_schedules SET state='completed' WHERE state='running'")
            elif state == 'running' or (state == 'starting' and row['cancelled']):
                if content['active'] != json.loads(row['profile']):
                    db.execute("UPDATE event_schedules SET state='cancelled' WHERE id=?", (identifier,))
                    return
                content['active'] = None
                db.execute("UPDATE arby_ambient_settings SET mode='oficina' WHERE id=1")
                state = 'ending'
                db.execute("UPDATE event_schedules SET state='ending' WHERE id=?", (identifier,))
            if row['state'] in ('pending', 'running') or (row['state'] == 'starting' and state == 'ending'):
                db.execute('INSERT OR REPLACE INTO support_content VALUES(1,?)', (json.dumps(content, ensure_ascii=False),))
                db.execute('INSERT OR REPLACE INTO support_configuration_revision VALUES(1,?)', (uuid.uuid4().hex,))
            # A lease prevents another portal process from issuing the same restart concurrently.
            db.execute('UPDATE event_schedules SET next_retry=? WHERE id=?', (now + 90, identifier))
            restart = (identifier, state)
        identifier, state = restart
        try:
            self.system('arby')
        except Exception:
            with closing(connection(self.database)) as db, db:
                db.execute("UPDATE event_schedules SET error='No se pudo reiniciar Arby. Se reintentará automáticamente.',next_retry=? WHERE id=?", (now + 60, identifier))
            return
        with closing(connection(self.database)) as db, db:
            final = 'running' if state == 'starting' else ('cancelled' if row['cancelled'] else 'completed')
            db.execute('UPDATE event_schedules SET state=?,error=?,next_retry=0 WHERE id=?', (final, '', identifier))

    def start(self):
        def work():
            while not self.stop_event.is_set():
                try:
                    self.tick()
                except Exception:
                    logging.getLogger(__name__).exception('No se pudo revisar la programación de eventos')
                self.stop_event.wait(5)
        self.thread = threading.Thread(target=work, name='arby-event-scheduler', daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
