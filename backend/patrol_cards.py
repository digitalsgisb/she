"""Small patrol card payloads and unresolved finding context."""
import json


def first_photo(db, patrol_id, question_id=None):
    row = db.execute('''SELECT id FROM patrol_attachments WHERE patrol_id=? AND update_id IS NULL
        AND mime_type IN ('image/jpeg','image/png','image/webp','image/gif')
        ORDER BY CASE WHEN question_id=? THEN 0 ELSE 1 END,created_at,id LIMIT 1''', (patrol_id, question_id or '')).fetchone()
    return f"/api/patrols/{patrol_id}/attachments/{row['id']}" if row else ''


def latest_followup_photo(db, patrol_id):
    row = db.execute("""SELECT id FROM patrol_attachments WHERE patrol_id=? AND update_id IS NOT NULL
        AND mime_type IN ('image/jpeg','image/png','image/webp','image/gif')
        ORDER BY created_at DESC,id DESC LIMIT 1""", (patrol_id,)).fetchone()
    return f"/api/patrols/{patrol_id}/attachments/{row['id']}" if row else ''


def finding_items(row, default_template):
    template = json.loads(row['template_json'])
    questions = (template or default_template)['questions']
    labels = {q['id']: q['label'] for q in questions if q['type']=='status'}
    remarks = json.loads(row['item_remarks_json'])
    issues=[]
    for key,value in json.loads(row['answers_json']).items():
        if value!='not_ok' or (template and key not in labels):
            continue
        issues.append(dict(key=key,label=labels.get(key,labels.get('q_'+key,key.replace('_',' ').capitalize())),
                           remark=remarks.get(key,remarks.get('q_'+key,''))))
    return issues


def card(db, row, default_template, photo=True):
    template = json.loads(row['template_json'])
    issues = finding_items(row, default_template)
    updates = db.execute('SELECT COUNT(*) FROM patrol_updates WHERE patrol_id=?', (row['id'],)).fetchone()[0]
    return dict(id=row['id'],inspector=row['inspector_name'],created_at=row['created_at'],status=row['followup_status'],
                title=template['title'] if template else 'Daily Safety Patrol',remarks=row['remarks'],findings=len(issues),issues=issues,
                update_count=updates,needs_attention=row['followup_status']!='resolved' and bool(issues or row['remarks'].strip() or updates or row['followup_status']=='action_taken'),
                thumbnail_url=first_photo(db,row['id']) if photo else '',
                progress=progress(item_states(db,row,issues)) if issues else None)


IMAGE_TYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/gif')


def item_states(db, row, issues):
    """Follow-up status per NOT OK item. An update without item_key covers every item
    (whole-patrol updates, CMMS closures and records made before per-item follow-up)."""
    keys = [issue['key'] for issue in issues] or ['']
    # Items start from the stored patrol status, so older records keep their state.
    states = {key: dict(status=row['followup_status'], updates=0, last_at=0) for key in keys}
    for update in db.execute('SELECT item_key,status,created_at FROM patrol_updates WHERE patrol_id=? ORDER BY created_at,id', (row['id'],)):
        targets = keys if update['item_key'] == '' else [update['item_key']] if update['item_key'] in states else []
        for key in targets:
            states[key].update(status=update['status'], last_at=update['created_at'])
            states[key]['updates'] += 1
    return states


def overall_status(states):
    """A patrol is closed when every item is closed, open while any item has no action yet."""
    statuses = [state['status'] for state in states.values()]
    if not statuses or all(status == 'resolved' for status in statuses):
        return 'resolved' if statuses else 'open'
    return 'open' if 'open' in statuses else 'action_taken'


def progress(states):
    statuses = [state['status'] for state in states.values()]
    return dict(total=len(statuses), resolved=statuses.count('resolved'), action_taken=statuses.count('action_taken'))


def item_photos(db, patrol_id, key):
    """Before = photos taken for the item at inspection; after = photos on follow-ups for the item."""
    before = [dict(a) for a in db.execute(f'''SELECT id,filename,mime_type,size FROM patrol_attachments
        WHERE patrol_id=? AND update_id IS NULL AND question_id=? AND mime_type IN {IMAGE_TYPES} ORDER BY created_at,id''', (patrol_id, key))] if key else []
    after = [dict(a) for a in db.execute(f'''SELECT a.id,a.filename,a.mime_type,a.size FROM patrol_attachments a
        JOIN patrol_updates u ON u.id=a.update_id WHERE a.patrol_id=? AND (u.item_key=? OR u.item_key='')
        AND a.mime_type IN {IMAGE_TYPES} ORDER BY a.created_at,a.id''', (patrol_id, key))]
    return before, after


def findings(db, row, default_template):
    """One tracking row per NOT OK item of a completed patrol."""
    issues = finding_items(row, default_template)
    if not issues:
        return []
    template = json.loads(row['template_json'])
    states = item_states(db, row, issues)
    url = lambda files: f"/api/patrols/{row['id']}/attachments/{files[0]['id']}" if files else ''
    rows = []
    for issue in issues:
        before, after = item_photos(db, row['id'], issue['key'])
        state = states[issue['key']]
        rows.append(dict(patrol_id=row['id'], key=issue['key'], label=issue['label'], remark=issue['remark'],
                         status=state['status'], update_count=state['updates'], last_update_at=state['last_at'],
                         created_at=row['created_at'], inspector=row['inspector_name'],
                         title=template['title'] if template else 'Daily Safety Patrol Checklist',
                         before_url=url(before), after_url=url(after[-1:]), before_count=len(before), after_count=len(after)))
    return rows
