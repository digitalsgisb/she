"""Red tag evidence: up to five photos and one short video, before and after."""
import base64
import unittest
from urllib.request import Request

import redtag_public
import server
import test_redtag as fixtures
from test_http_memory import urlopen

PHOTO = fixtures.PHOTO
VIDEO_BYTES = b'\x00\x00\x00\x18ftypmp42' + bytes(range(256)) * 4
VIDEO = 'data:video/mp4;base64,' + base64.b64encode(VIDEO_BYTES).decode()


class RedTagMediaTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def fetch(self, path, cookie=None, headers=None):
        request = Request(self.base + path, headers={**({'Cookie': cookie} if cookie else {}), **(headers or {})})
        return urlopen(request)

    def test_before_photos_and_video_are_saved_and_served(self):
        self.setup_accounts()
        data = self.payload()
        del data['photo']
        data.update(photos=[PHOTO, PHOTO, PHOTO], video=VIDEO)
        row = self.create(data)
        detail = self.request('/api/red-tags/%d' % row['id'], cookie=self.admin)[1]
        kinds = [item['kind'] for item in detail['finding']['media']]
        self.assertEqual(kinds, ['photo', 'photo', 'photo', 'video'])
        self.assertTrue(detail['finding']['media'][0]['url'].endswith('/photo'))  # the cover stays the printed photo
        video_url = detail['finding']['media'][3]['url']
        whole = self.fetch(video_url, self.admin)
        self.assertEqual(whole.body, VIDEO_BYTES)
        part = self.fetch(video_url, self.admin, {'Range': 'bytes=0-15'})
        self.assertEqual(part.status, 206)
        self.assertEqual(part.body, VIDEO_BYTES[:16])
        # The older single-photo field still works.
        self.assertEqual(len(self.request('/api/red-tags/%d' % self.create()['id'], cookie=self.admin)[1]['finding']['media']), 1)

    def test_limits_and_bad_files_are_refused(self):
        self.setup_accounts()
        for extra in [dict(photos=[PHOTO] * 6), dict(photos=[]), dict(photos=[PHOTO], video='data:video/mp4;base64,' + base64.b64encode(b'not a video').decode()),
                      dict(photos=[PHOTO], video=PHOTO)]:
            data = self.payload()
            del data['photo']
            data.update(extra)
            self.assertEqual(self.request('/api/red-tags', 'POST', data, self.admin, self.csrf)[0], 400, list(extra))

    def test_pic_after_evidence_in_app_and_from_the_qr(self):
        self.setup_accounts()
        row = self.create()
        path = '/api/red-tags/%d' % row['id']
        update = dict(status='In progress', note='Ordered a new guard', revision=row['revision'], after_photos=[PHOTO, PHOTO], after_video=VIDEO)
        self.assertEqual(self.request(path, 'PATCH', update, self.pic, self.pic_csrf)[0], 200)
        detail = self.request(path, cookie=self.pic)[1]
        self.assertEqual([m['kind'] for m in detail['updates'][0]['media']], ['photo', 'photo', 'video'])
        with server.database() as db:
            public = '/api/public/red-tags/%d/%s' % (row['id'], redtag_public.sign(db, row['id']))
        found = self.request(public)[1]
        sent = dict(status='Closed', note='Guard fitted', name='Fareez', revision=found['finding']['revision'], after_photos=[PHOTO, PHOTO, PHOTO])
        self.assertEqual(self.request(public + '/updates', 'POST', sent)[0], 200)
        latest = self.request(public)[1]['updates'][-1]
        self.assertEqual(len(latest['media']), 3)
        self.assertEqual(self.fetch(latest['media'][2]['url']).status, 200)

    def test_deleting_a_red_tag_removes_its_media(self):
        self.setup_accounts()
        data = self.payload()
        del data['photo']
        data.update(photos=[PHOTO, PHOTO], video=VIDEO)
        row = self.create(data)
        self.assertEqual(self.request('/api/red-tags/%d' % row['id'], 'DELETE', dict(revision=row['revision']), self.admin, self.csrf)[0], 200)
        with server.database() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM redtag_media').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
