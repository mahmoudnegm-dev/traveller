"""Who is online, and who may read when somebody was last here.

A travel community wants people to see that others are around, so the online
dot is for everybody signed in. The time somebody was last online is a
picture of their movements, so it travels only between people who share a
room, and reads empty for everyone else.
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


def rows(client, user):
    return client.get('/api/community/presence', headers=auth(user)).get_json()


def by_name(client, user):
    return {row['username']: row for row in rows(client, user)}


def test_the_online_dot_is_for_everybody(client):
    viewer = make_user('ps_viewer')
    other = make_user('ps_other')

    main.mongo.db.users.update_one(
        {'username': other['username']},
        {'$set': {'online': True, 'last_seen': main.utc_now()}}
    )

    seen = by_name(client, viewer)

    assert 'ps_other' in seen
    assert seen['ps_other']['online'] is True


def test_a_stranger_has_no_time_on_them(client):
    viewer = make_user('ps_viewer')
    other = make_user('ps_other')

    main.mongo.db.users.update_one(
        {'username': other['username']},
        {'$set': {'online': True, 'last_seen': main.utc_now()}}
    )

    assert by_name(client, viewer)['ps_other']['last_seen'] is None


def test_a_room_mate_does_carry_a_time(client):
    owner = make_user('ps_owner')
    mate = make_user('ps_mate')

    room_for(owner, [mate['username']])

    main.mongo.db.users.update_one(
        {'username': mate['username']},
        {'$set': {'online': True, 'last_seen': main.utc_now()}}
    )

    seen = by_name(client, owner)

    assert seen['ps_mate']['online'] is True
    assert seen['ps_mate']['last_seen'] is not None


def test_the_creator_counts_as_a_member(client):
    make_user('ps_owner')
    make_user('ps_mate')

    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'room_creator_only',
        'room_name': 'Aswan',
        'creator': 'ps_owner',
        'members': ['ps_mate'],
        'created_at': main.utc_now(),
    })

    main.mongo.db.users.update_one(
        {'username': 'ps_mate'},
        {'$set': {'online': True, 'last_seen': main.utc_now()}}
    )

    owner = main.mongo.db.users.find_one({'username': 'ps_owner'})

    assert by_name(client, owner)['ps_mate']['last_seen'] is not None


def test_the_caller_is_not_in_their_own_list(client):
    viewer = make_user('ps_viewer')
    make_user('ps_other')

    assert 'ps_viewer' not in by_name(client, viewer)


def test_a_new_account_with_no_rooms_still_sees_people(client):
    newcomer = make_user('ps_newcomer')
    other = make_user('ps_other')

    main.mongo.db.users.update_one(
        {'username': other['username']},
        {'$set': {'online': True, 'last_seen': main.utc_now()}}
    )

    seen = rows(client, newcomer)

    assert [row['username'] for row in seen] == ['ps_other']
    assert seen[0]['online'] is True
    assert seen[0]['last_seen'] is None


def test_a_visible_row_keeps_one_shape(client):
    viewer = make_user('ps_viewer')
    make_user('ps_other')

    seen = rows(client, viewer)

    assert seen
    assert set(seen[0]) == {'username', 'profile_pic', 'online', 'last_seen'}


def test_the_open_room_does_not_hand_out_times(client):
    owner = make_user('ps_owner')
    faraway = make_user('ps_faraway')

    main.mongo.db.custom_rooms.insert_one({
        'room_id': main.GLOBAL_ROOM,
        'room_name': 'Public Travelers',
        'creator': 'ps_owner',
        'members': ['ps_owner', 'ps_faraway'],
        'created_at': main.utc_now(),
    })

    main.mongo.db.users.update_one(
        {'username': 'ps_faraway'},
        {'$set': {'online': True, 'last_seen': main.utc_now()}}
    )

    seen = by_name(client, owner)

    assert seen['ps_faraway']['online'] is True
    assert seen['ps_faraway']['last_seen'] is None
