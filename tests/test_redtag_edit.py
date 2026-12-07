"""Executives edit a red tag's details; the change is logged and other users cannot do it."""
import unittest

import test_redtag as fixtures


class EditDetailsTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def details(self, row, **changes):
        keys = ('finding_date', 'section', 'pic', 'machine', 'type_of_stop', 'rank', 'hazard', 'recommendation')
        return dict({k: row[k] for k in keys}, revision=row['revision'], **changes)

    def test_executive_edits_details_and_history_records_it(self):
        self.setup_accounts()
        row = self.create()
        self.assertEqual(row['assigned_user_id'], self.pic_id)
        executive, csrf = self.login('executive', 'PasswordForTest123!')
        other = next(s for s in self.config['sections'] if s['name'] != 'FG Store')
        url = '/api/red-tags/%d/details' % row['id']

        status, result, _ = self.request(url, 'PATCH', self.details(row, section=other['name'], pic=other['pics'][0],
                                                                    rank='B', finding_date='2026-10-20', hazard='Loose guard rail'), executive, csrf)
        self.assertEqual(status, 200, result)
        edited = result['finding']
        self.assertEqual((edited['section'], edited['pic'], edited['rank'], edited['finding_date'], edited['hazard']),
                         (other['name'], other['pics'][0], 'B', '2026-10-20', 'Loose guard rail'))
        self.assertEqual((edited['red_tag_id'], edited['status']), (row['red_tag_id'], 'Open'))
        self.assertIsNone(edited['assigned_user_id'])  # the new section/PIC has no linked account
        self.assertEqual(edited['revision'], row['revision'] + 1)

        updates = self.request('/api/red-tags/%d' % row['id'], cookie=executive)[1]['updates']
        note = updates[-1]['note']
        self.assertEqual((updates[-1]['actor'], updates[-1]['status']), ('executive', 'Open'))
        self.assertIn('Details edited.', note)
        self.assertIn('Section: FG Store to ' + other['name'], note)
        self.assertIn('Rank: A to B', note)
        self.assertIn('Hazard updated', note)

        # Stale revision, unknown section/PIC pair and no change are refused.
        self.assertEqual(self.request(url, 'PATCH', self.details(row, rank='C'), executive, csrf)[0], 409)
        self.assertEqual(self.request(url, 'PATCH', self.details(edited, section='Nowhere', pic='Nobody'), executive, csrf)[0], 400)
        self.assertEqual(self.request(url, 'PATCH', self.details(edited), executive, csrf)[0], 400)
        self.assertEqual(self.request(url, 'PATCH', self.details(edited, machine=' '), executive, csrf)[0], 400)

        # The PIC who can update the tag still cannot edit its details.
        self.assertEqual(self.request(url, 'PATCH', self.details(edited, rank='C'), self.pic, self.pic_csrf)[0], 403)

    def test_imported_tag_keeps_unlisted_section_until_moved(self):
        self.setup_accounts()
        row = self.create()
        import server
        with server.database() as db:
            db.execute("UPDATE redtag_findings SET section='Not recorded',pic='Not recorded' WHERE id=?", (row['id'],))
            row = dict(db.execute('SELECT * FROM redtag_findings WHERE id=?', (row['id'],)).fetchone())
        status, result, _ = self.request('/api/red-tags/%d/details' % row['id'], 'PATCH',
                                         self.details(row, machine='Forklift 3'), self.admin, self.csrf)
        self.assertEqual(status, 200, result)
        self.assertEqual((result['finding']['section'], result['finding']['machine']), ('Not recorded', 'Forklift 3'))


if __name__ == '__main__':
    unittest.main()
