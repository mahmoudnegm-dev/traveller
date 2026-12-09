"""The owner role: what only it may do, and what an admin keeps doing.

The dangerous actions moved to the owner account. These tests hold both halves
of that: a plain admin is refused on every moved route, and a plain admin still
does the daily work (accounts, bans, reports) as before.
"""

from conftest import auth, main, make_user


def owner(name='owner'):
    return make_user(name, role='super_admin')


def plain_admin(name='boss'):
    return make_user(name, role='admin')


def moved_routes():
    """Every route that now belongs to the owner, with a body it accepts."""
    return [
        ('post', '/api/admin/users/mona/delete', {'reason': 'asked us to close it'}),
        ('post', '/api/admin/users/mona/remove-from-community', {}),
        ('post', '/api/admin/staff/mona/role', {'role': 'moderator'}),
        ('post', '/api/admin/settings', {'site_name': 'Society'}),
        ('post', '/api/admin/xp', {'rules': []}),
        ('get', '/api/admin/backup/export', None),
        ('post', '/api/admin/support/threads/cleanup', {'dry_run': True}),
    ]


def test_a_plain_admin_is_refused_on_every_moved_route(client):
    boss = plain_admin()
    mona = make_user('mona')

    # Closing an account is the owner's, except for one with nothing in it.
    # mona has written something, so this route is refused here like the rest.
    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'hello'},
                headers=auth(mona))

    for method, path, body in moved_routes():
        kwargs = {'headers': auth(boss)}
        if body is not None:
            kwargs['json'] = body
        out = getattr(client, method)(path, **kwargs)
        assert out.status_code == 403, (path, out.status_code, out.get_json())
        assert out.get_json()['code'] == 'super_admin_required', path


def test_the_owner_gets_through_the_moved_routes(client):
    boss = owner()
    make_user('mona')

    # The two that leave a mark are run in their harmless form: a dry run of the
    # support sweep, and a role change that is then put back.
    out = client.post('/api/admin/support/threads/cleanup', json={'dry_run': True},
                      headers=auth(boss))
    assert out.status_code == 200, out.get_json()
    assert out.get_json()['dry_run'] is True

    out = client.post('/api/admin/staff/mona/role', json={'role': 'moderator'},
                      headers=auth(boss))
    assert out.status_code == 200, out.get_json()

    out = client.post('/api/admin/settings', json={'site_name': 'Society'},
                      headers=auth(boss))
    assert out.status_code in (200, 400), out.get_json()
    assert out.get_json().get('code') != 'super_admin_required'


def test_a_plain_admin_still_runs_the_daily_work(client):
    boss = plain_admin()
    mona = make_user('mona')

    out = client.get('/api/admin/accounts', headers=auth(boss))
    assert out.status_code == 200, out.get_json()

    out = client.post('/api/admin/users/mona/ban', json={'reason': 'spam'},
                      headers=auth(boss))
    assert out.status_code == 200, out.get_json()
    assert main.mongo.db.users.find_one({'username': 'mona'})['banned'] is True

    out = client.post('/api/admin/users/mona/unban', json={}, headers=auth(boss))
    assert out.status_code == 200, out.get_json()

    out = client.get('/api/admin/verification-requests', headers=auth(boss))
    assert out.status_code == 200, out.get_json()

    assert mona['username'] == 'mona'


def test_nobody_can_hand_the_owner_role_to_themselves(client):
    boss = plain_admin()

    # Not through the staff route: a plain admin cannot reach it at all.
    out = client.post('/api/admin/staff/boss/role', json={'role': 'super_admin'},
                      headers=auth(boss))
    assert out.status_code == 403
    assert out.get_json()['code'] == 'super_admin_required'

    # And the owner cannot hand it out either: the role is named on the
    # deployment, not granted from the panel.
    root = owner()
    out = client.post('/api/admin/staff/boss/role', json={'role': 'super_admin'},
                      headers=auth(root))
    assert out.status_code == 403
    assert out.get_json()['code'] == 'super_admin_locked'
    assert (main.mongo.db.users.find_one({'username': 'boss'}).get('role') or 'user') == 'admin'


def test_the_owner_role_is_not_taken_away_from_the_panel(client):
    root = owner()

    out = client.post('/api/admin/staff/owner/role', json={'role': 'admin'},
                      headers=auth(root))
    assert out.status_code == 403
    assert out.get_json()['code'] == 'super_admin_locked'
    assert main.mongo.db.users.find_one({'username': 'owner'})['role'] == 'super_admin'


def test_the_owner_is_named_on_the_deployment_too(client, monkeypatch):
    # A name in SUPER_ADMIN_USERNAMES is the owner before any database edit,
    # which is how the deployment hands the role over.
    monkeypatch.setenv('SUPER_ADMIN_USERNAMES', 'owner')
    plain = make_user('owner', role='user')

    assert main.is_super_admin(plain) is True
    assert main.is_admin(plain) is True

    out = client.post('/api/admin/support/threads/cleanup', json={'dry_run': True},
                      headers=auth(plain))
    assert out.status_code == 200, out.get_json()


def test_closing_a_member_leaves_a_row_in_the_audit_trail(client):
    root = owner()
    make_user('mona')

    out = client.post('/api/admin/users/mona/remove-from-community',
                      headers=auth(root), json={})
    assert out.status_code == 200, out.get_json()

    rows = list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'user.community_remove'}))
    assert len(rows) == 1
    assert rows[0]['actor_username'] == 'owner'
    assert rows[0]['target_username'] == 'mona'


def test_purging_support_rooms_leaves_a_row_in_the_audit_trail(client):
    root = owner()
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'support_ghost',
        'is_support': True,
        'members': ['ghost_person', main.SUPPORT_USERNAME],
        'room_name': 'Support',
    })

    out = client.post('/api/admin/support/threads/cleanup', json={}, headers=auth(root))
    assert out.status_code == 200, out.get_json()
    assert out.get_json()['removed'] == 1

    rows = list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'support.cleanup'}))
    assert len(rows) == 1
    assert rows[0]['actor_username'] == 'owner'
    assert rows[0]['detail']['removed'] == 1
