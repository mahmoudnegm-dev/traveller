"""Challenges: a target, a window, and progress counted from real rows.

What is pinned:

1. A challenge is listed to a member as open with their own progress.
2. Progress counts the rows the member really wrote inside the window, and
   nothing outside it, and never a row that was hidden.
3. Finishing is recorded once and said once, however often the panel is read.
4. The Challenger cup comes from that record, and only after the finish.
5. A staff-closed challenge records no new finish.
6. Only staff open and close challenges, and every write is audited.
7. Closing an account takes its challenge progress with it.
"""

from datetime import timedelta

from conftest import auth, main, make_user


def make_challenge(client, admin, **extra):
    now = main.utc_now()

    payload = {
        'title': 'Two posts this week',
        'body': 'Say something about the Red Sea.',
        'kind': 'post',
        'target': 2,
        'reward': 'The Challenger cup',
        'starts_at': (now - timedelta(days=1)).isoformat(),
        'ends_at': (now + timedelta(days=2)).isoformat()
    }
    payload.update(extra)

    response = client.post('/api/admin/challenges', json=payload, headers=auth(admin))
    assert response.status_code in (200, 201), response.get_json()

    return response.get_json()['challenge']


def challenges(client, user=None):
    response = client.get('/api/community/challenges',
                          headers=auth(user) if user else None)
    assert response.status_code == 200, response.get_json()
    return response.get_json()['challenges']


def only(client, challenge, user):
    return [row for row in challenges(client, user) if row['id'] == challenge['id']][0]


def add_post(username, at, hidden=False):
    main.mongo.db.community_posts.insert_one({
        'username': username,
        'body': 'A post',
        'created_at': at,
        'hidden': hidden
    })


def cup_for(client, user, key='challenger'):
    response = client.get('/api/community/cups', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return [cup for cup in response.get_json()['cups'] if cup['key'] == key][0]


def test_an_open_challenge_is_listed_with_no_progress(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin)

    row = only(client, challenge, member)

    assert row['status'] == 'open'
    assert row['progress'] == 0
    assert row['completed'] is False
    assert row['target'] == 2
    assert row['title'] == 'Two posts this week'


def test_progress_counts_only_the_rows_inside_the_window(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin)
    now = main.utc_now()

    add_post('traveller', now - timedelta(hours=2))
    add_post('traveller', now - timedelta(hours=1))
    add_post('traveller', now - timedelta(days=5))       # before the window
    add_post('somebody_else', now - timedelta(hours=1))  # not this member

    row = only(client, challenge, member)

    assert row['progress'] == 2
    assert row['completed'] is True
    assert row['completed_at']


def test_a_hidden_row_does_not_count(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5), hidden=True)

    row = only(client, challenge, member)
    assert row['progress'] == 0
    assert row['completed'] is False


def test_finishing_is_recorded_once_and_said_once(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5))

    only(client, challenge, member)
    only(client, challenge, member)
    only(client, challenge, member)

    rows = list(main.mongo.db[main.CHALLENGE_PROGRESS_COLLECTION].find(
        {'challenge_id': challenge['id'], 'username': 'traveller'}
    ))
    assert len(rows) == 1, 'a finished challenge was recorded more than once'

    notes = list(main.mongo.db[main.NOTIFICATION_COLLECTION].find(
        {'user': 'traveller', 'kind': 'challenge_complete'}
    ))
    assert len(notes) == 1, 'finishing was announced more than once'


def test_a_buddy_ask_and_a_contest_entry_count_too(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    asks = make_challenge(client, admin, title='Ask one traveller',
                          kind='buddy_ask', target=1)
    entries = make_challenge(client, admin, title='Enter one contest',
                             kind='contest_entry', target=1)

    now = main.utc_now()

    main.mongo.db[main.BUDDY_COLLECTION].insert_one({
        'username': 'traveller',
        'destination': 'Aswan',
        'status': 'open',
        'created_at': now - timedelta(minutes=10)
    })
    main.mongo.db[main.CONTEST_ENTRIES_COLLECTION].insert_one({
        'contest_id': 'abc',
        'username': 'traveller',
        'note': 'A photo',
        'votes': [],
        'at': now - timedelta(minutes=10)
    })

    assert only(client, asks, member)['completed'] is True
    assert only(client, entries, member)['completed'] is True


def test_the_challenger_cup_arrives_with_the_finish(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    other = make_user('other')
    challenge = make_challenge(client, admin, target=1)

    assert cup_for(client, member)['earned'] is False

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    only(client, challenge, member)

    assert cup_for(client, member)['earned'] is True
    assert cup_for(client, other)['earned'] is False


def test_a_closed_challenge_takes_no_new_finish(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    closed = client.post('/api/admin/challenges/%s/close' % challenge['id'],
                         json={}, headers=auth(admin))
    assert closed.status_code == 200, closed.get_json()

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    row = only(client, challenge, member)

    assert row['status'] == 'closed'
    assert row['completed'] is False
    assert not list(main.mongo.db[main.CHALLENGE_PROGRESS_COLLECTION].find(
        {'challenge_id': challenge['id']}
    ))
    assert cup_for(client, member)['earned'] is False


def test_a_finish_earned_before_the_close_stays(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    only(client, challenge, member)

    client.post('/api/admin/challenges/%s/close' % challenge['id'], json={},
                headers=auth(admin))

    assert only(client, challenge, member)['completed'] is True
    assert cup_for(client, member)['earned'] is True


def test_only_staff_open_and_close_challenges(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin)

    assert client.get('/api/admin/challenges', headers=auth(member)).status_code == 403
    assert client.post(
        '/api/admin/challenges',
        json={'title': 'Mine', 'kind': 'post', 'target': 1,
              'ends_at': (main.utc_now() + timedelta(days=1)).isoformat()},
        headers=auth(member)
    ).status_code == 403
    assert client.post('/api/admin/challenges/%s/close' % challenge['id'], json={},
                       headers=auth(member)).status_code == 403


def test_a_challenge_needs_a_real_kind_and_an_end(client):
    admin = make_user('boss', role='admin')
    now = main.utc_now()

    bad_kind = client.post('/api/admin/challenges', json={
        'title': 'Do a thing', 'kind': 'dance', 'target': 1,
        'ends_at': (now + timedelta(days=1)).isoformat()
    }, headers=auth(admin))
    assert bad_kind.status_code == 400
    assert bad_kind.get_json()['field'] == 'kind'

    backwards = client.post('/api/admin/challenges', json={
        'title': 'Do a thing', 'kind': 'post', 'target': 1,
        'starts_at': now.isoformat(),
        'ends_at': (now - timedelta(days=1)).isoformat()
    }, headers=auth(admin))
    assert backwards.status_code == 400
    assert backwards.get_json()['field'] == 'ends_at'

    no_target = client.post('/api/admin/challenges', json={
        'title': 'Do a thing', 'kind': 'post', 'target': 0,
        'ends_at': (now + timedelta(days=1)).isoformat()
    }, headers=auth(admin))
    assert no_target.status_code == 400
    assert no_target.get_json()['field'] == 'target'


def test_every_challenge_write_is_audited(client):
    admin = make_user('boss', role='admin')
    challenge = make_challenge(client, admin)
    client.post('/api/admin/challenges/%s/close' % challenge['id'], json={},
                headers=auth(admin))

    assert list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'challenge.create'}))
    assert list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'challenge.close'}))


