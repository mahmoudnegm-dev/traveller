"""The banner above a group.

A pinned message is one message kept in place. An announcement is one line
that sits above the conversation: it is not a message, so it can be changed or
taken down without touching the history, and every reader sees it without
scrolling to find it.
"""

from conftest import auth, main, make_user


def make_group(client, owner, members=('friend', 'other')):
    for name in members:

        if main.mongo.db.users.find_one({'username': name}) is None:
            make_user(name)

    created = client.post(
        '/api/community/create-room',
        json={'room_name': 'nile explorers', 'members': list(members)},
        headers=auth(owner)
    )

    assert created.status_code == 201, created.get_json()

    return created.get_json()['room_id']


def announce(client, user, room_id, text=None):
    body = {}

    if text is not None:
        body['text'] = text

    return client.post(
        '/api/community/room/%s/announcement' % room_id,
        json=body,
        headers=auth(user)
    )


def read(client, user, room_id):
    return client.get(
        '/api/community/room/%s/announcement' % room_id,
        headers=auth(user)
    )


def test_the_owner_puts_up_a_banner_and_every_member_reads_it(client):
    owner = make_user('owner')
    friend = make_user('friend')

    room_id = make_group(client, owner)

    put = announce(client, owner, room_id, 'Trip moved to Friday, 7pm.')

    assert put.status_code == 200, put.get_json()

    body = read(client, friend, room_id).get_json()

    assert body['announcement']['text'] == 'Trip moved to Friday, 7pm.'
    assert body['announcement']['by'] == 'owner'
    assert body['announcement']['at']
    assert body['can_announce'] is False


def test_a_member_may_not_speak_for_the_group(client):
    owner = make_user('owner')
    friend = make_user('friend')

    room_id = make_group(client, owner)

    refused = announce(client, friend, room_id, 'I run this now.')

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'


def test_a_group_that_lets_everybody_pin_lets_everybody_announce(client):
    owner = make_user('owner')
    friend = make_user('friend')

    room_id = make_group(client, owner)

    main.mongo.db.custom_rooms.update_one(
        {'room_id': room_id},
        {'$set': {'permissions': {'pin_messages': 'all'}}}
    )

    put = announce(client, friend, room_id, 'Bus leaves at six.')

    assert put.status_code == 200, put.get_json()
    assert read(client, owner, room_id).get_json()['announcement']['by'] == 'friend'


def test_the_banner_comes_down(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    announce(client, owner, room_id, 'Old news.')

    taken = client.delete(
        '/api/community/room/%s/announcement' % room_id,
        headers=auth(owner)
    )

    assert taken.status_code == 200
    assert taken.get_json()['announcement'] is None
    assert read(client, owner, room_id).get_json()['announcement'] is None


def test_an_empty_banner_is_the_same_as_none(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    announce(client, owner, room_id, 'Old news.')

    cleared = announce(client, owner, room_id, '   ')

    assert cleared.status_code == 200
    assert cleared.get_json()['announcement'] is None


def test_a_banner_that_never_ends_is_refused(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    refused = announce(client, owner, room_id, 'x' * 501)

    assert refused.status_code == 400
    assert refused.get_json()['code'] == 'too_long'


def test_the_banner_is_in_the_room_page_and_the_chat_list(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    announce(client, owner, room_id, 'Meet at the station.')

    page = client.get('/api/community/room/%s' % room_id, headers=auth(owner))

    assert page.get_json()['announcement']['text'] == 'Meet at the station.'

    listed = client.get('/api/community/rooms', headers=auth(owner)).get_json()

    mine = [row for row in listed if row['room_id'] == room_id][0]

    assert mine['announcement']['text'] == 'Meet at the station.'


def test_the_banner_is_in_the_group_response(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    announce(client, owner, room_id, 'Bring water.')

    body = client.get(
        '/api/community/groups/%s' % room_id, headers=auth(owner)
    ).get_json()

    assert body['data']['announcement']['text'] == 'Bring water.'


def test_a_stranger_cannot_read_the_banner(client):
    owner = make_user('owner')
    stranger = make_user('stranger')

    room_id = make_group(client, owner)

    announce(client, owner, room_id, 'Members only.')

    refused = read(client, stranger, room_id)

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_a_member'


def test_a_banner_is_not_a_pinned_message(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    announce(client, owner, room_id, 'One line above the chat.')

    pinned = client.get(
        '/api/community/pinned',
        query_string={'room': room_id},
        headers=auth(owner)
    )

    assert pinned.status_code == 200
    assert pinned.get_json() == []
