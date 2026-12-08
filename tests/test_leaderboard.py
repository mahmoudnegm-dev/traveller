"""The leaderboard counts what people did, and it is the record that decides."""

from bson import ObjectId

from conftest import auth, main, make_user


def post(client, user, body='a tip from the road'):
    response = client.post('/api/community/posts',
                           json={'kind': 'post', 'body': body},
                           headers=auth(user))
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()['data']['post_id']


def comment(client, user, post_id, body='useful, thanks'):
    response = client.post('/api/community/posts/%s/comments' % post_id,
                           json={'body': body},
                           headers=auth(user))
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()['data']['comment_id']


def test_points_come_from_posts_and_comments(client):
    mona = make_user('mona')
    sam = make_user('sam')

    first = post(client, mona)
    post(client, mona)
    comment(client, sam, first)

    body = client.get('/api/community/leaderboard',
                      headers=auth(mona)).get_json()

    rows = {row['username']: row for row in body['data']}
    assert rows['mona']['posts'] == 2
    assert rows['mona']['points'] == 10
    assert rows['sam']['comments'] == 1
    assert rows['sam']['points'] == 2
    # The person with more points leads, and the ranks are dense from one.
    assert body['data'][0]['username'] == 'mona'
    assert body['data'][0]['rank'] == 1
    assert body['data'][1]['rank'] == 2


def test_a_hidden_post_stops_counting(client):
    mona = make_user('mona')

    post_id = post(client, mona)
    assert client.get('/api/community/leaderboard',
                      headers=auth(mona)).get_json()['me']['points'] == 5

    # A post the moderators took down is no longer something to be scored on.
    main.mongo.db.community_posts.update_one(
        {'_id': ObjectId(post_id)}, {'$set': {'hidden': True}})

    mine = client.get('/api/community/leaderboard',
                      headers=auth(mona)).get_json()['me']
    assert mine['points'] == 0
    assert mine['posts'] == 0


def test_your_own_line_is_reported_even_when_you_are_not_on_the_page(client):
    quiet = make_user('quiet')

    body = client.get('/api/community/leaderboard?limit=1',
                      headers=auth(quiet)).get_json()

    assert body['me']['username'] == 'quiet'
    assert body['me']['points'] == 0
    assert body['me']['rank'] is None
