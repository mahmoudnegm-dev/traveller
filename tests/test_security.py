"""Security tests for the traveller backend.

Each test names the problem it locks down. They run against an in-memory
Mongo (mongomock) and the real route code.
"""

import io
import os

import pytest

from conftest import auth, main, make_user, token_for


# ------------------------------------------------------------
# the surface did not change
# ------------------------------------------------------------

EXPECTED_ROUTES = {
    ('/', 'GET'),
    ('/health', 'GET'),
    ('/register', 'POST'),
    ('/login', 'POST'),
    ('/api/update-profile', 'POST'),
    ('/svc/me', 'GET'),
    ('/svc/logout', 'POST'),
    ('/svc/auth/forgot-password', 'POST'),
    ('/svc/auth/reset-password', 'POST'),
    ('/api/community/history', 'GET'),
    ('/api/community/send', 'POST'),
    ('/api/community/messages/new', 'GET'),
    ('/api/community/react', 'POST'),
    ('/api/community/reply', 'POST'),
    ('/api/community/edit', 'PUT'),
    ('/api/community/edit', 'POST'),
    ('/api/community/delete', 'DELETE'),
    ('/api/community/delete', 'POST'),
    ('/api/community/read', 'POST'),
    ('/api/community/unread', 'GET'),
    ('/api/community/typing', 'POST'),
    ('/api/community/typing', 'GET'),
    ('/api/community/presence', 'POST'),
    ('/api/community/presence', 'GET'),
    ('/api/community/search', 'GET'),
    ('/api/community/poll/create', 'POST'),
    ('/api/community/poll/vote', 'POST'),
    ('/api/community/users', 'GET'),
    ('/api/community/create-room', 'POST'),
    ('/api/community/join-room', 'POST'),
    ('/api/community/rooms', 'GET'),
    ('/api/community/upload', 'POST'),
    ('/api/community/media/<file_id>', 'GET'),
    ('/api/community/system-message', 'POST'),
    ('/api/community/share-location', 'POST'),
    ('/api/community/share-destination', 'POST'),
    ('/api/community/share-trip-plan', 'POST'),
    ('/chat', 'POST'),
    ('/api/feedback', 'POST'),
    ('/api/ai/chat', 'POST'),
    ('/api/ai/places', 'POST'),
    ('/api/admin/contests/<contest_id>', 'DELETE'),
    ('/api/admin/challenges/<challenge_id>', 'DELETE'),
    ('/api/community/stories/<story_id>/like', 'POST'),
    ('/api/community/groups/<room_id>/invite', 'POST'),
    ('/api/community/groups/invites/<invite_id>/respond', 'POST'),
}


def test_no_route_was_renamed_or_removed(app):
    live = set()

    for rule in app.url_map.iter_rules():
        for method in rule.methods:
            if method in ('HEAD', 'OPTIONS'):
                continue
            live.add((str(rule), method))

    missing = EXPECTED_ROUTES - live

    assert not missing, f'routes disappeared: {sorted(missing)}'


# ------------------------------------------------------------
# 1. nothing in the community is reachable without a signed-in user
# ------------------------------------------------------------

@pytest.mark.parametrize('method,path', [
    ('get', '/api/community/history'),
    ('get', '/api/community/messages/new?after=2026-01-01T00:00:00'),
    ('get', '/api/community/unread'),
    ('get', '/api/community/users'),
    ('get', '/api/community/rooms'),
    ('get', '/api/community/presence'),
    ('get', '/api/community/typing'),
    ('get', '/api/community/search?q=hi'),
    ('post', '/api/community/send'),
    ('post', '/api/community/react'),
    ('post', '/api/community/reply'),
    ('post', '/api/community/read'),
    ('post', '/api/community/typing'),
    ('post', '/api/community/presence'),
    ('post', '/api/community/poll/create'),
    ('post', '/api/community/poll/vote'),
    ('post', '/api/community/create-room'),
    ('post', '/api/community/join-room'),
    ('post', '/api/community/upload'),
    ('post', '/api/community/system-message'),
    ('post', '/api/community/share-location'),
    ('post', '/api/community/share-destination'),
    ('post', '/api/community/share-trip-plan'),
    ('post', '/api/update-profile'),
    ('post', '/api/community/reports'),
    ('get', '/api/admin/reports'),
    ('post', '/api/admin/reports/507f1f77bcf86cd799439011/resolve'),
    ('post', '/api/admin/posts/507f1f77bcf86cd799439011/hide'),
    ('get', '/api/community/users/mona'),
    ('get', '/api/community/highlights/mona'),
    ('post', '/api/community/highlights'),
    ('delete', '/api/community/highlights/507f1f77bcf86cd799439011'),
])
def test_anonymous_caller_is_refused(client, method, path):
    response = getattr(client, method)(path, json={})

    assert response.status_code == 401
    assert response.get_json()['code'] == 'auth_required'


