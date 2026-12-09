"""The WhatsApp-style message actions: forward, keep (star) and pin.

Every rule here is the server's: who may forward what, whose copy a star is,
and who is allowed to speak for a whole room by pinning.
"""

from datetime import timedelta

from conftest import auth, main, make_user


def send(client, user, room='global_group', text='hello'):
    response = client.post('/api/community/send',
                           json={'room': room, 'message': text},
                           headers=auth(user))
    assert response.status_code == 201, response.get_json()
    return response.get_json()['data']['msg_id']


def make_room(client, user, name='audit room'):
    response = client.post('/api/community/create-room',
                           json={'room_name': name},
                           headers=auth(user))
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()['room_id']


def test_forward_copies_the_message_into_another_chat(client):
    author = make_user('author')
    reader = make_user('reader')

    room = make_room(client, reader)
    msg_id = send(client, author, text='the nile at sunset')

    response = client.post('/api/community/forward',
                           json={'msg_id': msg_id, 'rooms': [room]},
                           headers=auth(reader))

    assert response.status_code == 201, response.get_json()
    assert response.get_json()['forwarded_to'] == [room]

    copied = main.mongo.db.community_messages.find_one({'room': room})
    assert copied['message'] == 'the nile at sunset'
    assert copied['username'] == 'reader'
    assert copied['forwarded'] is True
    assert copied['forwarded_from'] == 'author'
    # A copy is a new message: it starts with no reactions and no readers.
    assert copied['reactions'] == {}
    assert copied['read_by'] == ['reader']


def test_forward_needs_a_target_you_belong_to(client):
    author = make_user('author')
    outsider = make_user('outsider')

    owner = make_user('owner')
    closed = make_room(client, owner)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': closed},
        {'$set': {'members': ['owner'], 'is_group': True}}
    )

    msg_id = send(client, author)

    response = client.post('/api/community/forward',
                           json={'msg_id': msg_id, 'rooms': [closed]},
                           headers=auth(outsider))

    assert response.status_code == 403
    assert response.get_json()['code'] == 'no_target'
    assert response.get_json()['refused'][0]['room'] == closed
    assert main.mongo.db.community_messages.count_documents({'room': closed}) == 0


def test_forward_refuses_a_deleted_message_and_a_stranger(client):
    author = make_user('author')
    reader = make_user('reader')

    msg_id = send(client, author)

    main.mongo.db.community_messages.update_one(
        {'_id': main.message_by_id(msg_id)['_id']},
        {'$set': {'deleted': True}}
    )

    gone = client.post('/api/community/forward',
                       json={'msg_id': msg_id, 'rooms': ['global_group']},
                       headers=auth(reader))
    assert gone.status_code == 410
    assert gone.get_json()['code'] == 'message_deleted'

    anonymous = client.post('/api/community/forward',
                            json={'msg_id': msg_id, 'rooms': ['global_group']})
    assert anonymous.status_code == 401


def test_a_star_is_private_to_the_account_that_kept_it(client):
    author = make_user('author')
    keeper = make_user('keeper')
    other = make_user('other')

    msg_id = send(client, author, text='keep me')

    kept = client.post('/api/community/star',
                       json={'msg_id': msg_id},
                       headers=auth(keeper))
    assert kept.status_code == 200
    assert kept.get_json()['starred'] is True

    mine = client.get('/api/community/starred', headers=auth(keeper))
    assert mine.status_code == 200
    assert [row['message'] for row in mine.get_json()] == ['keep me']
    assert mine.get_json()[0]['room'] == 'global_group'
    assert mine.get_json()[0]['starred'] is True

    theirs = client.get('/api/community/starred', headers=auth(other))
    assert theirs.get_json() == []


def test_starring_twice_keeps_one_copy_and_unstarring_removes_it(client):
    author = make_user('author')
    keeper = make_user('keeper')

    msg_id = send(client, author)

    for _ in range(3):
        client.post('/api/community/star',
                    json={'msg_id': msg_id, 'starred': True},
                    headers=auth(keeper))

    assert main.mongo.db.community_starred_messages.count_documents(
        {'username': 'keeper'}) == 1

    removed = client.post('/api/community/star',
                          json={'msg_id': msg_id, 'starred': False},
                          headers=auth(keeper))
    assert removed.get_json()['starred'] is False
    assert main.mongo.db.community_starred_messages.count_documents(
        {'username': 'keeper'}) == 0
    assert client.get('/api/community/starred',
                      headers=auth(keeper)).get_json() == []


