"""SSFM Finding Status board: open/closed red tags per template section for a month."""
import unittest

import server
import test_redtag as fixtures


class MonthlyBoardTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def test_counts_by_section_with_gemba_dates(self):
        self.setup_accounts()
        ids = [self.create()['id'] for _ in range(4)]  # FG Store on 2026-10-13
        with server.database() as db:
            db.execute("UPDATE redtag_findings SET status='Closed' WHERE id=?", (ids[0],))
            db.execute("UPDATE redtag_findings SET section='Floor Carpet', finding_date='2026-10-20' WHERE id=?", (ids[1],))
            db.execute("UPDATE redtag_findings SET section='Paint Shop', finding_date='2026-11-02' WHERE id=?", (ids[2],))
        status, board, _ = self.request('/api/red-tags/monthly?month=2026-10', cookie=self.admin)
        self.assertEqual(status, 200, board)
        columns = {c['label']: c for c in board['columns']}
        self.assertEqual([c['label'] for c in board['columns']][:3], ['FG', 'Mold/ CF Storage', 'MF'])
        self.assertEqual(len(board['columns']), 11)
        self.assertEqual((columns['FG']['open'], columns['FG']['close'], columns['FG']['dates']), (1, 1, ['2026-10-13']))
        self.assertEqual((columns['FC']['open'], columns['FC']['dates']), (1, ['2026-10-20']))
        self.assertEqual((columns['MACRO']['open'], columns['MACRO']['dates']), (0, []))
        # Each column lists the red tags it counts, so the board can open them.
        self.assertEqual([(t['id'], t['status']) for t in columns['FG']['tags']], [(ids[0], 'Closed'), (ids[3], 'Open')])
        self.assertEqual({'id', 'red_tag_id', 'finding_date', 'status', 'pic', 'rank', 'hazard'}, set(columns['FC']['tags'][0]))
        self.assertEqual(columns['MACRO']['tags'], [])
        self.assertEqual((board['open'], board['close']), (2, 1))
        november = self.request('/api/red-tags/monthly?month=2026-11', cookie=self.admin)[1]
        self.assertEqual(november['columns'][-1]['label'], 'Paint Shop')  # sections outside the template get their own column
        self.assertEqual(self.request('/api/red-tags/monthly?month=2026-13', cookie=self.admin)[0], 400)
        self.assertEqual(self.request('/api/red-tags/monthly?month=2026-10')[0], 401)


if __name__ == '__main__':
    unittest.main()
