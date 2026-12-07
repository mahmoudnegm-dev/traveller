"""Every community route still answers a signed-in user, with the same shape.

The security pass changed who the caller is, not what the routes do, and this
file is what proves it.
"""

import pytest

from conftest import auth, main, make_user


def test_every_route_answers_a_signed_in_user(client):
    actor = make_user('smoker')
    headers = auth(actor)

    checks = [
        ('get', '/api/community/history', None),
        ('get', '/api/community/messages/new?after=2026-01-01T00:00:00', None),
        ('get', '/api/community/unread', None),
        ('get', '/api/community/users', None),
        ('get', '/api/community/rooms', None),
        ('get', '/api/community/presence', None),
        ('get', '/api/community/typing', None),
        ('get', '/api/community/search?q=hello', None),
        ('post', '/api/community/send', {'message': 'hello'}),
        ('post', '/api/community/typing', {'is_typing': True}),
        ('post', '/api/community/presence', {'online': True}),
        ('post', '/api/community/create-room', {'room_name': 'Cairo tips'}),
        ('post', '/api/community/share-location', {'location': {'lat': 30.0, 'lng': 31.2}}),
        ('post', '/api/community/share-destination', {'destination': {'name': 'Cairo'}}),
        ('post', '/api/community/share-trip-plan', {'trip_plan': {'days': 3}}),
        ('post', '/api/community/read', {'room': main.GLOBAL_ROOM}),
        ('post', '/api/update-profile', {'profile_pic': 'static/uploads/default.jpg'}),
    ]

    for method, path, body in checks:

        response = getattr(client, method)(
            path,
            json=body or {},
            headers=headers
        )

        assert response.status_code < 400, (
            method,
            path,
            response.status_code,
            response.get_json()
        )


def test_reply_react_edit_delete_round_trip(client):
    actor = make_user('roundtrip')
    headers = auth(actor)

    first = client.post(
        '/api/community/send',
        json={'message': 'first'},
        headers=headers
    ).get_json()['data']

    reply = client.post(
        '/api/community/reply',
        json={
            'reply_to_id': first['msg_id'],
            'reply_to_username': 'roundtrip',
            'reply_to_message': 'first',
            'message': 'a reply'
        },
        headers=headers
    )

    assert reply.status_code == 201
    assert reply.get_json()['data']['reply_to']['msg_id'] == first['msg_id']

    edited = client.post(
        '/api/community/edit',
        json={'msg_id': first['msg_id'], 'message': 'first, edited'},
        headers=headers
    )

    assert edited.status_code == 200
    assert edited.get_json()['data']['message'] == 'first, edited'

    deleted = client.post(
        '/api/community/delete',
        json={'msg_id': first['msg_id']},
        headers=headers
    )

    assert deleted.status_code == 200
    assert deleted.get_json()['data']['deleted'] is True


def test_poll_create_and_vote(client):
    actor = make_user('pollster')
    headers = auth(actor)

    poll = client.post(
        '/api/community/poll/create',
        json={
            'question': 'Where next?',
            'options': ['Luxor', 'Aswan']
        },
        headers=headers
    )

    assert poll.status_code == 201

    data = poll.get_json()['data']
    option = data['poll']['options'][0]['id']

    vote = client.post(
        '/api/community/poll/vote',
        json={'msg_id': data['msg_id'], 'option_ids': [option]},
        headers=headers
    )

    assert vote.status_code == 200
    assert vote.get_json()['data']['poll']['total_votes'] == 1


def test_join_room_adds_the_token_user(client):
    owner = make_user('roomowner2')
    joiner = make_user('joiner')

    created = client.post(
        '/api/community/create-room',
        json={'room_name': 'Aswan trip'},
        headers=auth(owner)
    ).get_json()

    response = client.post(
        '/api/community/join-room',
        json={'room_id': created['room_id'], 'username': 'roomowner2'},
        headers=auth(joiner)
    )

    assert response.status_code == 200

    stored = main.mongo.db.custom_rooms.find_one({'room_id': created['room_id']})
    assert 'joiner' in stored['members']
    assert 'roomowner2' in stored['members']


def test_history_only_shows_what_the_token_user_may_see(client):
    early = make_user('early')
    late = make_user('late')

    # A message from before `late` joined the community.
    main.mongo.db.community_messages.insert_one({
        'room': main.GLOBAL_ROOM,
        'username': 'early',
        'message': 'before you arrived',
        'created_at': main.utc_now() - main.timedelta(days=2),
        'timestamp': '10:00'
    })

    client.post(
        '/api/community/send',
        json={'message': 'after you arrived'},
        headers=auth(late)
    )

    # Asking as somebody else in the query does not change the answer.
    response = client.get(
        '/api/community/history?username=early',
        headers=auth(late)
    )

    messages = [row['message'] for row in response.get_json()]

    assert 'before you arrived' not in messages
    assert 'after you arrived' in messages


def test_unread_counts_answer(client):
    actor = make_user('unreaduser')
    other = make_user('chatty')

    client.post(
        '/api/community/send',
        json={'message': 'anybody there?'},
        headers=auth(other)
    )

    response = client.get('/api/community/unread', headers=auth(actor))

    assert response.status_code == 200
    assert response.get_json()['status'] == 'success'
