"""The social layer: media on posts, follows, notifications, the feed.

What is pinned here:

1. A post's pictures are files this app holds. A post cannot point at another
   site, cannot point at a file that is gone, and deleting the post takes the
   bytes with it.
2. Following is one row per pair, you cannot follow yourself, and both
   directions of the graph are readable.
3. The feed's "following" scope is computed from the caller's own rows, never
   from the query, so nobody can ask for someone else's feed.
4. Notifications belong to exactly one account: they are written for the
   person something happened to, never for the person who did it, and only
   that account can read or mark them.
"""

import io

from conftest import auth, main, make_user

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


def upload(client, user, name='pic.png'):
    response = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(PNG), name)},
        headers=auth(user),
        content_type='multipart/form-data'
    )

    assert response.status_code in (200, 201), response.get_json()

    return response.get_json()


def post(client, user, body='text', title='A title', media=None, kind='post'):
    payload = {'kind': kind, 'body': body}

    if title is not None:
        payload['title'] = title

    if media is not None:
        payload['media'] = media

    return client.post('/api/community/posts', json=payload, headers=auth(user))


# ------------------------------------------------------------------ media

def test_a_post_can_carry_pictures_this_app_holds(client):
    writer = make_user('writer')

    uploaded = upload(client, writer)

    assert uploaded['file_url'].startswith('/api/community/media/')

    made = post(client, writer, media=[{
        'url': uploaded['file_url'],
        'type': 'image/png',
        'name': 'pic.png',
        'size': len(PNG)
    }])

    assert made.status_code == 201

    data = made.get_json()['data']

    assert len(data['media']) == 1
    assert data['media'][0]['url'] == uploaded['file_url']
    assert data['media'][0]['type'] == 'image/png'

    listed = client.get('/api/community/posts', headers=auth(writer)).get_json()

    assert listed['data'][0]['media'][0]['url'] == uploaded['file_url']

    # The bytes are served by the app's own media route.
    served = client.get(uploaded['file_url'])

    assert served.status_code == 200
    assert served.mimetype == 'image/png'


def test_media_must_be_a_file_this_app_holds(client):
    writer = make_user('writer')

    stranger = post(client, writer, media=[{'url': 'https://example.com/x.png'}])

    assert stranger.status_code == 400
    assert stranger.get_json()['field'] == 'media'
    assert stranger.get_json()['message'] == (
        'Media must be a file uploaded to this community.')

    gone = post(client, writer, media=[{
        'url': '/api/community/media/%s' % main.ObjectId()}])

    assert gone.status_code == 400

    not_a_list = post(client, writer, media='nope')

    assert not_a_list.status_code == 400
    assert not_a_list.get_json()['message'] == 'Media must be a list.'

    too_many = post(client, writer, media=[{
        'url': '/api/community/media/%s' % main.ObjectId()}] * 5)

    assert too_many.status_code == 400
    assert 'at most' in too_many.get_json()['message']

    assert main.mongo.db.community_posts.count_documents({}) == 0


def test_deleting_a_post_takes_its_pictures(client):
    writer = make_user('writer')
    uploaded = upload(client, writer)

    made = post(client, writer, media=[{'url': uploaded['file_url']}]).get_json()['data']

    file_id = main.safe_object_id(uploaded['file_id'])

    assert main.fs.exists(file_id)

    removed = client.delete('/api/community/posts/' + made['post_id'],
                            headers=auth(writer))

    assert removed.status_code == 200
    assert removed.get_json()['data']['media_removed'] == 1
    assert not main.fs.exists(file_id)


# ------------------------------------------------------------------ follows

def test_following_is_one_row_per_pair(client):
    me = make_user('me')
    guide = make_user('guide')

    first = client.post('/api/community/follow/guide', headers=auth(me))

    assert first.status_code == 200
    assert first.get_json() == {
        'status': 'success', 'username': 'guide',
        'following': True, 'followers': 1, 'following_count': 0}

    again = client.post('/api/community/follow/guide', headers=auth(me))

    assert again.status_code == 200
    assert again.get_json()['followers'] == 1
    assert main.mongo.db[main.FOLLOW_COLLECTION].count_documents({}) == 1

    off = client.delete('/api/community/follow/guide', headers=auth(me))

    assert off.status_code == 200
    assert off.get_json()['following'] is False
    assert off.get_json()['followers'] == 0
    assert main.mongo.db[main.FOLLOW_COLLECTION].count_documents({}) == 0


