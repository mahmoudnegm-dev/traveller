"""Competitions: created by an admin, entered once, closed with a winner.

The two routes here had no test of their own, which is how a page can look
finished while the rule behind it is not. What is pinned:

1. An open contest is listed to a member as open, not entered, zero entries.
2. Entering works once; the second attempt is refused and the count stays one.
3. Entering needs an account, and an unknown contest is a 404, not a 500.
4. Closing names the winner, shuts the door, and writes an audit row.
"""

from conftest import auth, main, make_user


# An entry carries what the person put in.
NOTE = 'A photo of the Nile at sunset.'


def make_contest(client, admin, title='Best photo', **extra):
    payload = {'title': title, 'body': 'One photo of the Red Sea.', 'prize': 'A diving trip'}
    payload.update(extra)
    response = client.post('/api/admin/contests', json=payload, headers=auth(admin))
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()['contest']


def listing(client, user):
    response = client.get('/api/community/contests', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['contests']


def test_open_contest_is_listed_for_a_member(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')

    contest = make_contest(client, admin)

    row = [item for item in listing(client, member) if item['id'] == contest['id']][0]
    assert row['status'] == 'open'
    assert row['entered'] is False
    assert row['entries'] == 0
    assert row['title'] == 'Best photo'


def test_entering_once(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    url = '/api/community/contests/%s/enter' % contest['id']

    first = client.post(url, json={'note': NOTE}, headers=auth(member))
    assert first.status_code in (200, 201), first.get_json()
    assert first.get_json()['contest']['entered'] is True
    assert first.get_json()['contest']['entries'] == 1

    second = client.post(url, json={'note': NOTE}, headers=auth(member))
    assert second.status_code == 409
    assert second.get_json()['code'] == 'already_entered'

    assert listing(client, member)[0]['entries'] == 1


def test_entering_needs_an_account(client):
    admin = make_user('boss', role='admin')
    contest = make_contest(client, admin)

    response = client.post('/api/community/contests/%s/enter' % contest['id'],
                           json={'note': NOTE})

    assert response.status_code == 401


def test_unknown_contest_is_a_404(client):
    member = make_user('traveller')

    response = client.post(
        '/api/community/contests/6b183cf42c105af15069e03f/enter',
        json={'note': NOTE},
        headers=auth(member)
    )

    assert response.status_code == 404


def test_closing_names_the_winner_and_shuts_the_door(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)

    # The winner has to be somebody who actually entered, so the member does.
    entered = client.post('/api/community/contests/%s/enter' % contest['id'],
                          json={'note': NOTE}, headers=auth(member))
    assert entered.status_code in (200, 201), entered.get_json()

    closed = client.post(
        '/api/admin/contests/%s/close' % contest['id'],
        json={'winner': 'traveller'},
        headers=auth(admin)
    )
    assert closed.status_code == 200, closed.get_json()

    row = [item for item in listing(client, member) if item['id'] == contest['id']][0]
    assert row['status'] == 'closed'
    assert row['winner'] == 'traveller'

    late = client.post('/api/community/contests/%s/enter' % contest['id'],
                       json={'note': NOTE}, headers=auth(member))
    assert late.status_code == 409
    assert late.get_json()['code'] == 'contest_closed'

    assert list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'contest.close'})), \
        'closing a contest was not audited'


# ---------------------------------------------------------------------------
# Voting, ranking and the winner a close leaves on the record.
# ---------------------------------------------------------------------------

from datetime import timedelta


def enter(client, contest, user, note=NOTE):
    response = client.post('/api/community/contests/%s/enter' % contest['id'],
                           json={'note': note}, headers=auth(user))
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()['contest']


