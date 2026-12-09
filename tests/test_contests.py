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
