"""The safety desk: what the detector flags, what the platform notices, and
the appeal a person can make against a decision about their own content."""

import pytest

from conftest import auth, main, make_user


SPAM_BODY = 'CHECK https://a.co https://b.co https://c.co !!!!!!!!!!!'


def post(client, user, body='A normal post about Aswan.'):
    return client.post(
        '/api/community/posts',
        json={'kind': 'post', 'body': body},
        headers=auth(user)
    )


def test_a_link_flood_is_flagged_for_a_person_to_judge(client):
    writer = make_user('writer')
    moderator = make_user('mod', role='moderator')

    made = post(client, writer, SPAM_BODY)
    assert made.status_code == 201

    queue = client.get('/api/admin/safety/spam', headers=auth(moderator))

    assert queue.status_code == 200
    flags = queue.get_json()['flags']
    assert len(flags) == 1
    assert 'links' in flags[0]['reasons']
    assert 'repeated' in flags[0]['reasons']
    assert flags[0]['author'] == 'writer'

    # Nothing was hidden or deleted by the detector itself.
    still_there = main.mongo.db.community_posts.find_one({
        '_id': main.safe_object_id(flags[0]['target_id'])
    })
    assert still_there


def test_a_regular_member_cannot_read_the_spam_queue(client):
    user = make_user('nour')

    assert client.get('/api/admin/safety/spam', headers=auth(user)).status_code == 403


def test_a_moderator_removes_flagged_content(client):
    writer = make_user('writer')
    moderator = make_user('mod', role='moderator')

    post(client, writer, SPAM_BODY)
    flag = client.get('/api/admin/safety/spam', headers=auth(moderator)).get_json()['flags'][0]

    response = client.post(
        '/api/admin/safety/spam/' + flag['flag_id'] + '/resolve',
        json={'action': 'remove'},
        headers=auth(moderator)
    )

    assert response.status_code == 200
    assert response.get_json()['removed'] is True
    assert main.mongo.db.community_posts.find_one({
        '_id': main.safe_object_id(flag['target_id'])
    }) is None

    audited = main.mongo.db[main.AUDIT_COLLECTION].find_one({'action': 'spam.remove'})
    assert audited

    again = client.post(
        '/api/admin/safety/spam/' + flag['flag_id'] + '/resolve',
        json={'action': 'remove'},
        headers=auth(moderator)
    )

    assert again.status_code == 409


def test_a_moderator_lets_flagged_content_stand(client):
    writer = make_user('writer')
    moderator = make_user('mod', role='moderator')

    post(client, writer, SPAM_BODY)
    flag = client.get('/api/admin/safety/spam', headers=auth(moderator)).get_json()['flags'][0]

    response = client.post(
        '/api/admin/safety/spam/' + flag['flag_id'] + '/resolve',
        json={'action': 'keep'},
        headers=auth(moderator)
    )

    assert response.status_code == 200
    assert main.mongo.db.community_posts.find_one({
        '_id': main.safe_object_id(flag['target_id'])
    })

    bad = client.post(
        '/api/admin/safety/spam/' + flag['flag_id'] + '/resolve',
        json={'action': 'maybe'},
        headers=auth(moderator)
    )

    assert bad.status_code == 409

    missing = client.post(
        '/api/admin/safety/spam/6b186a810ba7694a329190a7/resolve',
        json={'action': 'keep'},
        headers=auth(moderator)
    )

    assert missing.status_code == 404


def test_many_reports_on_one_post_are_noticed(client):
    admin = make_user('boss', role='admin')
    author = make_user('author')

    made = post(client, author).get_json()['data']

    for index in range(5):
        reporter = make_user('rep%d' % index)
        client.post(
            '/api/community/reports',
            json={
                'target_type': 'post',
                'target_id': made['post_id'],
                'reason': 'spam'
            },
            headers=auth(reporter)
        )

    events = client.get('/api/admin/safety/events', headers=auth(admin)).get_json()['events']

    assert events
    assert events[0]['kind'] == 'mass_reports'
    assert events[0]['subject'] == 'author'
    assert events[0]['detail']['reports'] >= 5

    moderator = make_user('mod', role='moderator')
    assert client.get('/api/admin/safety/events', headers=auth(moderator)).status_code == 403


