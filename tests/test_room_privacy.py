"""A room id is not a password.

A chat between two people is as private as a private group. Every route that
names a room, or acts on a message by its id, answers the same question: is
the caller in this room? These tests hold both sides of that answer on every
route, and the third case: a caller who is not signed in at all.
"""

from conftest import auth, main, make_user


def room_for(owner, members=()):
    room_id = 'room_' + owner['username']

    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': 'Luxor tips',
        'creator': owner['username'],
        'members': [owner['username']] + list(members),
        'created_at': main.utc_now(),
    })

    return room_id


def send(client, user, room_id, text='hello'):
    return client.post(
        '/api/community/send',
        json={'room': room_id, 'message': text},
        headers=auth(user),
    )


def message_id(client, user, room_id, text='hello'):
    response = send(client, user, room_id, text)
    assert response.status_code == 201, response.get_json()
    return response.get_json()['data']['msg_id']


def test_history_is_for_the_people_in_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    send(client, owner, room_id, 'the boat leaves at six')

    assert client.get('/api/community/history', query_string={'room': room_id},
                      headers=auth(owner)).status_code == 200

    refused = client.get('/api/community/history', query_string={'room': room_id},
                         headers=auth(stranger))

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_a_member'

    assert client.get('/api/community/history',
                      query_string={'room': room_id}).status_code == 401


def test_search_is_for_the_people_in_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    send(client, owner, room_id, 'the boat leaves at six')

    found = client.get('/api/community/search',
                       query_string={'room': room_id, 'q': 'boat'},
                       headers=auth(owner))

    assert found.status_code == 200
    assert len(found.get_json()) == 1

    refused = client.get('/api/community/search',
                         query_string={'room': room_id, 'q': 'boat'},
                         headers=auth(stranger))

    assert refused.status_code == 403


def test_new_messages_and_the_long_poll_are_for_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    send(client, owner, room_id, 'the boat leaves at six')

    after = '2000-01-01T00:00:00'

    assert client.get('/api/community/messages/new',
                      query_string={'room': room_id, 'after': after},
                      headers=auth(owner)).status_code == 200

    for path in ('/api/community/messages/new', '/api/community/messages/wait'):
        refused = client.get(path,
                             query_string={'room': room_id, 'after': after, 'hold': 0},
                             headers=auth(stranger))
        assert refused.status_code == 403, path


def test_a_stranger_cannot_say_anything_in_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    refused = send(client, stranger, room_id, 'let me in')

    assert refused.status_code == 403
    assert main.mongo.db.community_messages.count_documents(
        {'room': room_id}) == 0


def test_reacting_to_a_message_needs_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)
    msg_id = message_id(client, owner, room_id)

    refused = client.post('/api/community/react',
                          json={'msg_id': msg_id, 'emoji': 'love'},
                          headers=auth(stranger))

    assert refused.status_code == 403

    allowed = client.post('/api/community/react',
                          json={'msg_id': msg_id, 'emoji': 'love'},
                          headers=auth(owner))

    assert allowed.status_code == 200


def test_a_poll_is_opened_only_inside_your_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    refused = client.post('/api/community/poll/create',
                          json={'room': room_id, 'question': 'Nile or sea?',
                                'options': ['Nile', 'Sea']},
                          headers=auth(stranger))

    assert refused.status_code == 403
    assert main.mongo.db.community_messages.count_documents(
        {'room': room_id}) == 0

    allowed = client.post('/api/community/poll/create',
                          json={'room': room_id, 'question': 'Nile or sea?',
                                'options': ['Nile', 'Sea']},
                          headers=auth(owner))

    assert allowed.status_code == 201


def test_voting_in_a_poll_needs_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    poll = client.post('/api/community/poll/create',
                       json={'room': room_id, 'question': 'Nile or sea?',
                             'options': ['Nile', 'Sea']},
                       headers=auth(owner))

    msg_id = poll.get_json()['data']['msg_id']

    refused = client.post('/api/community/poll/vote',
                          json={'msg_id': msg_id, 'option_id': 'option_1'},
                          headers=auth(stranger))

    assert refused.status_code == 403


def test_a_read_receipt_cannot_be_written_into_a_room_you_are_not_in(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)
    msg_id = message_id(client, owner, room_id)

    refused = client.post('/api/community/read',
                          json={'room': room_id},
                          headers=auth(stranger))

    assert refused.status_code == 403

    refused_one = client.post('/api/community/read',
                              json={'msg_id': msg_id},
                              headers=auth(stranger))

    assert refused_one.status_code == 403
    assert main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(msg_id)})['read_by'] == ['rp_owner']


def test_typing_is_only_visible_inside_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    assert client.post('/api/community/typing',
                       json={'room': room_id, 'is_typing': True},
                       headers=auth(owner)).status_code == 200

    refused = client.post('/api/community/typing',
                          json={'room': room_id, 'is_typing': True},
                          headers=auth(stranger))

    assert refused.status_code == 403

    refused_read = client.get('/api/community/typing',
                              query_string={'room': room_id},
                              headers=auth(stranger))

    assert refused_read.status_code == 403

    allowed_read = client.get('/api/community/typing',
                              query_string={'room': room_id},
                              headers=auth(owner))

    assert allowed_read.status_code == 200


def test_the_sharing_routes_need_the_room(client):
    owner = make_user('rp_owner')
    stranger = make_user('rp_stranger')
    room_id = room_for(owner)

    shares = (
        ('/api/community/share-location', {'location': {'lat': 25.7, 'lng': 32.6}}),
        ('/api/community/share-destination', {'destination': 'Aswan'}),
        ('/api/community/share-trip-plan', {'trip_plan': {'days': 3}}),
    )

    for path, body in shares:
        payload = dict(body)
        payload['room'] = room_id

        refused = client.post(path, json=payload, headers=auth(stranger))
        assert refused.status_code == 403, path

        allowed = client.post(path, json=payload, headers=auth(owner))
        assert allowed.status_code == 201, path


def test_unread_counts_cover_only_my_own_rooms(client):
    owner = make_user('rp_owner')
    guest = make_user('rp_guest')
    stranger = make_user('rp_stranger')

    room_id = room_for(owner, members=[guest['username']])

    send(client, owner, room_id, 'one')
    send(client, owner, room_id, 'two')

    mine = client.get('/api/community/unread', headers=auth(guest))

    assert mine.status_code == 200
    assert mine.get_json()['counts'].get(room_id) == 2

    theirs = client.get('/api/community/unread', headers=auth(stranger))

    assert theirs.status_code == 200
    assert room_id not in theirs.get_json()['counts']
    assert theirs.get_json()['total'] == 0


def test_forwarding_into_a_room_you_are_not_in_is_refused(client):
    owner = make_user('rp_owner')
    other_owner = make_user('rp_other')
    outsider = make_user('rp_outsider')

    mine = room_for(owner)
    theirs = room_for(other_owner)

    msg_id = message_id(client, owner, mine, 'pass it on')

    response = client.post('/api/community/forward',
                           json={'msg_id': msg_id, 'rooms': [theirs]},
                           headers=auth(outsider))

    assert response.status_code in (403, 404)
    assert main.mongo.db.community_messages.count_documents(
        {'room': theirs}) == 0


def test_the_global_room_stays_open(client):
    member = make_user('rp_member')
    reader = make_user('rp_reader')

    assert client.post('/api/community/send',
                       json={'room': main.GLOBAL_ROOM, 'message': 'hello all'},
                       headers=auth(member)).status_code == 201

    history = client.get('/api/community/history',
                         query_string={'room': main.GLOBAL_ROOM},
                         headers=auth(reader))

    assert history.status_code == 200
