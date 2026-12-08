"""Feed pagination: pages must not repeat a post and must not skip one.

The feed is read with `before=<created_at of the last row on this page>`, so
the risk is two posts written in the same millisecond: a plain `created_at <`
cursor would drop the second one for good. This pins the cursor against that.
"""

from conftest import auth, main, make_user


def write(client, user, count):
    for i in range(count):
        response = client.post(
            '/api/community/posts',
            json={'kind': 'post', 'title': 'Post %d' % i, 'body': 'Body %d' % i},
            headers=auth(user),
        )
        assert response.status_code in (200, 201), response.get_json()


def page(client, user, **params):
    response = client.get(
        '/api/community/posts',
        query_string=dict({'limit': 10}, **params),
        headers=auth(user),
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_pages_do_not_repeat_or_skip(client):
    user = make_user('writer')
    write(client, user, 25)

    collected = []
    rows = page(client, user)
    assert len(rows) == 10
    collected += [row['post_id'] for row in rows]

    rows = page(client, user, before=rows[-1]['created_at'], before_id=rows[-1]['post_id'])
    collected += [row['post_id'] for row in rows]

    rows = page(client, user, before=rows[-1]['created_at'], before_id=rows[-1]['post_id']) if rows else []
    collected += [row['post_id'] for row in rows]

    assert len(collected) == len(set(collected)), 'a page repeated a post'
    assert len(collected) == 25, 'pages reached %d of 25 posts' % len(collected)


def test_limit_is_capped(client):
    user = make_user('reader')
    write(client, user, 3)

    rows = page(client, user, limit=500)

    assert len(rows) <= 50


def test_posts_written_in_the_same_millisecond_are_still_reachable(client):
    """Real Mongo stores milliseconds, so a burst can share one timestamp."""
    user = make_user('burst')
    write(client, user, 25)

    same = main.utc_now().replace(microsecond=0)
    main.mongo.db.community_posts.update_many(
        {'username': 'burst'}, {'$set': {'created_at': same}}
    )

    collected = []
    rows = page(client, user)
    collected += [row['post_id'] for row in rows]

    for _ in range(3):
        if not rows:
            break
        rows = page(client, user, before=rows[-1]['created_at'], before_id=rows[-1]['post_id'])
        collected += [row['post_id'] for row in rows]

    assert len(collected) == len(set(collected)), 'a page repeated a post'
    assert len(collected) == 25, 'pages reached %d of 25 posts written in one millisecond' % len(collected)


def test_feed_pages_through_a_millisecond_burst(client):
    """The page the browser reads is /api/community/feed, so pin it there too."""
    user = make_user('feeder')
    write(client, user, 25)

    same = main.utc_now().replace(microsecond=0)
    main.mongo.db.community_posts.update_many(
        {'username': 'feeder'}, {'$set': {'created_at': same}}
    )

    def feed(**params):
        response = client.get(
            '/api/community/feed',
            query_string=dict({'scope': 'everyone', 'limit': 10}, **params),
            headers=auth(user),
        )
        assert response.status_code == 200, response.get_json()
        return response.get_json()['data']

    collected = []
    rows = feed()
    collected += [row['post_id'] for row in rows]

    for _ in range(3):
        if not rows:
            break
        rows = feed(before=rows[-1]['created_at'], before_id=rows[-1]['post_id'])
        collected += [row['post_id'] for row in rows]

    assert len(collected) == len(set(collected)), 'a page repeated a post'
    assert len(collected) == 25, 'feed pages reached %d of 25' % len(collected)
