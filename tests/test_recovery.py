"""Password recovery: no enumeration, single use, expiry, and a real mail path.

The transport is faked here: nothing in this file sends mail. What it proves is
that the flow produces exactly one message, to the right address, with a link
on his site, and that the token behind it works once.
"""

import pytest

from conftest import auth, main, make_user


@pytest.fixture()
def outbox(monkeypatch):
    """Capture what would have been mailed, and let mail work."""
    sent = []

    monkeypatch.setattr(main, 'mail_configured', lambda: True)
    monkeypatch.setattr(
        main,
        'send_reset_mail',
        lambda to, username, token: sent.append(
            {'to': to, 'username': username, 'token': token}
        ) or True
    )

    return sent


def test_forgot_password_is_off_until_mail_is_configured(client):
    make_user('waiting', email='waiting@example.com')

    response = client.post(
        '/svc/auth/forgot-password',
        json={'email': 'waiting@example.com'}
    )

    assert response.status_code == 503
    assert main.mongo.db.password_resets.count_documents({}) == 0


def test_forgot_password_sends_one_link_on_his_site(client, outbox):
    make_user('sender', email='sender@example.com')

    response = client.post(
        '/svc/auth/forgot-password',
        json={'email': 'sender@example.com'}
    )

    assert response.status_code == 200
    assert len(outbox) == 1
    assert outbox[0]['to'] == 'sender@example.com'

    link = main.reset_link(outbox[0]['token'])

    assert link.startswith('https://smart-ai.runasp.net/')
    assert '?token=' in link
    assert main.mongo.db.password_resets.count_documents({}) == 1


def test_forgot_password_says_the_same_thing_for_an_unknown_address(client, outbox):
    make_user('known', email='known@example.com')

    known = client.post(
        '/svc/auth/forgot-password',
        json={'email': 'known@example.com'}
    )

    stranger = client.post(
        '/svc/auth/forgot-password',
        json={'email': 'nobody-here@example.com'}
    )

    assert known.status_code == stranger.status_code == 200
    assert known.get_json() == stranger.get_json()
    assert len(outbox) == 1


def test_forgot_password_is_rate_limited(client):
    codes = [
        client.post(
            '/svc/auth/forgot-password',
            json={'email': f'x{i}@example.com'}
        ).status_code
        for i in range(6)
    ]

    assert codes[5] == 429


def test_a_reset_changes_the_password_once(client, outbox):
    user = make_user('forgetful', email='forgetful@example.com', password='oldpassword1')

    client.post(
        '/svc/auth/forgot-password',
        json={'email': 'forgetful@example.com'}
    )

    token = outbox[0]['token']

    response = client.post(
        '/svc/auth/reset-password',
        json={'token': token, 'password': 'newpassword1'}
    )

    assert response.status_code == 200

    old = client.post('/login', json={
        'username': 'forgetful',
        'password': 'oldpassword1'
    })

    new = client.post('/login', json={
        'username': 'forgetful',
        'password': 'newpassword1'
    })

    assert old.status_code == 401
    assert new.status_code == 200

    again = client.post(
        '/svc/auth/reset-password',
        json={'token': token, 'password': 'anotherpassword1'}
    )

    assert again.status_code == 400
    assert again.get_json()['code'] == 'invalid_token'


def test_a_reset_retires_sessions_that_were_already_open(client, outbox):
    user = make_user('sessions', email='sessions@example.com', password='oldpassword1')

    open_session = auth(user)

    client.post(
        '/svc/auth/forgot-password',
        json={'email': 'sessions@example.com'}
    )

    client.post(
        '/svc/auth/reset-password',
        json={'token': outbox[0]['token'], 'password': 'newpassword1'}
    )

    stale = client.get('/svc/me', headers=open_session)

    assert stale.status_code == 401
    assert stale.get_json()['code'] == 'auth_required'


def test_an_expired_link_is_refused(client, outbox):
    make_user('slowpoke', email='slowpoke@example.com')

    client.post(
        '/svc/auth/forgot-password',
        json={'email': 'slowpoke@example.com'}
    )

    main.mongo.db.password_resets.update_one(
        {'used_at': None},
        {'$set': {'expires_at': main.utc_now() - main.timedelta(minutes=1)}}
    )

    response = client.post(
        '/svc/auth/reset-password',
        json={'token': outbox[0]['token'], 'password': 'newpassword1'}
    )

    assert response.status_code == 400
    assert response.get_json()['code'] == 'invalid_token'


def test_a_short_password_is_refused(client, outbox):
    make_user('shorty', email='shorty@example.com')

    client.post(
        '/svc/auth/forgot-password',
        json={'email': 'shorty@example.com'}
    )

    response = client.post(
        '/svc/auth/reset-password',
        json={'token': outbox[0]['token'], 'password': 'short'}
    )

    assert response.status_code == 400
    assert response.get_json()['code'] == 'weak_password'


def test_a_made_up_token_is_refused(client):
    response = client.post(
        '/svc/auth/reset-password',
        json={'token': 'not-a-real-token', 'password': 'newpassword1'}
    )

    assert response.status_code == 400
    assert response.get_json()['code'] == 'invalid_token'


def test_only_the_hash_is_stored(client, outbox):
    make_user('hashed', email='hashed@example.com')

    client.post(
        '/svc/auth/forgot-password',
        json={'email': 'hashed@example.com'}
    )

    token = outbox[0]['token']
    stored = main.mongo.db.password_resets.find_one({})

    assert stored['token_hash'] != token
    assert stored['token_hash'] == main.hash_reset_token(token)


def test_brevo_is_one_variable(monkeypatch):
    monkeypatch.setenv('BREVO_API_KEY', 'test-key')
    monkeypatch.setenv('SMTP_FROM', 'noreply@smart-ai.runasp.net')

    captured = {}

    class Answer(object):
        status_code = 201

    def fake_post(url, headers=None, json=None, timeout=None):
        captured['url'] = url
        captured['headers'] = headers
        captured['json'] = json
        return Answer()

    monkeypatch.setattr(main.requests, 'post', fake_post)

    assert main.mail_configured() is True
    assert main.send_reset_mail('someone@example.com', 'someone', 'tok') is True

    assert captured['url'] == 'https://api.brevo.com/v3/smtp/email'
    assert captured['headers']['api-key'] == 'test-key'
    assert captured['json']['to'][0]['email'] == 'someone@example.com'
    assert 'tok' in captured['json']['textContent']

@pytest.fixture()
def broken_mail(monkeypatch):
    """Mail is configured, and the transport refuses the message."""
    monkeypatch.setattr(main, 'mail_configured', lambda: True)
    monkeypatch.setattr(
        main,
        'send_reset_mail',
        lambda to, username, token: False
    )


def test_a_refused_mail_is_reported_not_swallowed(client, broken_mail, caplog):
    """A transport that says no is not a success the caller never hears about."""
    make_user('mailsad', email='mailsad@example.com')

    with caplog.at_level('ERROR'):
        response = client.post(
            '/svc/auth/forgot-password',
            json={'email': 'mailsad@example.com'}
        )

    body = response.get_json()

    assert response.status_code == 502
    assert body['code'] == 'mail_failed'
    assert 'mailsad@example.com' not in body['message']
    assert 'mailsad@example.com' in caplog.text


def test_an_unknown_address_still_gets_the_plain_answer(client, broken_mail):
    response = client.post(
        '/svc/auth/forgot-password',
        json={'email': 'nobody-here@example.com'}
    )

    assert response.status_code == 200
    assert response.get_json()['status'] == 'success'
