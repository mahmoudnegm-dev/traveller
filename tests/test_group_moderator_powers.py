"""A group moderator runs one group, and no other.

The moderator label used to be a badge with nothing behind it. These tests
hold the three powers it now carries - taking a message down, pinning one,
and answering the door of a private group - and the walls around them: the
moderator of one group is nobody in the next, a plain member can do none of
it, and the group's owner and a site admin can do all of it.
"""

from conftest import auth, main, make_user


def staff_admin():
    staff = main.mongo.db.users.find_one({"username": 'staffer'})
    if not staff:
        staff = make_user('staffer', role='admin')
    return staff


def make_group(client, owner, privacy='open', name='Nile sailors'):
    body = {"room_name": name, "privacy": privacy}
    if privacy == 'open':
        body["description"] = "Anyone sailing the Nile this month"
    response = client.post('/api/community/groups', json=body,
                           headers=auth(owner))
    assert response.status_code == 201, response.get_json()
    room_id = response.get_json()['data']['room_id']
    if not owner.get('role'):
        client.post('/api/admin/groups/' + room_id + '/review',
                    json={"decision": "approve"}, headers=auth(staff_admin()))
    return room_id


def join_room(room_id, *names):
    for name in names:
        main.mongo.db.custom_rooms.update_one(
            {"room_id": room_id}, {"$addToSet": {"members": name}}
        )


def moderate(room_id, *names):
    join_room(room_id, *names)
    for name in names:
        main.mongo.db.custom_rooms.update_one(
            {"room_id": room_id}, {"$addToSet": {"moderators": name}}
        )


def say(client, user, room_id, text='hello'):
    response = client.post('/api/community/send',
                           json={'room': room_id, 'message': text},
                           headers=auth(user))
    assert response.status_code == 201, response.get_json()
    return response.get_json()['data']['msg_id']


def remove(client, user, msg_id):
    return client.post('/api/community/delete', json={'msg_id': msg_id},
                       headers=auth(user))


def stored(msg_id):
    return main.mongo.db.community_messages.find_one(
        {"_id": main.safe_object_id(msg_id)}
    )


# --------------------------------------------------------------- removing


