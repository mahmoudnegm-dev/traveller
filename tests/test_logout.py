"""Sign out, and the session a reset hands back."""

from conftest import auth, main, make_user


def test_logout_ends_the_session_it_was_given(client):
    user = make_user('leaver')
    headers = auth(user)

    assert client.get('/svc/me', headers=headers).status_code == 200

    out = client.post('/svc/logout', headers=headers)

    assert out.status_code == 200
    assert out.get_json()['status'] == 'success'

    after = client.get('/svc/me', headers=headers)

    assert after.status_code == 401
    assert after.get_json()['code'] == 'auth_required'


def test_logout_succeeds_when_nobody_is_signed_in(client):
    response = client.post('/svc/logout')

    assert response.status_code == 200
    assert response.get_json()['status'] == 'success'


def test_logout_clears_the_cookie(client):
    user = make_user('cookieleaver')

    client.set_cookie(main.AUTH_COOKIE_NAME, auth(user)['Authorization'].split()[-1])

    response = client.post('/svc/logout')

    cookie = response.headers.get('Set-Cookie', '')

    assert main.AUTH_COOKIE_NAME + '=;' in cookie
    assert 'Expires=' in cookie or 'Max-Age=0' in cookie

    assert client.get('/svc/me').status_code == 401


def test_logout_with_a_made_up_token_is_still_success(client):
    response = client.post(
        '/svc/logout',
        headers={'Authorization': 'Bearer not.a.token'}
    )

    assert response.status_code == 200


def test_a_reset_hands_back_a_session_that_works(client, monkeypatch):
    user = make_user('resethand', email='resethand@example.com', password='oldpassword1')

    sent = []

    monkeypatch.setattr(main, 'mail_configured', lambda: True)
    monkeypatch.setattr(
        main,
        'send_reset_mail',
        lambda to, username, token: sent.append(token) or True
    )

    client.post(
        '/svc/auth/forgot-password',
        json={'email': 'resethand@example.com'}
    )

    response = client.post(
        '/svc/auth/reset-password',
        json={'token': sent[0], 'password': 'newpassword1'}
    )

    body = response.get_json()

    assert response.status_code == 200
    assert body.get('token')

    check = client.get(
        '/svc/me',
        headers={'Authorization': 'Bearer ' + body['token']}
    )

    assert check.status_code == 200
    assert check.get_json()['user']['username'] == 'resethand'
