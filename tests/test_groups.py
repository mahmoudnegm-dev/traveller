"""Groups are his rooms, with a door.

A group is a custom_room: the same room his page already lists, plus a
description, open-or-private and posts that live inside it. These tests hold
the door: a private group is invisible to people who are not in it, joining a
private one takes the owner, and a room post never leaks into the public feed.
"""

from conftest import auth, main, make_user


def review_group(client, room_id, decision='approve'):
    """Staff decide. A member's group is not live until they do."""
    staff = main.mongo.db.users.find_one({"username": 'staffer'})
    if not staff:
        staff = make_user('staffer', role='admin')
    return client.post('/api/admin/groups/' + room_id + '/review',
                       json={"decision": decision}, headers=auth(staff))


def create_group(client, user, name='Nile sailors', description='', privacy=None):
    body = {"room_name": name, "description": description}
    if privacy:
        body["privacy"] = privacy
    response = client.post('/api/community/groups', json=body, headers=auth(user))
    # A member's new group waits for staff review; these tests are about a
    # group that is already live, so approve it here.
    if response.status_code == 201 and not user.get('role'):
        review_group(client, response.get_json()['data']['room_id'])
    return response


def group_id(client, user, **kwargs):
    return create_group(client, user, **kwargs).get_json()['data']['room_id']


def post_in(client, user, room_id, body='Hello group'):
    return client.post('/api/community/posts',
                       json={"title": "A note", "body": body, "room": room_id},
                       headers=auth(user))


def test_a_new_group_is_private_and_its_owner_is_in_it(client):
    owner = make_user('owner')

    response = create_group(client, owner)

    assert response.status_code == 201

    data = response.get_json()['data']

    assert data['privacy'] == 'private'
    assert data['is_owner'] is True
    assert data['is_member'] is True
    assert data['member_count'] == 1
    assert data['members'] == ['owner']


def test_an_open_group_needs_a_description(client):
    owner = make_user('owner')

    refused = create_group(client, owner, privacy='open')

    assert refused.status_code == 400
    assert refused.get_json()['field'] == 'description'

    allowed = create_group(client, owner, privacy='open',
                          description='Anyone sailing the Nile this month')

    assert allowed.status_code == 201
    assert allowed.get_json()['data']['privacy'] == 'open'


def test_the_list_shows_open_groups_and_mine_only(client):
    owner = make_user('owner')
    other = make_user('other')

    private_id = group_id(client, owner, name='Private one')
    open_id = group_id(client, owner, name='Open one', privacy='open',
                       description='come in')

    listed = client.get('/api/community/groups', headers=auth(other)).get_json()

    ids = [row['room_id'] for row in listed['data']]

    assert open_id in ids
    assert private_id not in ids
    # The summary does not carry the member list.
    assert 'members' not in listed['data'][0]

    owners = client.get('/api/community/groups', headers=auth(owner)).get_json()

    assert {row['room_id'] for row in owners['data']} == {private_id, open_id}


def test_a_private_group_is_not_there_for_a_stranger(client):
    owner = make_user('owner')
    stranger = make_user('stranger')

    room_id = group_id(client, owner)

    assert client.get('/api/community/groups/' + room_id,
                      headers=auth(stranger)).status_code == 404
    assert client.get('/api/community/groups/' + room_id + '/posts',
                      headers=auth(stranger)).status_code == 404


def test_joining_an_open_group_works_and_a_private_one_needs_the_owner(client):
    owner = make_user('owner')
    friend = make_user('friend')

    open_id = group_id(client, owner, privacy='open', description='come in')
    private_id = group_id(client, owner, name='Quiet one')

    joined = client.post('/api/community/groups/' + open_id + '/join',
                         headers=auth(friend))

    assert joined.status_code == 200
    assert joined.get_json()['data']['member_count'] == 2
    assert joined.get_json()['data']['is_member'] is True

    # A private group takes a request instead of a member, and it still
    # reads like a group that is not there until its staff answers.
    asked = client.post('/api/community/groups/' + private_id + '/join',
                        headers=auth(friend))

    assert asked.status_code == 202
    assert asked.get_json()['requested'] is True
    assert client.get('/api/community/groups/' + private_id,
                      headers=auth(friend)).status_code == 404

    left = client.delete('/api/community/groups/' + open_id + '/join',
                         headers=auth(friend))

    assert left.status_code == 200
    assert left.get_json()['data']['member_count'] == 1


