"""Email verification: a code at sign-up, a way to ask again, and a gate.

An account exists the moment it is created. Until the code comes back the
person can read everything but cannot post, comment or message. A mail that
fails to send never costs anyone their account.
"""

from datetime import timedelta

import pytest

from conftest import auth, main, make_user


@pytest.fixture()
def sent_codes(monkeypatch):
    codes = []

    def fake_send(to_address, username, code):
        codes.append({'to': to_address, 'username': username, 'code': code})
        return True

    monkeypatch.setattr(main, 'send_verify_via_emailjs', fake_send)

    return codes


def signup(client, username='newbie', email='newbie@example.com', password='secret123'):
    response = client.post('/register', json={
        'username': username,
        'email': email,
        'password': password,
    })
    # Signing up walks a person through the rules screen, so the account has
    # agreed to them; the only gate left in these tests is the email code.
    main.mongo.db.users.update_one(
        {'username': username},
        {'$set': {
            'rules_version': main.RULES_VERSION,
            'rules_accepted_at': main.utc_now(),
        }},
    )
    return response


def account(username='newbie'):
    return main.mongo.db.users.find_one({'username': username})


def headers_for(username='newbie'):
    return auth(account(username))


def test_signup_creates_the_account_and_starts_unconfirmed(client, sent_codes):
    response = signup(client)
    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body['email_verified'] is False
    assert body['verification_sent'] is True

    doc = account()
    assert doc is not None
    assert doc['email_verified'] is False
    # Only the hash of the code is kept, never the code itself.
    assert doc['email_code_hash'] != sent_codes[0]['code']
    assert doc['email_code_expires'] > main.utc_now()


def test_a_mail_failure_still_leaves_an_account(client, monkeypatch):
    monkeypatch.setattr(main, 'send_verify_via_emailjs', lambda *a, **k: False)

    response = signup(client, 'nomail', 'nomail@example.com')
    assert response.status_code == 201, response.get_json()
    assert response.get_json()['verification_sent'] is False

    doc = account('nomail')
    assert doc is not None
    assert doc['email_verified'] is False


def test_unconfirmed_accounts_read_but_cannot_write(client, sent_codes):
    signup(client)
    headers = headers_for()

    feed = client.get('/api/community/posts', headers=headers)
    assert feed.status_code == 200

    blocked = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'title': 'Hello', 'body': 'First words'},
        headers=headers,
    )
    assert blocked.status_code == 403, blocked.get_json()
    assert blocked.get_json()['code'] == 'email_unverified'


def test_the_right_code_opens_posting(client, sent_codes):
    signup(client)
    headers = headers_for()

    wrong = client.post('/api/community/verify-email', json={'code': '000000'}, headers=headers)
    assert wrong.status_code == 400
    assert wrong.get_json()['code'] == 'code_wrong'

    right = client.post(
        '/api/community/verify-email',
        json={'code': sent_codes[0]['code']},
        headers=headers,
    )
    assert right.status_code == 200, right.get_json()
    assert right.get_json()['verified'] is True

    allowed = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'title': 'Hello', 'body': 'First words'},
        headers=headers,
    )
    assert allowed.status_code in (200, 201), allowed.get_json()


def test_an_expired_code_is_refused_and_a_new_one_works(client, sent_codes):
    signup(client)
    headers = headers_for()

    main.mongo.db.users.update_one(
        {'username': 'newbie'},
        {'$set': {'email_code_expires': main.utc_now() - timedelta(minutes=1)}},
    )

    expired = client.post(
        '/api/community/verify-email',
        json={'code': sent_codes[0]['code']},
        headers=headers,
    )
    assert expired.status_code == 410
    assert expired.get_json()['code'] == 'code_expired'

    # The cooldown is on sending, not on asking after a code has expired.
    main.mongo.db.users.update_one(
        {'username': 'newbie'},
        {'$set': {'email_code_sent_at': main.utc_now() - timedelta(minutes=5)}},
    )
    again = client.post('/api/community/verify-email/resend', headers=headers)
    assert again.status_code == 200, again.get_json()
    assert again.get_json()['sent'] is True
    assert len(sent_codes) == 2

    fresh = client.post(
        '/api/community/verify-email',
        json={'code': sent_codes[1]['code']},
        headers=headers,
    )
    assert fresh.status_code == 200, fresh.get_json()


def test_resend_waits_a_minute(client, sent_codes):
    signup(client)
    headers = headers_for()

    early = client.post('/api/community/verify-email/resend', headers=headers)
    assert early.status_code == 429
    assert early.get_json()['code'] == 'resend_cooldown'


def test_too_many_wrong_codes_stop_the_guessing(client, sent_codes):
    signup(client)
    headers = headers_for()

    for _ in range(main.EMAIL_CODE_MAX_TRIES):
        guess = client.post('/api/community/verify-email', json={'code': '111111'}, headers=headers)
        assert guess.status_code == 400

    stopped = client.post(
        '/api/community/verify-email',
        json={'code': sent_codes[0]['code']},
        headers=headers,
    )
    assert stopped.status_code == 429
    assert stopped.get_json()['code'] == 'too_many_tries'


def test_accounts_from_before_verification_still_count_as_confirmed(client):
    old = make_user('veteran')

    status = client.get('/api/community/verify-email/status', headers=auth(old))
    assert status.status_code == 200
    assert status.get_json()['verified'] is True

    post = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'title': 'Still here', 'body': 'Old account'},
        headers=auth(old),
    )
    assert post.status_code in (200, 201), post.get_json()
