"""Feature access shared by account APIs and protected module routes."""
import json
FEATURES = ('patrol', 'red-tag', 'red-tag-pic', 'reporting', 'work-orders', 'health', 'waste')

def features(user):
    # Roles govern privileged actions; workspace features are shared.
    return list(FEATURES)

def validate(value):
    if not isinstance(value, list) or any(not isinstance(x, str) or x not in FEATURES for x in value) or len(set(value)) != len(value):
        raise ValueError('Choose valid, unique workspace features.')
    return json.dumps(value)

import re

# Safety Committee accounts work on Red Tag and Air Leak only. Account and session endpoints are not
# module APIs and stay open; every other module API is refused. Flood emergency pop-ups still reach them.
MODULE_PREFIXES = ('/api/patrols', '/api/patrol-templates', '/api/cmms/', '/api/she-monitoring/', '/api/finding-orders/',
                   '/api/flood-alerts', '/api/reporting/', '/api/workspace/', '/api/red-tags/statistics', '/api/users',
                   '/api/safety-calendar')
COMMITTEE_PATHS = re.compile(r'/api/reporting/(air-leak|submit|reports/\d+(/photos/[0-2])?)'
                             r'|/api/workspace/modules/(red-tag|air-leak)'
                             r'|/api/flood-alerts/notifications'  # flood emergency pop-ups reach everyone
                             r'|/api/safety-calendar(?:/[a-z0-9/-]*)?')  # view, add people; event edits are role-checked there


# Air Leak follow-up shows the issued work order and its photos: read-only, and only for orders raised from an Air Leak report.
COMMITTEE_ORDER = re.compile(r'/api/cmms/(?:work-orders|media)/([a-zA-Z0-9-]+)(?:/[a-zA-Z0-9._-]+)?')


def committee_allows(path, method='GET', db=None):
    if not path.startswith(MODULE_PREFIXES):
        return True
    order = COMMITTEE_ORDER.fullmatch(path)
    if order:
        if method != 'GET' or db is None:
            return False
        rows = db.execute('SELECT snapshot_json FROM finding_reports WHERE order_id=?', (order[1],)).fetchall()
        return any(json.loads(row[0]).get('group') == 'air-leak' for row in rows)
    return bool(COMMITTEE_PATHS.fullmatch(path))


def route_feature(path):
    if path.startswith('/api/she-monitoring/'):
        return 'patrol' if path.endswith('/accident') else 'reporting'
    if path.startswith(('/api/patrols', '/api/patrol-templates')): return 'patrol'
    if path.startswith('/api/red-tags'): return 'red-tag'
    if path.startswith('/api/cmms/'): return 'work-orders'
    if path.startswith('/api/reporting/') and path not in ('/api/reporting/public', '/api/reporting/submit'): return 'reporting'
    return None
