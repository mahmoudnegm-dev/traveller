"""The admin side of verification, addressed the way a page can address it.

Four rules are pinned here.

1. Only an admin reaches any of it. Anonymous is 401, a member or a moderator
   is 403 with code admin_required, because the admin page has to tell "you
   may not" apart from "no such member".

2. An admin cannot grant the badge to themselves, and the profile route does
   not carry the flag at all, so the only way to hold it is for another admin
   to give it.

3. The log is append-only: every grant and every revocation is a new row with
   who, when and why, and nothing rewrites an older one.

4. A revocation is visible on the very next profile read, because the badge is
   read from the account and never copied.
"""

from conftest import auth, main, make_user


def admin():
    user = make_user('boss', role='admin')
    return user, auth(user)


def grant(client, headers, username, reason='Ran trips in Luxor for six years.'):
    return client.post('/api/admin/verification/%s/grant' % username,
                       json={'reason': reason}, headers=headers)


def revoke(client, headers, username, reason='Complaint upheld.'):
    return client.post('/api/admin/verification/%s/revoke' % username,
                       json={'reason': reason}, headers=headers)


def test_nothing_is_reachable_without_a_session(client):
    target = make_user('guide')

    assert grant(client, {}, 'guide').status_code == 401
    assert revoke(client, {}, 'guide').status_code == 401
    assert client.get('/api/admin/verification/guide').status_code == 401
    assert client.get('/api/admin/verification/guide/log').status_code == 401

    assert main.mongo.db.users.find_one({'_id': target['_id']}).get(
        'verified') is None
    assert main.mongo.db[main.VERIFICATION_COLLECTION].count_documents({}) == 0


def test_a_member_or_a_moderator_gets_403_not_a_mask(client):
    make_user('guide')
    member = auth(make_user('plain'))
    moderator = auth(make_user('mod', role='moderator'))

    for headers in (member, moderator):
        for response in (
            grant(client, headers, 'guide'),
            revoke(client, headers, 'guide'),
            client.get('/api/admin/verification/guide', headers=headers),
            client.get('/api/admin/verification/guide/log', headers=headers)
        ):
            assert response.status_code == 403
            assert response.get_json()['code'] == 'admin_required'
            assert response.get_json()['message'] == 'Admins only.'

    assert main.mongo.db[main.VERIFICATION_COLLECTION].count_documents({}) == 0


def test_an_admin_grants_and_the_badge_is_live(client):
    admin_user, headers = admin()
    guide = make_user('guide')

    response = grant(client, headers, 'guide')

    assert response.status_code == 200
    payload = response.get_json()

    assert payload['verified'] is True
    assert payload['username'] == 'guide'
    assert payload['verification']['reason'] == 'Ran trips in Luxor for six years.'
    assert payload['verification']['granted_by'] == 'boss'
    assert payload['verification']['granted_at']

    stored = main.mongo.db.users.find_one({'_id': guide['_id']})
    assert stored['verified'] is True

    profile = client.get('/api/profile/guide', headers=auth(guide))

    assert profile.status_code == 200
    assert profile.get_json()['profile']['verified'] is True
    assert profile.get_json()['profile']['verification']['reason'] == (
        'Ran trips in Luxor for six years.')


def test_revoking_clears_the_badge_on_the_very_next_profile_read(client):
    admin_user, headers = admin()
    guide = make_user('guide')

    assert grant(client, headers, 'guide').status_code == 200
    assert client.get('/api/profile/guide',
                      headers=auth(guide)).get_json()['profile']['verified'] is True

    response = revoke(client, headers, 'guide', reason='Complaint upheld.')

    assert response.status_code == 200
    assert response.get_json()['verified'] is False
    assert response.get_json()['verification']['revoked_by'] == 'boss'
    assert response.get_json()['verification']['revocation_reason'] == (
        'Complaint upheld.')

    profile = client.get('/api/profile/guide', headers=auth(guide)).get_json()

    assert profile['profile']['verified'] is False


