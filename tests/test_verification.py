"""Verification is a grant, and the profile belongs to its owner.

Two rules are pinned here.

1. Verification is a grant one admin makes on one account, with a reason, and
   an admin can take it back. It is never self-service: the profile route does
   not accept the flag at all, the grant route refuses the admin's own account,
   and the flag has exactly one writer.

2. The profile's own words - description, country, the history in Egypt - are
   written by the owner and nobody else, and the badge is read from the account
   every time, never copied onto anything, so a revoked badge disappears
   everywhere at once.
"""

import inspect

from conftest import auth, main, make_user


def admin_token(username='boss'):
    user = make_user(username, role='admin')
    return user, auth(user)


def test_only_an_admin_may_grant(client):
    target = make_user('guide')

    member = auth(make_user('plain'))
    moderator = auth(make_user('mod', role='moderator'))
    _, admin = admin_token()

    body = {'reason': 'Ran trips in Luxor for six years.'}

    assert client.post('/api/admin/users/%s/verify' % target['_id'],
                       json=body, headers=member).status_code == 404
    assert client.post('/api/admin/users/%s/verify' % target['_id'],
                       json=body, headers=moderator).status_code == 404

    stranger = client.post('/api/admin/users/%s/verify' % target['_id'],
                           json=body)
    assert stranger.status_code == 401

    granted = client.post('/api/admin/users/%s/verify' % target['_id'],
                          json=body, headers=admin)

    assert granted.status_code == 200
    payload = granted.get_json()

    assert payload['verified'] is True
    assert payload['verification']['granted_by'] == 'boss'
    assert payload['verification']['reason'] == body['reason']

    stored = main.mongo.db.users.find_one({'_id': target['_id']})
    assert stored['verified'] is True
    assert stored['verification']['reason'] == body['reason']


def test_nobody_can_verify_themselves(client):
    # 1. The profile route does not carry the flag: sending it changes nothing.
    member_user = make_user('sneaky')
    member = auth(member_user)

    response = client.post('/api/update-profile',
                           json={'bio': 'hello', 'verified': True},
                           headers=member)

    assert response.status_code == 200
    assert main.mongo.db.users.find_one(
        {'_id': member_user['_id']}).get('verified') is None

    # 2. The grant route refuses the admin's own account.
    admin_user, admin = admin_token()

    own = client.post('/api/admin/users/%s/verify' % admin_user['_id'],
                      json={'reason': 'me'}, headers=admin)

    assert own.status_code == 409
    assert own.get_json()['message'] == 'You cannot verify your own account.'
    assert main.mongo.db.users.find_one(
        {'_id': admin_user['_id']}).get('verified') is None

    # 3. The flag has one writer: only set_verified touches it.
    source = inspect.getsource(main)
    writers = [
        line.strip()
        for line in source.splitlines()
        if '"verified"' in line and 'update_one' not in line
        and 'set' in line and 'set_verified' not in line
    ]

    assert all('"$set": {"verified": verified' in line
               for line in writers), writers


def test_a_reason_is_required_and_capped(client):
    target = make_user('guide')
    _, admin = admin_token()

    missing = client.post('/api/admin/users/%s/verify' % target['_id'],
                          json={}, headers=admin)

    assert missing.status_code == 400
    assert missing.get_json()['field'] == 'reason'

    blank = client.post('/api/admin/users/%s/verify' % target['_id'],
                        json={'reason': '   '}, headers=admin)

    assert blank.status_code == 400

    long_reason = client.post('/api/admin/users/%s/verify' % target['_id'],
                              json={'reason': 'x' * 501}, headers=admin)

    assert long_reason.status_code == 400
    assert '500' in long_reason.get_json()['message']


def test_granting_twice_is_refused(client):
    target = make_user('guide')
    _, admin = admin_token()
    body = {'reason': 'known guide'}

    first = client.post('/api/admin/users/%s/verify' % target['_id'],
                        json=body, headers=admin)

    assert first.status_code == 200

    second = client.post('/api/admin/users/%s/verify' % target['_id'],
                         json=body, headers=admin)

    assert second.status_code == 409
    assert second.get_json()['message'] == 'That account is already verified.'

    # One grant, one log row: the refusal did not write anything.
    assert main.mongo.db[main.VERIFICATION_COLLECTION].count_documents(
        {'target_id': str(target['_id'])}) == 1


def test_revoking_keeps_both_stories(client):
    target = make_user('guide')
    _, admin = admin_token()

    client.post('/api/admin/users/%s/verify' % target['_id'],
                json={'reason': 'Ran trips in Luxor.'}, headers=admin)

    revoked = client.post('/api/admin/users/%s/unverify' % target['_id'],
                          json={'reason': 'Asked for it to be removed.'},
                          headers=admin)

    assert revoked.status_code == 200
    payload = revoked.get_json()

    assert payload['verified'] is False
    assert payload['verification']['reason'] == 'Ran trips in Luxor.'
    assert payload['verification']['revoked_by'] == 'boss'
    assert payload['verification']['revocation_reason'] == \
        'Asked for it to be removed.'

    stored = main.mongo.db.users.find_one({'_id': target['_id']})
    assert stored['verified'] is False

    history = client.get('/api/admin/users/%s/verification' % target['_id'],
                         headers=admin).get_json()['history']

    assert [row['action'] for row in history] == ['user.unverify',
                                                  'user.verify']
    assert history[1]['reason'] == 'Ran trips in Luxor.'

    # Revoking twice is refused rather than silently accepted.
    again = client.post('/api/admin/users/%s/unverify' % target['_id'],
                        json={'reason': 'again'}, headers=admin)

    assert again.status_code == 409


