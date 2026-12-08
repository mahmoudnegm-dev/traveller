"""The forum: posts, replies, stories and tips.

Three rules are pinned here.

1. Stories are open to every signed-in account, tips are not: a tip is advice
   other people act on, so only a verified account may write one, and the
   check happens when the post is written.

2. The badge is read from the account when a post is rendered and never
   copied onto the post. Revoking verification therefore takes the badge off
   every post the person ever wrote, in one move, with no backfill.

3. Everything a person writes belongs to their account, so closing the
   account takes their posts, their replies and their reactions with it, and
   leaves no post claiming replies that are no longer there.
"""

import datetime

from conftest import auth, main, make_user


def post(client, user, body='some text', kind='post', title='A title', **extra):
    payload = {'kind': kind, 'body': body}

    if title is not None:
        payload['title'] = title

    payload.update(extra)

    return client.post('/api/community/posts', json=payload, headers=auth(user))


def make_verified(username, admin='boss'):
    user = make_user(username)
    main.mongo.db.users.update_one(
        {'_id': user['_id']},
        {'$set': {'verified': True,
                  'verification': {'granted_by_username': admin,
                                   'granted_at': main.utc_now(),
                                   'reason': 'ran trips'}}})
    user['verified'] = True
    return user


# ------------------------------------------------------------------ writing

def test_any_signed_in_account_can_post(client):
    writer = make_user('writer')

    response = post(client, writer, body='Luxor at sunrise is worth the alarm',
                    title='Sunrise in Luxor')

    assert response.status_code == 201
    data = response.get_json()['data']

    assert data['kind'] == 'post'
    assert data['title'] == 'Sunrise in Luxor'
    assert data['body'] == 'Luxor at sunrise is worth the alarm'
    assert data['author']['username'] == 'writer'
    assert data['author']['verified'] is False
    assert data['comment_count'] == 0
    assert data['created_at']

    stored = main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(data['post_id'])})

    assert stored['username'] == 'writer'
    # The badge is not copied onto the row.
    assert 'verified' not in stored


def test_writing_needs_a_session_and_real_text(client):
    user = make_user('writer')

    assert client.post('/api/community/posts',
                       json={'body': 'hi', 'title': 'x'}).status_code == 401

    assert post(client, user, body='').status_code == 400
    assert post(client, user, body='ok', kind='announcement').status_code == 400
    assert post(client, user, body='ok', title='x' * 200).status_code == 400
    assert post(client, user, body='x' * 6000).status_code == 400
    # A title is no longer required: the first line of the body becomes one.
    untitled = post(client, user, body='ok', title=None)
    assert untitled.status_code == 201
    assert untitled.get_json()['data']['title'] == 'ok'

    # Only the untitled post above was written; every refusal wrote nothing.
    assert main.mongo.db.community_posts.count_documents({}) == 1


def test_a_story_is_open_to_everyone(client):
    writer = make_user('plain')

    response = post(client, writer, kind='story', title=None,
                    body='walking the corniche tonight')

    assert response.status_code == 201
    assert response.get_json()['data']['kind'] == 'story'


def test_a_tip_needs_a_verified_account(client):
    plain = make_user('plain')
    guide = make_verified('guide')

    refused = post(client, plain, kind='tip', title='Cheap taxis',
                   body='never pay more than 50')

    assert refused.status_code == 403
    payload = refused.get_json()

    assert payload['code'] == 'verified_only'
    assert payload['message'] == 'Only verified accounts can post tips.'
    assert main.mongo.db.community_posts.count_documents({}) == 0

    allowed = post(client, guide, kind='tip', title='Cheap taxis',
                   body='never pay more than 50')

    assert allowed.status_code == 201
    assert allowed.get_json()['data']['kind'] == 'tip'
    assert allowed.get_json()['data']['author']['verified'] is True


# ------------------------------------------------------------------ the badge