def detail(client, contest, user):
    response = client.get('/api/community/contests/%s' % contest['id'],
                          headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def entry_of(client, contest, viewer, who):
    return [row for row in detail(client, contest, viewer)['entries']
            if row['username'] == who][0]


def vote(client, contest, entry_id, user, method='post'):
    return getattr(client, method)(
        '/api/community/contests/%s/entries/%s/vote' % (contest['id'], entry_id),
        headers=auth(user)
    )


def test_one_vote_per_member_and_it_moves(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    other = make_user('other')
    voter = make_user('voter')

    contest = make_contest(client, admin)
    enter(client, contest, writer)
    enter(client, contest, other)

    writer_entry = entry_of(client, contest, voter, 'writer')['entry_id']
    other_entry = entry_of(client, contest, voter, 'other')['entry_id']

    first = vote(client, contest, writer_entry, voter)
    assert first.status_code == 200, first.get_json()
    assert first.get_json()['entry']['votes'] == 1
    assert first.get_json()['entry']['my_vote'] is True

    # Voting again for the same entry is the same vote, not a second one.
    again = vote(client, contest, writer_entry, voter)
    assert again.get_json()['entry']['votes'] == 1

    # A vote cast elsewhere moves: the member holds one vote in a contest.
    moved = vote(client, contest, other_entry, voter)
    assert moved.get_json()['entry']['votes'] == 1
    assert entry_of(client, contest, voter, 'writer')['votes'] == 0


def test_nobody_votes_for_their_own_entry(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)

    own = entry_of(client, contest, member, 'traveller')['entry_id']
    response = vote(client, contest, own, member)

    assert response.status_code == 400
    assert response.get_json()['code'] == 'own_entry'


def test_voting_needs_an_account(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)
    entry = entry_of(client, contest, member, 'traveller')['entry_id']

    response = client.post(
        '/api/community/contests/%s/entries/%s/vote' % (contest['id'], entry)
    )

    assert response.status_code == 401


def test_a_vote_can_be_taken_back(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    voter = make_user('voter')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    entry = entry_of(client, contest, voter, 'writer')['entry_id']

    vote(client, contest, entry, voter)
    taken = vote(client, contest, entry, voter, method='delete')

    assert taken.status_code == 200, taken.get_json()
    assert taken.get_json()['entry']['votes'] == 0


def test_voting_stops_when_the_contest_closes(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    voter = make_user('voter')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    entry = entry_of(client, contest, voter, 'writer')['entry_id']

    closed = client.post('/api/admin/contests/%s/close' % contest['id'],
                         json={}, headers=auth(admin))
    assert closed.status_code == 200, closed.get_json()

    late = vote(client, contest, entry, voter)

    assert late.status_code == 409
    assert late.get_json()['code'] == 'contest_closed'


def test_entries_are_ranked_by_their_votes(client):
    admin = make_user('boss', role='admin')
    first = make_user('first')
    second = make_user('second')
    one = make_user('one')
    two = make_user('two')
    contest = make_contest(client, admin)
    enter(client, contest, first)
    enter(client, contest, second)

    second_entry = entry_of(client, contest, one, 'second')['entry_id']
    vote(client, contest, second_entry, one)
    vote(client, contest, second_entry, two)

    ranked = detail(client, contest, one)['entries']
    assert [row['username'] for row in ranked][0] == 'second'
    assert ranked[0]['votes'] == 2


def test_closing_without_a_name_takes_the_top_vote(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    other = make_user('other')
    voter = make_user('voter')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    enter(client, contest, other)

    writer_entry = entry_of(client, contest, voter, 'writer')['entry_id']
    vote(client, contest, writer_entry, voter)

    closed = client.post('/api/admin/contests/%s/close' % contest['id'],
                         json={}, headers=auth(admin))
    assert closed.status_code == 200, closed.get_json()
    row = closed.get_json()['contest']

    assert row['winner'] == 'writer'
    assert row['winner_votes'] == 1
    assert row['winner_tied'] is False
    assert row['winner_source'] == 'votes'


def test_a_tie_goes_to_the_entry_that_got_in_first(client):
    admin = make_user('boss', role='admin')
    early = make_user('early')
    late = make_user('late')
    one = make_user('one')
    two = make_user('two')
    contest = make_contest(client, admin)
    enter(client, contest, early)
    enter(client, contest, late)

    # Two entries on one vote each, and the earlier one wins the tie.
    main.mongo.db[main.CONTEST_ENTRIES_COLLECTION].update_one(
        {'contest_id': contest['id'], 'username': 'late'},
        {'$set': {'at': main.utc_now()}}
    )
    main.mongo.db[main.CONTEST_ENTRIES_COLLECTION].update_one(
        {'contest_id': contest['id'], 'username': 'early'},
        {'$set': {'at': main.utc_now() - timedelta(hours=1)}}
    )

    vote(client, contest, entry_of(client, contest, one, 'early')['entry_id'], one)
    vote(client, contest, entry_of(client, contest, two, 'late')['entry_id'], two)

    closed = client.post('/api/admin/contests/%s/close' % contest['id'],
                         json={}, headers=auth(admin))
    row = closed.get_json()['contest']

    assert row['winner'] == 'early'
    assert row['winner_votes'] == 1
    assert row['winner_tied'] is True


def test_no_votes_means_the_staff_names_the_winner(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)

    closed = client.post('/api/admin/contests/%s/close' % contest['id'],
                         json={}, headers=auth(admin))
    row = closed.get_json()['contest']

    assert row['winner'] is None
    assert row['winner_source'] == 'votes'

    named = client.post('/api/admin/contests/%s/winner' % contest['id'],
                        json={'winner': 'traveller'}, headers=auth(admin))
    assert named.status_code == 200, named.get_json()
    assert named.get_json()['contest']['winner'] == 'traveller'
    assert named.get_json()['contest']['winner_source'] == 'admin'

    notes = list(main.mongo.db[main.NOTIFICATION_COLLECTION].find(
        {'user': 'traveller', 'kind': 'contest_result'}
    ))
    assert notes, 'naming a winner did not tell the winner'


def test_staff_can_name_a_winner_before_a_close(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)

    named = client.post('/api/admin/contests/%s/winner' % contest['id'],
                        json={'winner': 'traveller'}, headers=auth(admin))

    assert named.status_code == 200, named.get_json()
    assert named.get_json()['contest']['winner'] == 'traveller'
    assert named.get_json()['contest']['status'] == 'open'

    # A name that never entered is refused.
    refused = client.post('/api/admin/contests/%s/winner' % contest['id'],
                          json={'winner': 'ghost'}, headers=auth(admin))
    assert refused.status_code == 400


def test_staff_can_fix_an_open_contest(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)

    edited = client.post('/api/admin/contests/%s' % contest['id'],
                         json={'prize': 'A week in Dahab'}, headers=auth(admin))
    assert edited.status_code == 200, edited.get_json()
    assert edited.get_json()['contest']['prize'] == 'A week in Dahab'

    client.post('/api/admin/contests/%s/close' % contest['id'], json={},
                headers=auth(admin))
    late = client.post('/api/admin/contests/%s' % contest['id'],
                       json={'prize': 'Something else'}, headers=auth(admin))
    assert late.status_code == 409
    assert late.get_json()['code'] == 'contest_closed'

    assert list(main.mongo.db[main.AUDIT_COLLECTION].find({'action': 'contest.edit'}))


def test_staff_can_take_a_bad_entry_out(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)
    entry = entry_of(client, contest, member, 'traveller')['entry_id']

    removed = client.delete(
        '/api/admin/contests/%s/entries/%s' % (contest['id'], entry),
        headers=auth(admin)
    )
    assert removed.status_code == 200, removed.get_json()

    assert detail(client, contest, admin)['entries'] == []
    assert listing(client, admin)[0]['entries'] == 0
    assert list(main.mongo.db[main.AUDIT_COLLECTION].find(
        {'action': 'contest.entry.delete'}
    ))


def test_a_member_cannot_use_the_staff_contest_routes(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)
    entry = entry_of(client, contest, member, 'traveller')['entry_id']

    assert client.post('/api/admin/contests/%s/winner' % contest['id'],
                       json={'winner': 'traveller'},
                       headers=auth(member)).status_code == 403
    assert client.post('/api/admin/contests/%s' % contest['id'],
                       json={'prize': 'mine'},
                       headers=auth(member)).status_code == 403
    assert client.delete(
        '/api/admin/contests/%s/entries/%s' % (contest['id'], entry),
        headers=auth(member)
    ).status_code == 403


def test_closing_an_account_takes_its_entry_and_its_vote(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    voter = make_user('voter')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    entry = entry_of(client, contest, voter, 'writer')['entry_id']
    vote(client, contest, entry, voter)

    closed = client.delete('/api/account', headers=auth(voter))
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['removed']['contest_votes_withdrawn'] == 1
    assert entry_of(client, contest, admin, 'writer')['votes'] == 0

    gone = client.delete('/api/account', headers=auth(writer))
    assert gone.status_code == 200, gone.get_json()
    assert gone.get_json()['removed']['community_contest_entries'] == 1
    assert detail(client, contest, admin)['entries'] == []


def test_a_moderator_cannot_use_the_staff_contest_routes(client):
    admin = make_user('boss', role='admin')
    moderator = make_user('keeper', role='moderator')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    enter(client, contest, member)
    entry = entry_of(client, contest, moderator, 'traveller')['entry_id']

    # A moderator acts on content; opening, editing, closing and judging a
    # contest is an admin's work, and the routes say so.
    assert client.get('/api/admin/contests',
                      headers=auth(moderator)).status_code == 403
    assert client.post('/api/admin/contests',
                       json={'title': 'Mine', 'prize': 'Mine'},
                       headers=auth(moderator)).status_code == 403
    assert client.post('/api/admin/contests/%s/close' % contest['id'],
                       json={}, headers=auth(moderator)).status_code == 403
    assert client.post('/api/admin/contests/%s/winner' % contest['id'],
                       json={'winner': 'traveller'},
                       headers=auth(moderator)).status_code == 403
    assert client.post('/api/admin/contests/%s' % contest['id'],
                       json={'prize': 'Mine'},
                       headers=auth(moderator)).status_code == 403
    assert client.delete(
        '/api/admin/contests/%s/entries/%s' % (contest['id'], entry),
        headers=auth(moderator)
    ).status_code == 403


def test_voting_is_rate_limited(client):
    main.CONTEST_VOTE_BUCKETS.clear()
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    voter = make_user('voter')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    entry = entry_of(client, contest, voter, 'writer')['entry_id']

    try:
        for _ in range(120):
            allowed = vote(client, contest, entry, voter)
            assert allowed.status_code == 200, allowed.get_json()

        over = vote(client, contest, entry, voter)
        assert over.status_code == 429
    finally:
        main.CONTEST_VOTE_BUCKETS.clear()


def test_entering_is_rate_limited(client):
    main.CONTEST_ENTRY_BUCKETS.clear()
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    contest = make_contest(client, admin)
    url = '/api/community/contests/%s/enter' % contest['id']

    try:
        for _ in range(30):
            client.post(url, json={'note': NOTE}, headers=auth(member))

        over = client.post(url, json={'note': NOTE}, headers=auth(member))
        assert over.status_code == 429
    finally:
        main.CONTEST_ENTRY_BUCKETS.clear()


def test_the_winner_comes_from_every_entry(client):
    admin = make_user('boss', role='admin')
    contest = make_contest(client, admin)
    cid = contest['id']

    # More entries than the page the ranking used to read, and the votes are
    # on the last of them.
    rows = [
        {
            'contest_id': cid,
            'username': 'writer%d' % index,
            'note': 'entry',
            'at': main.utc_now()
        }
        for index in range(205)
    ]
    main.mongo.db.community_contest_entries.insert_many(rows)

    late = main.mongo.db.community_contest_entries.find_one(
        {'username': 'writer204'}
    )

    for voter in ('ana', 'bassem', 'cam'):
        main.mongo.db.community_contest_votes.insert_one({
            'contest_id': cid,
            'voter_username': voter,
            'entry_id': str(late['_id']),
            'at': main.utc_now()
        })

    closed = client.post('/api/admin/contests/%s/close' % cid, json={},
                         headers=auth(admin))
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['contest']['winner'] == 'writer204'


def test_a_vote_that_lived_in_the_array_becomes_a_row(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    entry = entry_of(client, contest, admin, 'writer')['entry_id']

    # The shape an entry had before votes got rows of their own, with the same
    # member twice, which the array could hold and a row cannot.
    main.mongo.db.community_contest_entries.update_one(
        {'_id': main.safe_object_id(entry)},
        {'$set': {'votes': ['voter', 'voter']}}
    )

    main._contest_votes_backfill_done['done'] = False
    client.get('/api/community/contests', headers=auth(admin))

    assert entry_of(client, contest, admin, 'writer')['votes'] == 1
    assert main.mongo.db.community_contest_votes.count_documents({}) == 1
    assert not list(main.mongo.db.community_contest_entries.find(
        {'votes.0': {'$exists': True}}
    ))


def test_closing_an_account_keeps_the_contest_but_drops_the_name(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    watcher = make_user('watcher')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    client.post('/api/admin/contests/%s/winner' % contest['id'],
                json={'winner': 'writer'}, headers=auth(admin))

    gone = client.delete('/api/account', headers=auth(writer))
    assert gone.status_code == 200, gone.get_json()
    assert gone.get_json()['removed']['contest_wins_anonymised'] == 1

    row = [item for item in listing(client, watcher) if item['id'] == contest['id']][0]
    assert row['winner'] == 'deleted_user'
    assert row['entries'] == 0

    closed = client.delete('/api/account', headers=auth(admin))
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['removed']['contests_created_anonymised'] == 1

    # The contest stays: it is a place other people may still be in.
    assert [item for item in listing(client, watcher) if item['id'] == contest['id']]


def test_an_admin_deletes_a_contest_with_its_entries_and_votes(client):
    admin = make_user('boss', role='admin')
    writer = make_user('writer')
    voter = make_user('voter')
    contest = make_contest(client, admin)
    enter(client, contest, writer)
    entry = entry_of(client, contest, voter, 'writer')['entry_id']
    vote(client, contest, entry, voter)

    gone = client.delete('/api/admin/contests/%s' % contest['id'],
                         headers=auth(admin))

    assert gone.status_code == 200, gone.get_json()
    assert gone.get_json()['ok'] is True

    assert not list(main.mongo.db.community_contests.find({}))
    assert not list(main.mongo.db.community_contest_entries.find({}))
    assert not list(main.mongo.db.community_contest_votes.find({}))
    assert list(main.mongo.db[main.AUDIT_COLLECTION].find(
        {'action': 'contest.delete'}
    ))


def test_only_an_admin_deletes_a_contest(client):
    admin = make_user('boss', role='admin')
    member = make_user('traveller')
    moderator = make_user('keeper', role='moderator')
    contest = make_contest(client, admin)
    url = '/api/admin/contests/%s' % contest['id']

    assert client.delete(url).status_code == 401
    assert client.delete(url, headers=auth(member)).status_code == 403
    assert client.delete(url, headers=auth(moderator)).status_code == 403
    assert list(main.mongo.db.community_contests.find({}))


def test_deleting_a_contest_that_is_not_there_is_a_404(client):
    admin = make_user('boss', role='admin')

    assert client.delete('/api/admin/contests/%s' % ('0' * 24),
                         headers=auth(admin)).status_code == 404
    assert client.delete('/api/admin/contests/not-an-id',
                         headers=auth(admin)).status_code == 404