def test_a_person_can_appeal_a_decision_about_their_own_post(client):
    writer = make_user('writer')
    moderator = make_user('mod', role='moderator')

    made = post(client, writer).get_json()['data']

    response = client.post(
        '/api/community/appeals',
        json={
            'kind': 'post',
            'target_id': made['post_id'],
            'reason': 'This was a photo of my own trip.'
        },
        headers=auth(writer)
    )

    assert response.status_code == 201

    mine = client.get('/api/community/appeals', headers=auth(writer)).get_json()

    assert mine['count'] == 1
    assert mine['appeals'][0]['status'] == 'open'

    again = client.post(
        '/api/community/appeals',
        json={'kind': 'post', 'target_id': made['post_id'], 'reason': 'again'},
        headers=auth(writer)
    )

    assert again.status_code == 200
    assert again.get_json()['already_open'] is True

    queue = client.get('/api/admin/appeals', headers=auth(moderator)).get_json()

    assert queue['count'] == 1
    assert queue['appeals'][0]['username'] == 'writer'
    assert queue['appeals'][0]['target_id'] == made['post_id']


def test_an_appeal_needs_a_kind_and_a_reason(client):
    writer = make_user('writer')

    bad_kind = client.post(
        '/api/community/appeals',
        json={'kind': 'everything', 'reason': 'please'},
        headers=auth(writer)
    )

    no_reason = client.post(
        '/api/community/appeals',
        json={'kind': 'post', 'target_id': '6b186a810ba7694a329190a7', 'reason': ''},
        headers=auth(writer)
    )

    assert bad_kind.status_code == 400
    assert no_reason.status_code == 400


def test_a_granted_ban_appeal_puts_the_account_back(client):
    admin = make_user('boss', role='admin')
    member = make_user('trouble')

    client.post(
        '/api/admin/users/trouble/ban',
        json={'reason': 'spam in the room'},
        headers=auth(admin)
    )

    filed = client.post(
        '/api/community/appeals/ban',
        json={'username': 'trouble', 'password': 'secret123', 'reason': 'It was a mistake.'}
    )

    assert filed.status_code == 201

    appeal_id = filed.get_json()['appeal_id']

    resolved = client.post(
        '/api/admin/appeals/' + appeal_id + '/resolve',
        json={'decision': 'granted', 'note': 'Looked again.'},
        headers=auth(admin)
    )

    assert resolved.status_code == 200
    assert resolved.get_json()['restored'] is True

    row = main.mongo.db.users.find_one({'username': 'trouble'})
    assert row.get('banned') is False

    # The ban moved the account's token version, so the old session is gone:
    # read the notification the appeal produced from the row itself.
    notice = main.mongo.db[main.NOTIFICATION_COLLECTION].find_one({
        'user': 'trouble',
        'kind': 'appeal_result'
    })

    assert notice

    again = client.post(
        '/api/admin/appeals/' + appeal_id + '/resolve',
        json={'decision': 'denied'},
        headers=auth(admin)
    )

    assert again.status_code == 409


def test_a_ban_appeal_without_a_session_checks_the_password(client):
    admin = make_user('boss', role='admin')
    make_user('trouble')

    client.post(
        '/api/admin/users/trouble/ban',
        json={'reason': 'spam'},
        headers=auth(admin)
    )

    wrong = client.post(
        '/api/community/appeals/ban',
        json={'username': 'trouble', 'password': 'not-it', 'reason': 'please'}
    )

    assert wrong.status_code == 401

    not_banned = client.post(
        '/api/community/appeals/ban',
        json={'username': 'boss', 'password': 'secret123', 'reason': 'please'}
    )

    assert not_banned.status_code == 400

    missing = client.post(
        '/api/community/appeals/ban',
        json={'username': 'nobody', 'password': 'secret123', 'reason': 'please'}
    )

    assert missing.status_code == 401
