"""AppSheet Red Tag migration: column mapping, idempotent import, sync updates and ID clashes."""
import csv
import tempfile
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

import appsheet_redtag as appsheet
import redtag
import server
import test_redtag as fixtures

JPEG = b'\xff\xd8\xff\xe0' + b'before-photo' * 10
AFTER_JPEG = b'\xff\xd8\xff\xe0' + b'after-photo' * 10
COLUMNS = ['Record Key', 'Red Tag ID', 'Physical Tag No.', 'Date Open', 'Section', 'Machine / Equipment',
           'Hazard Identified', 'Before Picture', 'Type of Stop', 'Rank', 'Recommendation', 'PIC', 'Status',
           'After Picture', 'Remarks', 'Date Close', 'Printed?', 'Printed Date', 'Printed By', 'Print Batch ID']
SECTIONS = [dict(name=n, pics=p) for n, p in redtag.DEFAULT_SECTIONS]


def row(**values):
    base = {c: '' for c in COLUMNS}
    base.update({'Record Key': 'aa8d8237', 'Red Tag ID': 'RT2607-002', 'Date Open': '7/7/2026',
                 'Section': 'FG Store', 'Machine / Equipment': 'Pallet pecah', 'Hazard Identified': 'Pallet broken',
                 'Before Picture': 'Main_Images/aa8d8237.Before Picture.1.jpg', 'Type of Stop': '5 S', 'Rank': '5s',
                 'Recommendation': 'Repair/replace', 'PIC': 'Fareez', 'Status': 'Open'})
    base.update(values)
    return base


