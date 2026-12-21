"""Red Tag › Print: the not-printed queue, printing chosen tags, search, history and the old-QR requeue."""
import unittest

import redtag
import server
import test_redtag as fixtures


class PrintTabTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def test_queue_print_by_ids_marks_printed_and_reprints(self):
        self.setup_accounts()
        tags = [self.create() for _ in range(3)]
        with server.database() as db:
            db.execute("UPDATE redtag_findings SET status='Closed' WHERE id=?", (tags[2]['id'],))
        queue = self.request('/api/red-tags?view=unprinted', cookie=self.admin)[1]['findings']
        self.assertEqual([r['id'] for r in queue], [tags[0]['id'], tags[1]['id']])  # closed tags need no physical tag

        status, page, _ = self.request('/api/red-tags/print?ids=%d,%d&embed=1' % (tags[1]['id'], tags[0]['id']), cookie=self.admin)
        self.assertEqual(status, 200)
        self.assertIn('data-tag-ids="%d,%d"' % (tags[1]['id'], tags[0]['id']), page)
        self.assertEqual(page.count('RED TAG ATTACHMENT'), 2)
        self.assertEqual(self.request('/api/red-tags/print?ids=1,x', cookie=self.admin)[0], 400)

        # Pressing Print in the pop-up records it; the tags leave the queue. Reprinting is allowed.
        ids = [tags[0]['id'], tags[1]['id']]
        self.assertEqual(self.request('/api/red-tags/printed', 'POST', dict(ids=ids), self.admin, self.csrf)[0], 200)
        self.assertEqual(self.request('/api/red-tags?view=unprinted', cookie=self.admin)[1]['findings'], [])
        self.assertEqual(self.request('/api/red-tags/printed', 'POST', dict(ids=ids), self.admin, self.csrf)[0], 200)

    def test_search_by_tag_id_and_history_lists_everything(self):
        self.setup_accounts()
        first, second = self.create(), self.create()
        with server.database() as db:
            db.execute("UPDATE redtag_findings SET status='Closed' WHERE id=?", (second['id'],))
        found = self.request('/api/red-tags?q=' + first['red_tag_id'][-5:], cookie=self.admin)[1]['findings']
        self.assertIn(first['id'], [r['id'] for r in found])
        self.assertEqual(self.request('/api/red-tags?q=%25', cookie=self.admin)[0], 400)  # too short
        self.assertEqual(self.request('/api/red-tags?q=__', cookie=self.admin)[1]['findings'], [])  # wildcards are literal
        history = self.request('/api/red-tags?view=history', cookie=self.admin)[1]['findings']
        self.assertEqual([r['id'] for r in history], [second['id']])  # closed only
        active = self.request('/api/red-tags?view=active', cookie=self.admin)[1]['findings']
        self.assertEqual([r['id'] for r in active], [first['id']])
        status, csv_text, headers = self.request('/api/red-tags/export?view=history', cookie=self.admin)
        self.assertEqual(status, 200)
        self.assertEqual(csv_text.count('\n'), 2)  # header + the closed tag

    def test_open_tags_printed_with_the_old_qr_return_to_the_queue_once(self):
        self.setup_accounts()
        old_open, old_closed, new_open = self.create(), self.create(), self.create()
        with server.database() as db:
            before, after = redtag.OLD_QR_CUTOFF - 3600, redtag.OLD_QR_CUTOFF + 3600
            db.execute('UPDATE redtag_findings SET printed_at=?,printed_by=? WHERE id IN (?,?)', (before, 'SHE', old_open['id'], old_closed['id']))
            db.execute("UPDATE redtag_findings SET status='Closed' WHERE id=?", (old_closed['id'],))
            db.execute('UPDATE redtag_findings SET printed_at=? WHERE id=?', (after, new_open['id']))
            db.execute("DELETE FROM redtag_meta WHERE key='requeue_old_qr'")
            redtag.init(db)
            printed = {r['id']: r['printed_at'] for r in db.execute('SELECT id,printed_at FROM redtag_findings')}
            self.assertIsNone(printed[old_open['id']])
            self.assertEqual((printed[old_closed['id']], printed[new_open['id']]), (before, after))
            # It runs once: printing again later is not undone by the next start.
            db.execute('UPDATE redtag_findings SET printed_at=? WHERE id=?', (before, old_open['id']))
            redtag.init(db)
            self.assertEqual(db.execute('SELECT printed_at FROM redtag_findings WHERE id=?', (old_open['id'],)).fetchone()[0], before)


if __name__ == '__main__':
    unittest.main()
