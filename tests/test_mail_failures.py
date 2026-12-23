"""A mail that never went out has to say so.

A confirmation code that the transport refused used to come back as a plain
success with a friendly sentence, which is the one thing a person cannot act
on. These tests hold the two routes to telling them.
"""

import pytest

from conftest import auth, main, make_user


def signup(client, username, email):
    return client.post('/register', json={
        'username': username,
        'email': email,
        'password': 'secret123',
        'full_name': username,
        'country': 'Egypt',
        'accepted_rules': True
    })


def test_registration_says_when_the_code_did_not_go_out(client, monkeypatch):
    monkeypatch.setattr(main, 'deliver_mail', lambda *a, **k: False)
    monkeypatch.setattr(main, 'send_verify_via_emailjs', lambda *a, **k: False)

    response = signup(client, 'nomail', 'nomail@example.com')

    assert response.status_code == 201

    body = response.get_json()

    # The account is still made - that part is true - but nothing claims the
    # message left.
    assert body['status'] == 'success'
    assert body['verification_sent'] is False
    assert body['code'] == 'mail_failed'
    assert body['warning']
    assert 'could not be sent' in body['message']


def test_a_sent_code_carries_no_warning(client, monkeypatch):
    monkeypatch.setattr(main, 'deliver_mail', lambda *a, **k: True)

    response = signup(client, 'with', 'with@example.com')

    assert response.status_code == 201

    body = response.get_json()

    assert body['verification_sent'] is True
    assert body['code'] is None
    assert body['warning'] is None
    assert body['message'] == 'Account created successfully!'


def test_asking_for_another_code_that_fails_is_an_error(client, monkeypatch):
    user = make_user('nour', email='nour@example.com')

    main.mongo.db.users.update_one(
        {'username': 'nour'},
        {'$set': {'email_code_sent_at': None, 'email_verified': False}}
    )

    monkeypatch.setattr(main, 'deliver_mail', lambda *a, **k: False)
    monkeypatch.setattr(main, 'send_verify_via_emailjs', lambda *a, **k: False)

    response = client.post('/api/community/verify-email/resend', headers=auth(user))

    assert response.status_code == 502

    body = response.get_json()

    assert body['status'] == 'error'
    assert body['code'] == 'mail_failed'
    assert body['sent'] is False
    assert 'could not send' in body['message']
