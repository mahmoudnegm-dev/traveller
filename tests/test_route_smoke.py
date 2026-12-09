"""Every route the app exposes, asked for once.

The suite tests behaviour route by route. This walks the whole surface with a
signed-in owner so a route that raises, or one nobody ever calls, shows up as
a failure instead of waiting for a person to find it.
"""

import re

from conftest import auth, main, make_user

SKIP = (
    '/api/community/upload',
    '/api/upload',
    '/api/admin/backup/export',
    '/api/community/export',
    # A status report, not a page: the test database is deliberately
    # unreachable, so /health answers 503 degraded here by design. That it
    # says so instead of raising is the point.
    '/health',
)


def routes():
    found = []
    for rule in main.app.url_map.iter_rules():
        if 'GET' not in rule.methods:
            continue
        if '<' in rule.rule:
            continue
        found.append(rule.rule)
    return sorted(set(found))


def test_every_read_route_answers_without_raising(client):
    owner = make_user('smoke_owner', role='super_admin')
    headers = auth(owner)

    broken = []
    for path in routes():
        if any(path.startswith(skip) for skip in SKIP):
            continue
        answer = client.get(path, headers=headers)
        if answer.status_code >= 500:
            broken.append((path, answer.status_code))

    assert broken == []
