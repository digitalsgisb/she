"""Safety Committee accounts: Red Tag and Air Leak only, enforced by the server."""
import json
import time
import unittest

import access
import server
import test_redtag as fixtures


class CommitteeAccessTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def committee(self):
        self.setup_accounts()
        status, _, _ = self.request('/api/users', 'POST', dict(username='committee', display_name='Committee Member',
            password='PasswordForTest123!', role='safety_committee', features=[]), self.admin, self.csrf)
        self.assertEqual(status, 201)
        return self.login('committee', 'PasswordForTest123!')

    def report(self, group, order_id=''):
        with server.database() as db:
            cursor = db.execute(
                'INSERT INTO finding_reports (request_key,request_hash,snapshot_json,answers_json,reporter,contact,plant,location,photos_json,created_at,order_id) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (group + order_id, 'hash', json.dumps(dict(title=group, group=group, questions=[])), '{}', 'SHE', '',
                 'port-klang', 'FG Store', '[]', int(time.time()), order_id))
            return cursor.lastrowid

    def test_other_modules_are_refused(self):
        cookie, _ = self.committee()
        for path in ['/api/patrols', '/api/patrol-templates', '/api/cmms/config', '/api/cmms/work-orders',
                     '/api/reporting/reports', '/api/reporting/statistics', '/api/red-tags/statistics',
                     '/api/she-monitoring/accident', '/api/users', '/api/workspace/overview',
                     '/api/workspace/modules/hiyari-hatto', '/api/flood-alerts']:
            self.assertEqual(self.request(path, cookie=cookie)[0], 403, path)

    def test_red_tag_air_leak_and_account_stay_open(self):
        cookie, _ = self.committee()
        self.create()
        for path in ['/api/session', '/api/red-tags', '/api/red-tags?view=history', '/api/red-tags/settings',
                     '/api/red-tags/monthly?year=2026', '/api/workspace/modules/red-tag', '/api/workspace/modules/air-leak',
                     '/api/reporting/air-leak', '/api/flood-alerts/notifications']:
            self.assertEqual(self.request(path, cookie=cookie)[0], 200, path)

    def test_report_detail_is_air_leak_only(self):
        cookie, _ = self.committee()
        air, hiyari = self.report('air-leak'), self.report('hiyari-hatto')
        self.assertEqual(self.request('/api/reporting/reports/%d' % air, cookie=cookie)[0], 200)
        self.assertEqual(self.request('/api/reporting/reports/%d' % hiyari, cookie=cookie)[0], 404)
        self.assertEqual(self.request('/api/reporting/reports/%d/photos/0' % hiyari, cookie=cookie)[0], 404)
        self.assertEqual(self.request('/api/reporting/reports/%d' % hiyari, cookie=self.admin)[0], 200)

    def test_work_order_follow_up_is_read_only_and_air_leak_only(self):
        self.setup_accounts()
        self.report('air-leak', 'wo-air')
        self.report('hiyari-hatto', 'wo-hiyari')
        with server.database() as db:
            self.assertTrue(access.committee_allows('/api/cmms/work-orders/wo-air', 'GET', db))
            self.assertTrue(access.committee_allows('/api/cmms/media/wo-air/after.jpg', 'GET', db))
            self.assertFalse(access.committee_allows('/api/cmms/work-orders/wo-hiyari', 'GET', db))
            self.assertFalse(access.committee_allows('/api/cmms/work-orders/wo-air/comments', 'POST', db))
            self.assertFalse(access.committee_allows('/api/cmms/work-orders/wo-other', 'GET', db))


if __name__ == '__main__':
    unittest.main()