def test_a_made_up_token_is_refused(client):
    response = client.get(
        '/api/community/history',
        headers={'Authorization': 'Bearer not.a.token'}
    )

    assert response.status_code == 401


def test_an_expired_token_is_refused(client, monkeypatch):
    user = make_user('mona')

    token = main.auth_serializer().dumps(
        {"uid": str(user['_id']), "username": 'mona'}
    )

    # A one-second lifetime, then wait past it.
    monkeypatch.setattr(main, 'AUTH_TOKEN_MAX_AGE', 1)

    import time
    time.sleep(2.2)

    response = client.get(
        '/api/community/history',
        headers={'Authorization': 'Bearer ' + token}
    )

    assert response.status_code == 401


def test_a_token_from_a_deleted_account_is_refused(client):
    user = make_user('gone')
    headers = auth(user)

    main.mongo.db.users.delete_one({'_id': user['_id']})

    response = client.get('/api/community/history', headers=headers)

    assert response.status_code == 401


def test_login_sets_a_cookie_the_browser_can_send_cross_origin(client):
    make_user('cookiecarrier', password='secret123')

    response = client.post('/login', json={
        'username': 'cookiecarrier',
        'password': 'secret123'
    })

    cookie = response.headers.get('Set-Cookie', '')

    assert main.AUTH_COOKIE_NAME in cookie
    assert 'HttpOnly' in cookie
    assert 'Secure' in cookie
    assert 'SameSite=None' in cookie


def test_the_cookie_carries_the_session_for_reads(client):
    user = make_user('cookiereader')

    client.set_cookie(main.AUTH_COOKIE_NAME, token_for(user))

    response = client.get('/svc/me')

    assert response.status_code == 200
    assert response.get_json()['user']['username'] == 'cookiereader'


def test_a_cookie_session_cannot_write_from_another_site(client):
    """A cookie is attached by the browser on its own; the origin decides."""
    user = make_user('cookievictim')

    client.set_cookie(main.AUTH_COOKIE_NAME, token_for(user))

    response = client.post(
        '/api/community/send',
        json={'message': 'posted by another site'},
        headers={'Origin': 'https://evil.example'}
    )

    assert response.status_code == 403


def test_a_cookie_session_writes_from_his_own_site(client):
    user = make_user('cookiewriter')

    client.set_cookie(main.AUTH_COOKIE_NAME, token_for(user))

    response = client.post(
        '/api/community/send',
        json={'message': 'from the real page'},
        headers={'Origin': 'https://smart-ai.runasp.net'}
    )

    assert response.status_code == 201
    assert response.get_json()['data']['username'] == 'cookiewriter'


def test_a_header_request_needs_no_origin(client):
    """The bearer header is not attached by the browser, so it is enough."""
    user = make_user('headerperson')

    response = client.post(
        '/api/community/send',
        json={'message': 'hi'},
        headers=dict(auth(user), Origin='https://evil.example')
    )

    assert response.status_code == 201


