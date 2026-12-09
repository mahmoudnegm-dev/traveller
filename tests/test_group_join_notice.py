"""A join request answered: the person who asked is told.

Approving a request puts somebody in a room they are not standing in, so the
bell is the only place they find out. Refusing says nothing: a refusal is not
news, and a notice about it would only be a nudge to ask again.
"""

from conftest import auth, main, make_user


def group(owner, privacy='private'):
    room_id = 'grp_' + owner['username']

    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': 'Nile sailors',
        'description': 'People with a boat',
        'creator': owner['username'],
        'members': [owner['username']],
        'is_group': True,
        'privacy': privacy,
        'created_at': main.utc_now(),
    })

    return room_id


def ask(client, user, room_id):
    return client.post(
        '/api/community/groups/%s/join' % room_id,
        headers=auth(user),
    )


def decide(client, user, room_id, username, action):
    return client.post(
        '/api/community/groups/%s/requests/%s' % (room_id, username),
        json={'action': action},
        headers=auth(user),
    )


def notices(client, user):
    response = client.get('/api/community/notifications', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_an_approved_request_tells_the_person(client):
    owner = make_user('join_owner')
    guest = make_user('join_guest')
    room_id = group(owner)

    assert ask(client, guest, room_id).status_code == 202

    response = decide(client, owner, room_id, 'join_guest', 'approve')

    assert response.status_code == 200, response.get_json()

    room = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert 'join_guest' in room['members']

    told = [row for row in notices(client, guest) if row['kind'] == 'group_join_approved']

    assert len(told) == 1
    assert told[0]['actor']['username'] == 'join_owner'


def test_a_refused_request_says_nothing(client):
    owner = make_user('join_owner')
    guest = make_user('join_guest')
    room_id = group(owner)

    ask(client, guest, room_id)
    response = decide(client, owner, room_id, 'join_guest', 'refuse')

    assert response.status_code == 200, response.get_json()

    assert [row for row in notices(client, guest)
            if row['kind'] == 'group_join_approved'] == []


def test_a_plain_member_still_cannot_answer_a_request(client):
    owner = make_user('join_owner')
    member = make_user('join_member')
    guest = make_user('join_guest')
    room_id = group(owner)

    main.mongo.db.custom_rooms.update_one(
        {'room_id': room_id},
        {'$addToSet': {'members': 'join_member'}},
    )

    ask(client, guest, room_id)

    response = decide(client, member, room_id, 'join_guest', 'approve')

    assert response.status_code == 403, response.get_json()
    assert [row for row in notices(client, guest)
            if row['kind'] == 'group_join_approved'] == []