def test_the_badge_is_read_live_so_revoking_clears_it_everywhere(client):
    admin_user = make_user('boss', role='admin')
    guide = make_verified('guide')

    made = post(client, guide, kind='tip', title='Ferries', body='take the 6am')

    assert made.status_code == 201
    post_id = made.get_json()['data']['post_id']

    # A second post that must keep the same, live answer.
    post(client, guide, title='Karnak', body='go early')

    listed = client.get('/api/community/posts?kind=tip', headers=auth(admin_user))

    assert listed.get_json()['data'][0]['author']['verified'] is True
    assert listed.get_json()['data'][0]['author']['verification']['reason'] == (
        'ran trips')

    revoked = client.post('/api/admin/users/%s/unverify' % guide['_id'],
                          json={'reason': 'complaint upheld'},
                          headers=auth(admin_user))

    assert revoked.status_code == 200

    listed = client.get('/api/community/posts?kind=tip', headers=auth(admin_user))
    row = listed.get_json()['data'][0]

    assert row['post_id'] == post_id
    assert row['author']['verified'] is False
    assert row['author']['verification'] is None

    every = client.get('/api/community/posts', headers=auth(admin_user))

    assert all(item['author']['verified'] is False
               for item in every.get_json()['data'])

    # And nothing on the rows was ever the source of it.
    for stored in main.mongo.db.community_posts.find({}):
        assert 'verified' not in stored


# ------------------------------------------------------------------ reading

def test_the_list_is_newest_first_and_filters(client):
    writer = make_user('writer')
    other = make_user('other')

    first = post(client, writer, title='one', body='1').get_json()['data']
    second = post(client, other, title='two', body='2').get_json()['data']
    third = post(client, writer, kind='story', title=None,
                 body='3').get_json()['data']

    listed = client.get('/api/community/posts', headers=auth(writer)).get_json()

    assert [row['post_id'] for row in listed['data']] == [
        third['post_id'], second['post_id'], first['post_id']]
    assert listed['count'] == 3

    mine = client.get('/api/community/posts?author=writer',
                      headers=auth(writer)).get_json()

    assert [row['post_id'] for row in mine['data']] == [
        third['post_id'], first['post_id']]

    stories = client.get('/api/community/posts?kind=story',
                         headers=auth(writer)).get_json()

    assert [row['post_id'] for row in stories['data']] == [third['post_id']]

    assert client.get('/api/community/posts?kind=nope',
                      headers=auth(writer)).status_code == 400

    page = client.get('/api/community/posts?limit=1', headers=auth(writer))
    assert len(page.get_json()['data']) == 1

    older = client.get('/api/community/posts?before=%s' % third['created_at'],
                       headers=auth(writer)).get_json()

    assert third['post_id'] not in [row['post_id'] for row in older['data']]


def test_a_hidden_post_is_not_in_the_forum(client):
    writer = make_user('writer')
    reader = make_user('reader')
    made = post(client, writer).get_json()['data']

    main.mongo.db.community_posts.update_one(
        {'_id': main.safe_object_id(made['post_id'])},
        {'$set': {'hidden': True}})

    # Gone for everyone else, still there for the person who wrote it.
    assert client.get('/api/community/posts',
                      headers=auth(reader)).get_json()['data'] == []

    assert client.get('/api/community/posts',
                      headers=auth(writer)).get_json()['data'][0]['post_id'] \
        == made['post_id']


def test_one_post_can_be_opened_by_id(client):
    writer = make_user('writer')
    made = post(client, writer, title='Aswan', body='the felucca').get_json()['data']

    single = client.get('/api/community/posts/' + made['post_id'],
                        headers=auth(writer))

    assert single.status_code == 200
    assert single.get_json()['data']['title'] == 'Aswan'

    assert client.get('/api/community/posts/not-an-id',
                      headers=auth(writer)).status_code == 400
    assert client.get('/api/community/posts/%s' % main.ObjectId(),
                      headers=auth(writer)).status_code == 404


# ------------------------------------------------------------------ replies

