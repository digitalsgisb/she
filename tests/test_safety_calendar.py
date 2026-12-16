"""Safety Calendar: events, weekly repeats, Selangor holidays and the 8am Executive digest."""
import json
import sys
import types
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

import reporting_alerts
import safety_calendar as cal
import server
import test_server


def at(text):
    """A Malaysia-time moment as a Unix timestamp."""
    return datetime.fromisoformat(text + '+08:00').timestamp()


ICS = '\r\n'.join([
    'BEGIN:VCALENDAR',
    'BEGIN:VEVENT', 'DTSTART;VALUE=DATE:20261225', 'SUMMARY:Christmas Day', 'DESCRIPTION:Public holiday', 'END:VEVENT',
    'BEGIN:VEVENT', 'DTSTART;VALUE=DATE:20270201', 'SUMMARY:Federal Territory Day (regional holiday)',
    'DESCRIPTION:Public holiday in Kuala Lumpur\\, Labuan\\, Putrajaya', 'END:VEVENT',
    'BEGIN:VEVENT', 'DTSTART;VALUE=DATE:20270201', 'SUMMARY:Thaipusam (regional holiday)',
    'DESCRIPTION:Public holiday in Johor\\, Kedah\\, Negeri Sembilan\\, Penang\\, Perak\\, Selan',
    ' gor\\, Kuala Lumpur\\, Putrajaya', 'END:VEVENT',
    'BEGIN:VEVENT', 'DTSTART;VALUE=DATE:20261224', 'SUMMARY:Christmas Eve',
    'DESCRIPTION:Observance\\nTo hide observances\\, go to Google Calendar Settings', 'END:VEVENT',
    'END:VCALENDAR'])