def test_a_star_does_not_survive_a_deleted_message(client):
    author = make_user('author')
    keeper = make_user('keeper')

    msg_id = send(client, author)

    client.post('/api/community/star', json={'msg_id': msg_id},
                headers=auth(keeper))

    client.delete('/api/community/delete',
                  json={'msg_id': msg_id},
                  headers=auth(author))

    assert client.get('/api/community/starred',
                      headers=auth(keeper)).get_json() == []


def test_pinning_belongs_to_the_group_creator_and_the_admin(client):
    creator = make_user('creator')
    member = make_user('member')
    admin = make_user('siteadmin')

    main.mongo.db.users.update_one({'username': 'siteadmin'},
                                   {'$set': {'role': 'admin'}})

    room = make_room(client, creator)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': ['creator', 'member']}}
    )

    msg_id = send(client, member, room=room, text='meet at 7')

    refused = client.post('/api/community/pin',
                          json={'msg_id': msg_id},
                          headers=auth(member))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'

    allowed = client.post('/api/community/pin',
                          json={'msg_id': msg_id},
                          headers=auth(creator))
    assert allowed.status_code == 200
    assert allowed.get_json()['pinned'] is True

    pinned = client.get('/api/community/pinned?room=' + room,
                        headers=auth(member))
    assert pinned.status_code == 200
    assert [row['message'] for row in pinned.get_json()] == ['meet at 7']
    assert pinned.get_json()[0]['pinned'] is True

    by_admin = client.post('/api/community/pin',
                           json={'msg_id': msg_id, 'pinned': False},
                           headers=auth(admin))
    assert by_admin.status_code == 200
    assert by_admin.get_json()['pinned'] is False
    assert client.get('/api/community/pinned?room=' + room,
                      headers=auth(member)).get_json() == []


def test_a_room_keeps_three_pins_at_most(client):
    creator = make_user('creator')

    room = make_room(client, creator)

    ids = [send(client, creator, room=room, text='note %d' % n)
           for n in range(4)]

    for msg_id in ids[:3]:
        assert client.post('/api/community/pin', json={'msg_id': msg_id},
                           headers=auth(creator)).status_code == 200

    fourth = client.post('/api/community/pin', json={'msg_id': ids[3]},
                         headers=auth(creator))
    assert fourth.status_code == 409
    assert fourth.get_json()['code'] == 'too_many_pins'


def test_pinned_list_is_closed_to_strangers(client):
    creator = make_user('creator')
    stranger = make_user('stranger')

    room = make_room(client, creator)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': ['creator'], 'is_group': True}}
    )

    msg_id = send(client, creator, room=room)
    client.post('/api/community/pin', json={'msg_id': msg_id},
                headers=auth(creator))

    response = client.get('/api/community/pinned?room=' + room,
                          headers=auth(stranger))
    assert response.status_code == 403
    assert response.get_json()['code'] == 'not_a_member'


def test_a_mention_calls_out_a_member_of_the_room(client):
    maya = make_user('maya')
    omar = make_user('omar')

    room = make_room(client, maya)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': ['maya', 'omar'], 'is_group': True}}
    )

    response = client.post('/api/community/send',
                           json={'room': room, 'message': '@omar the boat leaves at six'},
                           headers=auth(maya))
    assert response.status_code == 201
    row = response.get_json()['data']
    assert row['mentions'] == ['omar']

    note = main.mongo.db.community_notifications.find_one({'user': 'omar'})
    assert note is not None
    assert note['kind'] == 'mention'
    assert note['actor'] == 'maya'
    assert note['room'] == room
    assert note['message_id'] == row['msg_id']

    # The sender hears nothing about their own message.
    assert main.mongo.db.community_notifications.find_one({'user': 'maya'}) is None


def test_a_mention_of_an_outsider_or_yourself_is_not_a_call_out(client):
    maya = make_user('maya')

    room = make_room(client, maya)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': ['maya'], 'is_group': True}}
    )

    response = client.post('/api/community/send',
                           json={'room': room, 'message': '@ghost @maya nobody is here'},
                           headers=auth(maya))

    assert response.status_code == 201
    assert response.get_json()['data']['mentions'] == []
    assert main.mongo.db.community_notifications.count_documents({}) == 0


