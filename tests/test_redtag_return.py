"""Executives return an unsuitable update to the PIC with a reason."""
import unittest

import redtag_public
import server
import test_redtag as fixtures


class ReturnTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def detail(self, tag):
        return self.request('/api/red-tags/%d' % tag['id'], cookie=self.admin)[1]

    def close(self, tag):
        return self.request('/api/red-tags/%d' % tag['id'], 'PATCH', dict(status='Closed', note='Done', after_photo=fixtures.PHOTO,
            revision=self.detail(tag)['finding']['revision']), self.pic, self.pic_csrf)[0]

    def send_back(self, tag, cookie, csrf, reason='Photo is blurry', revision=None):
        return self.request('/api/red-tags/%d/return' % tag['id'], 'POST',
                            dict(reason=reason, revision=revision or self.detail(tag)['finding']['revision']), cookie, csrf)[0]

    def test_return_reopens_with_reason_until_next_update(self):
        self.setup_accounts()
        boss, csrf = self.login('executive', 'PasswordForTest123!')
        tag = self.create()
        self.assertEqual(self.send_back(tag, boss, csrf), 400)  # nothing to return yet
        self.assertEqual(self.close(tag), 200)
        self.assertEqual(self.send_back(tag, self.pic, self.pic_csrf), 403)
        self.assertEqual(self.send_back(tag, boss, csrf, reason='  '), 400)
        self.assertEqual(self.send_back(tag, boss, csrf, revision=1), 409)
        self.assertEqual(self.send_back(tag, boss, csrf), 200)
        result = self.detail(tag)
        self.assertEqual((result['finding']['status'], result['finding']['return_note'], result['finding']['assigned_user_id']),
                         ('Open', 'Photo is blurry', self.pic_id))
        self.assertEqual([(u['actor'], u['note'], bool(u['has_after_photo'])) for u in result['updates']],
                         [('fareez', 'Done', True), ('executive', 'Returned: Photo is blurry', False)])
        self.assertIn(tag['id'], [r['id'] for r in self.request('/api/red-tags?inbox=1', cookie=self.pic)[1]['findings'] if r['status'] == 'Open'])
        self.assertEqual(self.close(tag), 200)
        self.assertIsNone(self.detail(tag)['finding']['return_note'])

    def test_qr_page_shows_reason_and_can_close_again(self):
        self.setup_accounts()
        tag = self.create()
        self.close(tag)
        self.assertEqual(self.send_back(tag, self.admin, self.csrf), 200)
        with server.database() as db:
            path = '/api/public/red-tags/%d/%s' % (tag['id'], redtag_public.sign(db, tag['id']))
        found = self.request(path)[1]['finding']
        self.assertEqual((found['status'], found['return_note']), ('Open', 'Photo is blurry'))
        self.assertEqual(self.request(path + '/updates', 'POST', dict(status='Closed', note='Clear photo', name='Ali',
                         after_photo=fixtures.PHOTO, revision=found['revision']))[0], 200)
        self.assertIsNone(self.request(path)[1]['finding']['return_note'])


if __name__ == '__main__':
    unittest.main()
