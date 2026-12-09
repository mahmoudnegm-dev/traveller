"""Answering the badge queue, and what a request does when its account goes.

The queue used to be answerable one way only: grant the badge by hand from
the lookup tab. These tests pin the two answers now, the reason both of them
need, and the rule that a request does not outlive the account that made it.
"""

from conftest import auth, main, make_user


def admin():
    user = make_user('queue_boss', role='admin')
    return user, auth(user)


def ask(client, user, reason='Ran trips in Aswan for years.'):
    made = client.post('/api/community/request-verification',
                       json={'reason': reason}, headers=auth(user))
    assert made.status_code == 201, made.get_json()
    return made.get_json()['request_id']


def test_the_queue_only_shows_open_requests(client):
    boss, headers = admin()
    person = make_user('queue_guide')
    ask(client, person)

    listed = client.get('/api/admin/verification-requests', headers=headers)

    assert listed.status_code == 200
    body = listed.get_json()
    assert body['count'] == 1
    assert body['requests'][0]['username'] == 'queue_guide'

    # A member who is not an admin does not reach the queue.
    assert client.get('/api/admin/verification-requests',
                      headers=auth(person)).status_code == 403


def test_approving_grants_the_badge_and_closes_the_request(client):
    boss, headers = admin()
    person = make_user('queue_guide_two')
    request_id = ask(client, person)

    granted = client.post('/api/admin/verification/%s/approve' % request_id,
                          json={'reason': 'Checked the trips.'}, headers=headers)

    assert granted.status_code == 200, granted.get_json()
    assert granted.get_json()['approved'] is True

    row = main.mongo.db[main.VERIFICATION_REQUESTS_COLLECTION].find_one(
        {'_id': main.ObjectId(request_id)})
    assert row['status'] == 'approved'
    assert row['answer_reason'] == 'Checked the trips.'
    assert row['answered_by'] == 'queue_boss'
    assert main.mongo.db.users.find_one(
        {'username': 'queue_guide_two'})['verified'] is True

    # The queue is empty again, and answering twice changes nothing.
    assert client.get('/api/admin/verification-requests',
                      headers=headers).get_json()['count'] == 0
    again = client.post('/api/admin/verification/%s/approve' % request_id,
                        json={'reason': 'Checked the trips.'}, headers=headers)
    assert again.status_code == 200
    assert again.get_json()['already'] is True


def test_rejecting_keeps_the_reason_and_grants_nothing(client):
    boss, headers = admin()
    person = make_user('queue_guide_three')
    request_id = ask(client, person)

    refused = client.post('/api/admin/verification/%s/reject' % request_id,
                          json={'reason': 'Nothing to check yet.'},
                          headers=headers)

    assert refused.status_code == 200
    assert refused.get_json()['rejected'] is True
    assert main.mongo.db.users.find_one(
        {'username': 'queue_guide_three'}).get('verified') is not True


def test_a_reason_is_required_for_either_answer(client):
    boss, headers = admin()
    person = make_user('queue_guide_four')
    request_id = ask(client, person)

    for action in ('approve', 'reject'):
        answer = client.post(
            '/api/admin/verification/%s/%s' % (request_id, action),
            json={}, headers=headers)
        assert answer.status_code == 400, answer.get_json()


def test_an_unknown_request_is_a_404(client):
    boss, headers = admin()

    for action in ('approve', 'reject'):
        answer = client.post(
            '/api/admin/verification/6b18e82869d10eea5046f2bc/%s' % action,
            json={'reason': 'Nothing there.'}, headers=headers)
        assert answer.status_code == 404


def test_deleting_an_account_takes_its_request_with_it(client):
    boss, headers = admin()
    person = make_user('queue_guide_five')
    ask(client, person)
    assert client.get('/api/admin/verification-requests',
                      headers=headers).get_json()['count'] == 1

    closed = client.delete('/api/account', headers=auth(person))

    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['removed']['verification_requests'] == 1
    assert main.mongo.db[main.VERIFICATION_REQUESTS_COLLECTION].count_documents(
        {}) == 0
    assert client.get('/api/admin/verification-requests',
                      headers=headers).get_json()['count'] == 0