def test_closing_an_account_takes_its_challenge_progress(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    only(client, challenge, member)

    closed = client.delete('/api/account', headers=auth(member))
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['removed']['community_challenge_progress'] == 1

    assert not list(main.mongo.db[main.CHALLENGE_PROGRESS_COLLECTION].find(
        {'username': 'traveller'}
    ))


def test_the_board_row_carries_the_challenge_count(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    only(client, challenge, member)

    board = client.get('/api/community/leaderboard?limit=10', headers=auth(member)).get_json()

    assert board['me']['challenges'] == 1


def test_a_moderator_cannot_open_or_close_challenges(client):
    admin = make_user('boss', role='admin')
    moderator = make_user('keeper', role='moderator')
    challenge = make_challenge(client, admin)
    now = main.utc_now()

    assert client.get('/api/admin/challenges',
                      headers=auth(moderator)).status_code == 403
    assert client.post('/api/admin/challenges', json={
        'title': 'Do a thing', 'kind': 'post', 'target': 1,
        'ends_at': (now + timedelta(days=1)).isoformat()
    }, headers=auth(moderator)).status_code == 403
    assert client.post('/api/admin/challenges/%s/close' % challenge['id'],
                       json={}, headers=auth(moderator)).status_code == 403


def test_a_challenge_target_has_a_ceiling_per_kind(client):
    admin = make_user('boss', role='admin')
    now = main.utc_now()

    def ask(kind, target):
        return client.post('/api/admin/challenges', json={
            'title': 'Do a thing', 'kind': kind, 'target': target,
            'ends_at': (now + timedelta(days=1)).isoformat()
        }, headers=auth(admin))

    # A buddy ask is one row a person can repeat cheaply, so its ceiling is
    # lower than the one a post or an entry carries.
    assert ask('post', 51).status_code == 400
    assert ask('buddy_ask', 11).status_code == 400
    assert ask('buddy_ask', 10).status_code in (200, 201)
    assert ask('contest_entry', 50).status_code in (200, 201)


def test_deleting_a_challenge_takes_the_progress_on_it(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    assert only(client, challenge, member)['completed'] is True

    closed = client.delete('/api/account', headers=auth(admin))
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['removed'][
        'challenge_progress_on_own_challenges'
    ] == 1

    assert not list(main.mongo.db[main.CHALLENGES_COLLECTION].find({}))
    assert not list(main.mongo.db[main.CHALLENGE_PROGRESS_COLLECTION].find({}))


def test_an_admin_deletes_a_challenge_with_its_progress(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    challenge = make_challenge(client, admin, target=1)

    add_post('traveller', main.utc_now() - timedelta(minutes=5))
    assert only(client, challenge, member)['completed'] is True

    gone = client.delete('/api/admin/challenges/%s' % challenge['id'],
                         headers=auth(admin))

    assert gone.status_code == 200, gone.get_json()
    assert gone.get_json()['ok'] is True

    assert not list(main.mongo.db[main.CHALLENGES_COLLECTION].find({}))
    assert not list(main.mongo.db[main.CHALLENGE_PROGRESS_COLLECTION].find({}))
    assert list(main.mongo.db[main.AUDIT_COLLECTION].find(
        {'action': 'challenge.delete'}
    ))


def test_only_an_admin_deletes_a_challenge(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    moderator = make_user('keeper', role='moderator')
    challenge = make_challenge(client, admin)
    url = '/api/admin/challenges/%s' % challenge['id']

    assert client.delete(url).status_code == 401
    assert client.delete(url, headers=auth(member)).status_code == 403
    assert client.delete(url, headers=auth(moderator)).status_code == 403
    assert list(main.mongo.db[main.CHALLENGES_COLLECTION].find({}))


def test_deleting_a_challenge_that_is_not_there_is_a_404(client):
    admin = make_user('boss', role='admin')

    assert client.delete('/api/admin/challenges/not-an-id',
                         headers=auth(admin)).status_code == 404
    assert client.delete('/api/admin/challenges/%s' % ('0' * 24),
                         headers=auth(admin)).status_code == 404