class SafetyCalendarTests(unittest.TestCase):
    setUp = test_server.AccountFlowTests.setUp
    tearDown = test_server.AccountFlowTests.tearDown
    first_admin = test_server.AccountFlowTests.first_admin
    login = test_server.AccountFlowTests.login
    request = test_server.AccountFlowTests.request

    def accounts(self):
        self.first_admin()
        self.admin, self.admin_csrf = self.login('admin', 'AdminPassword123!')
        ids = {}
        for name, role in (('exec', 'executive'), ('worker', 'user'), ('committee', 'safety_committee')):
            status, result, _ = self.request('/api/users', 'POST', dict(username=name, display_name=name.title(),
                password='PasswordForTest123!', role=role), self.admin, self.admin_csrf)
            self.assertEqual(status, 201, result)
            ids[name] = result['user']['id']
        self.ids = ids
        self.exec, self.exec_csrf = self.login('exec', 'PasswordForTest123!')
        self.worker, self.worker_csrf = self.login('worker', 'PasswordForTest123!')
        self.committee, _ = self.login('committee', 'PasswordForTest123!')

    def event(self, **extra):
        return {**dict(date='2027-03-03', title='SDY Gemba', category='gemba', start_time='11:30', section='FC'), **extra}

    def test_december_board_is_imported_and_everyone_can_view(self):
        self.accounts()
        status, month, _ = self.request('/api/safety-calendar?from=2026-12-01&to=2026-12-31', cookie=self.worker)
        self.assertEqual(status, 200, month)
        self.assertFalse(month['can_edit'])
        titles = [(e['date'], e['title']) for e in month['events']]
        self.assertIn(('2026-12-07', 'Air Stack Emission Monitoring at Chimney'), titles)
        self.assertEqual(sum(t == 'SDY Gemba' for _, t in titles), 5)
        legal = next(e for e in month['events'] if e['title'].startswith('Legal & EIA'))
        self.assertEqual((legal['start_time'], legal['end_time'], legal['trainer'], legal['done']), ('09:00', '17:00', 'En Khairi', True))
        self.assertTrue(next(e for e in month['events'] if e['date'] == '2026-12-02')['done'])
        self.assertEqual(next(e for e in month['events'] if e['date'] == '2026-12-11')['category'], 'holiday')
        self.assertTrue(self.request('/api/safety-calendar?from=2026-12-01&to=2026-12-31', cookie=self.exec)[1]['can_edit'])
        self.assertEqual(self.request('/api/safety-calendar?from=2026-12-01&to=2026-12-31', cookie=self.committee)[0], 200)
        self.assertEqual(self.request('/api/safety-calendar?from=2026-12-01&to=2026-12-31')[0], 401)
        self.assertEqual(self.request('/api/safety-calendar?from=2026-12-01&to=2027-06-01', cookie=self.exec)[0], 400)
        self.assertEqual(self.request('/api/safety-calendar/today', cookie=self.worker)[0], 200)

    def test_executives_add_edit_complete_and_delete_events(self):
        self.accounts()
        status, result, _ = self.request('/api/safety-calendar/events', 'POST', self.event(), self.worker, self.worker_csrf)
        self.assertEqual(status, 403)
        status, result, _ = self.request('/api/safety-calendar/events', 'POST', self.event(end_time='11:00'), self.exec, self.exec_csrf)
        self.assertEqual((status, result['error']), (400, 'The end time must be after the start time.'))
        self.assertEqual(self.request('/api/safety-calendar/events', 'POST', self.event(category='party'), self.exec, self.exec_csrf)[0], 400)
        status, result, _ = self.request('/api/safety-calendar/events', 'POST', self.event(participants='PIC Section'), self.exec, self.exec_csrf)
        self.assertEqual(status, 201, result)
        created = result['events'][0]
        self.assertEqual((created['title'], created['start_time'], created['done'], created['series_id']), ('SDY Gemba', '11:30', False, None))
        status, result, _ = self.request(f"/api/safety-calendar/events/{created['id']}", 'PATCH', dict(done=True), self.exec, self.exec_csrf)
        self.assertEqual((status, result['event']['done'], result['event']['participants']), (200, True, 'PIC Section'))
        # Moving it onto a Saturday saves, with a gentle warning that no alert goes out.
        status, result, _ = self.request(f"/api/safety-calendar/events/{created['id']}", 'PATCH',
                                         dict(date='2027-03-06', title='Audiometric Testing', all_day=True), self.admin, self.admin_csrf)
        self.assertEqual(status, 200, result)
        self.assertEqual((result['event']['date'], result['event']['start_time'], result['event']['all_day']), ('2027-03-06', None, True))
        self.assertEqual(result['warnings'], ['Saved. 6 Mar is a Saturday, so no morning alert goes out that day.'])
        status, result, _ = self.request(f"/api/safety-calendar/events/{created['id']}", 'DELETE', {}, self.exec, self.exec_csrf)
        self.assertEqual((status, result['deleted']), (200, [created['id']]))
        self.assertEqual(self.request(f"/api/safety-calendar/events/{created['id']}", 'PATCH', dict(done=False), self.exec, self.exec_csrf)[0], 404)

    def test_weekly_repeat_makes_independent_copies(self):
        self.accounts()
        status, result, _ = self.request('/api/safety-calendar/events', 'POST', self.event(repeat_until='2027-03-31'), self.exec, self.exec_csrf)
        self.assertEqual(status, 201, result)
        days = [e['date'] for e in result['events']]
        self.assertEqual(days, ['2027-03-03', '2027-03-10', '2027-03-17', '2027-03-24', '2027-03-31'])
        self.assertEqual(len({e['series_id'] for e in result['events']}), 1)
        ids = [e['id'] for e in result['events']]
        self.request(f'/api/safety-calendar/events/{ids[1]}', 'PATCH', dict(start_time='14:00'), self.exec, self.exec_csrf)
        status, result, _ = self.request(f'/api/safety-calendar/events/{ids[2]}', 'DELETE', dict(scope='following'), self.exec, self.exec_csrf)
        self.assertEqual(result['deleted'], ids[2:])
        month = self.request('/api/safety-calendar?from=2027-03-01&to=2027-03-31', cookie=self.exec)[1]['events']
        self.assertEqual([(e['date'], e['start_time']) for e in month], [('2027-03-03', '11:30'), ('2027-03-10', '14:00')])
        too_long = self.event(repeat_until='2028-06-01')
        self.assertEqual(self.request('/api/safety-calendar/events', 'POST', too_long, self.exec, self.exec_csrf)[0], 400)

    def test_holiday_feed_keeps_national_and_selangor_days(self):
        self.assertEqual(cal.parse_holidays(ICS), [('2026-12-25', 'Christmas Day'), ('2027-02-01', 'Thaipusam')])
        self.accounts()
        with server.database() as db:
            self.assertTrue(cal.refresh_holidays(db, fetch=lambda url: cal.parse_holidays(ICS), now=10**10))
            # Refreshed within a day: the saved copy is used, the feed is not asked again.
            self.assertFalse(cal.refresh_holidays(db, fetch=lambda url: self.fail('fetched twice')))
        status, result, _ = self.request('/api/safety-calendar/holidays/2027-02-01', 'PATCH', dict(name='Thaipusam', hidden=True), self.exec, self.exec_csrf)
        self.assertEqual(status, 200, result)
        self.assertEqual(self.request('/api/safety-calendar/holidays/2027-02-01', 'PATCH', dict(name='Thaipusam', hidden=True), self.worker, self.worker_csrf)[0], 403)
        with server.database() as db:
            db.execute("DELETE FROM calendar_meta")
            cal.refresh_holidays(db, fetch=lambda url: cal.parse_holidays(ICS))
            self.assertEqual(cal.refresh_holidays(db, fetch=lambda url: (_ for _ in ()).throw(OSError('offline')), now=10**11), False)
        holidays = self.request('/api/safety-calendar?from=2026-12-20&to=2027-02-05', cookie=self.worker)[1]['holidays']
        self.assertEqual(holidays, [dict(date='2026-12-25', name='Christmas Day', hidden=False),
                                    dict(date='2027-02-01', name='Thaipusam', hidden=True)])

    def test_morning_digest_on_working_days_only(self):
        self.accounts()
        sent = []
        with server.database() as db:
            cal.store_holidays(db, [('2026-12-25', 'Christmas Day')])
            self.assertIsNone(cal.run_digest(db, at('2026-12-07T07:59:00'), sent.append))
            message = cal.run_digest(db, at('2026-12-07T08:00:30'), sent.append)
            self.assertEqual(message, dict(title="Today's SHE events (1)", body='8:30am Air Stack Emission Monitoring at Chimney',
                                           tag='she-calendar-2026-12-07', url='/#/safety-calendar?date=2026-12-07'))
            self.assertIsNone(cal.run_digest(db, at('2026-12-07T09:00:00'), sent.append))  # never twice
            self.assertIsNone(cal.run_digest(db, at('2026-12-11T08:00:00'), sent.append))  # Sultan's birthday (manual)
            self.assertIsNone(cal.run_digest(db, at('2026-12-25T08:00:00'), sent.append))  # Christmas (feed)
            self.assertIsNone(cal.run_digest(db, at('2026-12-26T10:00:00'), sent.append))  # Saturday
            self.assertIsNone(cal.run_digest(db, at('2026-12-29T08:00:00'), sent.append))  # quiet day: silent
            # A server that was down at 8am catches up later the same morning; done events drop out.
            db.execute("UPDATE calendar_events SET done=1 WHERE event_date='2026-12-24' AND title='Internal Audit'")
            db.execute("INSERT INTO calendar_events(event_date,title,category,all_day,start_time,created_at,updated_at) VALUES"
                       "('2026-12-24','Toolbox Talk','training',0,'08:00',0,0),('2026-12-24','Fire Drill','training',0,'15:00',0,0),"
                       "('2026-12-24','Chemical Audit','audit',0,'10:00',0,0)")
            late = cal.run_digest(db, at('2026-12-24T10:15:00'), sent.append)
            self.assertEqual(late['title'], "Today's SHE events (4)")
            self.assertEqual(late['body'].split('\n'), ['8am Toolbox Talk', '10am Chemical Audit', '12pm Air Leak Gemba', '+1 more'])
        self.assertEqual(len(sent), 2)

    def test_digest_goes_to_executives_only(self):
        self.accounts()
        with server.database() as db:
            db.execute("INSERT INTO reporting_push_keys VALUES(1,'pem','public')")
            for name in ('admin', 'exec', 'worker'):
                user_id = 1 if name == 'admin' else self.ids[name]
                db.execute('INSERT INTO reporting_push_subscriptions VALUES(?,?,?)',
                           (f'https://fcm.googleapis.com/{name}', user_id, json.dumps(dict(endpoint=f'https://fcm.googleapis.com/{name}'))))
            vapid = types.ModuleType('py_vapid')
            vapid.Vapid = MagicMock()
            with patch.dict(sys.modules, py_vapid=vapid), patch.object(reporting_alerts, 'webpush') as push:
                cal.run_digest(db, at('2026-12-07T08:00:00'))
                reporting_alerts.send_push(db, dict(title='Report', tag='she-report-1'))
        endpoints = [call.kwargs['subscription_info']['endpoint'] for call in push.call_args_list]
        self.assertEqual(endpoints[0], 'https://fcm.googleapis.com/exec')
        self.assertEqual(len(endpoints), 3)  # digest to the Executive; a report alert still reaches Admin and Executive
        self.assertEqual(json.loads(push.call_args_list[0].kwargs['data'])['url'], '/#/safety-calendar?date=2026-12-07')

    def test_digest_reaches_my_account_event_notifications(self):
        # An Executive who only turned on Event notifications in My Account still gets the 8am digest.
        self.accounts()
        with server.database() as db:
            db.execute("INSERT INTO reporting_push_keys VALUES(1,'pem','public')")
            db.execute('INSERT INTO calendar_push_subscriptions VALUES(?,?,?)',
                       ('https://fcm.googleapis.com/exec-cal', self.ids['exec'], json.dumps(dict(endpoint='https://fcm.googleapis.com/exec-cal'))))
            db.execute('INSERT INTO reporting_push_subscriptions VALUES(?,?,?)',
                       ('https://fcm.googleapis.com/exec-rep', self.ids['exec'], json.dumps(dict(endpoint='https://fcm.googleapis.com/exec-rep'))))
            vapid = types.ModuleType('py_vapid')
            vapid.Vapid = MagicMock()
            with patch.dict(sys.modules, py_vapid=vapid), patch.object(reporting_alerts, 'webpush') as push:
                cal.run_digest(db, at('2026-12-07T08:00:00'))
        endpoints = [call.kwargs['subscription_info']['endpoint'] for call in push.call_args_list]
        self.assertEqual(endpoints, ['https://fcm.googleapis.com/exec-cal'])  # once, not twice

    def test_admin_test_notification_reaches_every_phone(self):
        self.accounts()
        with server.database() as db:
            db.execute("INSERT INTO reporting_push_keys VALUES(1,'pem','public')")
            for name in ('admin', 'exec', 'worker'):
                user_id = 1 if name == 'admin' else self.ids[name]
                db.execute('INSERT INTO calendar_push_subscriptions VALUES(?,?,?)',
                           (f'https://fcm.googleapis.com/{name}', user_id, json.dumps(dict(endpoint=f'https://fcm.googleapis.com/{name}'))))
            db.commit()
        self.assertEqual(self.request('/api/safety-calendar/push/test', 'POST', {}, self.exec, self.exec_csrf)[0], 403)
        vapid = types.ModuleType('py_vapid')
        vapid.Vapid = MagicMock()
        with patch.dict(sys.modules, py_vapid=vapid), patch.object(reporting_alerts, 'webpush') as push:
            status, result, _ = self.request('/api/safety-calendar/push/test', 'POST', {}, self.admin, self.admin_csrf)
        self.assertEqual(status, 200, result)
        self.assertEqual((result['sent'], result['accounts']), (3, 3))
        self.assertEqual(push.call_count, 3)

    def test_committee_adds_people_who_get_notified(self):
        self.accounts()
        status, result, _ = self.request('/api/safety-calendar/events', 'POST', self.event(), self.exec, self.exec_csrf)
        event = result['events'][0]
        self.committee, committee_csrf = self.login('committee', 'PasswordForTest123!')
        # Committee views the calendar and the people list, but cannot change the event itself.
        month = self.request('/api/safety-calendar?from=2027-03-01&to=2027-03-31', cookie=self.committee)[1]
        self.assertEqual((month['can_edit'], month['can_add_people']), (False, True))
        people = self.request('/api/safety-calendar/people', cookie=self.committee)[1]['people']
        self.assertEqual({p['name'] for p in people}, {'Admin User', 'Exec', 'Worker', 'Committee'})
        self.assertEqual(self.request(f"/api/safety-calendar/events/{event['id']}", 'PATCH', dict(done=True), self.committee, committee_csrf)[0], 403)
        self.assertEqual(self.request('/api/safety-calendar/people', cookie=self.worker)[0], 403)
        sent = []
        with patch.object(cal, 'notify_people', lambda db, ids, message: sent.append((list(ids), message))):
            path = f"/api/safety-calendar/events/{event['id']}/people"
            status, result, _ = self.request(path, 'PATCH', dict(user_ids=[self.ids['worker'], self.ids['exec']]), self.committee, committee_csrf)
            self.assertEqual(status, 200, result)
            self.assertEqual({p['name'] for p in result['event']['people']}, {'Worker', 'Exec'})
            self.assertEqual(sent[0][0], sorted([self.ids['worker'], self.ids['exec']]))
            self.assertEqual(sent[0][1], dict(title="You're in: SDY Gemba", body='Wed 3 Mar, 11:30am · FC',
                                              tag=f"she-calendar-event-{event['id']}", url='/#/safety-calendar?date=2027-03-03'))
            # Removing someone is silent; only newly added people hear about it.
            self.request(path, 'PATCH', dict(user_ids=[self.ids['worker']]), self.committee, committee_csrf)
            self.assertEqual(len(sent), 1)
            self.assertEqual(self.request(path, 'PATCH', dict(user_ids=[999]), self.committee, committee_csrf)[0], 400)
            self.assertEqual(self.request(path, 'PATCH', dict(user_ids=[self.ids['exec']]), self.worker, self.worker_csrf)[0], 403)
            # A new time tells the people on it; a wording change does not.
            self.request(f"/api/safety-calendar/events/{event['id']}", 'PATCH', dict(title='SDY Gemba walk'), self.exec, self.exec_csrf)
            self.request(f"/api/safety-calendar/events/{event['id']}", 'PATCH', dict(start_time='14:00'), self.exec, self.exec_csrf)
            self.assertEqual(sent[1], ([self.ids['worker']], dict(title='Updated: SDY Gemba walk', body='Now Wed 3 Mar, 2pm · FC',
                                                                  tag=f"she-calendar-event-{event['id']}", url='/#/safety-calendar?date=2027-03-03')))
        mine = self.request('/api/safety-calendar/mine', cookie=self.worker)[1]['events']
        self.assertEqual([e['title'] for e in mine], ['SDY Gemba walk'])
        self.assertEqual(self.request('/api/safety-calendar/mine', cookie=self.exec)[1]['events'], [])

    def test_people_get_an_8am_reminder_every_day_they_are_on(self):
        self.accounts()
        with server.database() as db:
            sat = cal.insert(db, dict(date='2026-12-12', title='Fire Drill', category='training', all_day=False, start_time='09:00',
                                      end_time=None, section='Latex', participants='', trainer='', notes='', done=False), None)
            db.execute('INSERT INTO calendar_event_people VALUES(?,?,NULL,0)', (sat, self.ids['worker']))
            db.commit()
            self.assertEqual(cal.run_person_reminders(db, at('2026-12-12T07:30:00'), lambda m: None), {})
            sent = cal.run_person_reminders(db, at('2026-12-12T08:05:00'), lambda m: None)  # a Saturday: still reminded
            self.assertEqual(sent[self.ids['worker']]['title'], "Today you're in 1 SHE event")
            self.assertEqual(sent[self.ids['worker']]['body'], '9am Fire Drill')
            self.assertEqual(cal.run_person_reminders(db, at('2026-12-12T09:00:00'), lambda m: None), {})

    def test_anyone_can_turn_on_event_notifications_for_their_phone(self):
        self.accounts()
        subscription = dict(endpoint='https://fcm.googleapis.com/fcm/send/abc', keys=dict(
            p256dh='BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM',
            auth='tBHItJI5svbpez7KI4CCXg'))
        with patch.object(reporting_alerts, 'push_config', lambda db: dict(enabled=True, publicKey='k')):
            status, result, _ = self.request('/api/safety-calendar/push/subscribe', 'POST', dict(subscription=subscription), self.worker, self.worker_csrf)
            self.assertEqual(status, 201, result)
        with server.database() as db:
            self.assertEqual(db.execute('SELECT user_id FROM calendar_push_subscriptions').fetchone()[0], self.ids['worker'])
        status, _, _ = self.request('/api/safety-calendar/push/unsubscribe', 'POST', dict(endpoint=subscription['endpoint']), self.worker, self.worker_csrf)
        self.assertEqual(status, 200)
        with server.database() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM calendar_push_subscriptions').fetchone())


if __name__ == '__main__':
    unittest.main()
