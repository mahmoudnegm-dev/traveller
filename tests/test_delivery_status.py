"""The ticks: sent, delivered, and read, worked out from one row per account."""

from datetime import timedelta

from conftest import auth, main, make_user


def make_chat(client, owner, others):
    response = client.post(
        '/api/community/create-room',
        json={'room_name': 'ticks', 'members': list(others)},
        headers=auth(owner)
    )

    assert response.status_code == 201, response.get_json()

    return response.get_json()['room_id']


def send(client, user, room, text='hello'):
    response = client.post(
        '/api/community/send',
        json={'room': room, 'message': text},
        headers=auth(user)
    )

    assert response.status_code == 201, response.get_json()

    return response.get_json()['data']


def poll(client, user, room, minutes_ago=5):
    after = main.iso_utc(main.utc_now() - timedelta(minutes=minutes_ago))

    return client.get(
        '/api/community/messages/new?room=%s&after=%s' % (room, after),
        headers=auth(user)
    ).get_json()


def history(client, user, room):
    return client.get(
        '/api/community/history?room=' + room,
        headers=auth(user)
    ).get_json()


def test_a_message_starts_as_sent(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, ['reader'])

    data = send(client, owner, room)

    assert data['status'] == 'sent'
    assert data['delivered_count'] == 0
    assert data['read_count'] == 0
    assert data['member_count'] == 2


def test_the_other_side_polling_makes_it_delivered(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, ['reader'])

    send(client, owner, room, 'the nile at sunset')

    poll(client, reader, room)

    mine = history(client, owner, room)

    assert mine[0]['status'] == 'delivered'
    assert mine[0]['delivered_count'] == 1
    assert mine[0]['read_count'] == 0


def test_reading_it_turns_the_ticks_blue(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, ['reader'])

    sent = send(client, owner, room)

    poll(client, reader, room)

    read = client.post(
        '/api/community/read',
        json={'msg_id': sent['msg_id'], 'room': room},
        headers=auth(reader)
    )

    assert read.status_code == 200

    mine = history(client, owner, room)

    assert mine[0]['status'] == 'read'
    assert mine[0]['read_count'] == 1


def test_a_group_counts_every_member(client):
    owner = make_user('owner')

    for name in ('one', 'two'):
        make_user(name)

    room = make_chat(client, owner, ['one', 'two'])

    send(client, owner, room, 'we leave at six')

    poll(client, _user('one'), room)

    partly = history(client, owner, room)

    assert partly[0]['member_count'] == 3
    assert partly[0]['delivered_count'] == 1
    assert partly[0]['status'] == 'sent'

    poll(client, _user('two'), room)

    whole = history(client, owner, room)

    assert whole[0]['delivered_count'] == 2
    assert whole[0]['status'] == 'delivered'


def _user(name):
    """The account row a helper needs, with its id, for a token."""
    return main.mongo.db.users.find_one({'username': name})


def test_the_open_room_has_no_ticks(client):
    author = make_user('author')

    data = send(client, author, 'global_group', 'hello everyone')

    assert data['status'] == 'sent'
    assert data['member_count'] == 0
    assert data['delivered_count'] == 0


def test_the_sender_can_see_who_has_it_and_who_read_it(client):
    owner = make_user('owner')
    reader = make_user('reader')

    room = make_chat(client, owner, ['reader'])

    sent = send(client, owner, room)

    poll(client, reader, room)

    detail = client.get(
        '/api/community/message/%s/reads' % sent['msg_id'],
        headers=auth(owner)
    ).get_json()

    assert detail['delivered_by'] == ['reader']
    assert detail['state'] == 'delivered'
    assert detail['pending'] == ['reader']
    assert detail['pending_delivery'] == []


def test_a_stranger_cannot_read_the_ticks(client):
    owner = make_user('owner')
    reader = make_user('reader')
    outsider = make_user('outsider')

    room = make_chat(client, owner, ['reader'])

    sent = send(client, owner, room)

    response = client.get(
        '/api/community/message/%s/reads' % sent['msg_id'],
        headers=auth(outsider)
    )

    assert response.status_code == 403
