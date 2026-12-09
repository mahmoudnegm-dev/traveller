"""Room ids, and the membership rule every room answers to.

A room id is not a password: a chat between two people is as private as a
private group. These tests pin the rule from both sides, and the codes the
page acts on.
"""

from conftest import auth, main, make_user


def make_room(client, user, name='Luxor tips'):
    response = client.post('/api/community/create-room',
                           json={'room_name': name},
                           headers=auth(user))

    assert response.status_code in (200, 201), response.get_json()

    return response.get_json()['room_id']


def test_a_new_room_id_is_not_a_clock(client):
    owner = make_user('roomowner')

    first = make_room(client, owner, 'one')
    second = make_room(client, owner, 'two')

    assert first.startswith('room_')
    assert first != second

    # The last part is a token, not the second it was made in.
    assert first.rsplit('_', 1)[-1] != str(int(main.utc_now().timestamp()))
    assert len(first.rsplit('_', 1)[-1]) >= 8


def test_a_stranger_cannot_read_a_room_by_naming_it(client):
    owner = make_user('roomowner')
    stranger = make_user('stranger')

    room_id = make_room(client, owner)

    client.post('/api/community/send',
                json={'room': room_id, 'message': 'hello'},
                headers=auth(owner))

    refused = client.get('/api/community/history?room=' + room_id,
                         headers=auth(stranger))

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_a_member'

    allowed = client.get('/api/community/history?room=' + room_id,
                         headers=auth(owner))

    assert allowed.status_code == 200
    assert len(allowed.get_json()) == 1


def test_the_rule_answers_not_a_member_with_a_stable_code(client, monkeypatch):
    owner = make_user('roomowner')
    stranger = make_user('stranger')

    room_id = make_room(client, owner)

    monkeypatch.setattr(main, 'ROOMS_REQUIRE_MEMBERSHIP', True)

    refused = client.get('/api/community/history?room=' + room_id,
                         headers=auth(stranger))

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_a_member'
    assert refused.get_json()['room'] == room_id

    said = client.post('/api/community/send',
                       json={'room': room_id, 'message': 'let me in'},
                       headers=auth(stranger))

    assert said.status_code == 403
    assert said.get_json()['code'] == 'not_a_member'
    assert main.mongo.db.community_messages.count_documents(
        {'room': room_id}) == 0


def test_the_rule_lets_the_creator_and_a_member_in(client, monkeypatch):
    owner = make_user('roomowner')
    member = make_user('member')

    room_id = make_room(client, owner)

    client.post('/api/community/join-room',
                json={'room_id': room_id},
                headers=auth(member))

    monkeypatch.setattr(main, 'ROOMS_REQUIRE_MEMBERSHIP', True)

    assert client.get('/api/community/history?room=' + room_id,
                      headers=auth(owner)).status_code == 200

    assert client.get('/api/community/history?room=' + room_id,
                      headers=auth(member)).status_code == 200


def test_the_rule_never_cuts_off_somebody_who_already_posted(client, monkeypatch):
    owner = make_user('roomowner')
    veteran = make_user('veteran')

    room_id = make_room(client, owner)

    # A row from before the rule: the name is in the room's history and not in
    # its member list.
    main.mongo.db.community_messages.insert_one({
        'room': room_id,
        'username': 'veteran',
        'message': 'said this last week',
        'created_at': main.utc_now()
    })

    monkeypatch.setattr(main, 'ROOMS_REQUIRE_MEMBERSHIP', True)

    history = client.get('/api/community/history?room=' + room_id,
                         headers=auth(veteran))

    assert history.status_code == 200
    assert len(history.get_json()) == 1

    said = client.post('/api/community/send',
                       json={'room': room_id, 'message': 'still here'},
                       headers=auth(veteran))

    assert said.status_code in (200, 201)


def test_the_rule_never_touches_the_global_room(client, monkeypatch):
    member = make_user('member')

    monkeypatch.setattr(main, 'ROOMS_REQUIRE_MEMBERSHIP', True)

    assert client.get('/api/community/history',
                      headers=auth(member)).status_code == 200

    assert client.post('/api/community/send',
                       json={'message': 'in the global room'},
                       headers=auth(member)).status_code in (200, 201)


def test_an_unknown_room_is_no_such_room(client, monkeypatch):
    member = make_user('member')

    monkeypatch.setattr(main, 'ROOMS_REQUIRE_MEMBERSHIP', True)

    response = client.get('/api/community/history?room=room_not_a_room',
                          headers=auth(member))

    assert response.status_code == 404
    assert response.get_json()['code'] == 'no_such_room'