def test_a_moderator_removes_a_message_in_their_own_group(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    writer = make_user('writer')

    room = make_group(client, owner)
    moderate(room, 'mod')
    join_room(room, 'writer')

    msg_id = say(client, writer, room, 'meet at the docks')

    answer = remove(client, moderator, msg_id)

    assert answer.status_code == 200, answer.get_json()

    data = answer.get_json()['data']

    assert data['deleted'] is True
    assert data['removed_by'] == 'mod'
    assert data['removed_by_role'] == 'moderator'
    assert data['message'] == 'This message was removed by a group moderator.'

    # The room keeps the gap, and it reads as a removal rather than a vanish.
    history = client.get('/api/community/history?room=' + room,
                         headers=auth(writer))
    assert history.status_code == 200
    rows = [row for row in history.get_json()
            if row.get('msg_id') == msg_id]
    assert len(rows) == 1
    assert rows[0]['deleted'] is True
    assert rows[0]['message'] == 'This message was removed by a group moderator.'


def test_a_moderator_cannot_remove_a_message_in_another_group(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    writer = make_user('writer')

    mine = make_group(client, owner, name='Mine')
    other = make_group(client, owner, name='Other')
    moderate(mine, 'mod')
    join_room(other, 'writer')

    msg_id = say(client, writer, other, 'this is not mod business')

    refused = remove(client, moderator, msg_id)

    assert refused.status_code == 403
    assert refused.get_json()['message'] == 'You can only delete your own messages'
    assert stored(msg_id)['deleted'] is not True


def test_a_plain_member_cannot_remove_someone_elses_message(client):
    owner = make_user('owner')
    member = make_user('member')
    writer = make_user('writer')

    room = make_group(client, owner)
    join_room(room, 'member', 'writer')

    msg_id = say(client, writer, room, 'not yours')

    refused = remove(client, member, msg_id)

    assert refused.status_code == 403
    assert stored(msg_id)['deleted'] is not True


def test_a_stranger_cannot_remove_a_message_at_all(client):
    owner = make_user('owner')
    writer = make_user('writer')
    stranger = make_user('stranger')

    room = make_group(client, owner)
    join_room(room, 'writer')

    msg_id = say(client, writer, room, 'keep out')

    refused = remove(client, stranger, msg_id)

    assert refused.status_code == 403
    assert stored(msg_id)['deleted'] is not True


def test_the_owner_and_an_admin_can_remove_a_message(client):
    owner = make_user('owner')
    writer = make_user('writer')
    admin = make_user('site_admin', role='admin')

    room = make_group(client, owner)
    join_room(room, 'writer')

    by_owner = say(client, writer, room, 'first')
    assert remove(client, owner, by_owner).status_code == 200
    assert stored(by_owner)['removed_by_role'] == 'moderator'

    by_admin = say(client, writer, room, 'second')
    assert remove(client, admin, by_admin).status_code == 200
    assert stored(by_admin)['deleted'] is True


# ----------------------------------------------------------------- pinning


def test_a_moderator_pins_and_unpins_in_their_own_group(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    member = make_user('member')

    room = make_group(client, owner)
    moderate(room, 'mod')
    join_room(room, 'member')

    msg_id = say(client, member, room, 'meet at 7')

    pinned = client.post('/api/community/pin', json={'msg_id': msg_id},
                         headers=auth(moderator))
    assert pinned.status_code == 200, pinned.get_json()
    assert pinned.get_json()['pinned'] is True

    listed = client.get('/api/community/pinned?room=' + room,
                        headers=auth(member))
    assert [row['msg_id'] for row in listed.get_json()] == [msg_id]

    unpinned = client.post('/api/community/pin',
                           json={'msg_id': msg_id, 'pinned': False},
                           headers=auth(moderator))
    assert unpinned.status_code == 200
    assert unpinned.get_json()['pinned'] is False
    assert client.get('/api/community/pinned?room=' + room,
                      headers=auth(member)).get_json() == []


def test_a_moderator_cannot_pin_in_another_group(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    member = make_user('member')

    mine = make_group(client, owner, name='Mine')
    other = make_group(client, owner, name='Other')
    moderate(mine, 'mod')
    join_room(other, 'member')

    msg_id = say(client, member, other, 'not yours to pin')

    refused = client.post('/api/community/pin', json={'msg_id': msg_id},
                          headers=auth(moderator))

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'
    assert stored(msg_id).get('pinned') is not True


def test_a_member_cannot_pin(client):
    owner = make_user('owner')
    member = make_user('member')

    room = make_group(client, owner)
    join_room(room, 'member')

    msg_id = say(client, member, room, 'pin me')

    refused = client.post('/api/community/pin', json={'msg_id': msg_id},
                          headers=auth(member))

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'


def test_the_owner_and_an_admin_can_pin(client):
    owner = make_user('owner')
    member = make_user('member')
    admin = make_user('site_admin', role='admin')

    room = make_group(client, owner)
    join_room(room, 'member')

    first = say(client, member, room, 'one')
    assert client.post('/api/community/pin', json={'msg_id': first},
                       headers=auth(owner)).status_code == 200

    second = say(client, member, room, 'two')
    assert client.post('/api/community/pin', json={'msg_id': second},
                       headers=auth(admin)).status_code == 200


# ------------------------------------------------------- the private door


def test_joining_a_private_group_asks_instead_of_refusing(client):
    owner = make_user('owner')
    stranger = make_user('stranger')

    room = make_group(client, owner, privacy='private', name='Closed circle')

    asked = client.post('/api/community/groups/' + room + '/join',
                        headers=auth(stranger))

    assert asked.status_code == 202, asked.get_json()
    assert asked.get_json()['requested'] is True

    # Asking twice is one request, and the door stays shut until it is answered.
    again = client.post('/api/community/groups/' + room + '/join',
                        headers=auth(stranger))
    assert again.status_code == 202

    waiting = list(main.mongo.db[main.GROUP_REQUESTS_COLLECTION].find(
        {"room_id": room, "username": 'stranger'}
    ))
    assert len(waiting) == 1
    assert waiting[0]['status'] == main.GROUP_REQUEST_PENDING

    members = main.mongo.db.custom_rooms.find_one({"room_id": room})['members']
    assert 'stranger' not in members
    assert client.get('/api/community/groups/' + room,
                      headers=auth(stranger)).status_code == 404


def test_a_moderator_sees_and_approves_a_request(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    stranger = make_user('stranger')

    room = make_group(client, owner, privacy='private')
    moderate(room, 'mod')

    client.post('/api/community/groups/' + room + '/join', headers=auth(stranger))

    queue = client.get('/api/community/groups/' + room + '/requests',
                       headers=auth(moderator))
    assert queue.status_code == 200, queue.get_json()
    assert queue.get_json()['count'] == 1
    assert queue.get_json()['data'][0]['username'] == 'stranger'

    approved = client.post(
        '/api/community/groups/' + room + '/requests/stranger',
        json={"action": "approve"}, headers=auth(moderator)
    )
    assert approved.status_code == 200, approved.get_json()

    members = main.mongo.db.custom_rooms.find_one({"room_id": room})['members']
    assert 'stranger' in members
    assert client.get('/api/community/groups/' + room,
                      headers=auth(stranger)).status_code == 200
    assert client.get('/api/community/groups/' + room + '/requests',
                      headers=auth(moderator)).get_json()['count'] == 0


def test_a_refusal_keeps_them_out(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    stranger = make_user('stranger')

    room = make_group(client, owner, privacy='private')
    moderate(room, 'mod')

    client.post('/api/community/groups/' + room + '/join', headers=auth(stranger))

    refused = client.post(
        '/api/community/groups/' + room + '/requests/stranger',
        json={"action": "refuse"}, headers=auth(moderator)
    )
    assert refused.status_code == 200, refused.get_json()

    members = main.mongo.db.custom_rooms.find_one({"room_id": room})['members']
    assert 'stranger' not in members
    assert client.get('/api/community/groups/' + room,
                      headers=auth(stranger)).status_code == 404

    # A request that was already answered is not answered twice.
    again = client.post(
        '/api/community/groups/' + room + '/requests/stranger',
        json={"action": "approve"}, headers=auth(moderator)
    )
    assert again.status_code == 404


def test_a_moderator_cannot_answer_another_groups_requests(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    stranger = make_user('stranger')

    mine = make_group(client, owner, name='Mine')
    other = make_group(client, owner, privacy='private', name='Other')
    moderate(mine, 'mod')

    client.post('/api/community/groups/' + other + '/join', headers=auth(stranger))

    assert client.get('/api/community/groups/' + other + '/requests',
                      headers=auth(moderator)).status_code == 403
    assert client.post(
        '/api/community/groups/' + other + '/requests/stranger',
        json={"action": "approve"}, headers=auth(moderator)
    ).status_code == 403
    assert 'stranger' not in main.mongo.db.custom_rooms.find_one(
        {"room_id": other})['members']


def test_a_plain_member_cannot_see_or_answer_requests(client):
    owner = make_user('owner')
    member = make_user('member')
    stranger = make_user('stranger')

    room = make_group(client, owner, privacy='private')
    join_room(room, 'member')

    client.post('/api/community/groups/' + room + '/join', headers=auth(stranger))

    assert client.get('/api/community/groups/' + room + '/requests',
                      headers=auth(member)).status_code == 403
    assert client.post(
        '/api/community/groups/' + room + '/requests/stranger',
        json={"action": "approve"}, headers=auth(member)
    ).status_code == 403
    assert 'stranger' not in main.mongo.db.custom_rooms.find_one(
        {"room_id": room})['members']


def test_the_owner_and_an_admin_answer_requests(client):
    owner = make_user('owner')
    admin = make_user('site_admin', role='admin')
    first = make_user('first')
    second = make_user('second')

    room = make_group(client, owner, privacy='private')

    client.post('/api/community/groups/' + room + '/join', headers=auth(first))
    client.post('/api/community/groups/' + room + '/join', headers=auth(second))

    assert client.post(
        '/api/community/groups/' + room + '/requests/first',
        json={"action": "approve"}, headers=auth(owner)
    ).status_code == 200
    assert client.post(
        '/api/community/groups/' + room + '/requests/second',
        json={"action": "refuse"}, headers=auth(admin)
    ).status_code == 200

    members = main.mongo.db.custom_rooms.find_one({"room_id": room})['members']
    assert 'first' in members
    assert 'second' not in members


def test_a_stranger_can_take_their_request_back(client):
    owner = make_user('owner')
    stranger = make_user('stranger')

    room = make_group(client, owner, privacy='private')

    client.post('/api/community/groups/' + room + '/join', headers=auth(stranger))

    withdrawn = client.delete('/api/community/groups/' + room + '/join',
                              headers=auth(stranger))

    assert withdrawn.status_code == 200, withdrawn.get_json()
    assert withdrawn.get_json()['withdrawn'] == 1
    assert main.mongo.db[main.GROUP_REQUESTS_COLLECTION].count_documents(
        {"room_id": room, "username": 'stranger',
         "status": main.GROUP_REQUEST_PENDING}
    ) == 0


def test_the_group_says_who_runs_it(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    member = make_user('member')

    room = make_group(client, owner)
    moderate(room, 'mod')
    join_room(room, 'member')

    as_mod = client.get('/api/community/groups/' + room,
                        headers=auth(moderator)).get_json()['data']
    assert as_mod['is_moderator'] is True
    assert as_mod['is_staff'] is True
    assert as_mod['moderators'] == ['mod']
    assert 'pending_requests' in as_mod

    as_member = client.get('/api/community/groups/' + room,
                           headers=auth(member)).get_json()['data']
    assert as_member['is_moderator'] is False
    assert as_member['is_staff'] is False
    assert 'pending_requests' not in as_member


def test_the_chat_door_asks_too(client):
    """The chat's own join button asks the same way the group route does."""
    owner = make_user('owner')
    moderator = make_user('mod')
    stranger = make_user('stranger')

    room = make_group(client, owner, privacy='private')
    moderate(room, 'mod')

    asked = client.post('/api/community/room/' + room + '/join',
                        headers=auth(stranger))

    assert asked.status_code == 202
    assert asked.get_json()['requested'] is True
    assert 'stranger' not in main.mongo.db.custom_rooms.find_one(
        {"room_id": room})['members']

    queue = client.get('/api/community/groups/' + room + '/requests',
                       headers=auth(moderator))
    assert [row['username'] for row in queue.get_json()['data']] == ['stranger']

    assert client.post(
        '/api/community/groups/' + room + '/requests/stranger',
        json={"action": "approve"}, headers=auth(moderator)
    ).status_code == 200
    assert 'stranger' in main.mongo.db.custom_rooms.find_one(
        {"room_id": room})['members']


def test_room_info_tells_a_moderator_they_run_it(client):
    owner = make_user('owner')
    moderator = make_user('mod')
    member = make_user('member')

    room = make_group(client, owner, privacy='private')
    moderate(room, 'mod')
    join_room(room, 'member')

    as_mod = client.get('/api/community/room/' + room,
                        headers=auth(moderator)).get_json()
    assert as_mod['is_moderator'] is True
    assert as_mod['is_staff'] is True
    assert as_mod['moderators'] == ['mod']

    as_member = client.get('/api/community/room/' + room,
                           headers=auth(member)).get_json()
    assert as_member['is_moderator'] is False
    assert as_member['is_staff'] is False
