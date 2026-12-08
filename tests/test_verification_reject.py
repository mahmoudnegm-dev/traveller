"""Turning a badge request down, so the queue can be emptied honestly."""

from conftest import auth, main, make_user


def admin(name='boss'):
    return make_user(name, role='admin')


def ask(client, person, reason='I run the Luxor guides group.'):
    out = client.post('/api/community/request-verification',
                      headers=auth(person), json={'reason': reason})
    assert out.status_code in (200, 201), out.get_json()
    return out.get_json()


def open_requests(client, boss):
    out = client.get('/api/admin/verification-requests', headers=auth(boss))
    assert out.status_code == 200
    return out.get_json()


def test_an_admin_turns_a_request_down_and_the_queue_empties(client):
    boss = admin()
    mona = make_user('mona')
    ask(client, mona)

    queued = open_requests(client, boss)
    assert queued['count'] == 1
    request_id = queued['requests'][0]['request_id']

    out = client.post('/api/admin/verification/' + request_id + '/reject',
                      headers=auth(boss), json={'reason': 'no evidence of the group'})

    assert out.status_code == 200, out.get_json()
    assert out.get_json()['rejected'] is True
    assert open_requests(client, boss)['count'] == 0

    row = main.mongo.db[main.VERIFICATION_REQUESTS_COLLECTION].find_one(
        {'_id': main.ObjectId(request_id)})
    assert row['status'] == 'rejected'
    assert row['rejection_reason'] == 'no evidence of the group'
    assert row['rejected_by'] == 'boss'

    # The badge itself is untouched: a rejection is not a revocation.
    assert main.mongo.db.users.find_one({'username': 'mona'}).get('verified') is not True


def test_the_rejection_is_recorded(client):
    boss = admin()
    ask(client, make_user('mona'))
    request_id = open_requests(client, boss)['requests'][0]['request_id']

    client.post('/api/admin/verification/' + request_id + '/reject',
                headers=auth(boss), json={'reason': 'not this time'})

    rows = list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'verification.reject'}))
    assert rows, 'a rejection has to leave a record'
    assert rows[0]['detail']['reason'] == 'not this time'


def test_a_reason_is_required(client):
    boss = admin()
    ask(client, make_user('mona'))
    request_id = open_requests(client, boss)['requests'][0]['request_id']

    out = client.post('/api/admin/verification/' + request_id + '/reject',
                      headers=auth(boss), json={})

    assert out.status_code == 400
    assert out.get_json()['field'] == 'reason'


def test_an_unknown_request_is_a_404(client):
    boss = admin()

    out = client.post('/api/admin/verification/6b183cf42c105af15069e03f/reject',
                      headers=auth(boss), json={'reason': 'nothing there'})

    assert out.status_code == 404


def test_a_member_cannot_reject_anything(client):
    boss = admin()
    ask(client, make_user('mona'))
    request_id = open_requests(client, boss)['requests'][0]['request_id']
    eve = make_user('eve')

    out = client.post('/api/admin/verification/' + request_id + '/reject',
                      headers=auth(eve), json={'reason': 'not mine to do'})

    assert out.status_code == 403
    assert open_requests(client, boss)['count'] == 1