def test_an_admin_cannot_grant_themselves(client):
    admin_user, headers = admin()

    response = grant(client, headers, 'boss')

    assert response.status_code == 409
    assert response.get_json()['message'] == 'You cannot verify your own account.'
    assert main.mongo.db.users.find_one(
        {'_id': admin_user['_id']}).get('verified') is None
    assert main.mongo.db[main.VERIFICATION_COLLECTION].count_documents({}) == 0

    # And not through the profile route either.
    client.post('/api/update-profile', json={'verified': True}, headers=headers)

    assert main.mongo.db.users.find_one(
        {'_id': admin_user['_id']}).get('verified') is None


def test_the_reason_is_required_on_both_moves(client):
    admin_user, headers = admin()
    make_user('guide')

    for body in ({}, {'reason': ''}, {'reason': '   '}, {'reason': 5}):
        refused = client.post('/api/admin/verification/guide/grant',
                              json=body, headers=headers)

        assert refused.status_code == 400
        assert refused.get_json()['field'] == 'reason'

    assert grant(client, headers, 'guide').status_code == 200

    for body in ({}, {'reason': ''}, {'reason': None}):
        refused = client.post('/api/admin/verification/guide/revoke',
                              json=body, headers=headers)

        assert refused.status_code == 400
        assert refused.get_json()['field'] == 'reason'

    # A refused revoke leaves the badge where it was.
    assert main.mongo.db.users.find_one({'username': 'guide'})['verified'] is True


def test_an_unknown_member_is_404_everywhere(client):
    admin_user, headers = admin()

    assert grant(client, headers, 'nobody').status_code == 404
    assert revoke(client, headers, 'nobody').status_code == 404
    assert client.get('/api/admin/verification/nobody',
                      headers=headers).status_code == 404
    assert client.get('/api/admin/verification/nobody/log',
                      headers=headers).status_code == 404

    assert grant(client, headers, 'nobody').get_json()['message'] == (
        'That member does not exist.')


def test_granting_twice_or_revoking_twice_is_refused(client):
    admin_user, headers = admin()
    make_user('guide')

    assert grant(client, headers, 'guide').status_code == 200

    again = grant(client, headers, 'guide')

    assert again.status_code == 409
    assert again.get_json()['message'] == 'That account is already verified.'

    assert revoke(client, headers, 'guide').status_code == 200

    twice = revoke(client, headers, 'guide')

    assert twice.status_code == 409
    assert twice.get_json()['message'] == 'That account is not verified.'

    # Two decisions, two rows: the refusals wrote nothing.
    assert main.mongo.db[main.VERIFICATION_COLLECTION].count_documents({}) == 2


def test_the_log_is_append_only_and_in_order(client):
    admin_user, headers = admin()
    make_user('guide')

    grant(client, headers, 'guide', reason='first grant')
    revoke(client, headers, 'guide', reason='first revoke')
    grant(client, headers, 'guide', reason='second grant')

    log = client.get('/api/admin/verification/guide/log', headers=headers)

    assert log.status_code == 200
    payload = log.get_json()

    assert payload['count'] == 3
    assert [row['action'] for row in payload['entries']] == [
        'user.verify', 'user.unverify', 'user.verify']
    assert [row['reason'] for row in payload['entries']] == [
        'second grant', 'first revoke', 'first grant']
    assert all(row['actor'] == 'boss' for row in payload['entries'])
    assert all(row['at'] for row in payload['entries'])

    # Nothing overwrote the first decision.
    first = main.mongo.db[main.VERIFICATION_COLLECTION].find_one(
        {'reason': 'first grant'})

    assert first['action'] == 'user.verify'
    assert first['verified'] is True
    assert first['actor_username'] == 'boss'
    assert first['target_username'] == 'guide'

    state = client.get('/api/admin/verification/guide', headers=headers).get_json()

    assert state['verified'] is True
    assert state['verification']['reason'] == 'second grant'
    assert len(state['history']) == 3


def test_a_username_is_matched_regardless_of_case(client):
    admin_user, headers = admin()
    make_user('GuideInLuxor')

    assert grant(client, headers, 'guideinluxor').status_code == 200
    assert client.get('/api/admin/verification/GUIDEINLUXOR',
                      headers=headers).get_json()['username'] == 'GuideInLuxor'