def test_the_allowed_origin_is_echoed_with_credentials(client):
    user = make_user('corsuser')

    response = client.get(
        '/svc/me',
        headers=dict(auth(user), Origin='https://smart-ai.runasp.net')
    )

    assert response.headers['Access-Control-Allow-Origin'] == 'https://smart-ai.runasp.net'
    assert response.headers['Access-Control-Allow-Credentials'] == 'true'


def test_a_stranger_origin_gets_no_allow_header(client):
    response = client.get(
        '/svc/me',
        headers={'Origin': 'https://evil.example'}
    )

    assert 'Access-Control-Allow-Origin' not in response.headers


def test_media_stays_public(client):
    response = client.get('/api/community/media/0123456789abcdef01234567')

    assert response.status_code == 404


def test_login_hands_out_a_working_token(client):
    make_user('hala', password='secret123')

    response = client.post('/login', json={
        'username': 'hala',
        'password': 'secret123'
    })

    body = response.get_json()

    assert response.status_code == 200
    assert body.get('token')

    follow = client.get(
        '/api/community/history',
        headers={'Authorization': 'Bearer ' + body['token']}
    )

    assert follow.status_code == 200


def test_a_staff_account_signs_in_by_its_username(client):
    """The admin account has a username, not an email address.

    The sign-in page used to insist on an email before it would send
    anything, which locked the staff account out of the form. The API has
    always looked the account up by username as well, so this pins that
    behaviour down: the username signs in and the session it returns really
    is staff.
    """

    make_user('smart_traveller_admin', role='admin', password='secret123')

    response = client.post('/login', json={
        'username': 'smart_traveller_admin',
        'password': 'secret123'
    })

    body = response.get_json()

    assert response.status_code == 200
    assert body.get('username') == 'smart_traveller_admin'

    token = body['token']

    admin = client.get(
        '/api/admin/groups',
        headers={'Authorization': 'Bearer ' + token}
    )

    assert admin.status_code == 200
    assert admin.get_json()['status'] == 'success'


def test_a_staff_username_still_needs_the_right_password(client):
    make_user('smart_traveller_admin', role='admin', password='secret123')

    response = client.post('/login', json={
        'username': 'smart_traveller_admin',
        'password': 'not-the-password'
    })

    assert response.status_code in (400, 401)
    assert not (response.get_json() or {}).get('token')


def test_login_with_no_password_is_not_a_crash(client):
    make_user('nada', password='secret123')

    response = client.post('/login', json={'username': 'nada'})

    assert response.status_code in (400, 401)


# ------------------------------------------------------------
# 2. the actor comes from the token, never from the body
# ------------------------------------------------------------

def test_send_ignores_a_username_in_the_body(client):
    actor = make_user('actor')
    make_user('victim')

    response = client.post(
        '/api/community/send',
        json={'message': 'hello', 'username': 'victim'},
        headers=auth(actor)
    )

    assert response.status_code == 201
    assert response.get_json()['data']['username'] == 'actor'


def test_edit_of_someone_elses_message_is_forbidden(client):
    author = make_user('author')
    attacker = make_user('attacker')

    sent = client.post(
        '/api/community/send',
        json={'message': 'mine'},
        headers=auth(author)
    ).get_json()['data']

    response = client.post(
        '/api/community/edit',
        json={
            'msg_id': sent['msg_id'],
            'message': 'not mine any more',
            'username': 'author'
        },
        headers=auth(attacker)
    )

    assert response.status_code == 403

    stored = main.mongo.db.community_messages.find_one({'_id': main.safe_object_id(sent['msg_id'])})
    assert stored['message'] == 'mine'


def test_delete_of_someone_elses_message_is_forbidden(client):
    author = make_user('author2')
    attacker = make_user('attacker2')

    sent = client.post(
        '/api/community/send',
        json={'message': 'keep me'},
        headers=auth(author)
    ).get_json()['data']

    response = client.post(
        '/api/community/delete',
        json={'msg_id': sent['msg_id'], 'username': 'author2'},
        headers=auth(attacker)
    )

    assert response.status_code == 403