def test_replies_count_and_list_in_order(client):
    writer = make_user('writer')
    reader = make_user('reader')
    made = post(client, writer, title='Nile', body='cruise?').get_json()['data']

    first = client.post('/api/community/posts/%s/comments' % made['post_id'],
                        json={'body': 'yes, three nights'}, headers=auth(reader))

    assert first.status_code == 201
    assert first.get_json()['data']['author']['username'] == 'reader'

    second = client.post('/api/community/posts/%s/comments' % made['post_id'],
                         json={'body': 'book early'}, headers=auth(writer))

    assert second.status_code == 201

    listed = client.get('/api/community/posts/%s/comments' % made['post_id'],
                        headers=auth(reader)).get_json()

    assert [row['body'] for row in listed['data']] == ['yes, three nights',
                                                       'book early']

    single = client.get('/api/community/posts/' + made['post_id'],
                        headers=auth(reader)).get_json()

    assert single['data']['comment_count'] == 2

    empty = client.post('/api/community/posts/%s/comments' % made['post_id'],
                        json={'body': '  '}, headers=auth(reader))

    assert empty.status_code == 400


def test_a_reply_can_be_deleted_by_its_author_or_an_admin(client):
    admin_user = make_user('boss', role='admin')
    writer = make_user('writer')
    reader = make_user('reader')
    made = post(client, writer).get_json()['data']

    def reply(user, text):
        return client.post('/api/community/posts/%s/comments' % made['post_id'],
                           json={'body': text}, headers=auth(user)).get_json()['data']

    mine = reply(reader, 'mine to remove')
    theirs = reply(reader, 'admin will remove this')
    kept = reply(writer, 'kept')

    refused = client.delete(
        '/api/community/posts/%s/comments/%s' % (made['post_id'], kept['comment_id']),
        headers=auth(reader))

    assert refused.status_code == 403

    removed = client.delete(
        '/api/community/posts/%s/comments/%s' % (made['post_id'], mine['comment_id']),
        headers=auth(reader))

    assert removed.status_code == 200

    by_admin = client.delete(
        '/api/community/posts/%s/comments/%s' % (made['post_id'], theirs['comment_id']),
        headers=auth(admin_user))

    assert by_admin.status_code == 200

    single = client.get('/api/community/posts/' + made['post_id'],
                        headers=auth(writer)).get_json()

    assert single['data']['comment_count'] == 1

    listed = client.get('/api/community/posts/%s/comments' % made['post_id'],
                        headers=auth(writer)).get_json()

    assert [row['body'] for row in listed['data']] == ['kept']


def test_a_reply_cannot_be_deleted_through_the_wrong_post(client):
    writer = make_user('writer')
    reader = make_user('reader')

    one = post(client, writer, title='one', body='1').get_json()['data']
    two = post(client, writer, title='two', body='2').get_json()['data']

    reply = client.post('/api/community/posts/%s/comments' % one['post_id'],
                        json={'body': 'under one'},
                        headers=auth(reader)).get_json()['data']

    wrong = client.delete(
        '/api/community/posts/%s/comments/%s' % (two['post_id'], reply['comment_id']),
        headers=auth(reader))

    assert wrong.status_code == 404


# ------------------------------------------------------------------ deleting a post

def test_a_post_can_be_deleted_by_its_author_only(client):
    writer = make_user('writer')
    stranger = make_user('stranger')
    reader = make_user('reader')
    made = post(client, writer, title='gone', body='bye').get_json()['data']

    client.post('/api/community/posts/%s/comments' % made['post_id'],
                json={'body': 'a reply'}, headers=auth(reader))

    refused = client.delete('/api/community/posts/' + made['post_id'],
                            headers=auth(stranger))

    assert refused.status_code == 403
    assert refused.get_json()['message'] == 'You can only delete your own posts'

    removed = client.delete('/api/community/posts/' + made['post_id'],
                            headers=auth(writer))

    assert removed.status_code == 200
    assert removed.get_json()['data']['comments_removed'] == 1

    assert main.mongo.db.community_posts.count_documents({}) == 0
    assert main.mongo.db.community_post_comments.count_documents({}) == 0

    assert client.get('/api/community/posts/' + made['post_id'],
                      headers=auth(writer)).status_code == 404


def test_an_admin_can_take_a_post_down(client):
    admin_user = make_user('boss', role='admin')
    writer = make_user('writer')
    made = post(client, writer).get_json()['data']

    response = client.delete('/api/community/posts/' + made['post_id'],
                             headers=auth(admin_user))

    assert response.status_code == 200
    assert main.mongo.db.community_posts.count_documents({}) == 0


# ------------------------------------------------------------------ reactions

