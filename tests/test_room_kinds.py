"""What a room is: a group, a one-to-one chat, or a support thread."""

from conftest import auth, main, make_user


def test_a_room_between_two_people_is_a_direct_chat(client):
    user = make_user('nour')
    make_user('hala')

    response = client.post(
        '/api/community/create-room',
        json={'room_name': 'Chat with hala', 'members': ['hala']},
        headers=auth(user)
    )

    assert response.status_code in (200, 201)
    room_id = response.get_json()['room_id']
    row = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert row['kind'] == 'dm'


def test_a_room_with_three_people_is_a_group(client):
    user = make_user('nour')
    make_user('hala')
    make_user('omar')

    response = client.post(
        '/api/community/create-room',
        json={'room_name': 'Aswan by night', 'members': ['hala', 'omar']},
        headers=auth(user)
    )

    assert response.status_code in (200, 201)
    room_id = response.get_json()['room_id']
    row = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert row['kind'] == 'group'


def test_the_groups_endpoint_marks_its_rooms_as_groups(client):
    user = make_user('nour')

    response = client.post(
        '/api/community/groups',
        json={'room_name': 'Nile walks', 'description': 'Evening walks.', 'privacy': 'open'},
        headers=auth(user)
    )

    assert response.status_code == 201
    room_id = response.get_json()['data']['room_id']
    row = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert row['kind'] == 'group'


def test_a_support_thread_is_a_support_room():
    make_user('nour')

    room = main.support_room_for('nour')

    row = main.mongo.db.custom_rooms.find_one({'room_id': room})
    assert row['kind'] == 'support'


def test_the_backfill_names_the_rooms_that_predate_the_kind():
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'old_support', 'members': ['support', 'x'],
        'is_support': True, 'created_at': main.utc_now()
    })
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'old_dm', 'members': ['a', 'b'],
        'is_group': True, 'created_at': main.utc_now()
    })
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'old_group', 'members': ['a', 'b', 'c'],
        'is_group': True, 'privacy': 'private', 'created_at': main.utc_now()
    })

    main.backfill_room_kinds()

    kinds = {}
    for row in main.mongo.db.custom_rooms.find({
        'room_id': {'$in': ['old_support', 'old_dm', 'old_group']}
    }):
        kinds[row['room_id']] = row['kind']

    assert kinds == {
        'old_support': 'support',
        'old_dm': 'dm',
        'old_group': 'group'
    }


def test_a_direct_chat_stays_out_of_the_groups_list(client):
    admin = make_user('boss', role='admin')
    make_user('nour')
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'the_dm', 'room_name': 'Chat with nour',
        'members': ['a', 'b'], 'kind': 'dm', 'is_private': True,
        'created_at': main.utc_now()
    })
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'the_group', 'room_name': 'Nile walks',
        'members': ['a', 'b', 'c'], 'kind': 'group', 'privacy': 'private',
        'created_at': main.utc_now()
    })

    response = client.get('/api/admin/groups', headers=auth(admin))

    assert response.status_code == 200
    assert [row['room_id'] for row in response.get_json()['groups']] == ['the_group']
