"""The chat's own rules: the agreement on the account, the badge on a name,
blocking, banning and taking an account out of the community.

Every check here is about what the server does, because the point of this
work is that none of it lives in a browser any more.
"""

from conftest import auth, main, make_user


def make_room(client, user, other=None):
    response = client.post('/api/community/create-room',
                           json={'room_name': 'audit room'},
                           headers=auth(user))
    assert response.status_code in (200, 201), response.get_json()
    room = response.get_json()['room_id']
    if other:
        main.mongo.db.custom_rooms.update_one(
            {'room_id': room},
            {'$set': {'members': [user['username'], other['username']]}}
        )
    return room


def test_reading_is_open_and_writing_needs_the_rules(client):
    quiet = make_user('quiet', accepted=False)
    other = make_user('other')

    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'hello from other'},
                headers=auth(other))

    # Reading works before agreeing to anything.
    history = client.get('/api/community/history?room=global_group',
                         headers=auth(quiet))
    assert history.status_code == 200
    assert len(history.get_json()) == 1

    # Writing does not.
    refused = client.post('/api/community/send',
                          json={'room': 'global_group', 'message': 'hi'},
                          headers=auth(quiet))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'rules_required'

    room = client.post('/api/community/create-room',
                       json={'room_name': 'nope'},
                       headers=auth(quiet))
    assert room.status_code == 403
    assert room.get_json()['code'] == 'rules_required'


def test_accepting_the_rules_is_recorded_on_the_account(client):
    user = make_user('newcomer', accepted=False)

    state = client.get('/api/community/rules-state', headers=auth(user))
    assert state.status_code == 200
    assert state.get_json()['accepted'] is False
    assert state.get_json()['version'] == main.RULES_VERSION

    accepted = client.post('/api/community/accept-rules', headers=auth(user))
    assert accepted.status_code == 200
    assert accepted.get_json()['accepted'] is True

    row = main.mongo.db.users.find_one({'username': 'newcomer'})
    assert row['rules_version'] == main.RULES_VERSION
    assert row.get('rules_accepted_at')

    after = client.get('/api/community/rules-state', headers=auth(user))
    assert after.get_json()['accepted'] is True

    # And the account can now write.
    sent = client.post('/api/community/send',
                       json={'room': 'global_group', 'message': 'hello'},
                       headers=auth(user))
    assert sent.status_code in (200, 201), sent.get_json()

    # /svc/me says the same thing, so a page never has to guess.
    me = client.get('/svc/me', headers=auth(user))
    assert me.get_json()['user']['rules_accepted'] is True


def test_an_older_agreement_is_asked_again(client):
    user = make_user('returning', accepted=False)
    main.mongo.db.users.update_one(
        {'username': 'returning'},
        {'$set': {'rules_version': '2020-01-01'}}
    )

    state = client.get('/api/community/rules-state', headers=auth(user))
    assert state.get_json()['accepted'] is False

    refused = client.post('/api/community/send',
                          json={'room': 'global_group', 'message': 'hi'},
                          headers=auth(user))
    assert refused.status_code == 403


def test_the_badge_is_read_from_the_account_on_every_row(client):
    writer = make_user('guide')
    reader = make_user('reader')

    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'first'},
                headers=auth(writer))

    rows = client.get('/api/community/history?room=global_group',
                      headers=auth(reader)).get_json()
    assert rows[0]['verified'] is False

    main.mongo.db.users.update_one({'username': 'guide'}, {'$set': {'verified': True}})
    rows = client.get('/api/community/history?room=global_group',
                      headers=auth(reader)).get_json()
    assert rows[0]['verified'] is True

    # Revoking takes the badge off the same message, without touching it.
    main.mongo.db.users.update_one({'username': 'guide'}, {'$set': {'verified': False}})
    rows = client.get('/api/community/history?room=global_group',
                      headers=auth(reader)).get_json()
    assert rows[0]['verified'] is False

    # The people list carries it too, and the badge on a fresh message. A
    # person who has written something is in the list, so a row without the
    # badge can be read from it.
    main.mongo.db.users.update_one({'username': 'guide'}, {'$set': {'verified': True}})
    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'reading along'},
                headers=auth(reader))
    people = client.get('/api/community/users', headers=auth(reader)).get_json()
    flags = {p['username']: p['verified'] for p in people}
    assert flags['guide'] is True
    assert flags['reader'] is False


