"""Two exits that remove rows instead of leaving a tombstone.

1. An author can delete one of their own messages for good. The moderation
   soft delete in /api/community/delete is untouched and still leaves the
   tombstone, because a hidden message should be visible as hidden.

2. A signed-in account can close itself. The caller comes from the token, so
   there is no id in the request that could name anyone else, and everything
   the account owns goes with it: the row, the profile fields on it, its
   messages, its files, its grants and its session.
"""

from conftest import auth, main, make_user


def send(client, user, text='hello there', **extra):
    body = {'room': 'global_group', 'message': text}
    body.update(extra)

    response = client.post('/api/community/send', json=body, headers=auth(user))

    assert response.status_code == 201, response.get_json()

    return response.get_json()['data']['msg_id']


def messages(room='global_group'):
    return list(main.mongo.db.community_messages.find({'room': room}))


# ------------------------------------------------------------------ one message

def test_author_deletes_their_own_message_for_good(client):
    writer = make_user('writer')
    msg_id = send(client, writer, 'this one goes')

    response = client.delete('/api/community/message/' + msg_id,
                             headers=auth(writer))

    assert response.status_code == 200
    payload = response.get_json()

    assert payload['data']['msg_id'] == msg_id
    assert payload['data']['deleted'] is True

    # The row is gone, not flagged.
    assert main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(msg_id)}) is None
    assert messages() == []

    # And it is gone from what the room serves.
    history = client.get('/api/community/history?room=global_group',
                         headers=auth(writer))

    assert history.status_code == 200
    assert [row['msg_id'] for row in history.get_json()] == []


def test_nobody_can_hard_delete_someone_elses_message(client):
    writer = make_user('writer')
    stranger = make_user('stranger')
    moderator = make_user('mod', role='moderator')

    msg_id = send(client, writer, 'not yours')

    for attacker in (stranger, moderator):
        refused = client.delete('/api/community/message/' + msg_id,
                                headers=auth(attacker))

        assert refused.status_code == 403
        assert refused.get_json()['message'] == (
            'You can only delete your own messages'
        )

    assert main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(msg_id)}) is not None

    anonymous = client.delete('/api/community/message/' + msg_id)

    assert anonymous.status_code == 401
    assert anonymous.get_json()['code'] == 'auth_required'


def test_hard_delete_rejects_a_bad_or_missing_id(client):
    writer = make_user('writer')

    assert client.delete('/api/community/message/not-an-id',
                         headers=auth(writer)).status_code == 400

    missing = client.delete('/api/community/message/%s' %
                            main.ObjectId(), headers=auth(writer))

    assert missing.status_code == 404
    assert missing.get_json()['message'] == 'Message not found'


def test_hard_delete_takes_the_file_with_it(client):
    writer = make_user('writer')

    stored = main.fs.put(b'fake-png-bytes', filename='pic.png')
    file_url = '/api/community/media/%s' % stored

    msg_id = send(client, writer, 'with a picture', file_url=file_url)

    assert main.fs.exists(stored)

    response = client.delete('/api/community/message/' + msg_id,
                             headers=auth(writer))

    assert response.status_code == 200
    assert response.get_json()['data']['file_removed'] is True
    assert not main.fs.exists(stored)


def test_the_soft_delete_still_leaves_a_tombstone(client):
    # The moderation shape must not change: this is the route an admin hides
    # a message with, and the room keeps the gap.
    writer = make_user('writer')
    msg_id = send(client, writer, 'hidden, not removed')

    response = client.delete('/api/community/delete',
                             json={'msg_id': msg_id}, headers=auth(writer))

    assert response.status_code == 200

    row = main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(msg_id)})

    assert row is not None
    assert row['deleted'] is True
    assert row['message'] == 'This message was deleted.'


# ------------------------------------------------------------------ the account

