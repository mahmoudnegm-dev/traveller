"""The notification centre: what arrives, what a person can mute, and the one
thing nobody can mute - the platform speaking."""

import pytest

from conftest import auth, main, make_user


def prefs(client, user):
    return client.get('/api/community/notifications/prefs', headers=auth(user))


def set_prefs(client, user, prefs):
    return client.post(
        '/api/community/notifications/prefs',
        json={'prefs': prefs},
        headers=auth(user)
    )


def notices(client, user):
    body = client.get('/api/community/notifications', headers=auth(user)).get_json()

    return body['data'], body['unread']


def make_post(client, user, body='A post about Aswan'):
    return client.post(
        '/api/community/posts',
        json={'kind': 'post', 'body': body},
        headers=auth(user)
    ).get_json()['data']['post_id']


def test_every_kind_is_on_until_it_is_turned_off(client):
    user = make_user('nour')

    body = prefs(client, user).get_json()

    assert body['status'] == 'success'
    assert set(body['kinds']) == set(main.NOTIFICATION_KINDS)
    assert all(body['prefs'].values())
    assert body['always'] == ['announcement']


def test_a_muted_kind_stops_arriving(client):
    owner = make_user('nour')
    reader = make_user('hala')

    post_id = make_post(client, owner)

    assert set_prefs(client, owner, {'comment': False}).status_code == 200

    client.post(
        '/api/community/posts/' + post_id + '/comments',
        json={'body': 'Lovely place.'},
        headers=auth(reader)
    )

    rows, unread = notices(client, owner)

    assert [row for row in rows if row['kind'] in ('comment', 'reply')] == []
    assert unread == 0

    assert set_prefs(client, owner, {'comment': True}).status_code == 200

    client.post(
        '/api/community/posts/' + post_id + '/comments',
        json={'body': 'And the food is good.'},
        headers=auth(reader)
    )

    rows, unread = notices(client, owner)

    assert [row for row in rows if row['kind'] == 'comment']
    assert unread >= 1


def test_an_announcement_cannot_be_muted(client):
    user = make_user('nour')

    response = set_prefs(client, user, {'announcement': False})

    assert response.status_code == 400
    assert 'always' in response.get_json()['message']


def test_an_unknown_kind_is_refused(client):
    user = make_user('nour')

    response = set_prefs(client, user, {'everything_ever': False})

    assert response.status_code == 400


def test_an_announcement_reaches_everyone_but_its_sender(client):
    admin = make_user('boss', role='admin')
    one = make_user('nour')
    two = make_user('hala')

    response = client.post(
        '/api/admin/announcements',
        json={'text': 'The Nile cruise season opens on Sunday.'},
        headers=auth(admin)
    )

    assert response.status_code == 200
    assert response.get_json()['sent'] == 2

    for user in (one, two):

        rows, unread = notices(client, user)

        assert [row for row in rows if row['kind'] == 'announcement']
        assert unread >= 1

    rows, _ = notices(client, admin)

    assert [row for row in rows if row['kind'] == 'announcement'] == []


def test_only_staff_can_announce(client):
    user = make_user('nour')

    response = client.post(
        '/api/admin/announcements',
        json={'text': 'hello everyone'},
        headers=auth(user)
    )

    assert response.status_code in (401, 403)


def test_closing_a_contest_tells_the_people_who_entered(client):
    admin = make_user('boss', role='admin')
    winner = make_user('nour')
    other = make_user('hala')

    contest = main.mongo.db[main.CONTESTS_COLLECTION].insert_one({
        'title': 'Best Aswan Photo',
        'status': 'open',
        'created_at': main.utc_now()
    })

    contest_id = str(contest.inserted_id)

    for user in (winner, other):

        main.mongo.db[main.CONTEST_ENTRIES_COLLECTION].insert_one({
            'contest_id': contest_id,
            'username': user['username'],
            'created_at': main.utc_now()
        })

    response = client.post(
        '/api/admin/contests/' + contest_id + '/close',
        json={'winner': 'nour'},
        headers=auth(admin)
    )

    assert response.status_code == 200

    rows, _ = notices(client, winner)

    mine = [row for row in rows if row['kind'] == 'contest_result']

    assert mine and 'won' in mine[0]['text']

    rows, _ = notices(client, other)

    theirs = [row for row in rows if row['kind'] == 'contest_result']

    assert theirs and 'the winner is nour' in theirs[0]['text']


def test_a_comment_on_your_post_and_a_reply_to_your_comment_are_told_apart(client):
    owner = make_user('nour')
    reader = make_user('hala')

    post_id = make_post(client, owner)

    comment = client.post(
        '/api/community/posts/' + post_id + '/comments',
        json={'body': 'Which month is best?'},
        headers=auth(reader)
    ).get_json()['data']

    rows, _ = notices(client, owner)

    assert [row['kind'] for row in rows] == ['comment']

    client.post(
        '/api/community/posts/' + post_id + '/comments',
        json={'body': 'October, the heat is gone.', 'parent_id': comment['comment_id']},
        headers=auth(owner)
    )

    rows, _ = notices(client, reader)

    assert [row['kind'] for row in rows] == ['reply']


def test_a_direct_message_reaches_the_other_side(client):
    one = make_user('nour')
    two = make_user('hala')

    room = 'dm_nour_hala'

    main.mongo.db.custom_rooms.insert_one({
        'room_id': room,
        'room_name': 'nour and hala',
        'creator': 'nour',
        'members': ['nour', 'hala'],
        'is_group': False,
        'created_at': main.utc_now()
    })

    response = client.post(
        '/api/community/send',
        json={'room': room, 'message': 'Are you going to Luxor?'},
        headers=auth(one)
    )

    assert response.status_code == 201

    rows, unread = notices(client, two)

    mine = [row for row in rows if row['kind'] == 'message']

    assert mine and 'Luxor' in mine[0]['preview']
    assert unread >= 1

    rows, _ = notices(client, one)

    assert [row for row in rows if row['kind'] == 'message'] == []


def test_a_new_contest_is_announced_to_everyone(client):
    admin = make_user('boss', role='admin')
    one = make_user('nour')
    two = make_user('hala')

    response = client.post(
        '/api/admin/contests',
        json={'title': 'Best Nile Photo', 'prize': 'A week in Aswan'},
        headers=auth(admin)
    )

    assert response.status_code == 201

    for user in (one, two):

        rows, _ = notices(client, user)

        mine = [row for row in rows if row['kind'] == 'contest_announcement']

        assert mine and 'Best Nile Photo' in mine[0]['text']

    rows, _ = notices(client, admin)

    assert [row for row in rows if row['kind'] == 'contest_announcement'] == []