def test_revoking_is_not_a_soft_ban(client):
    target = make_user('guide')
    headers = auth(target)
    _, admin = admin_token()

    client.post('/api/admin/users/%s/verify' % target['_id'],
                json={'reason': 'known'}, headers=admin)

    version_before = main.mongo.db.users.find_one(
        {'_id': target['_id']}).get('token_version', 0)

    client.post('/api/admin/users/%s/unverify' % target['_id'],
                json={'reason': 'not any more'}, headers=admin)

    version_after = main.mongo.db.users.find_one(
        {'_id': target['_id']}).get('token_version', 0)

    # Nothing else moved: the session survives and the member still works.
    assert version_before == version_after
    assert client.get('/svc/me', headers=headers).status_code == 200
    assert client.get('/api/community/rooms', headers=headers).status_code == 200

    stored = main.mongo.db.users.find_one({'_id': target['_id']})
    assert stored.get('status') != 'banned'
    assert stored.get('role') is None


def test_the_badge_is_read_not_copied(client):
    """An old post cannot carry a badge the account no longer has.

    There is no posts collection in this app yet, so the rule is checked where
    it lives: the profile payload reads the account every time, and the account
    is the only thing the grant writes.
    """
    target = make_user('guide')
    _, admin = admin_token()
    member = auth(target)

    before = client.get('/api/profile/%s' % target['username'],
                        headers=member).get_json()['profile']

    assert before['verified'] is False

    client.post('/api/admin/users/%s/verify' % target['_id'],
                json={'reason': 'known'}, headers=admin)

    during = client.get('/api/profile/%s' % target['username'],
                        headers=member).get_json()['profile']

    assert during['verified'] is True

    client.post('/api/admin/users/%s/unverify' % target['_id'],
                json={'reason': 'revoked'}, headers=admin)

    after = client.get('/api/profile/%s' % target['username'],
                       headers=member).get_json()['profile']

    assert after['verified'] is False
    assert after['verification']['revocation_reason'] == 'revoked'


def test_the_owner_writes_the_profile_fields(client):
    user = make_user('writer')
    member = auth(user)

    body = {
        'bio': 'I travel slowly and eat badly.',
        'country': 'EG',
        'egypt_history': [
            {'place': 'Luxor', 'activity': 'Valley of the Kings at sunrise',
             'stayed': '3 days', 'note': 'with two friends'},
            {'place': 'Aswan', 'stayed': 'a week'},
        ],
    }

    response = client.post('/api/update-profile', json=body, headers=member)

    assert response.status_code == 200

    profile = client.get('/api/profile', headers=member).get_json()['profile']

    assert profile['bio'] == body['bio']
    assert profile['country'] == 'EG'

    # Every entry comes back with all four keys, empty when not given, so the
    # page renders one shape rather than four cases.
    assert profile['egypt_history'] == [
        {'place': 'Luxor', 'activity': 'Valley of the Kings at sunrise',
         'stayed': '3 days', 'note': 'with two friends'},
        {'place': 'Aswan', 'activity': '', 'stayed': 'a week', 'note': ''},
    ]
    assert profile['verified'] is False

    # Another member reads the same three fields.
    other = auth(make_user('reader'))

    seen = client.get('/api/profile/writer', headers=other)

    assert seen.status_code == 200
    assert seen.get_json()['profile']['egypt_history'] == \
        profile['egypt_history']


def test_somebody_else_cannot_write_them(client):
    owner = make_user('owner')
    intruder = make_user('intruder')

    response = client.post('/api/update-profile',
                           json={'bio': 'not mine', 'country': 'FR'},
                           headers=auth(intruder))

    assert response.status_code == 200  # it wrote the intruder's own profile

    stored = main.mongo.db.users.find_one({'_id': owner['_id']})
    assert stored.get('bio') is None

    # An id in the body is ignored: the actor is the token's account.
    client.post('/api/update-profile',
                json={'user_id': str(owner['_id']), 'bio': 'hijacked'},
                headers=auth(intruder))

    stored = main.mongo.db.users.find_one({'_id': owner['_id']})
    assert stored.get('bio') is None


def test_the_history_limits_hold(client):
    member = auth(make_user('limits'))

    too_many = {'egypt_history': [{'place': 'p%d' % i} for i in range(21)]}

    assert client.post('/api/update-profile', json=too_many,
                       headers=member).status_code == 400

    not_a_list = {'egypt_history': 'Luxor'}

    response = client.post('/api/update-profile', json=not_a_list,
                           headers=member)

    assert response.status_code == 400
    assert response.get_json()['field'] == 'egypt_history'

    no_place = {'egypt_history': [{'activity': 'walking'}]}

    response = client.post('/api/update-profile', json=no_place,
                           headers=member)

    assert response.status_code == 400
    assert 'place' in response.get_json()['message']

    too_long = {'egypt_history': [{'place': 'x' * 81}]}

    assert client.post('/api/update-profile', json=too_long,
                       headers=member).status_code == 400

    # The caps on the two plain fields.
    assert client.post('/api/update-profile', json={'bio': 'x' * 401},
                       headers=member).status_code == 400
    assert client.post('/api/update-profile', json={'country': 'x' * 81},
                       headers=member).status_code == 400

    # A good entry still lands after all those refusals.
    ok = client.post('/api/update-profile',
                     json={'egypt_history': [{'place': 'Luxor'}]},
                     headers=member)

    assert ok.status_code == 200


def test_the_profile_needs_a_session(client):
    assert client.get('/api/profile').status_code == 401
    assert client.get('/api/profile/someone').status_code == 401
    assert client.get('/api/admin/users/%s/verification' % ('0' * 24)
                      ).status_code == 401
