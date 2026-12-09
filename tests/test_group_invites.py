"""Invitations into a group: its staff ask, the person answers.

A private group's door is opened by its owner or a moderator, and the person
being invited is the one who decides. The invitation expires on its own, the
same person cannot be asked twice while an invitation is open, and nobody
blocked may be pulled into a room with the person who blocked them.
"""

from datetime import timedelta

from conftest import auth, main, make_user


def group(owner, members=None, moderators=None, privacy='private', closed=False):
    room_id = 'grp_' + owner['username']

    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': 'Nile sailors',
        'description': 'People with a boat',
        'creator': owner['username'],
        'members': [owner['username']] + list(members or []),
        'moderators': list(moderators or []),
        'is_group': True,
        'privacy': privacy,
        'closed': closed,
        'created_at': main.utc_now(),
    })

    return room_id


def invite(client, user, room_id, username):
    return client.post(
        '/api/community/groups/%s/invite' % room_id,
        json={'username': username},
        headers=auth(user),
    )


def answer(client, user, invite_id, accept=True):
    return client.post(
        '/api/community/groups/invites/%s/respond' % invite_id,
        json={'accept': accept},
        headers=auth(user),
    )


def notices(client, user):
    response = client.get('/api/community/notifications', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_the_owner_invites_and_the_person_hears(client):
    owner = make_user('grp_owner')
    guest = make_user('grp_guest')
    room_id = group(owner)

    response = invite(client, owner, room_id, 'grp_guest')

    assert response.status_code == 201, response.get_json()
    invite_id = response.get_json()['invite_id']
    assert invite_id

    row = main.mongo.db.group_invites.find_one({'username': 'grp_guest'})
    assert row['status'] == 'pending'
    assert row['invited_by'] == 'grp_owner'
    assert row['expires_at'] > main.utc_now()

    told = [item for item in notices(client, guest) if item['kind'] == 'group_invite']
    assert len(told) == 1
    assert told[0]['actor']['username'] == 'grp_owner'


def test_a_moderator_may_invite(client):
    owner = make_user('grp_owner')
    mod = make_user('grp_mod')
    make_user('grp_guest')
    room_id = group(owner, members=[mod['username']], moderators=[mod['username']])

    response = invite(client, mod, room_id, 'grp_guest')

    assert response.status_code == 201, response.get_json()


def test_a_member_who_is_not_staff_may_not_invite(client):
    owner = make_user('grp_owner')
    member = make_user('grp_member')
    make_user('grp_guest')
    room_id = group(owner, members=[member['username']])

    response = invite(client, member, room_id, 'grp_guest')

    assert response.status_code == 403, response.get_json()


def test_a_stranger_may_not_invite(client):
    owner = make_user('grp_owner')
    stranger = make_user('grp_stranger')
    make_user('grp_guest')
    room_id = group(owner)

    response = invite(client, stranger, room_id, 'grp_guest')

    assert response.status_code == 403, response.get_json()


def test_somebody_already_in_is_a_conflict(client):
    owner = make_user('grp_owner')
    member = make_user('grp_member')
    room_id = group(owner, members=[member['username']])

    response = invite(client, owner, room_id, 'grp_member')

    assert response.status_code == 409, response.get_json()
    assert response.get_json()['code'] == 'already_member'


def test_the_same_invitation_twice_is_a_conflict(client):
    owner = make_user('grp_owner')
    make_user('grp_guest')
    room_id = group(owner)

    assert invite(client, owner, room_id, 'grp_guest').status_code == 201

    second = invite(client, owner, room_id, 'grp_guest')

    assert second.status_code == 409, second.get_json()
    assert second.get_json()['code'] == 'invite_pending'
    assert main.mongo.db.group_invites.count_documents({}) == 1


def test_an_account_that_is_not_there_is_404(client):
    owner = make_user('grp_owner')
    room_id = group(owner)

    response = invite(client, owner, room_id, 'nobody_here')

    assert response.status_code == 404


def test_a_blocked_account_cannot_be_invited(client):
    owner = make_user('grp_owner')
    make_user('grp_blocked')
    room_id = group(owner)

    main.mongo.db[main.BLOCKS_COLLECTION].insert_one({
        'blocker': 'grp_owner',
        'blocked': 'grp_blocked',
        'created_at': main.utc_now(),
    })

    response = invite(client, owner, room_id, 'grp_blocked')

    assert response.status_code == 403, response.get_json()
    assert response.get_json()['code'] == 'blocked'
    assert main.mongo.db.group_invites.count_documents({}) == 0


def test_a_closed_group_takes_no_invitations(client):
    owner = make_user('grp_owner')
    make_user('grp_guest')
    room_id = group(owner, closed=True)

    response = invite(client, owner, room_id, 'grp_guest')

    assert response.status_code == 403, response.get_json()
    assert response.get_json()['code'] == 'group_closed'


def test_accepting_makes_a_member(client):
    owner = make_user('grp_owner')
    guest = make_user('grp_guest')
    room_id = group(owner)

    invite_id = invite(client, owner, room_id, 'grp_guest').get_json()['invite_id']

    response = answer(client, guest, invite_id, accept=True)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['accepted'] is True

    room = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert 'grp_guest' in room['members']

    row = main.mongo.db.group_invites.find_one({'username': 'grp_guest'})
    assert row['status'] == 'accepted'
    assert row['answered_at'] is not None


def test_refusing_does_not_add_anybody(client):
    owner = make_user('grp_owner')
    guest = make_user('grp_guest')
    room_id = group(owner)

    invite_id = invite(client, owner, room_id, 'grp_guest').get_json()['invite_id']

    response = answer(client, guest, invite_id, accept=False)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['accepted'] is False

    room = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert 'grp_guest' not in room['members']
    assert main.mongo.db.group_invites.find_one({'username': 'grp_guest'})['status'] == 'refused'


def test_the_same_invitation_answered_twice_is_a_conflict(client):
    owner = make_user('grp_owner')
    guest = make_user('grp_guest')
    room_id = group(owner)

    invite_id = invite(client, owner, room_id, 'grp_guest').get_json()['invite_id']
    assert answer(client, guest, invite_id).status_code == 200

    second = answer(client, guest, invite_id)

    assert second.status_code == 409, second.get_json()
    assert second.get_json()['code'] == 'answered'


def test_an_expired_invitation_is_404(client):
    owner = make_user('grp_owner')
    guest = make_user('grp_guest')
    room_id = group(owner)

    invite_id = invite(client, owner, room_id, 'grp_guest').get_json()['invite_id']

    main.mongo.db.group_invites.update_one(
        {'username': 'grp_guest'},
        {'$set': {'expires_at': main.utc_now() - timedelta(minutes=1)}},
    )

    response = answer(client, guest, invite_id)

    assert response.status_code == 404
    assert response.get_json()['code'] == 'expired'
    room = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert 'grp_guest' not in room['members']


def test_somebody_else_cannot_answer(client):
    owner = make_user('grp_owner')
    make_user('grp_guest')
    other = make_user('grp_other')
    room_id = group(owner)

    invite_id = invite(client, owner, room_id, 'grp_guest').get_json()['invite_id']

    response = answer(client, other, invite_id)

    assert response.status_code == 404
    assert main.mongo.db.custom_rooms.find_one(
        {'room_id': room_id}
    )['members'] == ['grp_owner']


def test_the_invitation_is_in_the_audit_trail(client):
    owner = make_user('grp_owner')
    make_user('grp_guest')
    room_id = group(owner)

    invite(client, owner, room_id, 'grp_guest')

    row = main.mongo.db[main.AUDIT_COLLECTION].find_one({'action': 'group.invite'})

    assert row is not None
    assert row['actor_username'] == 'grp_owner'
    assert row['target_username'] == 'grp_guest'
    assert row['detail']['room_id'] == room_id


def test_signing_out_is_401(client):
    owner = make_user('grp_owner')
    room_id = group(owner)

    response = client.post(
        '/api/community/groups/%s/invite' % room_id,
        json={'username': 'grp_owner'},
    )

    assert response.status_code == 401


def test_closing_the_account_takes_its_invitations(client):
    owner = make_user('grp_owner')
    guest = make_user('grp_guest')
    room_id = group(owner)

    invite(client, owner, room_id, 'grp_guest')
    assert main.mongo.db.group_invites.count_documents({}) == 1

    response = client.delete('/api/account', headers=auth(guest))

    assert response.status_code == 200, response.get_json()
    assert main.mongo.db.group_invites.count_documents({}) == 0


def test_a_group_the_account_opened_stops_naming_it(client):
    owner = make_user('grp_owner')
    room_id = group(owner)

    response = client.delete('/api/account', headers=auth(owner))

    assert response.status_code == 200, response.get_json()
    room = main.mongo.db.custom_rooms.find_one({'room_id': room_id})

    if room is not None:
        assert room['creator'] == main.DELETED_USERNAME
