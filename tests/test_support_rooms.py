"""Support threads: one per person, none left behind by a closed account, and
never shown as a group in the admin list."""

from conftest import auth, main, make_user


def seed_group(room_id='grp_one', creator='nour'):
    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': 'Aswan by night',
        'creator': creator,
        'members': [creator],
        'kind': 'group',
        'is_group': True,
        'is_public': True,
        'created_at': main.utc_now()
    })
    return room_id


def test_the_groups_list_holds_groups_only(client):
    admin = make_user('boss', role='super_admin')
    seed_group()
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'support_abc123',
        'room_name': main.SUPPORT_NAME,
        'creator': main.SUPPORT_USERNAME,
        'members': [main.SUPPORT_USERNAME, 'nour'],
        'is_private': True,
        'is_support': True,
        'created_at': main.utc_now()
    })
    main.mongo.db.custom_rooms.insert_one({
        'room_id': 'room_dm',
        'room_name': 'Chat with nour',
        'creator': 'nour',
        'members': ['nour', 'hala'],
        'is_private': True,
        'created_at': main.utc_now()
    })

    response = client.get('/api/admin/groups', headers=auth(admin))

    assert response.status_code == 200
    rows = response.get_json()['groups']
    assert [row['room_id'] for row in rows] == ['grp_one']


def test_one_support_thread_per_person():
    make_user('nour')

    first = main.support_room_for('nour')
    second = main.support_room_for('nour')

    assert first == second
    assert main.mongo.db.custom_rooms.count_documents({
        'is_support': True,
        'members': 'nour'
    }) == 1


def test_a_closed_account_takes_its_empty_support_thread(client):
    make_user('nour')
    room = main.support_room_for('nour')
    assert main.mongo.db.custom_rooms.count_documents({'room_id': room}) == 1

    user = main.mongo.db.users.find_one({'username': 'nour'})
    removed = main.purge_account(user)

    assert removed['support_thread'] == 1
    assert main.mongo.db.custom_rooms.count_documents({'room_id': room}) == 0


def test_a_support_thread_with_words_stays(client):
    make_user('nour')
    room = main.support_room_for('nour')
    main.mongo.db.community_messages.insert_one({
        'room': room,
        'username': main.SUPPORT_USERNAME,
        'message': 'We are on it.',
        'created_at': main.utc_now()
    })

    user = main.mongo.db.users.find_one({'username': 'nour'})
    removed = main.purge_account(user)

    row = main.mongo.db.custom_rooms.find_one({'room_id': room})
    assert removed['support_thread'] == 0
    assert row is not None
    assert 'nour' not in (row.get('members') or [])


def test_cleanup_takes_only_empty_threads_of_gone_people(client):
    admin = make_user('boss', role='super_admin')
    make_user('ghost')
    make_user('nour')
    make_user('hala')

    gone = main.support_room_for('ghost')
    alive = main.support_room_for('nour')
    with_words = main.support_room_for('hala')

    main.mongo.db.users.delete_one({'username': 'ghost'})
    main.mongo.db.users.delete_one({'username': 'hala'})
    main.mongo.db.community_messages.insert_one({
        'room': with_words,
        'username': main.SUPPORT_USERNAME,
        'message': 'Hello.',
        'created_at': main.utc_now()
    })

    dry = client.post(
        '/api/admin/support/threads/cleanup',
        json={'dry_run': True},
        headers=auth(admin)
    ).get_json()

    assert dry['dry_run'] is True
    assert gone in dry['rooms']
    assert main.mongo.db.custom_rooms.count_documents({'room_id': gone}) == 1

    done = client.post(
        '/api/admin/support/threads/cleanup',
        json={},
        headers=auth(admin)
    ).get_json()

    assert done['removed'] == len(done['rooms'])
    assert main.mongo.db.custom_rooms.count_documents({'room_id': gone}) == 0
    assert main.mongo.db.custom_rooms.count_documents({'room_id': alive}) == 1
    assert main.mongo.db.custom_rooms.count_documents({'room_id': with_words}) == 1


def test_a_regular_member_cannot_run_the_cleanup(client):
    user = make_user('nour')

    response = client.post(
        '/api/admin/support/threads/cleanup',
        json={},
        headers=auth(user)
    )

    assert response.status_code == 403