def test_a_reaction_is_filed_under_the_token(client):
    actor = make_user('reactor')

    sent = client.post(
        '/api/community/send',
        json={'message': 'nice'},
        headers=auth(actor)
    ).get_json()['data']

    response = client.post(
        '/api/community/react',
        json={'msg_id': sent['msg_id'], 'emoji': '👍', 'username': 'someoneelse'},
        headers=auth(actor)
    )

    assert response.status_code == 200
    assert 'reactor' in response.get_json()['data']['reactions']


def test_a_room_object_cannot_be_a_query_operator(client):
    actor = make_user('roomuser')

    response = client.post(
        '/api/community/send',
        json={'message': 'hi', 'room': {'$ne': None}},
        headers=auth(actor)
    )

    assert response.status_code == 201
    assert response.get_json()['data']['room'] == main.GLOBAL_ROOM


def test_profile_takeover_by_object_id_is_closed(client):
    victim = make_user('victimprofile')
    attacker = make_user('attackerprofile')

    response = client.post(
        '/api/update-profile',
        json={
            'user_id': str(victim['_id']),
            'email': 'attacker@evil.example',
            'profile_pic': 'https://evil.example/x.png'
        },
        headers=auth(attacker)
    )

    assert response.status_code == 200

    victim_after = main.mongo.db.users.find_one({'_id': victim['_id']})
    attacker_after = main.mongo.db.users.find_one({'_id': attacker['_id']})

    assert victim_after['email'] == 'victimprofile@example.com'
    assert victim_after.get('profile_pic') == main.DEFAULT_PROFILE_PIC
    assert attacker_after['email'] == 'attacker@evil.example'


def test_profile_email_cannot_collide_with_another_account(client):
    make_user('taken', email='taken@example.com')
    actor = make_user('mover')

    response = client.post(
        '/api/update-profile',
        json={'email': 'taken@example.com'},
        headers=auth(actor)
    )

    assert response.status_code == 409


# ------------------------------------------------------------
# 3. register: shape, reserved names, rate limit
# ------------------------------------------------------------

def test_register_rate_limit(client):
    codes = []

    for index in range(6):
        codes.append(client.post('/register', json={
            'username': f'bulk{index}',
            'email': f'bulk{index}@example.com',
            'password': 'secret123'
        }).status_code)

    assert codes[:5] == [201] * 5
    assert codes[5] == 429


def test_register_refuses_a_reserved_name(client):
    response = client.post('/register', json={
        'username': 'System',
        'email': 'sys@example.com',
        'password': 'secret123'
    })

    assert response.status_code == 409


def test_register_refuses_a_dotted_or_short_name(client):
    for name in ('a', 'has space', 'dot.dot.dot', 'x' * 40):
        response = client.post('/register', json={
            'username': name,
            'email': f'{abs(hash(name))}@example.com',
            'password': 'secret123'
        })

        assert response.status_code == 400, name


def test_register_refuses_a_bad_email(client):
    response = client.post('/register', json={
        'username': 'goodname',
        'email': 'not-an-email',
        'password': 'secret123'
    })

    assert response.status_code == 400


def test_register_is_case_insensitive_about_duplicates(client):
    client.post('/register', json={
        'username': 'Mahmoud',
        'email': 'm@example.com',
        'password': 'secret123'
    })

    response = client.post('/register', json={
        'username': 'mahmoud',
        'email': 'other@example.com',
        'password': 'secret123'
    })

    assert response.status_code == 409


# ------------------------------------------------------------
# 4. uploads
# ------------------------------------------------------------

def test_upload_refuses_a_non_image(client):
    actor = make_user('uploader')

    response = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(b'<html><script>alert(1)</script>'), 'x.png')},
        headers=auth(actor),
        content_type='multipart/form-data'
    )

    assert response.status_code == 400


def test_upload_refuses_a_huge_file(client, monkeypatch):
    actor = make_user('biguploader')

    monkeypatch.setattr(main, 'CHAT_MEDIA_MAX_BYTES', 40)

    response = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(b'\xff\xd8\xff' + b'0' * 200), 'x.jpg')},
        headers=auth(actor),
        content_type='multipart/form-data'
    )

    assert response.status_code == 413