def test_blocking_hides_the_person_and_closes_the_room(client):
    me = make_user('blocker')
    them = make_user('blocked')
    # Made before the message goes out: the room only shows what was written
    # after a person joined it.
    onlooker = make_user('onlooker')
    room = make_room(client, me, them)

    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'still here'},
                headers=auth(them))

    blocked = client.post('/api/community/block/blocked',
                          json={'reason': 'kept messaging me'},
                          headers=auth(me))
    assert blocked.status_code == 201
    assert blocked.get_json()['blocked'] is True

    # A second block is not a second row.
    client.post('/api/community/block/blocked', json={}, headers=auth(me))
    assert main.mongo.db.community_blocks.count_documents({}) == 1

    # Their words are gone from my view of the room, and still in everyone else's.
    mine = client.get('/api/community/history?room=global_group',
                      headers=auth(me)).get_json()
    assert all(row['username'] != 'blocked' for row in mine)
    theirs = client.get('/api/community/history?room=global_group',
                        headers=auth(onlooker)).get_json()
    assert any(row['username'] == 'blocked' for row in theirs)

    # The private room between us is closed, in both directions.
    for sender, who in ((me, 'me'), (them, 'them')):
        refused = client.post('/api/community/send',
                              json={'room': room, 'message': 'hi'},
                              headers=auth(sender))
        assert refused.status_code == 403, who
        assert refused.get_json()['code'] == 'blocked'

    listed = client.get('/api/community/blocks', headers=auth(me)).get_json()
    assert listed['count'] == 1
    assert listed['blocked'][0]['username'] == 'blocked'
    assert listed['blocked'][0]['reason'] == 'kept messaging me'

    # Unblocking opens it again.
    undone = client.delete('/api/community/block/blocked', headers=auth(me))
    assert undone.status_code == 200
    again = client.get('/api/community/history?room=global_group',
                       headers=auth(me)).get_json()
    assert any(row['username'] == 'blocked' for row in again)
    sent = client.post('/api/community/send',
                       json={'room': room, 'message': 'back'},
                       headers=auth(me))
    assert sent.status_code in (200, 201), sent.get_json()


def test_a_ban_stops_a_session_that_is_already_open(client):
    admin = make_user('admin_one', role='super_admin')
    trouble = make_user('trouble')

    assert client.post('/api/community/send',
                       json={'room': 'global_group', 'message': 'before'},
                       headers=auth(trouble)).status_code in (200, 201)

    banned = client.post('/api/admin/users/trouble/ban',
                         json={'reason': 'spam in the room'},
                         headers=auth(admin))
    assert banned.status_code == 200
    assert banned.get_json()['banned'] is True

    row = main.mongo.db.users.find_one({'username': 'trouble'})
    assert row['banned'] is True
    assert row['banned_reason'] == 'spam in the room'

    # The session they already hold dies (the ban moves their token version,
    # so the old token answers auth_required), and signing in says why.
    refused = client.post('/api/community/send',
                          json={'room': 'global_group', 'message': 'after'},
                          headers=auth(trouble))
    assert refused.status_code in (401, 403)
    if refused.status_code == 403:
        assert refused.get_json()['code'] == 'banned'

    sign_in = client.post('/login',
                          json={'email': 'trouble@example.com',
                                'password': 'secret123'})
    assert sign_in.status_code == 403
    assert sign_in.get_json()['code'] == 'banned'

    # A reason is required, and unbanning lets them back in.
    assert client.post('/api/admin/users/trouble/ban', json={},
                       headers=auth(admin)).status_code == 400
    assert client.post('/api/admin/users/trouble/unban',
                       headers=auth(admin)).status_code == 200
    assert client.post('/login',
                       json={'email': 'trouble@example.com',
                             'password': 'secret123'}).status_code == 200


def test_removing_from_the_community_keeps_the_account(client):
    admin = make_user('admin_two', role='super_admin')
    leaver = make_user('leaver')

    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'goodbye'},
                headers=auth(leaver))
    client.post('/api/community/posts',
                json={'title': 'a post', 'body': 'some words', 'media': []},
                headers=auth(leaver))
    before = main.mongo.db.users.find_one({'username': 'leaver'})

    removed = client.post('/api/admin/users/leaver/remove-from-community',
                          headers=auth(admin))
    assert removed.status_code == 200
    counts = removed.get_json()['removed']
    assert counts['messages'] == 1
    assert counts['posts'] == 1

    after = main.mongo.db.users.find_one({'username': 'leaver'})
    assert after['_id'] == before['_id']
    assert after['community_left'] is True
    assert after.get('rules_version') in (None, '')

    assert main.mongo.db.community_messages.count_documents({}) == 0
    assert main.mongo.db.community_posts.count_documents({}) == 0

    # The account still signs in, and is not in the list of people to chat with.
    assert client.post('/login',
                       json={'email': 'leaver@example.com',
                             'password': 'secret123'}).status_code == 200
    people = client.get('/api/community/users', headers=auth(admin)).get_json()
    assert all(p['username'] != 'leaver' for p in people)

    # Coming back means accepting the rules again.
    back = client.post('/api/community/send',
                       json={'room': 'global_group', 'message': 'hello again'},
                       headers=auth(after))
    assert back.status_code == 403
    assert back.get_json()['code'] == 'rules_required'


def test_only_an_admin_can_ban_or_remove(client):
    member = make_user('plain')
    target = make_user('victim')

    assert client.post('/api/admin/users/victim/ban',
                       json={'reason': 'because'},
                       headers=auth(member)).status_code == 403
    assert client.post('/api/admin/users/victim/remove-from-community',
                       headers=auth(member)).status_code == 403
    assert main.mongo.db.users.find_one({'username': 'victim'}) is not None
