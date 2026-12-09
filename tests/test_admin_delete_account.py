"""Closing an account for good from the panel, with the two refusals."""

from conftest import auth, main, make_user


def admin(name='boss'):
    return make_user(name, role='super_admin')


def test_an_admin_closes_a_member_and_every_row_goes(client):
    boss = admin()
    mona = make_user('mona')

    client.post('/api/community/send', json={'room': 'global_group', 'message': 'hello'},
                headers=auth(mona))

    out = client.post('/api/admin/users/mona/delete', headers=auth(boss),
                      json={'reason': 'asked us to close it'})

    assert out.status_code == 200, out.get_json()
    body = out.get_json()
    assert body['username'] == 'mona'
    assert body['removed']['account'] == 1
    assert main.mongo.db.users.find_one({'username': 'mona'}) is None
    assert main.mongo.db.community_messages.count_documents({'username': 'mona'}) == 0


def test_an_admin_cannot_close_the_account_they_are_signed_in_with(client):
    boss = admin()

    out = client.post('/api/admin/users/boss/delete', headers=auth(boss),
                      json={'reason': 'testing'})

    assert out.status_code == 400
    assert out.get_json()['code'] == 'not_allowed'
    assert main.mongo.db.users.find_one({'username': 'boss'}) is not None


def test_the_guard_counts_the_admins_it_would_leave(client):
    boss = make_user('boss', role='super_admin')
    make_user('mona')

    # One admin, and it is the one asking: nobody would be left to run the panel.
    assert main.admin_accounts_left(boss['_id']) == 0

    make_user('second', role='super_admin')

    assert main.admin_accounts_left(boss['_id']) == 1


def test_a_member_cannot_close_anyone(client):
    make_user('mona')
    eve = make_user('eve')

    out = client.post('/api/admin/users/mona/delete', headers=auth(eve),
                      json={'reason': 'not mine to do'})

    assert out.status_code == 403
    assert main.mongo.db.users.find_one({'username': 'mona'}) is not None


def test_a_reason_is_required(client):
    boss = admin()
    make_user('mona')

    out = client.post('/api/admin/users/mona/delete', headers=auth(boss), json={})

    assert out.status_code == 400
    assert out.get_json()['field'] == 'reason'


def test_the_route_is_recorded_in_the_audit_trail(client):
    boss = admin()
    make_user('mona')

    client.post('/api/admin/users/mona/delete', headers=auth(boss),
                json={'reason': 'asked us to close it'})

    rows = list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'user.delete'}))
    assert rows, 'the deletion has to leave a record'


def test_an_admin_closes_an_account_with_nothing_in_it(client):
    staffer = make_user('staffer', role='admin')
    make_user('qa_probe_1')

    out = client.post('/api/admin/users/qa_probe_1/delete', headers=auth(staffer),
                      json={'reason': 'a probe that never wrote anything'})

    assert out.status_code == 200, out.get_json()
    assert main.mongo.db.users.find_one({'username': 'qa_probe_1'}) is None


def test_an_admin_cannot_close_an_account_that_holds_words(client):
    staffer = make_user('staffer', role='admin')
    mona = make_user('mona')
    client.post('/api/community/send', json={'room': 'global_group', 'message': 'hello'},
                headers=auth(mona))

    out = client.post('/api/admin/users/mona/delete', headers=auth(staffer), json={})

    assert out.status_code == 403
    assert out.get_json()['code'] == 'super_admin_required'
    assert main.mongo.db.users.find_one({'username': 'mona'}) is not None


def test_an_admin_cannot_close_an_account_that_posted_a_trip(client):
    staffer = make_user('staffer', role='admin')
    mona = make_user('mona')
    main.mongo.db[main.BUDDY_COLLECTION].insert_one({
        'username': 'mona', 'destination': 'Aswan', 'when_text': 'March',
        'duration_days': 3, 'participants': 2, 'budget': 'under_5k',
        'style': 'cultural', 'interests': [], 'description': '',
        'status': 'open', 'created_at': main.utc_now()})

    out = client.post('/api/admin/users/mona/delete', headers=auth(staffer), json={})

    assert out.status_code == 403
    assert main.mongo.db.users.find_one({'username': 'mona'}) is not None


def test_the_owner_closes_an_account_that_holds_words(client):
    boss = make_user('boss', role='super_admin')
    mona = make_user('mona')
    client.post('/api/community/send', json={'room': 'global_group', 'message': 'hello'},
                headers=auth(mona))

    out = client.post('/api/admin/users/mona/delete', headers=auth(boss),
                      json={'reason': 'asked us to close it'})

    assert out.status_code == 200, out.get_json()
    assert main.mongo.db.users.find_one({'username': 'mona'}) is None
