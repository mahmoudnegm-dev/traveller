"""Reposts: a real share with attribution, once each, and privacy kept.

A repost puts someone else's post in your own timeline. It has to say whose
post it was, it must not count as a post you wrote, it must not let a post
from a private group reach the public feed, and the same post cannot be
shared twice by the same person.
"""

from conftest import auth, main, make_user


def new_post(client, user, title='A post', room=None):
    response = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'title': title, 'body': 'Body of ' + title},
        headers=auth(user),
    )
    assert response.status_code in (200, 201), response.get_json()
    post_id = response.get_json()['data']['post_id']
    if room:
        main.mongo.db.community_posts.update_one(
            {'_id': main.mongo.db.community_posts.find_one({'username': user['username'], 'title': title})['_id']},
            {'$set': {'room': room}},
        )
    return post_id


def feed(client, user, limit=20):
    response = client.get('/api/community/posts', query_string={'limit': limit}, headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_repost_lands_in_the_timeline_with_attribution_and_a_counter(client):
    alice = make_user('alice_r')
    bob = make_user('bob_r')
    post_id = new_post(client, alice, 'Sunset over Luxor')

    response = client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob))
    assert response.status_code == 201, response.get_json()
    data = response.get_json()['data']
    assert data['kind'] == 'repost'
    assert data['title'] == 'Sunset over Luxor'
    assert data['author']['username'] == 'bob_r'
    assert data['original']['post_id'] == post_id
    assert data['original']['author'] == 'alice_r'

    rows = feed(client, bob)
    reposts = [row for row in rows if row['kind'] == 'repost']
    assert len(reposts) == 1
    assert reposts[0]['original']['author'] == 'alice_r'

    original = main.mongo.db.community_posts.find_one({'title': 'Sunset over Luxor', 'kind': 'post'})
    assert original['repost_count'] == 1


def test_the_same_post_cannot_be_reposted_twice(client):
    alice = make_user('alice_r2')
    bob = make_user('bob_r2')
    post_id = new_post(client, alice, 'Nile cruise')

    first = client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob))
    assert first.status_code == 201

    second = client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob))
    assert second.status_code == 409, second.get_json()
    assert 'already reposted' in second.get_json()['message']

    original = main.mongo.db.community_posts.find_one({'title': 'Nile cruise', 'kind': 'post'})
    assert original['repost_count'] == 1


def test_a_post_from_a_private_group_stays_in_its_group(client):
    alice = make_user('alice_r3')
    bob = make_user('bob_r3')
    post_id = new_post(client, alice, 'Group only', room='room-private-1')

    response = client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob))
    assert response.status_code == 403, response.get_json()
    assert 'private group' in response.get_json()['message']
    assert not [row for row in feed(client, bob) if row['kind'] == 'repost']


def test_a_repost_of_a_repost_points_at_the_original(client):
    alice = make_user('alice_r4')
    bob = make_user('bob_r4')
    carol = make_user('carol_r4')
    post_id = new_post(client, alice, 'Alexandria library')

    repost = client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob))
    assert repost.status_code == 201
    repost_id = repost.get_json()['data']['post_id']

    response = client.post('/api/community/posts/%s/repost' % repost_id, headers=auth(carol))
    assert response.status_code == 400, response.get_json()


def test_a_hidden_post_cannot_be_reposted(client):
    alice = make_user('alice_r5')
    bob = make_user('bob_r5')
    post_id = new_post(client, alice, 'Taken down')
    main.mongo.db.community_posts.update_one(
        {'_id': main.mongo.db.community_posts.find_one({'title': 'Taken down', 'kind': 'post'})['_id']},
        {'$set': {'hidden': True}},
    )

    response = client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob))
    assert response.status_code == 404, response.get_json()


def test_a_repost_is_not_a_post_you_wrote(client):
    alice = make_user('alice_r6')
    bob = make_user('bob_r6')
    post_id = new_post(client, alice, 'Sharm reef')

    assert client.post('/api/community/posts/%s/repost' % post_id, headers=auth(bob)).status_code == 201

    board = client.get('/api/community/leaderboard', headers=auth(bob))
    assert board.status_code == 200
    row = board.get_json()['me']
    assert row['posts'] == 0
