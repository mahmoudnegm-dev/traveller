"""Replies two levels deep, and editing your own words.

What is pinned here:

1. A reply to a reply lands under the same top-level reply and remembers who
   it answered, so a thread has two levels and nobody loses the thread.
2. Deleting a reply takes the answers under it, and the post's count drops by
   exactly what was removed - never below zero.
3. An author edits the words of their own post and nothing else: not the
   kind, not the pictures, not the poll's options or the votes on them.
4. Nobody edits somebody else's post.
"""

from conftest import auth, main, make_user


def post(client, user, body='Something worth saying', kind='post', extra=None):
    payload = {'kind': kind, 'body': body}

    if extra:
        payload.update(extra)

    response = client.post('/api/community/posts', json=payload, headers=auth(user))

    assert response.status_code in (200, 201), response.get_json()

    return response.get_json()['data']['post_id']


def reply(client, user, post_id, body, parent_id=None):
    payload = {'body': body}

    if parent_id:
        payload['parent_id'] = parent_id

    return client.post(
        '/api/community/posts/%s/comments' % post_id,
        json=payload, headers=auth(user)
    )


# ---------------------------------------------------------------- two levels

def test_a_reply_to_a_reply_stays_two_levels_deep(client):
    writer = make_user('thread_writer')
    first = make_user('thread_first')
    second = make_user('thread_second')

    post_id = post(client, writer)

    top = reply(client, first, post_id, 'first answer')
    assert top.status_code == 201, top.get_json()
    top_id = top.get_json()['data']['comment_id']

    answer = reply(client, second, post_id, 'answering you', parent_id=top_id)
    assert answer.status_code == 201, answer.get_json()

    made = answer.get_json()['data']

    assert made['parent_id'] == top_id
    assert made['reply_to'] == 'thread_first'

    # An answer to that answer is still level two: same parent, and it names
    # the person it was aimed at rather than growing a third level.
    third = reply(client, first, post_id, 'and back to you',
                  parent_id=made['comment_id'])
    assert third.status_code == 201, third.get_json()

    deeper = third.get_json()['data']

    assert deeper['parent_id'] == top_id
    assert deeper['reply_to'] == 'thread_second'

    rows = client.get(
        '/api/community/posts/%s/comments' % post_id, headers=auth(writer)
    ).get_json()['data']

    assert len(rows) == 3
    assert [row['parent_id'] for row in rows].count(None) == 1


def test_a_parent_from_another_post_is_refused(client):
    writer = make_user('thread_two_posts')

    one = post(client, writer, body='the first post')
    two = post(client, writer, body='the second post')

    elsewhere = reply(client, writer, one, 'on the first').get_json()['data']['comment_id']

    crossed = reply(client, writer, two, 'on the second', parent_id=elsewhere)

    assert crossed.status_code == 404
    assert crossed.get_json()['field'] == 'parent_id'


def test_deleting_a_reply_takes_the_answers_under_it(client):
    writer = make_user('cascade_writer')
    talker = make_user('cascade_talker')

    post_id = post(client, writer)

    top = reply(client, talker, post_id, 'top').get_json()['data']['comment_id']
    reply(client, writer, post_id, 'answer one', parent_id=top)
    reply(client, writer, post_id, 'answer two', parent_id=top)

    counted = client.get(
        '/api/community/posts/%s' % post_id, headers=auth(writer)
    ).get_json()['data']

    assert counted['comment_count'] == 3

    removed = client.delete(
        '/api/community/posts/%s/comments/%s' % (post_id, top),
        headers=auth(talker)
    )

    assert removed.status_code == 200, removed.get_json()

    assert main.mongo.db.community_post_comments.count_documents(
        {'post_id': post_id}) == 0

    after = client.get(
        '/api/community/posts/%s' % post_id, headers=auth(writer)
    ).get_json()['data']

    assert after['comment_count'] == 0


# ---------------------------------------------------------------- editing

