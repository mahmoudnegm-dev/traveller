"""A busy group is one line in the bell, not one per message.

A group that talks all evening would otherwise fill the notifications with the
same room over and over. The bell holds one row per unread conversation, the
row carries the newest words and how many messages it stands for, and the
sender never hears from himself.
"""

from conftest import auth, main, make_user


def group(members, room_id='grp_chat'):
    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': 'Nile sailors',
        'creator': members[0],
        'members': list(members),
        'is_group': True,
        'privacy': 'private',
        'created_at': main.utc_now(),
    })

    return room_id


def say(client, user, room_id, text):
    response = client.post(
        '/api/community/send',
        json={'room': room_id, 'message': text},
        headers=auth(user),
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()['data']


def notices(client, user):
    response = client.get('/api/community/notifications', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def unread(client, user):
    response = client.get(
        '/api/community/notifications',
        query_string={'unread': 1},
        headers=auth(user),
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_three_messages_are_one_line(client):
    owner = make_user('chat_owner')
    one = make_user('chat_one')
    two = make_user('chat_two')
    room_id = group(['chat_owner', 'chat_one', 'chat_two'])

    say(client, owner, room_id, 'First')
    say(client, owner, room_id, 'Second')
    say(client, owner, room_id, 'Third')

    for name, user in (('chat_one', one), ('chat_two', two)):

        rows = [row for row in notices(client, user) if row['kind'] == 'message']

        assert len(rows) == 1, name
        assert rows[0]['count'] == 3
        assert rows[0]['preview'] == 'Third'


def test_the_sender_is_not_told(client):
    owner = make_user('chat_owner')
    make_user('chat_one')
    room_id = group(['chat_owner', 'chat_one'])

    say(client, owner, room_id, 'Anybody there?')

    assert [row for row in notices(client, owner) if row['kind'] == 'message'] == []


def test_a_new_message_after_reading_is_a_new_line(client):
    owner = make_user('chat_owner')
    reader = make_user('chat_one')
    room_id = group(['chat_owner', 'chat_one'])

    say(client, owner, room_id, 'One')
    say(client, owner, room_id, 'Two')

    assert len(unread(client, reader)) == 1

    marked = client.post(
        '/api/community/notifications/read',
        json={'all': True},
        headers=auth(reader),
    )
    assert marked.status_code == 200, marked.get_json()
    assert unread(client, reader) == []

    say(client, owner, room_id, 'Three')

    rows = unread(client, reader)

    assert len(rows) == 1
    assert rows[0]['count'] == 1
    assert rows[0]['preview'] == 'Three'


def test_a_muted_room_says_nothing(client):
    owner = make_user('chat_owner')
    reader = make_user('chat_one')
    room_id = group(['chat_owner', 'chat_one'])

    main.mongo.db.community_chat_flags.insert_one({
        'username': 'chat_one',
        'room': room_id,
        'muted': True,
    })

    say(client, owner, room_id, 'Quiet please')

    assert [row for row in notices(client, reader) if row['kind'] == 'message'] == []


def test_a_direct_message_is_still_one_per_message(client):
    one = make_user('dm_one')
    two = make_user('dm_two')

    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'dm_one_two',
        'room_name': 'one and two',
        'creator': 'dm_one',
        'members': ['dm_one', 'dm_two'],
        'is_group': False,
        'created_at': main.utc_now(),
    })

    say(client, one, 'dm_one_two', 'Are you coming?')
    say(client, one, 'dm_one_two', 'Tonight?')

    rows = [row for row in notices(client, two) if row['kind'] == 'message']

    assert len(rows) == 2