def test_message_info_is_the_senders_to_read(client):
    maya = make_user('maya')
    omar = make_user('omar')
    stranger = make_user('stranger')
    admin = make_user('siteadmin')
    main.mongo.db.users.update_one({'username': 'siteadmin'},
                                   {'$set': {'role': 'admin'}})

    room = make_room(client, maya)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': ['maya', 'omar', 'stranger'], 'is_group': True}}
    )

    msg_id = send(client, maya, room=room, text='who is coming?')

    # omar opens the room, which is what marks the message read.
    read = client.post('/api/community/read',
                       json={'username': 'omar', 'room': room},
                       headers=auth(omar))
    assert read.status_code in (200, 201), read.get_json()

    info = client.get('/api/community/message/%s/reads' % msg_id, headers=auth(maya))
    assert info.status_code == 200, info.get_json()
    body = info.get_json()
    assert body['read_by'] == ['omar']
    assert body['read_count'] == 1
    assert 'stranger' in body['pending']

    refused = client.get('/api/community/message/%s/reads' % msg_id,
                         headers=auth(stranger))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'

    allowed = client.get('/api/community/message/%s/reads' % msg_id,
                         headers=auth(admin))
    assert allowed.status_code == 200


def group(client, creator, members):
    room = make_room(client, creator)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': members, 'is_group': True}}
    )
    return room


def test_the_creator_adds_somebody_and_the_chat_says_so(client):
    creator = make_user('creator')
    maya = make_user('maya')

    room = group(client, creator, ['creator'])

    added = client.post('/api/community/room/%s/members' % room,
                        json={'action': 'add', 'username': 'maya'},
                        headers=auth(creator))
    assert added.status_code == 200, added.get_json()
    assert 'maya' in added.get_json()['members']

    info = client.get('/api/community/room/%s' % room, headers=auth(maya))
    assert info.status_code == 200
    body = info.get_json()
    assert [m['username'] for m in body['members']] == ['creator', 'maya']
    assert body['members'][0]['is_creator'] is True
    assert body['you_run_it'] is False

    note = main.mongo.db.community_notifications.find_one({'user': 'maya'})
    assert note is not None
    assert note['kind'] == 'group_added'
    assert note['room'] == room


def test_only_the_creator_or_the_admin_changes_the_members(client):
    creator = make_user('creator')
    maya = make_user('maya')
    omar = make_user('omar')

    room = group(client, creator, ['creator', 'maya'])

    refused = client.post('/api/community/room/%s/members' % room,
                          json={'action': 'add', 'username': 'omar'},
                          headers=auth(maya))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'

    missing = client.post('/api/community/room/%s/members' % room,
                          json={'action': 'add', 'username': 'ghost'},
                          headers=auth(creator))
    assert missing.status_code == 404
    assert missing.get_json()['code'] == 'no_such_user'

    twice = client.post('/api/community/room/%s/members' % room,
                        json={'action': 'add', 'username': 'maya'},
                        headers=auth(creator))
    assert twice.status_code == 409
    assert twice.get_json()['code'] == 'already_member'


def test_a_member_can_be_removed_but_never_the_creator(client):
    creator = make_user('creator')
    maya = make_user('maya')

    room = group(client, creator, ['creator', 'maya'])

    removed = client.post('/api/community/room/%s/members' % room,
                          json={'action': 'remove', 'username': 'maya'},
                          headers=auth(creator))
    assert removed.status_code == 200
    assert removed.get_json()['members'] == ['creator']

    creator_out = client.post('/api/community/room/%s/members' % room,
                              json={'action': 'remove', 'username': 'creator'},
                              headers=auth(creator))
    assert creator_out.status_code == 409
    assert creator_out.get_json()['code'] == 'is_creator'


def test_leaving_is_for_members_and_the_creator_keeps_the_group(client):
    creator = make_user('creator')
    maya = make_user('maya')
    stranger = make_user('stranger')

    room = group(client, creator, ['creator', 'maya'])

    left = client.post('/api/community/room/%s/leave' % room, json={}, headers=auth(maya))
    assert left.status_code == 200
    assert left.get_json()['left'] is True
    assert 'maya' not in main.mongo.db.custom_rooms.find_one({'room_id': room})['members']

    refused = client.post('/api/community/room/%s/leave' % room, json={}, headers=auth(creator))
    assert refused.status_code == 409
    assert refused.get_json()['code'] == 'is_creator'

    outsider = client.post('/api/community/room/%s/leave' % room, json={}, headers=auth(stranger))
    assert outsider.status_code == 403


