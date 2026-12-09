"""The admin desk: reviewing comments, setting what the community pays for,
and taking a group down."""

import pytest

from conftest import auth, main, make_user


def comment_rows(client, user, query=''):
    response = client.get('/api/admin/comments' + query, headers=auth(user))
    return response


def seed_post_and_comment(author='nour', commenter='hala', body='Lovely place.'):
    post = main.mongo.db.community_posts.insert_one({
        'username': author,
        'kind': 'post',
        'body': 'Sunset over the Nile.',
        'comment_count': 1,
        'created_at': main.utc_now()
    })
    comment = main.mongo.db.community_post_comments.insert_one({
        'post_id': str(post.inserted_id),
        'username': commenter,
        'body': body,
        'created_at': main.utc_now()
    })
    return str(post.inserted_id), str(comment.inserted_id)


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


def test_a_regular_member_cannot_read_the_comment_queue(client):
    user = make_user('nour')

    assert comment_rows(client, user).status_code == 403


def test_a_moderator_reads_the_comment_queue(client):
    moderator = make_user('mod', role='moderator')
    seed_post_and_comment()

    response = comment_rows(client, moderator)

    assert response.status_code == 200
    rows = response.get_json()['comments']
    assert rows and rows[0]['author'] == 'hala'
    assert rows[0]['post_excerpt'] == 'Sunset over the Nile.'


def test_the_comment_queue_searches(client):
    moderator = make_user('mod', role='moderator')
    seed_post_and_comment(body='The temple opens at six.')

    found = comment_rows(client, moderator, '?q=temple').get_json()['comments']
    missing = comment_rows(client, moderator, '?q=airport').get_json()['comments']

    assert len(found) == 1
    assert missing == []


def test_a_moderator_takes_a_comment_down_on_the_record(client):
    moderator = make_user('mod', role='moderator')
    post_id, comment_id = seed_post_and_comment()

    response = client.post(
        '/api/admin/comments/' + comment_id + '/delete',
        json={'reason': 'abuse'},
        headers=auth(moderator)
    )

    assert response.status_code == 200
    assert main.mongo.db.community_post_comments.find_one(
        {'_id': main.safe_object_id(comment_id)}
    ) is None

    post = main.mongo.db.community_posts.find_one({'_id': main.safe_object_id(post_id)})
    assert post['comment_count'] == 0

    log = main.mongo.db[main.MODERATION_LOG_COLLECTION].find_one({'action': 'comment.delete'})
    assert log and log['reason'] == 'abuse'

    audited = main.mongo.db[main.AUDIT_COLLECTION].find_one({'action': 'comment.delete'})
    assert audited


def test_deleting_a_comment_that_is_not_there_is_a_404(client):
    moderator = make_user('mod', role='moderator')

    response = client.post(
        '/api/admin/comments/6b186a810ba7694a329190a7/delete',
        json={},
        headers=auth(moderator)
    )

    assert response.status_code == 404


def test_the_points_rules_start_from_the_defaults(client):
    admin = make_user('boss', role='super_admin')

    body = client.get('/api/admin/xp', headers=auth(admin)).get_json()

    assert body['rules']['post'] == main.POINTS_PER_POST
    assert len(body['rules']['levels']) >= 2
    assert body['rules']['levels'][0]['points'] == 0


def test_a_bad_rule_is_refused(client):
    admin = make_user('boss', role='super_admin')

    negative = client.post('/api/admin/xp', json={'post': -1}, headers=auth(admin))
    words = client.post('/api/admin/xp', json={'post': 'five'}, headers=auth(admin))

    assert negative.status_code == 400
    assert words.status_code == 400


def test_levels_have_to_climb(client):
    admin = make_user('boss', role='super_admin')

    response = client.post(
        '/api/admin/xp',
        json={'levels': [{'name': 'One', 'points': 10}, {'name': 'Two', 'points': 5}]},
        headers=auth(admin)
    )

    assert response.status_code == 400
    assert response.get_json()['field'] == 'levels'


def test_a_changed_rule_changes_the_leaderboard(client):
    admin = make_user('boss', role='super_admin')
    user = make_user('nour')

    main.mongo.db.community_posts.insert_one({
        'username': 'nour',
        'kind': 'post',
        'body': 'A post worth points.',
        'created_at': main.utc_now()
    })

    before = client.get('/api/community/leaderboard', headers=auth(user)).get_json()
    assert before['rules']['post'] == main.POINTS_PER_POST

    assert client.post('/api/admin/xp', json={'post': 9}, headers=auth(admin)).status_code == 200

    after = client.get('/api/community/leaderboard', headers=auth(user)).get_json()

    assert after['rules']['post'] == 9
    mine = [row for row in after['data'] if row['username'] == 'nour'][0]
    assert mine['points'] == 9


def test_a_level_is_the_last_floor_passed():
    rules = main.xp_rules()

    assert main.xp_level(0, rules) == rules['levels'][0]['name']
    assert main.xp_level(10 ** 9, rules) == rules['levels'][-1]['name']


def test_only_an_admin_takes_a_group_down(client):
    admin = make_user('boss', role='super_admin')
    moderator = make_user('mod', role='moderator')
    room_id = seed_group()

    refused = client.post(
        '/api/admin/groups/' + room_id + '/hidden',
        json={'hidden': True},
        headers=auth(moderator)
    )

    assert refused.status_code == 403

    response = client.post(
        '/api/admin/groups/' + room_id + '/hidden',
        json={'hidden': True, 'reason': 'spam'},
        headers=auth(admin)
    )

    assert response.status_code == 200

    row = main.mongo.db.custom_rooms.find_one({'room_id': room_id})
    assert row['hidden'] is True
    assert row['is_public'] is False

    listed = client.get('/api/admin/groups', headers=auth(admin)).get_json()['groups']
    mine = [group for group in listed if group['room_id'] == room_id][0]
    assert mine['hidden'] is True

    audited = main.mongo.db[main.AUDIT_COLLECTION].find_one({'action': 'groups.hide'})
    assert audited