def test_a_reaction_toggles(client):
    writer = make_user('writer')
    reader = make_user('reader')
    made = post(client, writer).get_json()['data']
    url = '/api/community/posts/%s/react' % made['post_id']

    on = client.post(url, json={'reaction': 'love'}, headers=auth(reader))

    assert on.status_code == 200
    assert on.get_json()['data']['reaction_counts'] == {'love': 1}
    assert on.get_json()['data']['my_reaction'] == 'love'

    other = client.post(url, json={'reaction': 'love'}, headers=auth(writer))
    assert other.get_json()['data']['reaction_counts'] == {'love': 2}

    off = client.post(url, json={'reaction': 'love'}, headers=auth(reader))

    assert off.get_json()['data']['reaction_counts'] == {'love': 1}
    assert off.get_json()['data']['my_reaction'] is None

    assert client.post(url, json={}, headers=auth(reader)).status_code == 400


# ------------------------------------------------------------------ closing an account

def test_closing_an_account_takes_its_forum_rows(client):
    leaver = make_user('leaver')
    other = make_user('other')

    own = post(client, leaver, title='mine', body='mine').get_json()['data']

    client.post('/api/community/posts/%s/comments' % own['post_id'],
                json={'body': 'reply on my post'}, headers=auth(other))

    theirs = post(client, other, title='theirs', body='theirs').get_json()['data']

    mine_reply = client.post('/api/community/posts/%s/comments' % theirs['post_id'],
                             json={'body': 'leaver reply'},
                             headers=auth(leaver)).get_json()['data']

    client.post('/api/community/posts/%s/comments' % theirs['post_id'],
                json={'body': 'other reply'}, headers=auth(other))

    client.post('/api/community/posts/%s/react' % theirs['post_id'],
                json={'reaction': 'love'}, headers=auth(leaver))

    removed = client.delete('/api/account', headers=auth(leaver)).get_json()['removed']

    assert removed['posts'] == 1
    assert removed['replies_under_own_posts'] == 1
    assert removed['replies'] == 1
    assert removed['post_reactions'] == 1

    # The other person's post is still there, with an honest counter and no
    # trace of the closed account.
    kept = main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(theirs['post_id'])})

    assert kept is not None
    assert kept['comment_count'] == 1
    assert 'leaver' not in kept.get('reactions', {})

    assert main.mongo.db.community_post_comments.count_documents(
        {'username': 'leaver'}) == 0
    assert main.mongo.db.community_posts.count_documents(
        {'username': 'leaver'}) == 0

    # And the thread reads correctly for the survivor.
    listed = client.get('/api/community/posts/%s/comments' % theirs['post_id'],
                        headers=auth(other)).get_json()

    assert [row['body'] for row in listed['data']] == ['other reply']

def test_replies_page_on_the_same_before_after_as_posts(client):
    writer = make_user('writer')
    reader = make_user('reader')
    made = post(client, writer).get_json()['data']

    ids = []

    for text in ('one', 'two', 'three'):
        made_reply = client.post(
            '/api/community/posts/%s/comments' % made['post_id'],
            json={'body': text}, headers=auth(reader)).get_json()['data']
        ids.append(made_reply['comment_id'])

    # The three replies are written in the same millisecond, which is the
    # precision the database keeps, so the instants are set apart here rather
    # than read back from what the writes happened to produce.
    base = main.utc_now()

    for offset, comment_id in enumerate(ids):
        main.mongo.db.community_post_comments.update_one(
            {'_id': main.safe_object_id(comment_id)},
            {'$set': {'created_at': base - datetime.timedelta(seconds=3 - offset)}})

    everything = client.get('/api/community/posts/%s/comments' % made['post_id'],
                            headers=auth(reader)).get_json()['data']

    middle = everything[1]['created_at']

    older = client.get('/api/community/posts/%s/comments?before=%s' % (
        made['post_id'], middle), headers=auth(reader)).get_json()['data']

    newer = client.get('/api/community/posts/%s/comments?after=%s' % (
        made['post_id'], middle), headers=auth(reader)).get_json()['data']

    # before means older than that instant, after means newer, both exclusive.
    assert [row['comment_id'] for row in older] == ids[:1]
    assert [row['comment_id'] for row in newer] == ids[2:]