def test_upload_stores_what_the_bytes_are(client):
    actor = make_user('realuploader')

    response = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(b'\x89PNG\r\n\x1a\n' + b'0' * 40), 'evil.html')},
        headers=auth(actor),
        content_type='multipart/form-data'
    )

    body = response.get_json()

    assert response.status_code == 201
    assert body['file_type'] == 'image/png'
    assert body['file_name'].endswith('.png') or body['file_name'] == 'evil.html'


def test_an_old_html_file_in_gridfs_cannot_execute(client):
    """Files stored before the sniffer existed are served by their bytes."""
    old = main.fs.put(
        io.BytesIO(b'<html><script>alert(1)</script></html>'),
        filename='old.html',
        content_type='text/html'
    )

    response = client.get(f'/api/community/media/{old}')

    assert response.status_code == 200
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['Content-Security-Policy'] == "default-src 'none'"
    assert response.headers['Content-Disposition'].startswith('attachment')
    assert response.mimetype == 'application/octet-stream'


def test_a_real_image_is_served_inline(client):
    picture = main.fs.put(
        io.BytesIO(b'\x89PNG\r\n\x1a\n' + b'0' * 40),
        filename='pic.png',
        content_type='image/png'
    )

    response = client.get(f'/api/community/media/{picture}')

    assert response.headers['Content-Disposition'].startswith('inline')
    assert response.mimetype == 'image/png'


# ------------------------------------------------------------
# 5. no exception text reaches the caller
# ------------------------------------------------------------

class ExplodingMessages(object):
    """Fails the way a broken driver does, with a message full of detail."""

    def __getattr__(self, name):
        raise RuntimeError('mongodb+srv://user:pw@cluster0.mongodb.net')


class ExplodingDb(object):
    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        if name == 'community_messages':
            return ExplodingMessages()

        return getattr(self._real, name)


class ExplodingMongo(object):
    """Users still resolve, so the guard passes and the route is the one that
    breaks."""

    def __init__(self, real):
        self._real = real

    @property
    def db(self):
        return ExplodingDb(self._real.db)


def test_errors_do_not_carry_the_reason(app, client):
    actor = make_user('erruser')

    real = main.mongo
    main.mongo = ExplodingMongo(real)

    try:
        response = client.post(
            '/api/community/send',
            json={'message': 'hi'},
            headers=auth(actor)
        )
    finally:
        main.mongo = real

    assert response.status_code == 500
    body = response.get_json()
    assert body['message'] == 'Something went wrong. Please try again.'
    assert 'mongodb' not in str(body).lower()


def test_no_route_returns_the_exception_text():
    source = io.open(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'main.py'),
        encoding='utf-8'
    ).read()

    assert 'str(e)' not in source


# ------------------------------------------------------------
# 6. search is literal text
# ------------------------------------------------------------

def test_search_treats_the_query_as_plain_text(client):
    actor = make_user('searcher')

    for text in ('a.b', 'aXb', 'axb'):
        client.post(
            '/api/community/send',
            json={'message': text},
            headers=auth(actor)
        )

    response = client.get(
        '/api/community/search?q=a.b',
        headers=auth(actor)
    )

    found = [row['message'] for row in response.get_json()]

    assert found == ['a.b']


def test_search_cannot_be_asked_for_everything(client):
    actor = make_user('searcher2')

    client.post(
        '/api/community/send',
        json={'message': 'anything'},
        headers=auth(actor)
    )

    response = client.get(
        '/api/community/search?q=.*',
        headers=auth(actor)
    )

    assert response.get_json() == []


# ------------------------------------------------------------
# 7. system messages
# ------------------------------------------------------------

def test_a_normal_user_cannot_post_a_system_message(client):
    actor = make_user('plainuser')

    response = client.post(
        '/api/community/system-message',
        json={'message': 'The admin deleted this room'},
        headers=auth(actor)
    )

    assert response.status_code == 403


