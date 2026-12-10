"""Delete-for-me: a chat leaves this account's list, and nobody else's."""

from datetime import timedelta

from conftest import auth, main, make_user


def make_chat(client, owner, other):
    response = client.post(
        '/api/community/create-room',
        json={'room_name': 'nile talk', 'members': [other]},
        headers=auth(owner)
    )

    assert response.status_code == 201, response.get_json()

    return response.get_json()['room_id']


def send(client, user, room, text):
    response = client.post(
        '/api/community/send',
        json={'room': room, 'message': text},
        headers=auth(user)
    )

    assert response.status_code == 201, response.get_json()

    return response.get_json()['data']['msg_id']


def room_ids(client, user, query=''):
    response = client.get(
        '/api/community/rooms' + query,
        headers=auth(user)
    )

    assert response.status_code == 200

    return [row['room_id'] for row in response.get_json()]


def test_a_cleared_chat_leaves_this_accounts_list_and_history(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, 'reader')

    send(client, owner, room, 'the first thing')
    send(client, owner, room, 'the second thing')

    before = client.get(
        '/api/community/history?room=' + room,
        headers=auth(reader)
    ).get_json()

    assert len(before) == 2

    cleared = client.post(
        '/api/community/room/%s/hide' % room,
        headers=auth(reader)
    )

    assert cleared.status_code == 200, cleared.get_json()
    assert cleared.get_json()['hidden'] is True

    assert room not in room_ids(client, reader)

    after = client.get(
        '/api/community/history?room=' + room,
        headers=auth(reader)
    ).get_json()

    assert after == []

    # Nobody else's copy moved: the owner still has both messages and the
    # chat is still in the owner's list.
    still = client.get(
        '/api/community/history?room=' + room,
        headers=auth(owner)
    ).get_json()

    assert len(still) == 2
    assert room in room_ids(client, owner)
    assert main.mongo.db.community_messages.count_documents(
        {'room': room}
    ) == 2


def test_a_new_message_brings_a_cleared_chat_back(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, 'reader')

    send(client, owner, room, 'before the clear')

    client.post(
        '/api/community/room/%s/hide' % room,
        headers=auth(reader)
    )

    after = main.iso_utc(main.utc_now() - timedelta(minutes=5))

    # Nothing new yet: the poll answers with nothing.
    quiet = client.get(
        '/api/community/messages/new?room=%s&after=%s' % (room, after),
        headers=auth(reader)
    ).get_json()

    assert quiet == []

    send(client, owner, room, 'after the clear')

    fresh = client.get(
        '/api/community/messages/new?room=%s&after=%s' % (room, after),
        headers=auth(reader)
    ).get_json()

    assert [row['message'] for row in fresh] == ['after the clear']

    # And the chat is back in the list, without the words from before.
    assert room in room_ids(client, reader)

    history = client.get(
        '/api/community/history?room=' + room,
        headers=auth(reader)
    ).get_json()

    assert [row['message'] for row in history] == ['after the clear']


def test_a_cleared_chat_does_not_count_towards_the_badge(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, 'reader')

    send(client, owner, room, 'unread thing')

    counted = client.get(
        '/api/community/unread',
        headers=auth(reader)
    ).get_json()

    assert counted['counts'].get(room) == 1

    client.post(
        '/api/community/room/%s/hide' % room,
        headers=auth(reader)
    )

    quiet = client.get(
        '/api/community/unread',
        headers=auth(reader)
    ).get_json()

    assert room not in quiet['counts']


def test_a_cleared_chat_can_be_brought_back(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, 'reader')

    send(client, owner, room, 'still here')

    client.post(
        '/api/community/room/%s/hide' % room,
        headers=auth(reader)
    )

    back = client.delete(
        '/api/community/room/%s/hide' % room,
        headers=auth(reader)
    )

    assert back.status_code == 200
    assert back.get_json()['hidden'] is False

    assert room in room_ids(client, reader)

    history = client.get(
        '/api/community/history?room=' + room,
        headers=auth(reader)
    ).get_json()

    assert [row['message'] for row in history] == ['still here']


def test_the_cleared_list_names_the_chats(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, 'reader')

    client.post(
        '/api/community/room/%s/hide' % room,
        headers=auth(reader)
    )

    listed = client.get(
        '/api/community/hidden-chats',
        headers=auth(reader)
    ).get_json()

    assert listed['count'] == 1
    assert listed['chats'][0]['room'] == room
    assert listed['chats'][0]['room_name'] == 'nile talk'

    # Only the account that cleared it sees it in its own list.
    assert client.get(
        '/api/community/hidden-chats',
        headers=auth(owner)
    ).get_json()['count'] == 0


def test_a_stranger_cannot_clear_a_chat_he_is_not_in(client):
    owner = make_user('owner')
    outsider = make_user('outsider')

    room = make_chat(client, owner, 'owner')

    response = client.post(
        '/api/community/room/%s/hide' % room,
        headers=auth(outsider)
    )

    assert response.status_code == 403
    assert response.get_json()['code'] == 'not_a_member'
