"""A member's card, their feed, and the highlights they keep.

Three rules are pinned here.

1. A profile card is counts and follow state, read from the rows that already
   exist: no counter is copied onto the account.
2. The feed can be narrowed to one author, and a hidden post stays out of a
   stranger's copy of that feed.
3. A highlight holds ids of the owner's own stories. It copies nothing, so a
   story that is deleted stops appearing in it.
"""

from conftest import auth, main, make_user

MISSING_ID = '507f1f77bcf86cd799439011'


def write_post(client, user, body='some text', kind='post', title='A title'):
    payload = {'kind': kind, 'body': body}

    if title is not None:
        payload['title'] = title

    response = client.post(
        '/api/community/posts', json=payload, headers=auth(user)
    )

    assert response.status_code == 201, response.get_json()

    return response.get_json()['data']['post_id']


def write_story(client, user, body='a day out'):
    return write_post(client, user, body=body, kind='story', title=None)


def make_admin():
    return make_user('boss', role='admin')


def make_premium(user):
    """A highlight is built from more than one story a day.

    A free account posts one story a day, so the tests about highlights put
    their author on Premium rather than testing the story allowance twice.
    """
    main.mongo.db.users.update_one(
        {'username': user['username']},
        {'$set': {
            'tier': 'premium',
            'tier_since': main.utc_now(),
            'tier_source': 'manual',
            'tier_ends_at': None
        }}
    )

    return user


def highlights(client, user, username=None):
    response = client.get(
        '/api/community/highlights/%s' % (username or user['username']),
        headers=auth(user)
    )

    assert response.status_code == 200, response.get_json()

    return response.get_json()


# ------------------------------------------------------------------ the card

def test_a_profile_card_carries_counts_and_follows(client):
    mona = make_user('mona')
    sam = make_user('sam')

    write_post(client, mona)
    write_post(client, mona, body='a second post')

    assert client.post(
        '/api/community/follow/mona', headers=auth(sam)
    ).status_code in (200, 201)

    response = client.get('/api/community/users/mona', headers=auth(sam))

    assert response.status_code == 200

    body = response.get_json()

    assert body['status'] == 'success'
    assert body['username'] == 'mona'
    assert body['profile_pic']
    assert body['verified'] is False
    assert body['joined_at']
    assert body['counts'] == {'posts': 2, 'followers': 1, 'following': 0}
    assert body['you_follow'] is True
    assert body['follows_you'] is False

    mine = client.get('/api/community/users/mona', headers=auth(mona)).get_json()

    # Nobody follows themselves, so the card says so rather than inventing it.
    assert mine['you_follow'] is False
    assert mine['follows_you'] is False


def test_a_verified_account_says_so_on_the_card(client):
    mona = make_user('mona')
    sam = make_user('sam')

    main.mongo.db.users.update_one(
        {'_id': mona['_id']},
        {'$set': {'verified': True}}
    )

    assert client.get(
        '/api/community/users/mona', headers=auth(sam)
    ).get_json()['verified'] is True


def test_an_unknown_profile_is_404(client):
    me = make_user('me')

    assert client.get(
        '/api/community/users/nobody', headers=auth(me)
    ).status_code == 404


# ------------------------------------------------------------------ the author feed

def test_the_feed_can_be_narrowed_to_one_author(client):
    mona = make_user('mona')
    sam = make_user('sam')
    me = make_user('me')

    first = write_post(client, mona, body='mona one')
    write_post(client, mona, body='mona two')
    write_post(client, sam, body='sam one')

    response = client.get(
        '/api/community/feed?author=mona', headers=auth(me)
    )

    assert response.status_code == 200

    body = response.get_json()

    assert body['count'] == 2
    assert {row['author']['username'] for row in body['data']} == {'mona'}

    # Same paging as the whole feed: one page, then older than the last one.
    page = client.get(
        '/api/community/feed?author=mona&limit=1', headers=auth(me)
    ).get_json()

    assert page['count'] == 1
    assert page['data'][0]['post_id'] != first

    older = client.get(
        '/api/community/feed?author=mona&before=%s' % page['data'][0]['created_at'],
        headers=auth(me)
    ).get_json()

    assert [row['post_id'] for row in older['data']] == [first]


def test_an_author_feed_hides_a_hidden_post_from_strangers_only(client):
    mona = make_user('mona')
    sam = make_user('sam')
    boss = make_admin()

    post_id = write_post(client, mona)

    assert client.post(
        '/api/admin/posts/%s/hide' % post_id,
        json={'hidden': True},
        headers=auth(boss)
    ).status_code == 200

    stranger = client.get(
        '/api/community/feed?author=mona', headers=auth(sam)
    ).get_json()

    assert stranger['count'] == 0

    own = client.get(
        '/api/community/feed?author=mona', headers=auth(mona)
    ).get_json()

    assert [row['post_id'] for row in own['data']] == [post_id]

    admin_view = client.get(
        '/api/community/feed?author=mona', headers=auth(boss)
    ).get_json()

    assert [row['post_id'] for row in admin_view['data']] == [post_id]


# ------------------------------------------------------------------ highlights

