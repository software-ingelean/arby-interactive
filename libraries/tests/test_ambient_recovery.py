"""Startup reads must allow SQLite to recover an interrupted transaction."""

from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from libraries.core.arby_ambient import (
    AmbientSettings, load_ambient_settings, save_ambient_settings,
)


class AmbientRecoveryTests(unittest.TestCase):
    def test_startup_recovers_hot_journal_and_preserves_committed_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.sqlite3'
            saved = AmbientSettings(mode='evento')
            save_ambient_settings(saved, path)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE recovery_fixture (value BLOB)')
                db.executemany('INSERT INTO recovery_fixture VALUES (zeroblob(4096))',
                               [()] * 100)
            # Force dirty pages to disk, then exit without rollback or close.
            subprocess.run([sys.executable, '-c', '''
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=5')
db.execute('BEGIN IMMEDIATE')
db.execute("UPDATE arby_ambient_settings SET mode='oficina'")
db.execute('UPDATE recovery_fixture SET value=randomblob(4096)')
os._exit(0)
''', str(path)], check=True)
            self.assertTrue(Path(str(path) + '-journal').exists())
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                with self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
                    db.execute('PRAGMA table_info(arby_ambient_settings)').fetchall()
            self.assertEqual(load_ambient_settings(path), saved)

    def test_missing_database_returns_defaults_without_creating_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.sqlite3'
            self.assertEqual(load_ambient_settings(path), AmbientSettings())
            self.assertFalse(path.exists())
