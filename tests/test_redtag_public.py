"""No-login PIC updates from a printed red tag's QR, and the framed print sheet."""
import unittest
from urllib.request import Request

from test_http_memory import urlopen

import redtag_public
import server
import test_redtag as fixtures

PHOTO = fixtures.PHOTO
PNG = bytes([0x89]) + b'PNG'


class PublicTagTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def status_of(self, path):
        with urlopen(Request(self.base + path)) as response:
            return response.status, response.read()

    def tag(self):
        self.setup_accounts()
        finding = self.create()
        with server.database() as db:
            link = redtag_public.link(db, finding['id'])
            signature = redtag_public.sign(db, finding['id'])
        return finding, link, f"/api/public/red-tags/{finding['id']}/{signature}"

    def test_qr_link_opens_the_tag_without_signing_in(self):
        finding, link, api = self.tag()
        self.assertRegex(link, r'/tag/%d/[0-9a-f]{24}$' % finding['id'])
        status, page, _ = self.request('/tag/' + link.split('/tag/')[1])
        self.assertEqual(status, 200)
        self.assertIn('tagRoot', page)
        status, data, _ = self.request(api)
        self.assertEqual(status, 200, data)
        self.assertEqual(data['finding']['red_tag_id'], finding['red_tag_id'])
        self.assertNotIn('photo', data['finding'])
        self.assertTrue(self.status_of(api + '/photo')[1].startswith(PNG))
        # A wrong signature or another tag's id opens nothing.
        self.assertEqual(self.request(api[:-1] + ('0' if api[-1] != '0' else '1'))[0], 404)
        other = self.create()
        self.assertEqual(self.request(api.replace(f"/{finding['id']}/", f"/{other['id']}/"))[0], 404)
        self.assertEqual(self.request('/tag/%d/%s' % (finding['id'], 'f' * 24))[0], 200)  # page loads, API refuses

    def test_pic_sends_an_action_and_only_she_closes(self):
        finding, _, api = self.tag()
        revision = self.request(api)[1]['finding']['revision']
        base = dict(note='Replaced the guard.', name='Fareez', revision=revision)
        status, result, _ = self.request(api + '/updates', 'POST', dict(base, status='Action taken · awaiting review'))
        self.assertEqual(status, 400, result)  # after photo required
        self.assertEqual(self.request(api + '/updates', 'POST', dict(base, status='Closed', after_photo=PHOTO))[0], 400)
        self.assertEqual(self.request(api + '/updates', 'POST', dict(base, name='', status='In progress'))[0], 400)
        status, result, _ = self.request(api + '/updates', 'POST', dict(base, status='Action taken · awaiting review', after_photo=PHOTO))
        self.assertEqual(status, 200, result)
        self.assertEqual(self.request(api + '/updates', 'POST', dict(base, status='In progress'))[0], 409)  # stale revision
        data = self.request(api)[1]
        self.assertEqual(data['finding']['status'], 'Action taken · awaiting review')
        self.assertEqual(data['updates'][-1]['actor'], 'Fareez (via QR)')
        self.assertTrue(self.status_of(f"{api}/updates/{data['updates'][-1]['id']}/photo")[1].startswith(PNG))
        # SHE verifies in the app; the QR page then refuses more updates.
        detail = self.request('/api/red-tags/%d' % finding['id'], cookie=self.admin)[1]['finding']
        self.assertEqual(self.request('/api/red-tags/%d' % finding['id'], 'PATCH', dict(status='Closed', note='Verified', revision=detail['revision']), self.admin, self.csrf)[0], 200)
        revision = self.request(api)[1]['finding']['revision']
        self.assertEqual(self.request(api + '/updates', 'POST', dict(base, status='In progress', revision=revision))[0], 409)

    def test_print_sheet_uses_qr_links_and_can_open_in_the_app_popup(self):
        finding, link, _ = self.tag()
        status, page, headers = self.request('/api/red-tags/print?id=%d&embed=1' % finding['id'], cookie=self.admin)
        self.assertEqual(status, 200)
        self.assertIn(link, page)
        self.assertIn('is-embedded', page)
        self.assertEqual(headers['X-Frame-Options'], 'SAMEORIGIN')
        self.assertIn("frame-ancestors 'self'", headers['Content-Security-Policy'])
        self.assertEqual(self.request('/api/red-tags', cookie=self.admin)[2]['X-Frame-Options'], 'DENY')


if __name__ == '__main__':
    unittest.main()