def test_a_highlight_groups_my_own_stories(client):
    mona = make_premium(make_user('mona'))
    sam = make_user('sam')

    one = write_story(client, mona, body='the nile at dawn')
    two = write_story(client, mona, body='a night in aswan')

    response = client.post(
        '/api/community/highlights',
        json={'title': 'Aswan', 'story_ids': [one, two]},
        headers=auth(mona)
    )

    assert response.status_code == 201

    created = response.get_json()

    assert created['count'] == 2
    assert created['title'] == 'Aswan'

    strip = highlights(client, sam, 'mona')

    assert isinstance(strip, list)
    assert len(strip) == 1

    item = strip[0]

    assert item['highlight_id'] == created['highlight_id']
    assert item['title'] == 'Aswan'
    assert item['count'] == 2
    assert item['cover_url'] is None
    assert [story['post_id'] for story in item['stories']] == [one, two]
    assert item['stories'][0]['author']['username'] == 'mona'


def test_a_highlight_needs_a_title_and_my_own_stories(client):
    mona = make_user('mona')
    sam = make_user('sam')

    mine = write_story(client, mona)
    theirs = write_story(client, sam)
    plain = write_post(client, mona)

    headers = auth(mona)

    assert client.post(
        '/api/community/highlights',
        json={'story_ids': [mine]},
        headers=headers
    ).status_code == 400

    assert client.post(
        '/api/community/highlights',
        json={'title': '   ', 'story_ids': [mine]},
        headers=headers
    ).status_code == 400

    assert client.post(
        '/api/community/highlights',
        json={'title': 'x' * 41, 'story_ids': [mine]},
        headers=headers
    ).status_code == 400

    assert client.post(
        '/api/community/highlights',
        json={'title': 'Mine', 'story_ids': []},
        headers=headers
    ).status_code == 400

    assert client.post(
        '/api/community/highlights',
        json={'title': 'Mine', 'story_ids': [theirs]},
        headers=headers
    ).status_code == 400

    assert client.post(
        '/api/community/highlights',
        json={'title': 'Mine', 'story_ids': [plain]},
        headers=headers
    ).status_code == 400

    assert client.post(
        '/api/community/highlights',
        json={'title': 'Mine', 'story_ids': [MISSING_ID]},
        headers=headers
    ).status_code == 400

    assert main.mongo.db.community_highlights.count_documents({}) == 0


def test_a_highlight_can_hold_one_story_twice(client):
    mona = make_user('mona')

    story_id = write_story(client, mona)

    response = client.post(
        '/api/community/highlights',
        json={'title': 'Again', 'story_ids': [story_id, story_id]},
        headers=auth(mona)
    )

    assert response.status_code == 201
    assert response.get_json()['count'] == 1


def test_highlights_are_newest_first(client):
    mona = make_premium(make_user('mona'))

    one = write_story(client, mona)
    two = write_story(client, mona)

    first = client.post(
        '/api/community/highlights',
        json={'title': 'First', 'story_ids': [one]},
        headers=auth(mona)
    ).get_json()['highlight_id']

    second = client.post(
        '/api/community/highlights',
        json={'title': 'Second', 'story_ids': [two]},
        headers=auth(mona)
    ).get_json()['highlight_id']

    strip = highlights(client, mona)

    assert [item['highlight_id'] for item in strip] == [second, first]


def test_only_the_owner_deletes_a_highlight(client):
    mona = make_user('mona')
    sam = make_user('sam')

    story_id = write_story(client, mona)

    highlight_id = client.post(
        '/api/community/highlights',
        json={'title': 'Mine', 'story_ids': [story_id]},
        headers=auth(mona)
    ).get_json()['highlight_id']

    assert client.delete(
        '/api/community/highlights/%s' % highlight_id, headers=auth(sam)
    ).status_code == 403

    assert client.delete(
        '/api/community/highlights/%s' % highlight_id, headers=auth(mona)
    ).status_code == 200

    assert client.delete(
        '/api/community/highlights/%s' % highlight_id, headers=auth(mona)
    ).status_code == 404

    assert highlights(client, mona) == []


def test_a_deleted_story_drops_out_of_the_highlight(client):
    mona = make_premium(make_user('mona'))

    kept = write_story(client, mona, body='kept')
    gone = write_story(client, mona, body='gone')

    client.post(
        '/api/community/highlights',
        json={'title': 'Trip', 'story_ids': [kept, gone]},
        headers=auth(mona)
    )

    assert client.delete(
        '/api/community/posts/%s' % gone, headers=auth(mona)
    ).status_code == 200

    strip = highlights(client, mona)

    assert len(strip) == 1
    assert strip[0]['count'] == 1
    assert [story['post_id'] for story in strip[0]['stories']] == [kept]


def test_a_highlight_of_nothing_but_deleted_stories_drops_out(client):
    mona = make_user('mona')

    only = write_story(client, mona)

    client.post(
        '/api/community/highlights',
        json={'title': 'Gone', 'story_ids': [only]},
        headers=auth(mona)
    )

    assert client.delete(
        '/api/community/posts/%s' % only, headers=auth(mona)
    ).status_code == 200

    assert highlights(client, mona) == []
