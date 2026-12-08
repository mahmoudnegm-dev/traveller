"""Discovery: one query returns the people and the posts that match it.

What is pinned here:

1. A word finds a member by name and a post by its text, in one request.
2. The accounts the members list hides (left, banned) are hidden here too.
3. A post hidden by moderation is not returned to somebody else.
4. The query is plain text: regular expression characters are not a pattern.
5. Nothing is returned without a signed-in account.
"""

from conftest import auth, main, make_user


def discover(client, user, q, **params):
    return client.get(
        '/api/community/discover',
        query_string={'q': q, **params},
        headers=auth(user) if user else {}
    )


def write_post(client, user, title, body):
    response = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'title': title, 'body': body},
        headers=auth(user)
    )
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()


def test_needs_an_account(client):
    assert discover(client, None, 'alex').status_code == 401


def test_short_query_is_answered_empty(client):
    user = make_user('reader')
    body = discover(client, user, 'a').get_json()
    assert body['people'] == []
    assert body['posts'] == []


def test_finds_member_by_name(client):
    user = make_user('reader')
    make_user('alexandria_fan')
    make_user('someone_else')

    body = discover(client, user, 'ALEX').get_json()

    names = [row['username'] for row in body['people']]
    assert 'alexandria_fan' in names
    assert 'someone_else' not in names
    assert body['people_count'] == len(body['people'])


def test_finds_post_by_body(client):
    user = make_user('reader')
    write_post(client, user, 'A weekend in Dahab', 'The blue hole is worth the drive.')

    body = discover(client, user, 'blue hole').get_json()

    titles = [row['title'] for row in body['posts']]
    assert 'A weekend in Dahab' in titles


def test_hidden_and_gone_accounts_are_left_out(client):
    user = make_user('reader')
    make_user('banned_one')
    left = make_user('left_one')

    main.mongo.db.users.update_one(
        {'username': 'banned_one'}, {'$set': {'banned': True}}
    )
    main.mongo.db.users.update_one(
        {'username': 'left_one'}, {'$set': {'community_left': True}}
    )

    names = [row['username'] for row in discover(client, user, 'one').get_json()['people']]

    assert 'banned_one' not in names
    assert 'left_one' not in names
    assert left['username'] == 'left_one'


def test_hidden_post_is_not_returned_to_others(client):
    author = make_user('writer')
    reader = make_user('reader')
    write_post(client, author, 'Hidden words', 'This line mentions penguins.')

    main.mongo.db.community_posts.update_one(
        {'title': 'Hidden words'}, {'$set': {'hidden': True}}
    )

    titles = [row['title'] for row in discover(client, reader, 'penguins').get_json()['posts']]
    assert 'Hidden words' not in titles

    own = [row['title'] for row in discover(client, author, 'penguins').get_json()['posts']]
    assert 'Hidden words' in own


def test_query_is_plain_text(client):
    user = make_user('reader')
    write_post(client, user, 'Alpha beta', 'Nothing special here.')

    body = discover(client, user, 'a.*b').get_json()

    assert body['posts'] == []
