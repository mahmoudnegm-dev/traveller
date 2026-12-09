"""Who may see a presence dot.

Presence used to be the whole site: any signed-in account could ask for every
other account and the time it was last online. It is now the people who share
a room with the caller, plus the caller. Somebody outside is not in the answer
at all, so there is no last_seen to read.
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


def names(client, user):
    rows = client.get('/api/community/presence', headers=auth(user)).get_json()

    return {row['username'] for row in rows}


def test_a_room_mate_is_in_the_answer(client):
    owner = make_user('ps_owner')
    mate = make_user('ps_mate')

    room_for(owner, [mate['username']])

    assert names(client, owner) == {'ps_owner', 'ps_mate'}


def test_the_caller_is_in_their_own_answer(client):
    lonely = make_user('ps_lonely')
    make_user('ps_other')

    assert names(client, lonely) == {'ps_lonely'}


def test_a_stranger_is_not_in_the_answer(client):
    owner = make_user('ps_owner')
    mate = make_user('ps_mate')
    stranger = make_user('ps_stranger')

    room_for(owner, [mate['username']])

    seen = names(client, owner)

    assert 'ps_mate' in seen
    assert 'ps_stranger' not in seen


def test_an_outsider_gets_only_themselves(client):
    owner = make_user('ps_owner')
    mate = make_user('ps_mate')
    outsider = make_user('ps_outsider')

    room_for(owner, [mate['username']])

    assert names(client, outsider) == {'ps_outsider'}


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

    owner = main.mongo.db.users.find_one({'username': 'ps_owner'})

    assert names(client, owner) == {'ps_owner', 'ps_mate'}


def test_a_visible_row_still_carries_the_presence(client):
    owner = make_user('ps_owner')
    room_for(owner)

    rows = client.get('/api/community/presence', headers=auth(owner)).get_json()

    assert rows
    assert set(rows[0]) == {'username', 'profile_pic', 'online', 'last_seen'}


def test_the_open_room_does_not_open_the_whole_site(client):
    owner = make_user('ps_owner')
    make_user('ps_faraway')

    main.mongo.db.custom_rooms.insert_one({
        'room_id': main.GLOBAL_ROOM,
        'room_name': 'Public Travelers',
        'creator': 'ps_owner',
        'members': ['ps_owner', 'ps_faraway'],
        'created_at': main.utc_now(),
    })

    assert names(client, owner) == {'ps_owner'}