def test_only_the_owner_changes_the_door(client):
    owner = make_user('owner')
    member = make_user('member')

    room_id = group_id(client, owner)

    assert client.patch('/api/community/groups/' + room_id,
                        json={"privacy": "open"}, headers=auth(member)).status_code == 403

    # Opening it without a description is refused even for the owner.
    assert client.patch('/api/community/groups/' + room_id,
                        json={"privacy": "open"}, headers=auth(owner)).status_code == 400

    opened = client.patch('/api/community/groups/' + room_id,
                          json={"description": "Nile sailors, open to all",
                                "privacy": "open"}, headers=auth(owner))

    assert opened.status_code == 200
    assert opened.get_json()['data']['privacy'] == 'open'


def test_a_room_post_stays_in_the_room(client):
    owner = make_user('owner')
    member = make_user('member')
    outsider = make_user('outsider')

    room_id = group_id(client, owner, privacy='open', description='come in')
    client.post('/api/community/groups/' + room_id + '/join', headers=auth(member))

    refused = post_in(client, outsider, room_id)
    assert refused.status_code == 403
    assert refused.get_json()['field'] == 'room'

    written = post_in(client, member, room_id, 'The wind is right today')
    assert written.status_code == 201
    assert written.get_json()['data']['room'] == room_id

    inside = client.get('/api/community/groups/' + room_id + '/posts',
                        headers=auth(member)).get_json()
    assert inside['count'] == 1
    assert inside['data'][0]['body'] == 'The wind is right today'

    # The public feed and the forum do not show it.
    feed = client.get('/api/community/feed', headers=auth(outsider)).get_json()
    assert feed['count'] == 0

    forum = client.get('/api/community/posts', headers=auth(outsider)).get_json()
    assert forum['count'] == 0


def test_a_room_that_does_not_exist_is_refused(client):
    user = make_user('owner')

    response = post_in(client, user, 'room_missing', 'x')

    assert response.status_code == 404
    assert response.get_json()['field'] == 'room'


def test_the_owner_closes_the_group_and_its_posts_go(client):
    owner = make_user('owner')

    room_id = group_id(client, owner)
    post_in(client, owner, room_id)

    closed = client.delete('/api/community/groups/' + room_id, headers=auth(owner))

    assert closed.status_code == 200
    assert closed.get_json()['data']['posts_removed'] == 1
    assert client.get('/api/community/groups/' + room_id,
                      headers=auth(owner)).status_code == 404


def test_group_routes_are_signed_in_only(client):
    owner = make_user('owner')
    room_id = group_id(client, owner)

    assert client.get('/api/community/groups').status_code == 401
    assert client.post('/api/community/groups', json={"room_name": "x"}).status_code == 401
    assert client.get('/api/community/groups/' + room_id).status_code == 401
    assert client.post('/api/community/groups/' + room_id + '/join').status_code == 401
    assert client.get('/api/community/groups/' + room_id + '/posts').status_code == 401


def test_staff_close_a_room_with_nobody_in_it(client):
    owner = make_user('owner')
    staffer = make_user('staffer9', role='admin')
    room_id = group_id(client, owner)

    # The last person leaves, so there is no owner left to close it.
    main.mongo.db.custom_rooms.update_one({'room_id': room_id},
                                          {'$set': {'members': []}})

    out = client.delete('/api/community/groups/' + room_id, headers=auth(staffer))

    assert out.status_code == 200, out.get_json()
    assert main.mongo.db.custom_rooms.find_one({'room_id': room_id}) is None


def test_staff_leave_a_room_with_people_in_it_alone(client):
    owner = make_user('owner')
    staffer = make_user('staffer10', role='admin')
    room_id = group_id(client, owner)

    out = client.delete('/api/community/groups/' + room_id, headers=auth(staffer))

    assert out.status_code == 403
    assert main.mongo.db.custom_rooms.find_one({'room_id': room_id}) is not None
