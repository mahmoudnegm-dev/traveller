"""Who may add, remove, talk, pin and delete in a group.

The group's own rules decide, and the owner and the site admins always may.
"""

from conftest import auth, main, make_user


def make_group(client, owner, others=('member',)):
    for name in others:
        if main.mongo.db.users.find_one({'username': name}) is None:
            make_user(name)

    response = client.post(
        '/api/community/create-room',
        json={'room_name': 'nile explorers', 'members': list(others)},
        headers=auth(owner)
    )

    assert response.status_code == 201, response.get_json()

    room = response.get_json()['room_id']

    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'is_group': True}}
    )

    return room


def promote(client, owner, room, name, role='moderator'):
    return client.post(
        '/api/community/room/%s/moderators' % room,
        json={'username': name, 'role': role},
        headers=auth(owner)
    )


def members(client, user, room, action, name):
    return client.post(
        '/api/community/room/%s/members' % room,
        json={'action': action, 'username': name},
        headers=auth(user)
    )


def test_the_owner_names_a_moderator(client):
    owner = make_user('owner')

    room = make_group(client, owner)

    response = promote(client, owner, room, 'member')

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['moderators'] == ['member']

    row = main.mongo.db.custom_rooms.find_one({'room_id': room})

    assert 'member' in row['moderators']

    # The person hears about it once, in the bell.
    assert main.mongo.db[main.NOTIFICATION_COLLECTION].count_documents({
        'user': 'member',
        'kind': 'group_role'
    }) == 1


def test_a_moderator_can_add_somebody(client):
    owner = make_user('owner')
    make_user('newcomer')

    room = make_group(client, owner)

    promote(client, owner, room, 'member')

    response = members(client, _row('member'), room, 'add', 'newcomer')

    assert response.status_code == 200, response.get_json()
    assert 'newcomer' in response.get_json()['members']

    row = main.mongo.db.custom_rooms.find_one({'room_id': room})

    assert 'newcomer' in row['members']

    assert main.mongo.db[main.NOTIFICATION_COLLECTION].count_documents({
        'user': 'newcomer',
        'kind': 'group_added'
    }) == 1


def test_a_moderator_can_remove_somebody(client):
    owner = make_user('owner')

    room = make_group(client, owner, ('member', 'guest'))

    promote(client, owner, room, 'member')

    response = members(client, _row('member'), room, 'remove', 'guest')

    assert response.status_code == 200, response.get_json()

    row = main.mongo.db.custom_rooms.find_one({'room_id': room})

    assert 'guest' not in row['members']

    assert main.mongo.db[main.NOTIFICATION_COLLECTION].count_documents({
        'user': 'guest',
        'kind': 'group_removed'
    }) == 1


def test_a_moderator_cannot_remove_another_moderator(client):
    owner = make_user('owner')

    room = make_group(client, owner, ('one', 'two'))

    promote(client, owner, room, 'one')
    promote(client, owner, room, 'two')

    response = members(client, _row('one'), room, 'remove', 'two')

    assert response.status_code == 403
    assert response.get_json()['code'] == 'is_moderator'

    # The owner may.
    allowed = members(client, owner, room, 'remove', 'two')

    assert allowed.status_code == 200


def test_a_plain_member_cannot_add_or_remove(client):
    owner = make_user('owner')
    make_user('newcomer')

    room = make_group(client, owner)

    adding = members(client, _row('member'), room, 'add', 'newcomer')

    assert adding.status_code == 403
    assert adding.get_json()['code'] == 'not_allowed'

    removing = members(client, _row('member'), room, 'remove', 'owner')

    assert removing.status_code == 403


def test_the_owner_can_open_adding_to_everybody(client):
    owner = make_user('owner')
    make_user('newcomer')

    room = make_group(client, owner)

    opened = client.post(
        '/api/community/room/%s/permissions' % room,
        json={'add_members': 'all'},
        headers=auth(owner)
    )

    assert opened.status_code == 200, opened.get_json()
    assert opened.get_json()['permissions']['add_members'] == 'all'

    response = members(client, _row('member'), room, 'add', 'newcomer')

    assert response.status_code == 200, response.get_json()


def test_a_group_can_be_closed_to_staff_only(client):
    owner = make_user('owner')

    room = make_group(client, owner)

    closed = client.post(
        '/api/community/room/%s/permissions' % room,
        json={'send_messages': 'staff'},
        headers=auth(owner)
    )

    assert closed.status_code == 200

    refused = client.post(
        '/api/community/send',
        json={'room': room, 'message': 'should not land'},
        headers=auth(_row('member'))
    )

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'send_closed'

    assert main.mongo.db.community_messages.count_documents(
        {'room': room}
    ) == 0

    # The owner still speaks, and so does a moderator.
    promote(client, owner, room, 'member')

    allowed = client.post(
        '/api/community/send',
        json={'room': room, 'message': 'a moderator may'},
        headers=auth(_row('member'))
    )

    assert allowed.status_code == 201, allowed.get_json()


def test_only_the_owner_changes_the_rules(client):
    owner = make_user('owner')

    room = make_group(client, owner)

    promote(client, owner, room, 'member')

    refused = client.post(
        '/api/community/room/%s/permissions' % room,
        json={'send_messages': 'staff'},
        headers=auth(_row('member'))
    )

    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'

    # A moderator reads them, and reads what he may do.
    read = client.get(
        '/api/community/room/%s/permissions' % room,
        headers=auth(_row('member'))
    ).get_json()

    assert read['permissions']['send_messages'] == 'all'
    assert read['you']['is_moderator'] is True
    assert read['you']['can_add_members'] is True
    assert read['you']['can_edit_group'] is True


def test_an_outsider_cannot_read_the_rules(client):
    owner = make_user('owner')
    outsider = make_user('outsider')

    room = make_group(client, owner)

    response = client.get(
        '/api/community/room/%s/permissions' % room,
        headers=auth(outsider)
    )

    assert response.status_code == 403
    assert response.get_json()['code'] == 'not_a_member'


def test_a_group_still_reads_as_it_did_before_any_rule(client):
    owner = make_user('owner')

    room = make_group(client, owner)

    group = client.get(
        '/api/community/groups/%s' % room,
        headers=auth(owner)
    ).get_json()['data']

    assert group['permissions'] == main.GROUP_PERMISSION_DEFAULTS
    assert group['you']['can_send'] is True
    assert group['you']['can_add_members'] is True


def test_deleting_a_message_follows_the_rule_too(client):
    owner = make_user('owner')

    room = make_group(client, owner)

    sent = client.post(
        '/api/community/send',
        json={'room': room, 'message': 'said by the owner'},
        headers=auth(owner)
    ).get_json()['data']

    refused = client.post(
        '/api/community/delete',
        json={'msg_id': sent['msg_id']},
        headers=auth(_row('member'))
    )

    assert refused.status_code == 403

    client.post(
        '/api/community/room/%s/permissions' % room,
        json={'delete_messages': 'all'},
        headers=auth(owner)
    )

    allowed = client.post(
        '/api/community/delete',
        json={'msg_id': sent['msg_id']},
        headers=auth(_row('member'))
    )

    assert allowed.status_code == 200, allowed.get_json()
    assert allowed.get_json()['data']['deleted'] is True


def _row(name):
    """The account row a helper needs, with its id, for a token."""
    return main.mongo.db.users.find_one({'username': name})
