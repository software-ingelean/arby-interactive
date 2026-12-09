"""Scheduled starts stay active until a manual close or another activation."""
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from libraries.core.arby_content import update_content, load_content
from libraries.core.arby_ambient import load_ambient_settings
from libraries.core.arby_event_schedule import create_schedule, list_schedules, cancel_schedule, EventScheduler
from libraries.core.arby_visits import BOGOTA
from tests.test_event_content import profile


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / 'settings.sqlite3'
        update_content(profile(), database=self.database)
        self.start = datetime(2027, 1, 10, 9, tzinfo=BOGOTA).timestamp()
        self.system = Mock()
        self.scheduler = EventScheduler(self.database, self.system)

    def create(self, **changes):
        return create_schedule({**{'event_id': 'feria', 'start': '2027-01-10T09:00'}, **changes},
                               self.database, now=self.start - 60)

    def test_start_applies_snapshot_once_and_never_closes_automatically(self):
        self.create()
        update_content(profile(context='Una edición posterior.'), database=self.database)
        self.scheduler.tick(self.start)
        self.scheduler.tick(self.start + 86400 * 30)
        self.assertEqual(load_content(self.database)['active'], profile())
        self.assertEqual(load_ambient_settings(self.database).mode, 'evento')
        self.assertEqual(self.system.call_count, 1)
        self.assertEqual(list_schedules(self.database)[0]['state'], 'running')
        self.assertNotIn('ends_at', list_schedules(self.database)[0])

    def test_same_start_and_past_dates_are_rejected_but_later_starts_are_allowed(self):
        self.create()
        with self.assertRaisesRegex(ValueError, 'otro evento'):
            self.create()
        with self.assertRaisesRegex(ValueError, 'futuro'):
            self.create(start='2027-01-09T09:30')
        self.create(start='2027-01-10T09:30')
        self.assertEqual(len(list_schedules(self.database)), 2)

    def test_legacy_end_dates_do_not_close_events(self):
        from contextlib import closing
        from libraries.core.arby_event_schedule import connection
        self.create()
        with closing(connection(self.database)) as db, db:
            db.execute('UPDATE event_schedules SET ends_at=?,restore=1', (self.start + 3600,))
        self.scheduler.tick(self.start)
        self.scheduler.tick(self.start + 86400)
        self.assertEqual(list_schedules(self.database)[0]['state'], 'running')
        self.assertEqual(load_content(self.database)['active'], profile())
        self.assertEqual(self.system.call_count, 1)

    def test_after_downtime_only_the_latest_due_start_is_applied(self):
        self.create()
        update_content(profile(id='colegio', name='Colegio'), database=self.database)
        self.create(event_id='colegio', start='2027-01-10T10:00')
        self.scheduler.tick(self.start + 7200)
        self.assertEqual(load_content(self.database)['active']['id'], 'colegio')
        self.assertEqual(self.system.call_count, 1)
        self.assertEqual(sorted(row['state'] for row in list_schedules(self.database)), ['missed', 'running'])

    def test_restart_failure_retries_without_republishing_the_profile(self):
        self.create()
        self.system.side_effect = [ValueError('offline'), None]
        self.scheduler.tick(self.start)
        self.scheduler.tick(self.start + 30)
        self.assertEqual(self.system.call_count, 1)
        self.scheduler.tick(self.start + 61)
        self.assertEqual(list_schedules(self.database)[0]['state'], 'running')
        self.assertEqual(load_content(self.database)['active'], profile())

    def test_cancel_pending_and_manually_close_running(self):
        identifier = self.create()[0]['id']
        cancel_schedule(identifier, self.database)
        self.scheduler.tick(self.start)
        self.system.assert_not_called()
        identifier = next(row['id'] for row in self.create() if row['state'] == 'pending')
        self.scheduler.tick(self.start)
        cancel_schedule(identifier, self.database)
        self.scheduler.tick(self.start + 11)
        self.assertIsNone(load_content(self.database)['active'])
        self.assertEqual(load_ambient_settings(self.database).mode, 'oficina')
        self.assertEqual(next(s for s in list_schedules(self.database) if s['id'] == identifier)['state'], 'cancelled')

    def test_scheduled_profile_cannot_be_deleted(self):
        self.create()
        with self.assertRaisesRegex(ValueError, 'programación'):
            update_content(delete=True, profile_id='feria', database=self.database)

    def test_manual_switch_is_preserved_and_marks_the_old_start_closed(self):
        self.create()
        self.scheduler.tick(self.start)
        update_content(activate=True, profile_id='toco-madera', database=self.database)
        self.scheduler.tick(self.start + 1)
        self.assertEqual(load_content(self.database)['active']['id'], 'toco-madera')
        self.assertEqual(list_schedules(self.database)[0]['state'], 'completed')
        self.assertEqual(self.system.call_count, 1)