def test_an_author_edits_their_own_words(client):
    writer = make_user('editor')

    post_id = post(client, writer, body='first words')

    edited = client.put(
        '/api/community/posts/%s' % post_id,
        json={'body': 'better words'}, headers=auth(writer)
    )

    assert edited.status_code == 200, edited.get_json()

    card = edited.get_json()['data']

    assert card['body'] == 'better words'
    assert card['edited_at'] is not None


def test_nobody_edits_somebody_elses_post(client):
    writer = make_user('edit_owner')
    other = make_user('edit_other')

    post_id = post(client, writer)

    refused = client.put(
        '/api/community/posts/%s' % post_id,
        json={'body': 'not mine to change'}, headers=auth(other)
    )

    assert refused.status_code == 403

    kept = client.get(
        '/api/community/posts/%s' % post_id, headers=auth(writer)
    ).get_json()['data']

    assert kept['body'] == 'Something worth saying'


def test_an_edit_cannot_rewrite_a_poll_or_its_votes(client):
    writer = make_user('poll_editor')
    voter = make_user('poll_editor_voter')

    post_id = post(
        client, writer, body='Where next?', kind='poll',
        extra={'poll': {'question': 'Where next?', 'options': ['Cairo', 'Luxor']}}
    )

    voted = client.post(
        '/api/community/polls/%s/vote' % post_id,
        json={'option': 'o1'}, headers=auth(voter)
    )

    assert voted.status_code == 200, voted.get_json()

    edited = client.put(
        '/api/community/posts/%s' % post_id,
        json={'body': 'Where next, then?'}, headers=auth(writer)
    )

    assert edited.status_code == 200, edited.get_json()

    poll = edited.get_json()['data']['poll']

    assert poll['question'] == 'Where next, then?'
    assert [option['key'] for option in poll['options']] == ['o1', 'o2']
    assert [option['text'] for option in poll['options']] == ['Cairo', 'Luxor']
    assert poll['total_votes'] == 1


def test_an_edit_that_changes_nothing_is_a_400(client):
    writer = make_user('edit_nothing')

    post_id = post(client, writer)

    empty = client.put(
        '/api/community/posts/%s' % post_id, json={}, headers=auth(writer)
    )

    assert empty.status_code == 400


# ---------------------------------------------------------------- titles

def test_editing_the_words_moves_the_title_with_them(client):
    writer = make_user('title_mirror')

    post_id = post(client, writer, body='first words')

    edited = client.put(
        '/api/community/posts/%s' % post_id,
        json={'body': 'better words'}, headers=auth(writer)
    )

    assert edited.status_code == 200, edited.get_json()

    card = edited.get_json()['data']

    assert card['body'] == 'better words'
    assert card['title'] == 'better words'


def test_an_edit_leaves_a_title_somebody_wrote(client):
    writer = make_user('title_kept')

    post_id = post(client, writer, body='first words',
                   extra={'title': 'A headline of my own'})

    edited = client.put(
        '/api/community/posts/%s' % post_id,
        json={'body': 'better words'}, headers=auth(writer)
    )

    assert edited.status_code == 200, edited.get_json()
    assert edited.get_json()['data']['title'] == 'A headline of my own'


def test_a_poll_keeps_its_title_and_question_together(client):
    writer = make_user('poll_title')

    post_id = post(
        client, writer, body='Where next?', kind='poll',
        extra={'poll': {'question': 'Where next?', 'options': ['Cairo', 'Luxor']}}
    )

    edited = client.put(
        '/api/community/posts/%s' % post_id,
        json={'body': 'Where next, then?'}, headers=auth(writer)
    )

    assert edited.status_code == 200, edited.get_json()

    card = edited.get_json()['data']

    assert card['title'] == 'Where next, then?'
    assert card['poll']['question'] == 'Where next, then?'
    assert [option['key'] for option in card['poll']['options']] == ['o1', 'o2']