def test_following_yourself_or_a_ghost_is_refused(client):
    me = make_user('me')

    itself = client.post('/api/community/follow/me', headers=auth(me))

    assert itself.status_code == 409
    assert itself.get_json()['message'] == 'You cannot follow yourself.'

    ghost = client.post('/api/community/follow/nobody', headers=auth(me))

    assert ghost.status_code == 404
    assert ghost.get_json()['message'] == 'That member does not exist.'

    assert client.post('/api/community/follow/guide').status_code == 401
    assert main.mongo.db[main.FOLLOW_COLLECTION].count_documents({}) == 0


def test_the_graph_is_readable_both_ways(client):
    me = make_user('me')
    guide = make_user('guide')
    other = make_user('other')

    client.post('/api/community/follow/guide', headers=auth(me))
    client.post('/api/community/follow/guide', headers=auth(other))
    client.post('/api/community/follow/me', headers=auth(guide))

    view = client.get('/api/community/follows/guide', headers=auth(me))

    assert view.status_code == 200

    payload = view.get_json()

    assert payload['followers'] == 2
    assert payload['following_count'] == 1
    assert sorted(payload['followers_list']) == ['me', 'other']
    assert payload['following_list'] == ['me']
    assert payload['you_follow'] is True
    assert payload['follows_you'] is True

    assert client.get('/api/community/follows/guide').status_code == 401


# ------------------------------------------------------------------ the feed

def test_the_following_feed_is_only_the_people_you_follow(client):
    me = make_user('me')
    friend = make_user('friend')
    stranger = make_user('stranger')

    mine = post(client, me, title='mine').get_json()['data']
    theirs = post(client, friend, title='friend').get_json()['data']
    ignored = post(client, stranger, title='stranger').get_json()['data']

    everyone = client.get('/api/community/feed', headers=auth(me)).get_json()

    assert everyone['scope'] == 'everyone'
    assert [row['post_id'] for row in everyone['data']] == [
        ignored['post_id'], theirs['post_id'], mine['post_id']]

    client.post('/api/community/follow/friend', headers=auth(me))

    following = client.get('/api/community/feed?scope=following',
                           headers=auth(me)).get_json()

    assert following['scope'] == 'following'
    assert [row['post_id'] for row in following['data']] == [
        theirs['post_id'], mine['post_id']]

    # And it is the caller's own graph, not a parameter anyone can set.
    theirs_view = client.get('/api/community/feed?scope=following&username=me',
                             headers=auth(stranger)).get_json()

    assert [row['post_id'] for row in theirs_view['data']] == [
        ignored['post_id']]

    assert client.get('/api/community/feed?scope=nope',
                      headers=auth(me)).status_code == 400

    # A guest still reads the public feed - that is what the Community page asks
    # for before anyone signs in - but a personal scope is refused rather than
    # answered with everybody's posts.
    assert client.get('/api/community/feed').status_code == 200
    assert client.get('/api/community/feed?scope=following').status_code == 401
    assert client.get('/api/community/feed?scope=saved').status_code == 401
    assert client.get('/api/community/feed?scope=mine').status_code == 401


# ------------------------------------------------------------------ notifications

def test_a_follow_notifies_the_person_followed(client):
    me = make_user('me')
    guide = make_user('guide')

    client.post('/api/community/follow/guide', headers=auth(me))

    mine = client.get('/api/community/notifications', headers=auth(me)).get_json()

    assert mine['count'] == 0

    theirs = client.get('/api/community/notifications',
                        headers=auth(guide)).get_json()

    assert theirs['unread'] == 1
    assert theirs['data'][0]['kind'] == 'follow'
    assert theirs['data'][0]['actor']['username'] == 'me'
    assert theirs['data'][0]['read'] is False


def test_a_reply_and_a_reaction_notify_the_author_but_never_themselves(client):
    writer = make_user('writer')
    reader = make_user('reader')

    made = post(client, writer).get_json()['data']
    url = '/api/community/posts/%s' % made['post_id']

    client.post(url + '/comments', json={'body': 'a reply'}, headers=auth(reader))
    client.post(url + '/react', json={'reaction': 'love'}, headers=auth(reader))

    # The author's own reply on their own post notifies nobody.
    client.post(url + '/comments', json={'body': 'mine'}, headers=auth(writer))

    mine = client.get('/api/community/notifications',
                      headers=auth(writer)).get_json()

    # A comment on the post is a comment; a reply to a comment is a reply.
    assert [row['kind'] for row in mine['data']] == ['reaction', 'comment']
    assert all(row['actor']['username'] == 'reader' for row in mine['data'])
    assert mine['data'][1]['preview'] == 'a reply'
    assert mine['data'][0]['post_id'] == made['post_id']

    # Taking the reaction off again does not add a third.
    client.post(url + '/react', json={'reaction': 'love'}, headers=auth(reader))

    after = client.get('/api/community/notifications',
                       headers=auth(writer)).get_json()

    assert after['count'] == 2

    assert client.get('/api/community/notifications',
                      headers=auth(reader)).get_json()['count'] == 0