class MappingTests(unittest.TestCase):
    def test_full_row_maps_to_she_fields(self):
        mapped = appsheet.map_row(row(**{'Printed?': 'TRUE', 'Printed Date': '7/8/2026'}), SECTIONS)
        self.assertEqual(mapped['source_key'], 'aa8d8237')
        self.assertEqual(mapped['red_tag_id'], 'RT2607-002')
        self.assertEqual(mapped['finding_date'], '2026-07-07')
        self.assertEqual((mapped['section'], mapped['pic'], mapped['assignee']), ('FG Store', 'Fareez', 'Fareez'))
        self.assertEqual((mapped['type_of_stop'], mapped['rank']), ('5S', '5S'))
        self.assertEqual(mapped['before_file'], 'aa8d8237.Before Picture.1.jpg')
        self.assertEqual(mapped['printed_date'], '2026-07-08')

    def test_dates(self):
        self.assertEqual(appsheet.parse_date('12/1/2026'), '2026-12-01')
        self.assertEqual(appsheet.parse_date('2026-11-05'), '2026-11-05')
        self.assertEqual(appsheet.parse_date(''), '')
        with self.assertRaises(ValueError):
            appsheet.parse_date('31/12/2026')

    def test_section_variants_merge_into_she_list(self):
        for value, expected in [('Floor Carpet 1&2', 'Floor Carpet'), ('Floor Carpet 3&4', 'Floor Carpet'),
                                ('Roll Making 1', 'Roll Making'), ('Roll Making 2', 'Roll Making'),
                                ('Raw mat Store', 'Raw Material Store'), ('fg store', 'FG Store'),
                                ('', 'Not recorded'), ('New Area', 'New Area')]:
            self.assertEqual(appsheet.map_section(value, SECTIONS), expected, value)

    def test_pic_variants(self):
        for value, expected in [('Nagen/abu', ('Nagen/Abu', 'Nagen')), ('Abu/nagen', ('Abu/Nagen', 'Abu')),
                                ('Yusop', ('Yusof', 'Yusof')), ('md fauzi', ('MD Fauzi', 'MD Fauzi')),
                                ('Zul', ('Zul', 'Zul')), ('', ('Not recorded', None))]:
            self.assertEqual(appsheet.map_pic(value, 'Floor Carpet', SECTIONS), expected, value)

    def test_stop_and_rank(self):
        for value, expected in [('STOP 6', 'STOP 6'), ('Stop 6', 'STOP 6'), ('6', 'STOP 6'), ('5 S', '5S'),
                                ('5s', '5S'), ('5', 'STOP 5'), ('', 'Not recorded')]:
            self.assertEqual(appsheet.map_stop(value), expected, value)
        for value, expected in [('c', 'C'), ('A', 'A'), ('5s', '5S'), ('', 'Not recorded')]:
            self.assertEqual(appsheet.map_rank(value), expected, value)

    def test_status(self):
        for values, expected in [({'Status': 'Close'}, 'Closed'), ({'Status': 'Open'}, 'Open'),
                                 ({'Status': 'In Progress'}, 'In progress'),
                                 ({'Status': '', 'Date Close': '7/9/2026'}, 'Closed'),
                                 ({'Status': '', 'After Picture': 'Main_Images/x.jpg'}, 'Closed'),
                                 ({'Status': ''}, 'Open'), ({'Status': 'Odd'}, 'Open')]:
            self.assertEqual(appsheet.map_status(row(**values)), expected, values)

    def test_empty_shell_rows_are_skipped_and_blank_record_key_uses_tag(self):
        self.assertIsNone(appsheet.map_row({c: '' for c in COLUMNS} | {'Red Tag ID': 'RT2609-036'}, SECTIONS))
        self.assertEqual(appsheet.map_row(row(**{'Record Key': ''}), SECTIONS)['source_key'], 'id:RT2607-002')
        blank = appsheet.map_row(row(**{'Machine / Equipment': '', 'Hazard Identified': '', 'Recommendation': ''}), SECTIONS)
        self.assertEqual({blank[k] for k in ('machine', 'hazard', 'recommendation')}, {'Not recorded'})

    def test_placeholder_is_a_valid_png(self):
        self.assertTrue(appsheet.PLACEHOLDER.startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertIsNone(appsheet.load_photo('/nowhere', '../secret.jpg'))


class ImportTests(unittest.TestCase):
    setUp = fixtures.GenbaTests.setUp
    tearDown = fixtures.GenbaTests.tearDown
    first_admin = fixtures.GenbaTests.first_admin
    login = fixtures.GenbaTests.login
    request = fixtures.GenbaTests.request
    setup_accounts = fixtures.GenbaTests.setup_accounts
    payload = fixtures.GenbaTests.payload
    create = fixtures.GenbaTests.create

    def write_source(self, rows):
        self.files = getattr(self, 'files', None) or tempfile.TemporaryDirectory()
        folder = Path(self.files.name)
        (folder / 'Main_Images').mkdir(exist_ok=True)
        (folder / 'Main_Images' / 'aa8d8237.Before Picture.1.jpg').write_bytes(JPEG)
        (folder / 'Main_Images' / 'aa8d8237.After Picture.2.jpg').write_bytes(AFTER_JPEG)
        with open(folder / 'main.csv', 'w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        return str(folder / 'main.csv'), str(folder / 'Main_Images')

    def raw(self, path):
        with urlopen(Request(self.base + path, headers={'Cookie': self.admin})) as response:
            return response.read()

    def sync(self, rows, dry_run=False):
        source, photos = self.write_source(rows)
        return appsheet.sync(server.database, source, photos, dry_run)

    def tearDown(self):
        if getattr(self, 'files', None):
            self.files.cleanup()
        fixtures.GenbaTests.tearDown(self)

    def test_import_is_idempotent_and_visible_in_app(self):
        self.setup_accounts()
        rows = [row(**{'Printed?': 'TRUE', 'Printed Date': '7/7/2026'}),
                row(**{'Record Key': '', 'Red Tag ID': 'RT2607-003', 'Section': 'Floor Carpet 1&2', 'PIC': 'Abu/nagen',
                       'Before Picture': 'Main_Images/missing.jpg', 'Status': 'Close',
                       'After Picture': 'Main_Images/aa8d8237.After Picture.2.jpg', 'Remarks': 'Ganti pallet baru',
                       'Date Close': '7/13/2026'}),
                {c: '' for c in COLUMNS} | {'Red Tag ID': 'RT2609-036'}]
        dry = self.sync(rows, dry_run=True)
        self.assertEqual((dry['created'], dry['skipped_empty']), (2, 1))
        with server.database() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM redtag_findings').fetchone()[0], 0)
        first = self.sync(rows)
        self.assertEqual((first['created'], first['missing_photos'], first['errors']), (2, 1, []))
        again = self.sync(rows)
        self.assertEqual((again['created'], again['updated'], again['unchanged']), (0, 0, 2))
        with server.database() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM redtag_findings').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM redtag_updates').fetchone()[0], 3)

        findings = self.request('/api/red-tags?date=2026-07-07', cookie=self.admin)[1]['findings']
        self.assertEqual([f['red_tag_id'] for f in findings], ['RT2607-002', 'RT2607-003'])
        open_tag, closed_tag = findings
        self.assertEqual((open_tag['section'], open_tag['status'], open_tag['issued_by']), ('FG Store', 'Open', ''))  # AppSheet rows have no issuing account
        self.assertEqual(open_tag['assigned_user_id'], self.pic_id)
        self.assertIsNotNone(open_tag['printed_at'])
        self.assertEqual(self.raw('/api/red-tags/%d/photo' % open_tag['id']), JPEG)
        self.assertEqual((closed_tag['section'], closed_tag['pic'], closed_tag['status']), ('Floor Carpet', 'Abu/Nagen', 'Closed'))
        self.assertTrue(self.raw('/api/red-tags/%d/photo' % closed_tag['id']).startswith(b'\x89PNG'))
        detail = self.request('/api/red-tags/%d' % closed_tag['id'], cookie=self.admin)[1]
        self.assertEqual([(u['status'], u['note']) for u in detail['updates']],
                         [('Open', 'Imported from AppSheet (Record Key none).'), ('Closed', 'Ganti pallet baru')])
        update = detail['updates'][1]
        self.assertEqual(self.raw('/api/red-tags/%d/updates/%d/photo' % (closed_tag['id'], update['id'])),
                         AFTER_JPEG)
        self.assertIn(open_tag['red_tag_id'], [f['red_tag_id'] for f in self.request('/api/red-tags?inbox=1', cookie=self.pic)[1]['findings']])

        # SHE's own numbering continues after the imported IDs.
        data = self.payload()
        data['finding_date'] = '2026-07-20'
        self.assertEqual(self.create(data)['red_tag_id'], 'RT2607-004')

    def test_appsheet_change_wins_and_records_history(self):
        self.setup_accounts()
        self.sync([row()])
        finding = self.request('/api/red-tags?date=2026-07-07', cookie=self.admin)[1]['findings'][0]
        changed = row(Status='Close', Remarks='Ganti pallet baru', **{'Date Close': '7/13/2026',
                      'After Picture': 'Main_Images/aa8d8237.After Picture.2.jpg', 'Machine / Equipment': 'Pallet rack'})
        report = self.sync([changed])
        self.assertEqual((report['updated'], report['created']), (1, 0))
        detail = self.request('/api/red-tags/%d' % finding['id'], cookie=self.admin)[1]
        self.assertEqual((detail['finding']['status'], detail['finding']['machine']), ('Closed', 'Pallet rack'))
        self.assertEqual(detail['finding']['revision'], 2)
        self.assertEqual(detail['updates'][-1]['note'], 'Ganti pallet baru')
        self.assertTrue(detail['updates'][-1]['has_after_photo'])
        self.assertEqual(self.sync([changed])['unchanged'], 1)
        # Record Key filled in later for an old row: still the same finding.
        self.assertEqual(self.sync([row(**{'Record Key': ''}) | {'Red Tag ID': 'RT2607-009'}])['created'], 1)
        self.assertEqual(self.sync([row(**{'Record Key': 'beef0001', 'Red Tag ID': 'RT2607-009'})])['created'], 0)
        with server.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM redtag_findings WHERE red_tag_id='RT2607-009'").fetchone()[0], 1)

    def test_pic_account_follows_up_appsheet_tags_by_section(self):
        self.setup_accounts()
        status, result, _ = self.request('/api/users', 'POST', dict(username='nagen', display_name='Nagen', password='PasswordForTest123!',
            role='redtag_pic', pic_links=[dict(section='Floor Carpet', pic='Nagen'), dict(section='Mould/Jig Storage', pic='Radzi')]), self.admin, self.csrf)
        self.assertEqual(status, 201, result)
        pic, csrf = self.login('nagen', 'PasswordForTest123!')
        def tag(n, section, name):
            return row(**{'Record Key': 'dd%06d' % n, 'Red Tag ID': 'RT2607-1%02d' % n, 'Section': section, 'PIC': name})
        rows = [tag(1, 'Floor Carpet 1&2', 'Wrong Person'), tag(2, 'floor  carpet', ''), tag(3, 'Mold/CF Storage', 'Fareez'),
                tag(4, 'Floor Carpet', 'Abu/nagen'), tag(5, 'FG Store', 'Nagen'), tag(6, '', 'Nagen')]
        self.sync(rows)
        with server.database() as db:  # stored before the spelling was merged
            db.execute("UPDATE redtag_findings SET section='Floor Carpet 1&2' WHERE red_tag_id='RT2607-101'")
            db.commit()
        found = self.request('/api/red-tags', cookie=pic)[1]['findings']
        self.assertEqual([(f['red_tag_id'], f['mine']) for f in found],
                         [('RT2607-104', True), ('RT2607-103', False), ('RT2607-102', False), ('RT2607-101', False)])
        for item in found:
            path = '/api/red-tags/%d' % item['id']
            self.assertEqual(self.request(path, cookie=pic)[0], 200)
            self.assertEqual(self.request(path, 'PATCH', dict(status='Closed', note='Fixed', revision=item['revision'], after_photo=fixtures.PHOTO), pic, csrf)[0], 200)
        self.assertEqual(self.request('/api/red-tags', cookie=pic)[1]['findings'], [])

    def test_appsheet_edit_does_not_undo_a_she_update(self):
        self.setup_accounts()
        for remembered in (True, False):
            key = {'Record Key': 'ee%06d' % remembered, 'Red Tag ID': 'RT2607-20%d' % remembered}
            self.sync([row(**key)])
            with server.database() as db:
                if not remembered:
                    db.execute('UPDATE redtag_appsheet_links SET source_status=NULL')
                db.execute("UPDATE redtag_findings SET status='Closed' WHERE red_tag_id=?", (key['Red Tag ID'],))
                db.commit()
            state = lambda: tuple(self.first(key['Red Tag ID'])[k] for k in ('status', 'machine'))
            self.assertEqual(self.sync([row(**key, **{'Machine / Equipment': 'Rack 9'})])['updated'], 1)
            self.assertEqual(state(), ('Closed', 'Rack 9'))
            # A status changed in AppSheet itself still comes through.
            self.sync([row(Status='In progress', **key)])
            self.assertEqual(state()[0], 'In progress')
            self.sync([row(Status='Close', **key)])
            self.assertEqual(state()[0], 'Closed')

    def first(self, tag):
        with server.database() as db:
            return dict(db.execute('SELECT * FROM redtag_findings WHERE red_tag_id=?', (tag,)).fetchone())

    def test_anyone_can_update_any_red_tag(self):
        self.setup_accounts()
        self.sync([row()])
        tag = self.request('/api/red-tags?date=2026-07-07', cookie=self.admin)[1]['findings'][0]
        self.assertTrue(tag['imported'])
        # 'outsider' is a regular user who neither raised nor is assigned this tag.
        status, _, _ = self.request('/api/red-tags/%d' % tag['id'], 'PATCH',
                                    dict(status='In progress', note='Checked on site', revision=tag['revision']), self.other, self.other_csrf)
        self.assertEqual(status, 200)
        detail = self.request('/api/red-tags/%d' % tag['id'], cookie=self.admin)[1]
        self.assertEqual((detail['updates'][-1]['actor'], detail['updates'][-1]['note']), ('outsider', 'Checked on site'))
        # Closing still needs an after photo.
        self.assertEqual(self.request('/api/red-tags/%d' % tag['id'], 'PATCH', dict(status='Closed', note='Done',
                         revision=detail['finding']['revision']), self.other, self.other_csrf)[0], 403)
        # SHE-created tags are open to everyone too.
        mine = self.create()
        self.assertEqual(self.request('/api/red-tags/%d' % mine['id'], 'PATCH', dict(status='In progress', note='x',
                         revision=mine['revision']), self.other, self.other_csrf)[0], 200)

    def test_she_clash_is_reported_and_deleted_finding_stays_deleted(self):
        self.setup_accounts()
        mine = self.create()  # SHE-created RT2610-001
        report = self.sync([row(**{'Record Key': 'cc000001', 'Red Tag ID': mine['red_tag_id'], 'Date Open': '10/13/2026'}), row()])
        self.assertEqual((report['created'], report['conflicts']), (1, [mine['red_tag_id']]))
        with server.database() as db:
            self.assertEqual(db.execute('SELECT machine FROM redtag_findings WHERE id=?', (mine['id'],)).fetchone()[0], 'Packing line')
        imported = self.request('/api/red-tags?date=2026-07-07', cookie=self.admin)[1]['findings'][0]
        self.assertEqual(self.request('/api/red-tags/%d' % imported['id'], 'DELETE', dict(revision=1), self.admin, self.csrf)[0], 200)
        report = self.sync([row(Status='Close')])
        self.assertEqual((report['created'], report['deleted_in_she']), (0, 1))

    def test_overview_month_range_marks_imported_tags_and_prints_one(self):
        self.setup_accounts()
        mine = self.create()  # SHE-created, dated in October
        self.sync([row(), row(**{'Record Key': 'bb000002', 'Red Tag ID': 'RT2607-003', 'Date Open': '7/20/2026'})])
        status, month, _ = self.request('/api/red-tags?start=2026-07-01&end=2026-07-31', cookie=self.admin)
        self.assertEqual(status, 200, month)
        self.assertEqual([(f['red_tag_id'], f['finding_date'], f['imported']) for f in month['findings']],
                         [('RT2607-002', '2026-07-07', True), ('RT2607-003', '2026-07-20', True)])
        self.assertTrue(month['findings'][0]['imported_at'])
        detail = self.request('/api/red-tags/%d' % month['findings'][0]['id'], cookie=self.admin)[1]['finding']
        self.assertEqual((detail['imported'], detail['source']['record_key']), (True, 'aa8d8237'))
        own = self.request('/api/red-tags/%d' % mine['id'], cookie=self.admin)[1]['finding']
        self.assertEqual((own['imported'], own['source']), (False, None))
        self.assertFalse([f for f in self.request('/api/red-tags?view=active', cookie=self.admin)[1]['findings'] if f['id'] == mine['id']][0]['imported'])
        self.assertEqual(self.request('/api/red-tags?start=2026-07-01&end=2026-09-30', cookie=self.admin)[0], 400)
        self.assertEqual(self.request('/api/red-tags?start=2026-07-31&end=2026-07-01', cookie=self.admin)[0], 400)
        page = self.raw('/api/red-tags/print?id=%d' % month['findings'][1]['id']).decode()
        self.assertIn('RT2607-003', page)
        self.assertNotIn('RT2607-002', page)
        self.assertIn('Safety genba findings · 2026-07-20', page)

    def test_missing_columns_are_rejected(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'pic.csv'
        path.write_text('Section,PIC\nFG Store,Fareez\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Publish the Main tab'):
            appsheet.read_rows(str(path))
        with self.assertRaisesRegex(ValueError, 'docs.google.com'):
            appsheet.read_rows('https://example.com/data.csv')


if __name__ == '__main__':
    unittest.main()
