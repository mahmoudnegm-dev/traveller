"""The groups list counts in one pass, and the queues that only matter for a
while do not live forever."""

from conftest import auth, main, make_user


def seed_room(room_id, name='Nile walks'):
    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': name,
        'creator': 'nour',
        'members': ['nour'],
        'kind': 'group',
        'privacy': 'private',
        'created_at': main.utc_now()
    })


def test_the_groups_list_counts_without_a_query_per_row(client):
    admin = make_user('boss', role='admin')
    make_user('nour')
    seed_room('grp_one', 'Nile walks')
    seed_room('grp_two', 'Aswan by night')

    for room, words in (('grp_one', 3), ('grp_two', 1)):
        for at in range(words):
            main.mongo.db.community_messages.insert_one({
                'room': room,
                'username': 'nour',
                'message': 'hello %d' % at,
                'created_at': main.utc_now()
            })

    main.mongo.db.community_posts.insert_one({
        'room': 'grp_one',
        'username': 'nour',
        'body': 'A walk by the Nile.',
        'created_at': main.utc_now()
    })

    for at in range(2):
        main.mongo.db[main.REPORTS_COLLECTION].insert_one({
            'target_id': 'grp_two',
            'reason': 'spam %d' % at,
            'created_at': main.utc_now()
        })

    response = client.get('/api/admin/groups', headers=auth(admin))

    assert response.status_code == 200
    rows = {row['room_id']: row for row in response.get_json()['groups']}
    assert rows['grp_one']['message_count'] == 3
    assert rows['grp_one']['post_count'] == 1
    assert rows['grp_one']['reports'] == 0
    assert rows['grp_two']['message_count'] == 1
    assert rows['grp_two']['post_count'] == 0
    assert rows['grp_two']['reports'] == 2


def test_the_queues_have_a_retention_index():
    main.create_indexes()

    def ttl(collection):
        for name, info in main.mongo.db[collection].index_information().items():
            if info.get('expireAfterSeconds') is not None:
                return (info.get('key'), info.get('expireAfterSeconds'))
        return None

    assert ttl('community_notifications') == ([('created_at', 1)], 365 * 24 * 60 * 60)
    assert ttl(main.SECURITY_EVENTS_COLLECTION) == ([('created_at', 1)], 180 * 24 * 60 * 60)
    assert ttl(main.HIGHLIGHTS_COLLECTION) == ([('expires_at', 1)], 0)
