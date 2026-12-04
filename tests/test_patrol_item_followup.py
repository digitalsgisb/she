"""Each NOT OK item on a patrol is followed up and closed on its own."""
import json
import unittest
from datetime import datetime, timedelta, timezone
import server
from test_server import AccountFlowTests

MY = timezone(timedelta(hours=8))
TEMPLATE = {'title': 'Daily Safety Patrol Checklist', 'questions': [
    {'id': 'exits', 'type': 'status', 'label': 'Emergency exits are clear'},
    {'id': 'aid', 'type': 'status', 'label': 'First aid kits are stocked'},
    {'id': 'ppe', 'type': 'status', 'label': 'Workers wearing PPE'},
    {'id': 'signs', 'type': 'status', 'label': 'Signage visible'}]}


class PatrolItemFollowupTests(unittest.TestCase):
    setUp = AccountFlowTests.setUp
    tearDown = AccountFlowTests.tearDown
    request = AccountFlowTests.request
    first_admin = AccountFlowTests.first_admin
    login = AccountFlowTests.login

    def prepare(self):
        self.first_admin()
        self.cookie, self.csrf = self.login('admin', 'AdminPassword123!')
        self.day = datetime(2026, 12, 8, 9, tzinfo=MY)
        with server.database() as db:
            answers = {'exits': 'not_ok', 'aid': 'not_ok', 'ppe': 'not_ok', 'signs': 'ok'}
            db.execute('INSERT INTO patrols(user_id,inspector_name,answers_json,rating,remarks,created_at,completed,template_json,item_remarks_json) VALUES(1,?,?,2,?,?,1,?,?)',
                       ('Aman', json.dumps(answers), '', int(self.day.timestamp()), json.dumps(TEMPLATE), json.dumps({'aid': 'Kit at line 3 empty'})))
            db.execute('INSERT INTO patrols(user_id,inspector_name,answers_json,rating,remarks,created_at,completed,template_json) VALUES(1,?,?,3,?,?,1,?)',
                       ('Aman', json.dumps({'exits': 'ok', 'aid': 'ok', 'ppe': 'ok', 'signs': 'ok'}), '', int((self.day + timedelta(days=1)).timestamp()), json.dumps(TEMPLATE)))
            db.execute("INSERT INTO patrol_attachments(id,patrol_id,filename,mime_type,size,created_at,question_id) VALUES(?,1,'aid.png','image/png',8,1,'aid')", ('c' * 32,))

    def update(self, payload):
        return self.request('/api/patrols/1/updates', 'POST', payload, self.cookie, self.csrf)

    def test_closing_one_item_leaves_the_others_open(self):
        self.prepare()
        status, result, _ = self.update({'item_key': 'aid', 'message': 'Restocked the kit.', 'status': 'resolved', 'expected_status': 'open'})
        self.assertEqual(status, 201, result)
        patrol = self.request('/api/patrols/1', cookie=self.cookie)[1]['patrol']
        self.assertEqual({item['key']: item['status'] for item in patrol['items']}, {'exits': 'open', 'aid': 'resolved', 'ppe': 'open'})
        self.assertEqual(patrol['followup_status'], 'open')
        self.assertEqual(patrol['progress'], dict(total=3, resolved=1, action_taken=0))
        self.assertEqual(patrol['items'][1]['before'][0]['id'], 'c' * 32)
        self.assertEqual(patrol['updates'][0]['item_key'], 'aid')
        # Stale expected status is refused per item.
        self.assertEqual(self.update({'item_key': 'aid', 'message': 'Again', 'status': 'open', 'expected_status': 'open'})[0], 409)
        self.assertEqual(self.update({'item_key': 'signs', 'message': 'OK item', 'status': 'resolved', 'expected_status': 'open'})[0], 400)
        for key in ('exits', 'ppe'):
            self.assertEqual(self.update({'item_key': key, 'message': 'Fixed', 'status': 'action_taken', 'expected_status': 'open'})[0], 201)
        self.assertEqual(self.request('/api/patrols/1', cookie=self.cookie)[1]['patrol']['followup_status'], 'action_taken')
        for key in ('exits', 'ppe'):
            self.assertEqual(self.update({'item_key': key, 'message': 'Verified', 'status': 'resolved', 'expected_status': 'action_taken'})[0], 201)
        self.assertEqual(self.request('/api/patrols/1', cookie=self.cookie)[1]['patrol']['followup_status'], 'resolved')

    def test_fix_photos_belong_to_their_item(self):
        self.prepare()
        update_id = self.update({'item_key': 'aid', 'message': 'Restocked', 'status': 'action_taken', 'expected_status': 'open'})[1]['id']
        with server.database() as db:
            db.execute("INSERT INTO patrol_attachments(id,patrol_id,filename,mime_type,size,created_at,update_id) VALUES(?,1,'fix.png','image/png',8,2,?)", ('d' * 32, update_id))
        items = {item['key']: item for item in self.request('/api/patrols/1', cookie=self.cookie)[1]['patrol']['items']}
        self.assertEqual([a['id'] for a in items['aid']['after']], ['d' * 32])
        self.assertEqual(items['exits']['after'], [])
        queue = {f['key']: f for f in self.request('/api/patrols/findings?open=1', cookie=self.cookie)[1]['findings']}
        self.assertEqual(queue['aid']['after_url'], '/api/patrols/1/attachments/' + 'd' * 32)
        self.assertEqual(self.request('/api/patrols/summary', cookie=self.cookie)[1]['counts']['awaiting_review'], 1)

    def test_whole_patrol_update_still_covers_every_item(self):
        self.prepare()
        self.assertEqual(self.update({'message': 'Closed in CMMS', 'status': 'resolved', 'expected_status': 'open'})[0], 201)
        patrol = self.request('/api/patrols/1', cookie=self.cookie)[1]['patrol']
        self.assertTrue(all(item['status'] == 'resolved' for item in patrol['items']))

    def test_only_executives_close_an_item(self):
        self.prepare()
        with server.database() as db:
            db.execute("UPDATE users SET role='user' WHERE id=1")
        self.assertEqual(self.update({'item_key': 'aid', 'message': 'Done', 'status': 'resolved', 'expected_status': 'open'})[0], 403)
        self.assertEqual(self.update({'item_key': 'aid', 'message': 'Done', 'status': 'action_taken', 'expected_status': 'open'})[0], 201)

    def test_findings_feed_for_calendar_and_open_queue(self):
        self.prepare()
        self.update({'item_key': 'aid', 'message': 'Restocked', 'status': 'resolved', 'expected_status': 'open'})
        start, end = int(datetime(2026, 12, 1, tzinfo=MY).timestamp()), int(datetime(2027, 1, 1, tzinfo=MY).timestamp())
        status, month, _ = self.request(f'/api/patrols/findings?start={start}&end={end}', cookie=self.cookie)
        self.assertEqual(status, 200, month)
        self.assertEqual(month['patrols_by_day'], {'2026-12-08': 1, '2026-12-09': 1})
        self.assertEqual([(f['key'], f['status']) for f in month['findings']], [('exits', 'open'), ('aid', 'resolved'), ('ppe', 'open')])
        aid = month['findings'][1]
        self.assertEqual((aid['remark'], aid['before_url']), ('Kit at line 3 empty', '/api/patrols/1/attachments/' + 'c' * 32))
        queue = self.request('/api/patrols/findings?open=1', cookie=self.cookie)[1]
        self.assertEqual([f['key'] for f in queue['findings']], ['exits', 'ppe'])
        self.assertEqual(self.request('/api/patrols/findings?start=1&end=99999999', cookie=self.cookie)[0], 400)
        self.assertEqual(self.request('/api/patrols/findings?open=1')[0], 401)


if __name__ == '__main__':
    unittest.main()