def test_staff_post_and_the_name_is_forced(app, client):
    staff = make_user('boss', role='admin')

    response = client.post(
        '/api/community/system-message',
        json={'message': 'Room created', 'username': 'boss'},
        headers=auth(staff)
    )

    body = response.get_json()

    assert response.status_code == 201
    assert body['data']['username'] == 'System'


def test_a_room_creator_may_post_in_their_own_room(client):
    owner = make_user('roomowner')

    created = client.post(
        '/api/community/create-room',
        json={'room_name': 'Cairo tips', 'creator': 'somebodyelse'},
        headers=auth(owner)
    ).get_json()

    assert created['status'] == 'success'

    stored = main.mongo.db.custom_rooms.find_one({'room_id': created['room_id']})
    assert stored['creator'] == 'roomowner'

    response = client.post(
        '/api/community/system-message',
        json={'message': 'Welcome', 'room': created['room_id']},
        headers=auth(owner)
    )

    assert response.status_code == 201

    stranger = make_user('stranger')

    response = client.post(
        '/api/community/system-message',
        json={'message': 'Not welcome', 'room': created['room_id']},
        headers=auth(stranger)
    )

    assert response.status_code == 403


def test_a_token_signed_with_the_published_default_key_is_refused(client):
    """The fallback SECRET_KEY is in the repository, so it cannot sign alone."""
    user = make_user('target')

    forged = main.URLSafeTimedSerializer(
        main.DEFAULT_SECRET_KEY,
        salt='traveller-community-session'
    ).dumps({"uid": str(user['_id']), "username": 'target'})

    response = client.get(
        '/api/community/history',
        headers={'Authorization': 'Bearer ' + forged}
    )

    assert response.status_code == 401


# ------------------------------------------------------------
# 8. /svc/me
# ------------------------------------------------------------

def test_svc_me_returns_the_token_user(client):
    actor = make_user('whome', role='admin')

    response = client.get('/svc/me', headers=auth(actor))

    body = response.get_json()

    assert response.status_code == 200
    assert body['user']['username'] == 'whome'
    assert body['user']['email'] == 'whome@example.com'
    assert body['user']['role'] == 'admin'
    assert body['user']['id'] == str(actor['_id'])


def test_svc_me_is_a_clean_401_without_a_token(client):
    response = client.get('/svc/me')

    assert response.status_code == 401
    assert response.get_json()['code'] == 'auth_required'


def test_svc_me_rejects_a_forged_token(client):
    actor = make_user('whome2')

    forged = main.URLSafeTimedSerializer(
        main.DEFAULT_SECRET_KEY,
        salt='traveller-community-session'
    ).dumps({"uid": str(actor['_id']), "username": 'whome2'})

    response = client.get(
        '/svc/me',
        headers={'Authorization': 'Bearer ' + forged}
    )

    assert response.status_code == 401


# ------------------------------------------------------------
# 6. a per-caller answer is never stored by a shared cache
# ------------------------------------------------------------

def test_a_signed_in_answer_is_private_and_not_stored(client):
    user = make_user('cache_header_user')

    response = client.get('/api/community/users', headers=auth(user))

    assert response.status_code == 200

    cache = response.headers.get('Cache-Control', '')
    assert 'private' in cache
    assert 'no-store' in cache
    assert 'public' not in cache

    vary = response.headers.get('Vary', '')
    assert 'Authorization' in vary

    # With a browser origin on the allowlist the answer varies on both: the
    # token decides whose rows these are, the origin decides whether the page
    # may read them at all.
    from_origin = client.get(
        '/api/community/users',
        headers=dict(auth(user), Origin=main.ALLOWED_ORIGINS[0])
    )

    both = from_origin.headers.get('Vary', '')
    assert 'Authorization' in both
    assert 'Origin' in both


def test_the_media_route_keeps_its_own_cache(client):
    user = make_user('cache_media_user')

    response = client.get(
        '/api/community/media/0123456789abcdef01234567', headers=auth(user)
    )

    assert 'no-store' not in response.headers.get('Cache-Control', '')