def test_notifications_can_be_marked_read_and_only_by_their_owner(client):
    writer = make_user('writer')
    reader = make_user('reader')
    made = post(client, writer).get_json()['data']

    client.post('/api/community/posts/%s/comments' % made['post_id'],
                json={'body': 'one'}, headers=auth(reader))
    client.post('/api/community/posts/%s/comments' % made['post_id'],
                json={'body': 'two'}, headers=auth(reader))

    listing = client.get('/api/community/notifications',
                         headers=auth(writer)).get_json()

    assert listing['unread'] == 2

    first = listing['data'][0]['notification_id']

    # The reader cannot mark the writer's notifications read.
    stolen = client.post('/api/community/notifications/read',
                         json={'ids': [first]}, headers=auth(reader))

    assert stolen.status_code == 200
    assert stolen.get_json()['marked'] == 0
    assert client.get('/api/community/notifications',
                      headers=auth(writer)).get_json()['unread'] == 2

    marked = client.post('/api/community/notifications/read',
                         json={'ids': [first]}, headers=auth(writer))

    assert marked.get_json()['marked'] == 1
    assert marked.get_json()['unread'] == 1

    cleared = client.post('/api/community/notifications/read',
                          json={'all': True}, headers=auth(writer))

    assert cleared.get_json()['marked'] == 1
    assert cleared.get_json()['unread'] == 0

    empty = client.post('/api/community/notifications/read',
                        json={}, headers=auth(writer))

    assert empty.status_code == 400
    assert empty.get_json()['field'] == 'ids'

    assert client.get('/api/community/notifications').status_code == 401


# ------------------------------------------------------------------ closing an account

def test_closing_an_account_takes_its_social_rows(client):
    leaver = make_user('leaver')
    other = make_user('other')

    uploaded = upload(client, leaver)
    made = post(client, leaver, media=[{'url': uploaded['file_url']}]).get_json()['data']

    client.post('/api/community/follow/other', headers=auth(leaver))
    client.post('/api/community/follow/leaver', headers=auth(other))
    client.post('/api/community/posts/%s/comments' % made['post_id'],
                json={'body': 'reply'}, headers=auth(other))

    removed = client.delete('/api/account', headers=auth(leaver)).get_json()['removed']

    assert removed['follows_made'] == 1
    assert removed['followers_removed'] == 1
    assert removed['posts'] == 1
    assert removed['post_media_files'] == 1
    assert removed['notifications'] >= 1

    assert main.mongo.db[main.FOLLOW_COLLECTION].count_documents({}) == 0
    assert main.mongo.db[main.NOTIFICATION_COLLECTION].count_documents(
        {'user': 'leaver'}) == 0
    assert not main.fs.exists(main.safe_object_id(uploaded['file_id']))
    assert main.mongo.db.users.find_one({'_id': other['_id']}) is not None


# ------------------------------------------------------------------ stories

def test_stories_come_back_in_one_strip_per_person(client):
    guide = make_user('guide')

    # Two stories in one day is Premium; a free account posts one.
    main.mongo.db.users.update_one(
        {'username': 'guide'},
        {'$set': {'tier': 'premium', 'tier_since': main.utc_now(),
                  'tier_source': 'manual', 'tier_ends_at': None}}
    )
    other = make_user('other')
    reader = make_user('reader')

    first = post(client, guide, kind='story', title=None,
                 body='corniche tonight').get_json()['data']
    second = post(client, guide, kind='story', title=None,
                  body='felucca at dawn').get_json()['data']
    third = post(client, other, kind='story', title=None,
                 body='museum day').get_json()['data']

    # A normal post is not a story.
    post(client, guide, title='not a story', body='x')

    view = client.get('/api/community/stories', headers=auth(reader))

    assert view.status_code == 200

    payload = view.get_json()

    assert payload['count'] == 3
    assert [strip['author']['username'] for strip in payload['authors']] == [
        'other', 'guide']
    assert payload['authors'][1]['count'] == 2
    assert [story['post_id'] for story in payload['authors'][1]['stories']] == [
        second['post_id'], first['post_id']]
    assert payload['authors'][1]['latest_at'] == payload['authors'][1]['stories'][0]['created_at']

    one_person = client.get('/api/community/stories?author=guide',
                            headers=auth(reader)).get_json()

    assert one_person['count'] == 2
    assert len(one_person['authors']) == 1

    assert client.get('/api/community/stories').status_code == 401


# ------------------------------------------------------- posts without a title