def test_closing_an_account_removes_everything_it_owns(client):
    leaver = make_user('leaver')
    other = make_user('other')

    stored = main.fs.put(b'fake-png-bytes', filename='pic.png')
    own_file_url = '/api/community/media/%s' % stored

    send(client, leaver, 'mine to lose', file_url=own_file_url)
    send(client, leaver, 'second one')

    kept_id = send(client, other, 'someone else stays')

    # Rows that belong to the account in other tables.
    main.mongo.db.community_typing.insert_one(
        {'room': 'global_group', 'username': 'leaver'})
    main.mongo.db.community_presence.insert_one(
        {'username': 'leaver', 'online': True})
    main.mongo.db.password_resets.insert_one(
        {'user_id': str(leaver['_id']), 'username': 'leaver',
         'token_hash': 'x', 'used_at': None})
    main.mongo.db[main.VERIFICATION_COLLECTION].insert_one(
        {'target_id': str(leaver['_id']), 'target_username': 'leaver',
         'action': 'user.verify', 'verified': True, 'reason': 'was a guide'})
    main.mongo.db.chat_history.insert_one(
        {'user_id': str(leaver['_id']), 'query': 'q', 'response': 'r'})

    # The other account's message carries a reaction and a read receipt
    # from the leaver.
    main.mongo.db.community_messages.update_one(
        {'_id': main.safe_object_id(kept_id)},
        {'$set': {'reactions.leaver': 'love', 'read_by': ['leaver', 'other']}})

    headers = auth(leaver)
    response = client.delete('/api/account', headers=headers)

    assert response.status_code == 200
    payload = response.get_json()

    assert payload['message'] == 'Account deleted.'
    removed = payload['removed']

    assert removed['account'] == 1
    assert removed['messages'] == 2
    assert removed['message_files'] == 1
    assert removed['typing'] == 1
    assert removed['presence'] == 1
    assert removed['password_resets'] == 1
    assert removed['verification_grants'] == 1
    assert removed['chat_history'] == 1
    assert removed['reactions'] == 1
    assert removed['read_receipts'] == 1

    # The account and its profile fields are gone.
    assert main.mongo.db.users.find_one({'_id': leaver['_id']}) is None
    assert main.mongo.db.community_messages.count_documents(
        {'username': 'leaver'}) == 0
    assert not main.fs.exists(stored)

    # The other account is untouched apart from losing the leaver's traces.
    assert main.mongo.db.users.find_one({'_id': other['_id']}) is not None
    kept = main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(kept_id)})

    assert kept['message'] == 'someone else stays'
    assert 'leaver' not in kept.get('reactions', {})
    assert kept['read_by'] == ['other']

    # The session is over: the same token is refused everywhere.
    assert client.get('/svc/me', headers=headers).status_code == 401
    assert client.get('/api/community/history?room=global_group',
                      headers=headers).status_code == 401
    assert client.get('/api/profile', headers=headers).status_code == 401


def test_the_request_cannot_name_someone_else(client):
    # There is no id to send, and sending one anyway changes nothing.
    caller = make_user('caller')
    victim = make_user('victim')

    send(client, victim, 'still here')

    response = client.delete('/api/account', headers=auth(caller), json={
        'user_id': str(victim['_id']),
        'username': 'victim',
        '_id': str(victim['_id'])
    })

    assert response.status_code == 200

    assert main.mongo.db.users.find_one({'_id': caller['_id']}) is None
    assert main.mongo.db.users.find_one({'_id': victim['_id']}) is not None
    assert main.mongo.db.community_messages.count_documents(
        {'username': 'victim'}) == 1


def test_an_anonymous_call_deletes_nothing(client):
    user = make_user('safe')
    send(client, user, 'stays')

    response = client.delete('/api/account')

    assert response.status_code == 401
    assert response.get_json()['code'] == 'auth_required'
    assert main.mongo.db.users.find_one({'_id': user['_id']}) is not None
    assert main.mongo.db.community_messages.count_documents(
        {'username': 'safe'}) == 1


def test_a_room_the_account_opened_stays_open(client):
    # Closing an account is not a moderation decision, so the room and
    # everybody else's messages in it survive.
    owner = make_user('roomowner')
    guest = make_user('guest')

    room = client.post('/api/community/create-room', headers=auth(owner), json={
        'room_name': 'Luxor tips', 'description': 'share'
    })

    assert room.status_code in (200, 201), room.get_json()
    room_id = room.get_json()['room_id']

    # A room takes words only from the people in it, so the guest is put in
    # first; what this test is about is what closing the account leaves behind.
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room_id},
        {'$addToSet': {'members': 'guest'}}
    )

    client.post('/api/community/send', headers=auth(guest),
                json={'room': room_id, 'message': 'guest stays'})

    assert client.delete('/api/account',
                         headers=auth(owner)).status_code == 200

    assert main.mongo.db.custom_rooms.find_one({'room_id': room_id}) is not None
    assert main.mongo.db.community_messages.count_documents(
        {'room': room_id, 'username': 'guest'}) == 1
    assert main.mongo.db.community_messages.count_documents(
        {'room': room_id, 'username': 'roomowner'}) == 0