def test_the_group_description_is_the_creators_to_write(client):
    creator = make_user('creator')
    maya = make_user('maya')

    room = group(client, creator, ['creator', 'maya'])

    written = client.post('/api/community/room/%s/info' % room,
                          json={'description': 'Trips up the Nile, every Friday.'},
                          headers=auth(creator))
    assert written.status_code == 200
    assert written.get_json()['description'] == 'Trips up the Nile, every Friday.'

    info = client.get('/api/community/room/%s' % room, headers=auth(maya))
    assert info.get_json()['description'] == 'Trips up the Nile, every Friday.'

    refused = client.post('/api/community/room/%s/info' % room,
                          json={'description': 'mine now'},
                          headers=auth(maya))
    assert refused.status_code == 403

    too_long = client.post('/api/community/room/%s/info' % room,
                           json={'description': 'x' * 301},
                           headers=auth(creator))
    assert too_long.status_code == 400
    assert too_long.get_json()['code'] == 'too_long'


def test_a_group_page_is_closed_to_people_outside_it(client):
    creator = make_user('creator')
    stranger = make_user('stranger')

    room = group(client, creator, ['creator'])

    response = client.get('/api/community/room/%s' % room, headers=auth(stranger))
    assert response.status_code == 403
    assert response.get_json()['code'] == 'not_a_member'

    anonymous = client.get('/api/community/room/%s' % room)
    assert anonymous.status_code == 401


def test_archiving_and_muting_belong_to_one_account(client):
    maya = make_user('maya')
    omar = make_user('omar')

    archived = client.post('/api/community/chat-flags',
                           json={'room': 'global_group', 'archived': True},
                           headers=auth(maya))
    assert archived.status_code == 200
    assert archived.get_json()['archived'] is True

    muted = client.post('/api/community/chat-flags',
                        json={'room': 'global_group', 'muted': True},
                        headers=auth(maya))
    assert muted.get_json()['muted'] is True
    # Muting did not quietly undo the archive.
    assert muted.get_json()['archived'] is True

    mine = client.get('/api/community/chat-flags', headers=auth(maya)).get_json()
    assert mine['archived'] == ['global_group']
    assert mine['muted'] == ['global_group']

    theirs = client.get('/api/community/chat-flags', headers=auth(omar)).get_json()
    assert theirs['archived'] == []
    assert theirs['muted'] == []

    back = client.post('/api/community/chat-flags',
                       json={'room': 'global_group', 'archived': False},
                       headers=auth(maya))
    assert back.get_json()['archived'] is False
    assert client.get('/api/community/chat-flags',
                      headers=auth(maya)).get_json()['archived'] == []


def test_a_muted_chat_does_not_ring_for_a_mention(client):
    maya = make_user('maya')
    omar = make_user('omar')

    room = make_room(client, maya)
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room},
        {'$set': {'members': ['maya', 'omar'], 'is_group': True}}
    )

    client.post('/api/community/chat-flags',
                json={'room': room, 'muted': True},
                headers=auth(omar))

    sent = client.post('/api/community/send',
                       json={'room': room, 'message': '@omar quiet please'},
                       headers=auth(maya))

    assert sent.status_code == 201
    assert sent.get_json()['data']['mentions'] == ['omar']
    assert main.mongo.db.community_notifications.count_documents({'user': 'omar'}) == 0


def test_a_disappearing_room_forgets_what_has_gone(client):
    creator = make_user('creator')

    room = group(client, creator, ['creator'])

    set_to = client.post('/api/community/room/%s/disappearing' % room,
                         json={'seconds': 86400},
                         headers=auth(creator))
    assert set_to.status_code == 200
    assert set_to.get_json()['disappear_seconds'] == 86400

    send(client, creator, room=room, text='here for a day')

    row = main.mongo.db.community_messages.find_one({'room': room})
    assert row['expires_at'] is not None

    shown = client.get('/api/community/history?room=' + room, headers=auth(creator))
    assert [m['message'] for m in shown.get_json()] == ['here for a day']
    assert shown.get_json()[0]['expires_at'] is not None

    main.mongo.db.community_messages.update_one(
        {'room': room},
        {'$set': {'expires_at': main.utc_now() - timedelta(seconds=1)}}
    )

    gone = client.get('/api/community/history?room=' + room, headers=auth(creator))
    assert gone.get_json() == []


