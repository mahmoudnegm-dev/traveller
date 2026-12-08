"""Taking a feedback row down, and only that row.

The feedback form is public, so the list collects whatever arrives, including
our own test rows. Removing one is an admin action on content, and it removes
exactly the row named by the id, nothing beside it.
"""

from conftest import auth, main, make_user


def leave_feedback(client, name='AUDIT-PROBE-1', message='automated check'):
    response = client.post('/api/feedback', json={
        "name": name, "message": message, "rating": 5
    })
    assert response.status_code == 201
    return main.mongo.db.feedbacks.find_one({"name": name})


def test_an_admin_sees_the_feedback_list(client):
    admin = make_user('boss', role='admin')

    leave_feedback(client, 'AUDIT-PROBE-1')
    leave_feedback(client, 'A real person', 'the app is lovely')

    body = client.get('/api/admin/feedback', headers=auth(admin)).get_json()

    assert body['count'] == 2
    assert {row['name'] for row in body['data']} == {'AUDIT-PROBE-1', 'A real person'}
    assert body['data'][0]['feedback_id']


def test_an_admin_deletes_exactly_one_row(client):
    admin = make_user('boss', role='admin')

    probe = leave_feedback(client, 'AUDIT-PROBE-1')
    keep = leave_feedback(client, 'A real person', 'the app is lovely')

    gone = client.delete('/api/admin/feedback/' + str(probe['_id']),
                         headers=auth(admin))

    assert gone.status_code == 200
    assert gone.get_json()['data']['deleted'] is True
    assert gone.get_json()['data']['name'] == 'AUDIT-PROBE-1'

    remaining = client.get('/api/admin/feedback', headers=auth(admin)).get_json()

    assert remaining['count'] == 1
    assert remaining['data'][0]['feedback_id'] == str(keep['_id'])
    assert main.mongo.db.feedbacks.count_documents({}) == 1


def test_a_normal_account_is_refused(client):
    member = make_user('traveller')

    probe = leave_feedback(client)

    assert client.get('/api/admin/feedback', headers=auth(member)).status_code == 403
    assert client.delete('/api/admin/feedback/' + str(probe['_id']),
                         headers=auth(member)).status_code == 403

    # And the row is still there.
    assert main.mongo.db.feedbacks.count_documents({}) == 1


def test_signed_out_is_refused(client):
    probe = leave_feedback(client)

    assert client.get('/api/admin/feedback').status_code == 401
    assert client.delete('/api/admin/feedback/' + str(probe['_id'])).status_code == 401
    assert main.mongo.db.feedbacks.count_documents({}) == 1


def test_a_bad_id_and_a_missing_row(client):
    admin = make_user('boss', role='admin')

    assert client.delete('/api/admin/feedback/not-an-id',
                         headers=auth(admin)).status_code == 400
    assert client.delete('/api/admin/feedback/64b7f0c2a1b2c3d4e5f60718',
                         headers=auth(admin)).status_code == 404