def test_a_post_needs_no_title_and_gets_one_from_the_first_line(client):
    user = make_user('writer')

    response = client.post('/api/community/posts', json={
        "body": "Sunset over the Nile\nanyone walking the corniche tonight?"
    }, headers=auth(user))

    assert response.status_code == 201

    data = response.get_json()['data']

    assert data['title'] == 'Sunset over the Nile'
    assert data['body'] == "Sunset over the Nile\nanyone walking the corniche tonight?"


def test_a_story_needs_no_title(client):
    user = make_user('writer')

    response = client.post('/api/community/posts', json={
        "kind": "story", "body": "corniche tonight"
    }, headers=auth(user))

    assert response.status_code == 201
    assert response.get_json()['data']['kind'] == 'story'


def test_a_post_with_no_text_at_all_is_still_refused(client):
    user = make_user('writer')

    response = client.post('/api/community/posts', json={"body": "   "},
                           headers=auth(user))

    assert response.status_code == 400
    assert response.get_json()['field'] == 'body'


# --------------------------------------------- feed scopes and post kinds

def test_the_feed_leaves_stories_to_the_strip(client):
    """A story is shown once, in the strip, and not again as a feed card."""

    writer = make_user('storyteller')

    story = post(client, writer, body='a ring, not a card',
                 title=None, kind='story')

    assert story.status_code == 201

    written = post(client, writer, body='a card worth reading')

    assert written.status_code == 201

    feed = client.get('/api/community/feed',
                      headers=auth(writer)).get_json()

    ids = [row['post_id'] for row in feed['data']]

    assert written.get_json()['data']['post_id'] in ids
    assert story.get_json()['data']['post_id'] not in ids

    # The strip still has it, so nothing was lost by leaving it out.
    strip = client.get('/api/community/stories',
                       headers=auth(writer)).get_json()

    assert any(
        row['post_id'] == story.get_json()['data']['post_id']
        for author in strip['authors']
        for row in author['stories']
    )


def test_my_posts_scope_is_the_callers_own_and_nothing_else(client):
    me = make_user('mine_owner')
    other = make_user('mine_other')

    mine = post(client, me, body='mine').get_json()['data']
    theirs = post(client, other, body='theirs').get_json()['data']

    rows = client.get('/api/community/feed?scope=mine',
                      headers=auth(me)).get_json()['data']

    ids = [row['post_id'] for row in rows]

    assert mine['post_id'] in ids
    assert theirs['post_id'] not in ids

    # The scope is the token's, not a parameter's: asking for someone else's
    # name changes nothing.
    snooped = client.get(
        '/api/community/feed?scope=mine&username=mine_other',
        headers=auth(me)
    ).get_json()

    assert [row['post_id'] for row in snooped['data']] == [mine['post_id']]


def test_the_feed_can_be_narrowed_to_one_kind(client):
    writer = make_user('kinds')

    question = post(client, writer, body='Where is the ferry?',
                    kind='question')

    assert question.status_code == 201
    assert question.get_json()['data']['kind'] == 'question'

    plain = post(client, writer, body='Just a note')

    rows = client.get('/api/community/feed?kind=question',
                      headers=auth(writer)).get_json()['data']

    assert [row['post_id'] for row in rows] == [
        question.get_json()['data']['post_id']
    ]
    assert plain.get_json()['data']['post_id'] not in [
        row['post_id'] for row in rows
    ]


def test_every_composer_kind_is_accepted_and_story_is_not_a_feed_kind(client):
    writer = make_user('composer')

    for kind in ('experience', 'recommendation', 'itinerary'):

        made = post(client, writer, body='written as ' + kind, kind=kind)

        assert made.status_code == 201, kind
        assert made.get_json()['data']['kind'] == kind

    # A review is about a place the site holds, with a rating: that is the whole
    # point of the kind, so it is written with one rather than as free text.
    place_id = main.places_index()['places'][0]['id']

    bare = post(client, writer, body='no place, no stars', kind='review')

    assert bare.status_code == 400
    assert bare.get_json()['field'] == 'place_id'

    reviewed = client.post('/api/community/posts', headers=auth(writer), json={
        'kind': 'review', 'body': 'a proper review', 'title': 'Aswan',
        'place_id': place_id, 'rating': 5
    })

    assert reviewed.status_code == 201
    assert reviewed.get_json()['data']['kind'] == 'review'

    # A tip is advice other people act on, so it stays verified-only.
    assert post(client, writer, body='a tip', kind='tip').status_code == 403

    # The feed filter does not take a story: the strip owns it.
    assert client.get('/api/community/feed?kind=story',
                      headers=auth(writer)).status_code == 400

    # And nothing invents a kind the app never wrote.
    assert post(client, writer, body='x', kind='announcement').status_code == 400
