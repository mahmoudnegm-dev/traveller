"""Friends are a request, an answer, and one row for the pair."""

from conftest import auth, main, make_user


def ask(client, who, whom):
    return client.post('/api/community/friends/request',
                       json={'username': whom}, headers=auth(who))


def answer(client, who, whom, accept):
    return client.post('/api/community/friends/respond',
                       json={'username': whom, 'accept': accept}, headers=auth(who))


def test_a_request_shows_on_both_sides_until_it_is_answered(client):
    mona = make_user('mona')
    sam = make_user('sam')

    assert ask(client, mona, 'sam').status_code == 201

    mine = client.get('/api/community/friends', headers=auth(mona)).get_json()
    assert mine['outgoing'] == ['sam']
    assert mine['friends'] == []

    theirs = client.get('/api/community/friends', headers=auth(sam)).get_json()
    assert theirs['incoming'] == ['mona']

    assert answer(client, sam, 'mona', True).status_code == 200

    assert client.get('/api/community/friends',
                      headers=auth(mona)).get_json()['friends'] == ['sam']
    assert client.get('/api/community/friends',
                      headers=auth(sam)).get_json()['friends'] == ['mona']


def test_only_the_person_asked_can_answer(client):
    mona = make_user('mona')
    sam = make_user('sam')

    ask(client, mona, 'sam')

    refused = answer(client, mona, 'sam', True)
    assert refused.status_code == 403

    # Still waiting for sam, and nobody is a friend yet.
    assert client.get('/api/community/friends',
                      headers=auth(mona)).get_json()['friends'] == []


def test_declining_clears_it_and_the_pair_can_ask_again(client):
    mona = make_user('mona')
    sam = make_user('sam')

    ask(client, mona, 'sam')
    assert answer(client, sam, 'mona', False).status_code == 200
    assert client.get('/api/community/friends',
                      headers=auth(mona)).get_json()['outgoing'] == []

    again = ask(client, mona, 'sam')
    assert again.status_code == 201, again.get_json()


def test_a_second_ask_is_not_a_second_request(client):
    mona = make_user('mona')
    sam = make_user('sam')

    ask(client, mona, 'sam')
    second = ask(client, mona, 'sam')

    assert second.status_code == 200
    assert second.get_json()['already'] is True
    assert main.mongo.db.community_friends.count_documents({}) == 1


def test_you_cannot_add_yourself_or_a_stranger(client):
    mona = make_user('mona')

    assert ask(client, mona, 'mona').status_code == 400
    assert ask(client, mona, 'nobody_at_all').status_code == 404


def test_purging_an_account_takes_its_friendships(client):
    mona = make_user('mona')
    sam = make_user('sam')
    omar = make_user('omar')

    ask(client, mona, 'sam')
    answer(client, sam, 'mona', True)
    ask(client, mona, 'omar')

    removed = main.purge_account(mona)

    assert removed['friends'] == 2
    assert client.get('/api/community/friends',
                      headers=auth(sam)).get_json()['friends'] == []
    assert client.get('/api/community/friends',
                      headers=auth(omar)).get_json()['incoming'] == []


def test_the_person_asked_hears_about_it(client):
    mona = make_user('mona')
    sam = make_user('sam')

    ask(client, mona, 'sam')

    rows = list(main.mongo.db.community_notifications.find({'user': 'sam'}))
    assert [row['kind'] for row in rows] == ['friend_request']
    assert rows[0]['actor'] == 'mona'

    answer(client, sam, 'mona', True)

    heard = list(main.mongo.db.community_notifications.find({'user': 'mona'}))
    assert [row['kind'] for row in heard] == ['friend_accepted']


def test_a_blocked_pair_cannot_ask(client):
    mona = make_user('mona')
    sam = make_user('sam')

    assert client.post('/api/community/block/sam',
                       headers=auth(mona)).status_code in (200, 201)

    refused = ask(client, sam, 'mona')
    assert refused.status_code == 403
    assert main.mongo.db.community_friends.count_documents({}) == 0
