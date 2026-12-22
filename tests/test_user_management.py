"""User Management: correcting a username and deleting an account."""
import unittest

import server
import test_redtag as fixtures

PASSWORD = 'PasswordForTest123!'


class UserManagementTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def sign_in(self, username):
        return self.request('/api/login', 'POST', dict(username=username, password=PASSWORD))[0]

    def edit(self, user_id, cookie=None, csrf=None, **data):
        return self.request('/api/users/%d' % user_id, 'PATCH', data, cookie or self.admin, csrf or self.csrf)

    def delete(self, user_id, cookie=None, csrf=None):
        return self.request('/api/users/%d' % user_id, 'DELETE', {}, cookie or self.admin, csrf or self.csrf)

    def test_username_can_be_corrected(self):
        self.setup_accounts()
        status, result, _ = self.edit(self.pic_id, username=' Fareez.FG ')
        self.assertEqual((status, result['user']['username']), (200, 'fareez.fg'))
        self.assertEqual(self.request('/api/session', cookie=self.pic)[0], 200)  # still signed in
        self.assertEqual((self.sign_in('fareez'), self.sign_in('fareez.fg')), (401, 200))
        self.assertEqual(self.edit(self.pic_id, username='OUTSIDER')[0], 409)
        for bad in ['ab', 'has space', '~deleted-1', '', None]:
            self.assertEqual(self.edit(self.pic_id, username=bad)[0], 400, bad)
        self.assertEqual(self.edit(self.pic_id, username='fareez.fg', display_name='Fareez')[0], 200)

    def test_delete_keeps_records_and_frees_the_username(self):
        self.setup_accounts()
        tag = self.create()
        self.assertEqual(tag['assigned_user_id'], self.pic_id)
        by_pic = self.request('/api/red-tags', 'POST', self.payload(), self.pic, self.pic_csrf)[1]['finding']
        self.assertEqual(self.delete(self.pic_id)[0], 200)
        self.assertEqual(self.request('/api/session', cookie=self.pic)[0], 401)
        self.assertEqual(self.sign_in('fareez'), 401)
        self.assertNotIn(self.pic_id, [u['id'] for u in self.request('/api/users', cookie=self.admin)[1]['users']])
        self.assertEqual(self.request('/api/red-tags/settings', cookie=self.admin)[1]['assignments'], [])
        self.assertIsNone(self.request('/api/red-tags/%d' % tag['id'], cookie=self.admin)[1]['finding']['assigned_user_id'])
        self.assertEqual(self.request('/api/red-tags/%d' % by_pic['id'], cookie=self.admin)[1]['finding']['issued_by'], 'fareez')
        # Gone for every account action, and the name can be used again.
        self.assertEqual(self.delete(self.pic_id)[0], 404)
        self.assertEqual(self.edit(self.pic_id, active=True)[0], 404)
        self.assertEqual(self.request('/api/users/%d/reset-password' % self.pic_id, 'POST', dict(password=PASSWORD), self.admin, self.csrf)[0], 404)
        self.assertEqual(self.request('/api/users', 'POST', dict(username='fareez', display_name='Fareez', password=PASSWORD), self.admin, self.csrf)[0], 201)
        with server.database() as db:
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_who_can_delete(self):
        self.setup_accounts()
        boss, csrf = self.login('executive', PASSWORD)
        self.assertEqual(self.delete(1)[0], 400)  # own account
        self.assertEqual(self.delete(1, boss, csrf)[0], 403)
        self.assertEqual(self.delete(self.exec_id, boss, csrf)[0], 403)
        self.assertEqual(self.delete(self.other_id, self.pic, self.pic_csrf)[0], 403)
        self.assertEqual(self.request('/api/users/%d' % self.other_id, 'DELETE', {}, self.admin, 'wrong')[0], 403)
        self.assertEqual(self.edit(self.other_id, boss, csrf, username='outsider2')[0], 200)
        self.assertEqual(self.delete(self.other_id, boss, csrf)[0], 200)


if __name__ == '__main__':
    unittest.main()