def test_only_whoever_runs_the_group_sets_disappearing(client):
    creator = make_user('creator')
    maya = make_user('maya')

    room = group(client, creator, ['creator', 'maya'])

    refused = client.post('/api/community/room/%s/disappearing' % room,
                          json={'seconds': 86400},
                          headers=auth(maya))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'

    bad = client.post('/api/community/room/%s/disappearing' % room,
                      json={'seconds': 42},
                      headers=auth(creator))
    assert bad.status_code == 400
    assert bad.get_json()['code'] == 'bad_choice'

    off = client.post('/api/community/room/%s/disappearing' % room,
                      json={'seconds': 0},
                      headers=auth(creator))
    assert off.get_json()['disappear_seconds'] == 0

    send(client, creator, room=room, text='this one stays')
    row = main.mongo.db.community_messages.find_one({'room': room})
    assert row.get('expires_at') is None


def test_a_public_group_shows_up_and_opens_its_door(client):
    creator = make_user('creator')
    maya = make_user('maya')

    room = group(client, creator, ['creator'])

    opened = client.post('/api/community/room/%s/public' % room,
                         json={'public': True},
                         headers=auth(creator))
    assert opened.status_code == 200
    assert opened.get_json()['public'] is True

    listed = client.get('/api/community/public-groups', headers=auth(maya))
    assert listed.status_code == 200
    ids = [row['room_id'] for row in listed.get_json()]
    assert room in ids
    row = [r for r in listed.get_json() if r['room_id'] == room][0]
    assert row['joined'] is False
    assert row['member_count'] == 1

    joined = client.post('/api/community/room/%s/join' % room, json={}, headers=auth(maya))
    assert joined.status_code == 200
    assert joined.get_json()['joined'] is True
    assert joined.get_json()['already'] is False
    assert 'maya' in main.mongo.db.custom_rooms.find_one({'room_id': room})['members']

    again = client.post('/api/community/room/%s/join' % room, json={}, headers=auth(maya))
    assert again.get_json()['already'] is True

    after = [r for r in client.get('/api/community/public-groups',
                                   headers=auth(maya)).get_json()
             if r['room_id'] == room][0]
    assert after['joined'] is True
    assert after['member_count'] == 2

    note = main.mongo.db.community_notifications.find_one({'user': 'creator'})
    assert note is not None
    assert note['kind'] == 'group_joined'


def test_a_private_group_cannot_be_joined_and_only_its_owner_opens_it(client):
    creator = make_user('creator')
    maya = make_user('maya')

    room = group(client, creator, ['creator', 'maya'])

    # A member is already in; a stranger asks, and the door stays shut
    # until the owner or a moderator answers.
    member = client.post('/api/community/room/%s/join' % room, json={},
                         headers=auth(maya))
    assert member.status_code == 200
    assert member.get_json()['already'] is True

    stranger = make_user('stranger')

    shut = client.post('/api/community/room/%s/join' % room, json={},
                       headers=auth(stranger))
    assert shut.status_code == 202
    assert shut.get_json()['requested'] is True
    assert 'stranger' not in main.mongo.db.custom_rooms.find_one(
        {'room_id': room})['members']

    refused = client.post('/api/community/room/%s/public' % room,
                          json={'public': True},
                          headers=auth(maya))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_allowed'

    closed = client.post('/api/community/room/%s/public' % room,
                         json={'public': False},
                         headers=auth(creator))
    assert closed.get_json()['public'] is False


def test_the_room_list_says_which_chats_are_groups(client):
    owner = make_user('owner')
    mate = make_user('mate')

    made = client.post('/api/community/create-room',
                       json={'room_name': 'two of us', 'members': ['mate']},
                       headers=auth(owner))
    room_id = made.get_json()['room_id']

    rooms = client.get('/api/community/rooms', headers=auth(owner)).get_json()
    row = [r for r in rooms if r['room_id'] == room_id][0]
    # A named group of two is still a group: the sidebar must not hide it.
    assert row['is_group'] is True

    solo = make_room(client, owner, 'just me')
    rooms = client.get('/api/community/rooms', headers=auth(owner)).get_json()
    solo_row = [r for r in rooms if r['room_id'] == solo][0]
    assert solo_row['is_group'] is False
