"""Red tag lists: admins and executives edit the Type of stop and Rank choices with the sections."""
import unittest

import test_redtag as fixtures


class RedTagListsTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def save(self, cookie, csrf, **changes):
        config = self.request('/api/red-tags/settings', cookie=self.admin)[1]
        body = dict(revision=config['revision'], sections=config['sections'], assignments=config['assignments'], **changes)
        return self.request('/api/red-tags/settings', 'PATCH', body, cookie, csrf)

    def test_starting_lists_and_saving_new_ones(self):
        self.setup_accounts()
        row = self.create()
        config = self.request('/api/red-tags/settings', cookie=self.admin)[1]
        self.assertEqual([s['code'] for s in config['stops']][-1], '5S')
        self.assertEqual([r['code'] for r in config['ranks']], ['A', 'B', 'C', '5S'])
        stops = [dict(code=' STOP 7 ', title=' Chemical splash '), dict(code='5S', title='Housekeeping')]
        ranks = [dict(code='A', title='Serious', note='Permanent injury'), dict(code='B', title='Medical')]
        status, saved, _ = self.save(self.admin, self.csrf, stops=stops, ranks=ranks)
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved['stops'][0], dict(code='STOP 7', title='Chemical splash'))
        self.assertEqual(saved['ranks'][1], dict(code='B', title='Medical', note=''))
        # Saving sections alone keeps the lists; red tags saved before keep their old values.
        self.assertEqual(self.save(self.admin, self.csrf)[0], 200)
        again = self.request('/api/red-tags/settings', cookie=self.pic)[1]
        self.assertEqual([s['code'] for s in again['stops']], ['STOP 7', '5S'])
        detail = self.request('/api/red-tags/%d' % row['id'], cookie=self.admin)[1]['finding']
        self.assertEqual(detail['type_of_stop'], row['type_of_stop'])

    def test_bad_lists_and_other_roles_are_refused(self):
        self.setup_accounts()
        for stops in [[], [dict(code='A', title='x'), dict(code='a', title='y')], [dict(code='', title='x')],
                      [dict(code='A', title='')], [dict(code='A' * 21, title='x')], 'STOP 1']:
            self.assertEqual(self.save(self.admin, self.csrf, stops=stops)[0], 400, stops)
        self.assertEqual(self.save(self.admin, self.csrf, ranks=[dict(code='A', title='x', note='n' * 201)])[0], 400)
        self.assertEqual(self.save(self.pic, self.pic_csrf, stops=[dict(code='A', title='x')])[0], 403)


if __name__ == '__main__':
    unittest.main()
