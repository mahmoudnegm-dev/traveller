"""Confirming an email without the code: owner only, logged, reversible.

The posting gate reads `email_verified`, which registration sets to false and
only the emailed code clears. The owner needs a way to clear it for a probe or
a person whose mailbox cannot receive the code. That route has to stay out of
every other admin's reach, has to leave a row behind, and has to be undoable.
"""

from conftest import auth, main, make_user


def unconfirmed(username):
    user = make_user(username)
    main.mongo.db.users.update_one({'_id': user['_id']},
                                   {'$set': {'email_verified': False}})
    user['email_verified'] = False
    return user


def owner():
    user = make_user('platform_owner', role=main.SUPER_ADMIN_ROLE)
    return user, auth(user)


def test_the_owner_confirms_an_email_and_the_account_can_post(client):
    boss, headers = owner()
    person = unconfirmed('confirm_me')

    before = client.post('/api/community/posts', json={'body': 'Hello there'},
                         headers=auth(person))
    assert before.status_code == 403
    assert before.get_json()['code'] == 'email_unverified'

    done = client.post('/api/admin/verification/confirm_me/email-verify',
                       json={'reason': 'Probe account, mailbox not reachable.'},
                       headers=headers)

    assert done.status_code == 200, done.get_json()
    assert done.get_json()['email_verified'] is True
    assert main.mongo.db.users.find_one(
        {'username': 'confirm_me'})['email_verified'] is True

    row = main.mongo.db[main.AUDIT_COLLECTION].find_one(
        {'action': 'email_confirm'})
    assert row['actor_username'] == 'platform_owner'
    assert row['detail']['reason'] == 'Probe account, mailbox not reachable.'

    after = client.post('/api/community/posts', json={'body': 'Hello there'},
                         headers=auth(person))
    assert after.status_code == 201, after.get_json()


def test_an_admin_who_is_not_the_owner_cannot_confirm(client):
    make_user('plain_admin', role='admin')
    admin_headers = auth(main.mongo.db.users.find_one({'username': 'plain_admin'}))
    person = unconfirmed('not_for_admin')

    denied = client.post('/api/admin/verification/not_for_admin/email-verify',
                         json={'reason': 'Just helping out.'},
                         headers=admin_headers)

    assert denied.status_code == 403
    assert denied.get_json()['code'] == 'super_admin_required'
    assert main.mongo.db.users.find_one(
        {'username': 'not_for_admin'})['email_verified'] is False
    assert main.mongo.db[main.AUDIT_COLLECTION].find_one(
        {'action': 'email_confirm'}) is None


def test_a_member_cannot_confirm_anyone(client):
    person = unconfirmed('just_a_member')

    denied = client.post('/api/admin/verification/just_a_member/email-verify',
                         json={'reason': 'Me, myself.'}, headers=auth(person))

    assert denied.status_code == 403


def test_a_reason_is_required_and_a_second_call_changes_nothing(client):
    boss, headers = owner()
    unconfirmed('reason_needed')

    no_reason = client.post('/api/admin/verification/reason_needed/email-verify',
                            json={}, headers=headers)
    assert no_reason.status_code == 400
    assert no_reason.get_json()['field'] == 'reason'

    first = client.post('/api/admin/verification/reason_needed/email-verify',
                        json={'reason': 'Owner check.'}, headers=headers)
    assert first.status_code == 200

    again = client.post('/api/admin/verification/reason_needed/email-verify',
                        json={'reason': 'Owner check.'}, headers=headers)
    assert again.status_code == 409
    assert again.get_json()['code'] == 'already_confirmed'


def test_the_confirmation_can_be_taken_back(client):
    boss, headers = owner()
    person = unconfirmed('reversible')

    client.post('/api/admin/verification/reversible/email-verify',
                json={'reason': 'Owner check.'}, headers=headers)

    undone = client.post('/api/admin/verification/reversible/email-unverify',
                         json={'reason': 'Confirmed the wrong account.'},
                         headers=headers)

    assert undone.status_code == 200, undone.get_json()
    assert undone.get_json()['email_verified'] is False
    assert main.mongo.db.users.find_one(
        {'username': 'reversible'})['email_verified'] is False
    assert main.mongo.db[main.AUDIT_COLLECTION].find_one(
        {'action': 'email_unconfirm'})['actor_username'] == 'platform_owner'

    blocked = client.post('/api/community/posts', json={'body': 'Back again'},
                           headers=auth(person))
    assert blocked.status_code == 403
    assert blocked.get_json()['code'] == 'email_unverified'

    # An admin who is not the owner cannot take it back either.
    make_user('plain_admin_two', role='admin')
    other = auth(main.mongo.db.users.find_one({'username': 'plain_admin_two'}))
    assert client.post('/api/admin/verification/reversible/email-unverify',
                       json={'reason': 'Nope.'}, headers=other).status_code == 403
