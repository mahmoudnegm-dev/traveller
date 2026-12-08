"""Moderation: reports, the admin queue, and hiding without deleting.

Four rules are pinned here.

1. A report is one person's claim, not a decision. It opens a row, and the
   same person reporting the same thing again is still that one row.
2. Hiding is a flag on a row that already existed. Nothing is deleted, so an
   admin can put back what they took down.
3. Every write lands in the audit log.
4. A hidden post is gone for everyone but its author and the admins.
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


def write_comment(client, user, post_id, body='a reply'):
    client.post(
        '/api/community/posts/%s/comments' % post_id,
        json={'body': body},
        headers=auth(user)
    )

    row = main.mongo.db.community_post_comments.find_one({'body': body})

    assert row is not None

    return str(row['_id'])


def send_report(client, user, target_type, target_id, reason='spam', note=None):
    payload = {
        'target_type': target_type,
        'target_id': target_id,
        'reason': reason
    }

    if note is not None:
        payload['note'] = note

    return client.post('/api/community/reports', json=payload, headers=auth(user))


def make_admin():
    return make_user('boss', role='admin')


def feed_ids(client, user):
    response = client.get('/api/community/feed', headers=auth(user))

    assert response.status_code == 200, response.get_json()

    return [row['post_id'] for row in response.get_json()['data']]


def log_actions():
    return [row['action'] for row in main.mongo.db.moderation_log.find({})]


# ------------------------------------------------------------------ reporting

def test_a_report_opens_one_open_row_and_is_logged(client):
    writer = make_user('writer')
    reader = make_user('reader')

    post_id = write_post(client, writer, body='cheap sunglasses for sale')

    response = send_report(client, reader, 'post', post_id, reason='spam',
                           note='third one today')

    assert response.status_code == 201

    report_id = response.get_json()['report_id']

    stored = main.mongo.db.community_reports.find_one(
        {'_id': main.safe_object_id(report_id)}
    )

    assert stored['status'] == 'open'
    assert stored['reporter'] == 'reader'
    assert stored['reporter_id'] == str(reader['_id'])
    assert stored['target_type'] == 'post'
    assert stored['target_id'] == post_id
    assert stored['reason'] == 'spam'
    assert stored['note'] == 'third one today'
    assert stored['created_at']

    assert log_actions() == ['report.create']

    entry = main.mongo.db.moderation_log.find_one({})

    assert entry['actor_username'] == 'reader'
    assert entry['target_id'] == post_id
    assert entry['report_id'] == report_id


def test_the_same_person_reporting_again_keeps_one_row(client):
    writer = make_user('writer')
    reader = make_user('reader')

    post_id = write_post(client, writer)

    first = send_report(client, reader, 'post', post_id)

    assert first.status_code == 201

    second = send_report(client, reader, 'post', post_id, reason='still spam')

    assert second.status_code == 200
    assert second.get_json()['report_id'] == first.get_json()['report_id']
    assert second.get_json()['already_reported'] is True

    assert main.mongo.db.community_reports.count_documents({}) == 1


def test_a_second_person_is_a_second_report(client):
    writer = make_user('writer')
    one = make_user('readerone')
    two = make_user('readertwo')

    post_id = write_post(client, writer)

    assert send_report(client, one, 'post', post_id).status_code == 201
    assert send_report(client, two, 'post', post_id).status_code == 201

    assert main.mongo.db.community_reports.count_documents({}) == 2


def test_a_report_needs_a_real_target_and_a_reason(client):
    writer = make_user('writer')
    reader = make_user('reader')

    post_id = write_post(client, writer)

    assert send_report(client, reader, 'user', post_id).status_code == 400
    assert send_report(client, reader, 'post', 'not-an-id').status_code == 400
    assert send_report(client, reader, 'post', MISSING_ID).status_code == 404
    # A post id is not a comment id.
    assert send_report(client, reader, 'comment', post_id).status_code == 404
    assert send_report(client, reader, 'post', post_id, reason='   ').status_code == 400

    assert main.mongo.db.community_reports.count_documents({}) == 0


def test_a_comment_can_be_reported(client):
    writer = make_user('writer')
    reader = make_user('reader')

    post_id = write_post(client, writer)
    comment_id = write_comment(client, reader, post_id, body='something rude')

    response = send_report(client, writer, 'comment', comment_id,
                           reason='insult')

    assert response.status_code == 201

    stored = main.mongo.db.community_reports.find_one({})

    assert stored['target_type'] == 'comment'
    assert stored['target_id'] == comment_id


# ------------------------------------------------------------------ the queue

def test_only_an_admin_reads_the_queue(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer, body='cheap sunglasses for sale')
    send_report(client, reader, 'post', post_id, note='third one today')

    assert client.get('/api/admin/reports', headers=auth(reader)).status_code == 403

    response = client.get('/api/admin/reports', headers=auth(boss))

    assert response.status_code == 200

    body = response.get_json()

    assert body['count'] == 1

    card = body['reports'][0]

    assert card['reporter'] == 'reader'
    assert card['reason'] == 'spam'
    assert card['note'] == 'third one today'
    assert card['status'] == 'open'
    assert card['created_at']
    assert card['target']['author'] == 'writer'
    assert card['target']['excerpt'] == 'cheap sunglasses for sale'
    assert card['target']['hidden'] is False


def test_the_queue_filters_by_status(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer)

    report_id = send_report(client, reader, 'post', post_id).get_json()['report_id']

    client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'dismiss'},
        headers=auth(boss)
    )

    assert client.get('/api/admin/reports', headers=auth(boss)).get_json()['count'] == 0
    assert client.get(
        '/api/admin/reports?status=dismissed', headers=auth(boss)
    ).get_json()['count'] == 1
    assert client.get(
        '/api/admin/reports?status=all', headers=auth(boss)
    ).get_json()['count'] == 1
    assert client.get(
        '/api/admin/reports?status=nonsense', headers=auth(boss)
    ).status_code == 400


# ------------------------------------------------------------------ resolving

def test_hiding_a_reported_post_takes_it_out_of_the_forum(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer, body='cheap sunglasses for sale')

    report_id = send_report(client, reader, 'post', post_id).get_json()['report_id']

    response = client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'hide', 'note': 'spam confirmed'},
        headers=auth(boss)
    )

    assert response.status_code == 200

    closed = response.get_json()['report']

    assert closed['status'] == 'resolved'
    assert closed['action'] == 'hide'
    assert closed['resolved_by'] == 'boss'
    assert closed['resolved_at']

    stored = main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(post_id)}
    )

    assert stored['hidden'] is True
    assert stored['hidden_by'] == 'boss'
    assert stored['body'] == 'cheap sunglasses for sale'

    # Gone for everyone else.
    assert feed_ids(client, reader) == []
    assert client.get(
        '/api/community/posts/%s' % post_id, headers=auth(reader)
    ).status_code == 404

    # Still there for its author and for an admin.
    assert feed_ids(client, writer) == [post_id]
    assert feed_ids(client, boss) == [post_id]
    assert client.get(
        '/api/community/posts/%s' % post_id, headers=auth(writer)
    ).status_code == 200

    assert log_actions() == ['report.create', 'target.hide', 'report.resolve']


def test_dismissing_leaves_the_post_alone(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer, body='a normal post')

    report_id = send_report(client, reader, 'post', post_id).get_json()['report_id']

    response = client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'dismiss', 'note': 'not spam'},
        headers=auth(boss)
    )

    assert response.status_code == 200
    assert response.get_json()['report']['status'] == 'dismissed'

    stored = main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(post_id)}
    )

    assert stored.get('hidden') is not True

    assert feed_ids(client, reader) == [post_id]
    assert log_actions() == ['report.create', 'report.resolve']


def test_a_closed_report_cannot_be_resolved_twice(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer)

    report_id = send_report(client, reader, 'post', post_id).get_json()['report_id']

    assert client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'dismiss'},
        headers=auth(boss)
    ).status_code == 200

    assert client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'hide'},
        headers=auth(boss)
    ).status_code == 409

    assert client.post(
        '/api/admin/reports/%s/resolve' % MISSING_ID,
        json={'action': 'hide'},
        headers=auth(boss)
    ).status_code == 404

    assert client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'shred'},
        headers=auth(boss)
    ).status_code == 409


# ------------------------------------------------------------------ hiding directly

def test_an_admin_can_hide_and_restore_a_post(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer, body='a post that goes too far')

    response = client.post(
        '/api/admin/posts/%s/hide' % post_id,
        json={'hidden': True, 'note': 'off topic'},
        headers=auth(boss)
    )

    assert response.status_code == 200
    assert response.get_json()['hidden'] is True
    assert response.get_json()['hidden_by'] == 'boss'

    assert feed_ids(client, reader) == []
    assert feed_ids(client, writer) == [post_id]

    # The row is still there, with the words intact.
    stored = main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(post_id)}
    )

    assert stored['body'] == 'a post that goes too far'

    response = client.post(
        '/api/admin/posts/%s/hide' % post_id,
        json={'hidden': False, 'note': 'appeal upheld'},
        headers=auth(boss)
    )

    assert response.status_code == 200
    assert response.get_json()['hidden'] is False

    assert feed_ids(client, reader) == [post_id]
    assert log_actions() == ['post.hide', 'post.unhide']

    entry = main.mongo.db.moderation_log.find_one({'action': 'post.unhide'})

    assert entry['note'] == 'appeal upheld'
    assert entry['actor_username'] == 'boss'
    assert entry['at']


def test_hiding_needs_a_boolean_and_a_real_post(client):
    boss = make_admin()
    writer = make_user('writer')

    post_id = write_post(client, writer)

    assert client.post(
        '/api/admin/posts/%s/hide' % post_id,
        json={'hidden': 'yes'},
        headers=auth(boss)
    ).status_code == 400

    assert client.post(
        '/api/admin/posts/%s/hide' % MISSING_ID,
        json={'hidden': True},
        headers=auth(boss)
    ).status_code == 404

    assert client.post(
        '/api/admin/posts/not-an-id/hide',
        json={'hidden': True},
        headers=auth(boss)
    ).status_code == 400


def test_a_normal_account_cannot_use_the_admin_routes(client):
    writer = make_user('writer')
    reader = make_user('reader')

    post_id = write_post(client, writer)

    report_id = send_report(client, reader, 'post', post_id).get_json()['report_id']

    headers = auth(reader)

    assert client.get('/api/admin/reports', headers=headers).status_code == 403
    assert client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'hide'},
        headers=headers
    ).status_code == 403
    assert client.post(
        '/api/admin/posts/%s/hide' % post_id,
        json={'hidden': True},
        headers=headers
    ).status_code == 403

    stored = main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(post_id)}
    )

    assert stored.get('hidden') is not True


def test_a_hidden_comment_drops_out_of_the_thread(client):
    writer = make_user('writer')
    reader = make_user('reader')
    boss = make_admin()

    post_id = write_post(client, writer)
    comment_id = write_comment(client, reader, post_id, body='something rude')

    report_id = send_report(client, writer, 'comment', comment_id,
                            reason='insult').get_json()['report_id']

    assert client.post(
        '/api/admin/reports/%s/resolve' % report_id,
        json={'action': 'hide'},
        headers=auth(boss)
    ).status_code == 200

    thread = client.get(
        '/api/community/posts/%s/comments' % post_id, headers=auth(writer)
    ).get_json()

    assert thread['count'] == 0

    stored = main.mongo.db.community_post_comments.find_one(
        {'_id': main.safe_object_id(comment_id)}
    )

    assert stored['hidden'] is True
    assert stored['body'] == 'something rude'
