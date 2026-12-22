"""Red Tag PIC accounts: follow up open red tags in their own sections, and nothing else."""
import tempfile
import unittest
from pathlib import Path
from urllib.request import Request

import server
import test_redtag as fixtures
from test_http_memory import urlopen


class PicAccountTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def user(self, username, role='redtag_pic', cookie=None, csrf=None, **extra):
        return self.request('/api/users', 'POST', dict(username=username, display_name=username.title(),
            password='PasswordForTest123!', role=role, **extra), cookie or self.admin, csrf or self.csrf)

    def reload(self):
        self.config = self.request('/api/red-tags/settings', cookie=self.admin)[1]

    def prepare(self):
        self.first_admin()
        self.admin, self.csrf = self.login('admin', 'AdminPassword123!')
        status, result, _ = self.user('shahrul', pic_links=[dict(section='FG Store', pic='Shahrul')])
        self.assertEqual(status, 201, result)
        self.pic_id = result['user']['id']
        self.reload()
        self.pic, self.pic_csrf = self.login('shahrul', 'PasswordForTest123!')

    def tag(self, section, pic, day='2026-10-13'):
        return self.create(dict(self.payload(), section=section, pic=pic, finding_date=day))

    def patch(self, row, **data):
        return self.request('/api/red-tags/%d' % row['id'], 'PATCH', dict(dict(note='Fixed', revision=row['revision']), **data), self.pic, self.pic_csrf)

    def test_list_is_own_sections_with_own_name_first(self):
        self.prepare()
        mine = self.tag('FG Store', 'Shahrul', '2026-09-01')
        colleague = self.tag('FG Store', 'Fareez', '2026-10-13')
        self.tag('Maintenance', 'Shahmy')
        self.assertEqual(mine['assigned_user_id'], self.pic_id)
        # The query cannot widen the list.
        for query in ['', '?inbox=1', '?view=active', '?q=RT', '?start=2026-10-01&end=2026-10-31']:
            rows = self.request('/api/red-tags' + query, cookie=self.pic)[1]['findings']
            self.assertEqual([(r['id'], r['mine']) for r in rows], [(mine['id'], True), (colleague['id'], False)], query)
        config = self.request('/api/red-tags/settings', cookie=self.pic)[1]
        self.assertEqual([s['name'] for s in config['sections']], ['FG Store'])
        self.assertNotIn('accounts', config)

    def test_history_is_closed_tags_in_own_sections(self):
        self.prepare()
        mine, colleague = self.tag('FG Store', 'Shahrul', '2026-09-01'), self.tag('FG Store', 'Fareez')
        other, still_open = self.tag('Maintenance', 'Shahmy'), self.tag('FG Store', 'Shahrul')
        with server.database() as db:
            db.execute("UPDATE redtag_findings SET status='Closed' WHERE id IN (?,?)", (mine['id'], other['id']))
            db.execute("UPDATE redtag_findings SET status='Resolved' WHERE id=?", (colleague['id'],))
            db.commit()
        listed = lambda query: [r['id'] for r in self.request('/api/red-tags' + query, cookie=self.pic)[1]['findings']]
        self.assertEqual(listed('?view=history'), [mine['id'], colleague['id']])
        self.assertEqual(listed(''), [still_open['id']])

    def test_follow_up_is_limited_to_open_tags_in_own_sections(self):
        self.prepare()
        colleague, other = self.tag('FG Store', 'Fareez'), self.tag('Maintenance', 'Shahmy')
        for path in ['', '/photo']:
            self.assertEqual(self.request('/api/red-tags/%d%s' % (other['id'], path), cookie=self.pic)[0], 404)
        photo = Request(self.base + '/api/red-tags/%d/photo' % colleague['id'], headers={'Cookie': self.pic})
        self.assertEqual(urlopen(photo).status, 200)
        self.assertEqual(self.patch(other, status='In progress')[0], 404)
        self.assertEqual(self.patch(colleague, status='Open')[0], 400)
        self.assertEqual(self.patch(colleague, status='Closed')[0], 403)  # needs the after photo
        self.assertEqual(self.patch(colleague, status='In progress')[0], 200)
        colleague['revision'] += 1
        self.assertEqual(self.patch(colleague, status='Closed', after_photo=fixtures.PHOTO)[0], 200)
        colleague['revision'] += 1
        self.assertEqual(self.patch(colleague, status='In progress')[0], 409)  # closed stays closed

    def test_everything_else_is_refused(self):
        self.prepare()
        row = self.tag('FG Store', 'Shahrul')
        for path in ['/api/patrols', '/api/users', '/api/cmms/config', '/api/reporting/reports', '/api/workspace/overview',
                     '/api/workspace/modules/red-tag', '/api/safety-calendar', '/api/flood-alerts', '/api/red-tags/print',
                     '/api/red-tags/export', '/api/red-tags/monthly', '/api/red-tags/statistics', '/api/finding-orders/red-tag/%d' % row['id']]:
            self.assertEqual(self.request(path, cookie=self.pic)[0], 403, path)
        for path, method, data in [('/api/red-tags', 'POST', self.payload()), ('/api/red-tags/printed', 'POST', dict(ids=[row['id']])),
                                   ('/api/red-tags/settings', 'PATCH', self.config), ('/api/red-tags/%d/details' % row['id'], 'PATCH', self.payload()),
                                   ('/api/red-tags/%d' % row['id'], 'DELETE', dict(revision=1)), ('/api/users', 'POST', {})]:
            self.assertEqual(self.request(path, method, data, self.pic, self.pic_csrf)[0], 403, (method, path))
        self.assertEqual(self.request('/api/session', cookie=self.pic)[1]['user']['features'], ['red-tag-pic'])
        self.assertEqual(self.request('/api/flood-alerts/notifications', cookie=self.pic)[0], 200)
        people = self.request('/api/safety-calendar/people', cookie=self.admin)[1]['people']
        self.assertNotIn(self.pic_id, [p['id'] for p in people])
        self.assertEqual(self.request('/api/logout', 'POST', {}, self.pic, self.pic_csrf)[0], 200)

    def test_links_move_open_tags_and_never_take_over_a_name(self):
        self.prepare()
        row = self.tag('Mini Forming', 'Abu')
        self.assertIsNone(row['assigned_user_id'])
        path = '/api/users/%d' % self.pic_id
        stale = self.config
        self.assertEqual(self.request(path, 'PATCH', dict(pic_links=[dict(section='Mini Forming', pic='Abu')]), self.admin, self.csrf)[0], 200)
        self.assertEqual([r['id'] for r in self.request('/api/red-tags', cookie=self.pic)[1]['findings']], [row['id']])
        # A Red tag lists window opened earlier cannot put the old links back.
        self.assertEqual(self.request('/api/red-tags/settings', 'PATCH', stale, self.admin, self.csrf)[0], 409)
        status, result, _ = self.user('second', pic_links=[dict(section='Mini Forming', pic='Abu')])
        self.assertEqual(status, 400)
        self.assertIn('Shahrul', result['error'])
        for links in [[dict(section='FG Store', pic='Nobody')], 'FG Store', [1], [dict(section=['x'], pic='Abu')]]:
            self.assertEqual(self.user('second', pic_links=links)[0], 400)
        self.assertEqual(self.user('second', role='user', pic_links=[])[0], 400)
        # Each refusal undid the whole account.
        self.assertNotIn('second', [u['username'] for u in self.request('/api/users', cookie=self.admin)[1]['users']])
        # Renaming the account alone keeps its links; unticking a name releases its open tags.
        self.assertEqual(self.request(path, 'PATCH', dict(display_name='Shahrul A'), self.admin, self.csrf)[0], 200)
        self.assertEqual(len(self.request('/api/red-tags', cookie=self.pic)[1]['findings']), 1)
        self.assertEqual(self.request(path, 'PATCH', dict(pic_links=[]), self.admin, self.csrf)[0], 200)
        self.assertEqual(self.request('/api/red-tags', cookie=self.pic)[1]['findings'], [])

    def test_executives_manage_pic_accounts(self):
        self.prepare()
        self.assertEqual(self.user('boss', role='executive')[0], 201)
        cookie, csrf = self.login('boss', 'PasswordForTest123!')
        self.assertIn(self.pic_id, [u['id'] for u in self.request('/api/users', cookie=cookie)[1]['users']])
        self.assertEqual(self.user('abu', cookie=cookie, csrf=csrf, pic_links=[dict(section='Mini Forming', pic='Abu')])[0], 201)
        path = '/api/users/%d' % self.pic_id
        self.assertEqual(self.request(path, 'PATCH', dict(role='user'), cookie, csrf)[0], 200)
        self.assertEqual(self.request(path, 'PATCH', dict(role='safety_committee'), cookie, csrf)[0], 403)


class PicMigrationTests(unittest.TestCase):
    def test_existing_accounts_survive_the_new_role(self):
        original = server.DB_PATH
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            try:
                server.DB_PATH = Path(temp) / 'existing.db'
                with server.database() as db:
                    db.execute("""CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('admin', 'executive', 'user', 'safety_committee')),
                        active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)), created_at INTEGER NOT NULL, feature_access TEXT)""")
                    db.execute("INSERT INTO users VALUES(7,'member','Member','hash','safety_committee',1,123,'[]')")
                    db.commit()
                server.init_db()
                server.init_db()
                with server.database() as db:
                    self.assertEqual(tuple(db.execute('SELECT * FROM users').fetchone())[:8], (7, 'member', 'Member', 'hash', 'safety_committee', 1, 123, '[]'))
                    db.execute("UPDATE users SET role='redtag_pic' WHERE id=7")
                    self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
            finally:
                server.DB_PATH = original


if __name__ == '__main__':
    unittest.main()
