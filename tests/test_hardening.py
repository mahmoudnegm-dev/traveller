"""The hardening pass: what a caller may send, and what a closed account leaves.

Every test here names the route it protects, so the fix is proven by the suite
and not only by the report.
"""

import io

import pytest

from conftest import auth, main, make_user

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64

POST_ID = '507f1f77bcf86cd799439011'


# ---------------------------------------------------------------- sign in

def test_a_login_name_must_be_text(client):
    make_user('mona')

    response = client.post('/login', json={
        'username': {'$ne': None},
        'password': 'secret123'
    })

    assert response.status_code == 400
    assert response.get_json()['message'] == 'Invalid credentials'
    assert 'token' not in response.get_json()


def test_a_login_password_must_be_text(client):
    make_user('mona')

    response = client.post('/login', json={
        'username': 'mona',
        'password': {'$ne': None}
    })

    assert response.status_code == 400
    assert 'token' not in response.get_json()


def test_a_login_still_works_with_text(client):
    make_user('mona')

    response = client.post('/login', json={
        'username': 'mona',
        'password': 'secret123'
    })

    assert response.status_code == 200
    assert response.get_json()['token']


def test_register_refuses_a_field_that_is_not_text(client):
    response = client.post('/register', json={
        'username': 5,
        'email': 'five@example.com',
        'password': 'secret123'
    })

    assert response.status_code == 400
    assert main.mongo.db.users.count_documents({}) == 0


# ---------------------------------------------------------------- feedback

def test_feedback_is_stored_as_text_of_a_known_length(client):
    response = client.post('/api/feedback', json={
        'name': 'x' * 500,
        'message': 'y' * 5000,
        'rating': 'high'
    })

    assert response.status_code == 201

    row = main.mongo.db.feedbacks.find_one({})

    assert len(row['name']) == main.MAX_FEEDBACK_NAME
    assert len(row['message']) == main.MAX_FEEDBACK_MESSAGE
    assert row['rating'] == 5


def test_feedback_refuses_a_field_that_is_not_text(client):
    response = client.post('/api/feedback', json={
        'name': 'someone',
        'message': {'$ne': None}
    })

    assert response.status_code == 400
    assert main.mongo.db.feedbacks.count_documents({}) == 0


def test_feedback_is_rate_limited(client):
    for _ in range(10):
        assert client.post('/api/feedback', json={'message': 'hi'}).status_code == 201

    assert client.post('/api/feedback', json={'message': 'hi'}).status_code == 429
    assert main.mongo.db.feedbacks.count_documents({}) == 10


# ---------------------------------------------------------------- upload

def test_an_upload_over_the_cap_is_refused(client, monkeypatch):
    user = make_user('uploader')

    monkeypatch.setattr(main, 'CHAT_MEDIA_MAX_BYTES', 256)

    big = PNG + b'\x00' * 4096

    response = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(big), 'big.png')},
        content_type='multipart/form-data',
        headers=auth(user)
    )

    assert response.status_code == 413
    assert main.mongo.db['fs.files'].count_documents({}) == 0


def test_a_long_file_name_is_shortened(client):
    user = make_user('uploader')

    response = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(PNG), 'n' * 400 + '.png')},
        content_type='multipart/form-data',
        headers=auth(user)
    )

    assert response.status_code == 201

    row = main.mongo.db['fs.files'].find_one({})

    assert len(row['filename']) <= 120


# ---------------------------------------------------------------- profile

def test_a_profile_picture_must_be_an_address(client):
    user = make_user('picky')

    bad = client.post('/api/update-profile',
                      json={'profile_pic': 'javascript:alert(1)'},
                      headers=auth(user))

    assert bad.status_code == 400
    assert bad.get_json()['field'] == 'profile_pic'

    too_long = client.post('/api/update-profile',
                           json={'profile_pic': '/' + 'a' * 600},
                           headers=auth(user))

    assert too_long.status_code == 400

    good = client.post('/api/update-profile',
                       json={'profile_pic': '/static/uploads/me.png'},
                       headers=auth(user))

    assert good.status_code == 200

    # The page sends the path the way the default picture is stored: relative.
    relative = client.post('/api/update-profile',
                           json={'profile_pic': 'static/uploads/default.jpg'},
                           headers=auth(user))

    assert relative.status_code == 200
    assert main.mongo.db.users.find_one(
        {'username': 'picky'})['profile_pic'] == 'static/uploads/default.jpg'


# ------------------------------------------------------- closing an account

def test_closing_an_account_takes_its_poll_vote(client):
    author = make_user('polster')
    voter = make_user('voter')

    created = client.post(
        '/api/community/poll/create',
        json={
            'room': main.GLOBAL_ROOM,
            'question': 'Nile at sunset?',
            'options': ['yes', 'no']
        },
        headers=auth(author)
    )

    assert created.status_code in (200, 201), created.get_json()
    msg_id = created.get_json()['data']['msg_id']

    voted = client.post(
        '/api/community/poll/vote',
        json={'msg_id': msg_id, 'option_ids': ['option_1']},
        headers=auth(voter)
    )

    assert voted.status_code == 200, voted.get_json()
    assert voted.get_json()['data']['poll']['total_votes'] == 1

    assert client.delete('/api/account', headers=auth(voter)).status_code == 200

    row = main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(msg_id)})

    assert 'voter' not in (row.get('poll_votes') or {})
    assert row['poll']['total_votes'] == 0
    assert row['poll']['options'][0]['votes'] == 0


def test_closing_an_account_leaves_the_room_but_not_the_name(client):
    owner = make_user('roomowner')
    make_user('roomfriend')

    room = client.post('/api/community/create-room',
                       json={'room_name': 'Luxor tips'},
                       headers=auth(owner)).get_json()

    # Somebody else is still in the room, so it stays open for them.
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room['room_id']}, {'$push': {'members': 'roomfriend'}})

    assert client.delete('/api/account',
                         headers=auth(owner)).status_code == 200

    row = main.mongo.db.custom_rooms.find_one({'room_id': room['room_id']})

    assert row is not None
    assert 'roomowner' not in (row.get('members') or [])


def test_closing_an_account_takes_a_room_nobody_is_left_in(client):
    owner = make_user('roomowner')

    room = client.post('/api/community/create-room',
                       json={'room_name': 'Nobody left'},
                       headers=auth(owner)).get_json()

    closed = client.delete('/api/account', headers=auth(owner))

    assert closed.status_code == 200
    assert closed.get_json()['removed']['empty_rooms'] >= 1
    assert main.mongo.db.custom_rooms.find_one(
        {'room_id': room['room_id']}) is None


# ---------------------------------------------------------------- upstream

class FakeRefusal:
    """Stands in for an upstream that echoes the key it refused."""

    status_code = 401

    def json(self):
        return {'error': {
            'message': 'Incorrect API key provided: gsk_live_9f8e7d6c5b4a3210'
        }}


def test_an_upstream_error_never_carries_a_key(client, monkeypatch, caplog):
    main.AI_RATE_BUCKETS.clear()

    monkeypatch.setattr(main.requests, 'post',
                        lambda *a, **k: FakeRefusal())

    response = client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content': 'hi'}]
    })

    # The router answers for the chain, so a refused key is a busy assistant,
    # not the provider's own 401 - and the provider's text never reaches the
    # caller, which is what keeps the echoed key out of the response.
    assert response.status_code == 503
    assert 'gsk_' not in response.get_data(as_text=True)
    assert 'Incorrect API key' not in response.get_data(as_text=True)
    assert response.get_json()['error']['message'] == main.LLM_EXHAUSTED_MESSAGE

    # The log still says a hop came back 401, so a bad key is diagnosable.
    assert '401' in caplog.text


# ------------------------------------------------------ every guarded route

@pytest.mark.parametrize('method,path', [
    ('post', '/api/community/posts'),
    ('delete', '/api/community/posts/' + POST_ID),
    ('post', '/api/community/posts/' + POST_ID + '/comments'),
    ('delete', '/api/community/posts/' + POST_ID + '/comments/' + POST_ID),
    ('post', '/api/community/posts/' + POST_ID + '/react'),
    ('get', '/api/community/stories'),
    ('get', '/api/community/notifications'),
    ('post', '/api/community/notifications/read'),
    ('post', '/api/community/follow/mona'),
    ('delete', '/api/community/follow/mona'),
    ('get', '/api/community/follows/mona'),
    ('put', '/api/community/edit'),
    ('post', '/api/community/edit'),
    ('delete', '/api/community/delete'),
    ('post', '/api/community/delete'),
    ('delete', '/api/community/message/' + POST_ID),
    ('get', '/api/plans'),
    ('post', '/api/plans'),
    ('get', '/api/plans/' + POST_ID),
    ('put', '/api/plans/' + POST_ID),
    ('delete', '/api/plans/' + POST_ID),
    ('get', '/api/profile'),
    ('get', '/api/profile/mona'),
    ('delete', '/api/account'),
    ('get', '/api/admin/feedback'),
    ('delete', '/api/admin/feedback/' + POST_ID),
    ('post', '/api/admin/users/' + POST_ID + '/verify'),
    ('post', '/api/admin/users/' + POST_ID + '/unverify'),
    ('get', '/api/admin/users/' + POST_ID + '/verification'),
    ('post', '/api/admin/verification/mona/grant'),
    ('post', '/api/admin/verification/mona/revoke'),
    ('get', '/api/admin/verification/mona'),
    ('get', '/api/admin/verification/mona/log'),
])
def test_a_guarded_route_refuses_an_anonymous_caller(client, method, path):
    response = getattr(client, method)(path, json={})

    assert response.status_code == 401, (path, response.status_code)
    assert response.get_json()['code'] == 'auth_required'


# The public reads in the same area answer a guest on purpose: the Community
# page renders for visitors before anyone signs in (checked against the live
# API, which answers 200 to a guest on /api/community/feed). What a guest may
# not do is ask for somebody's own view of it.
def test_a_guest_reads_the_public_forum_but_not_a_personal_scope(client):
    for path in ('/api/community/posts', '/api/community/feed',
                 '/api/community/posts/' + POST_ID,
                 '/api/community/posts/' + POST_ID + '/comments'):
        answer = client.get(path)
        assert answer.status_code != 401, (path, answer.status_code)

    for scope in ('following', 'saved', 'mine'):
        answer = client.get('/api/community/feed?scope=' + scope)
        assert answer.status_code == 401, (scope, answer.status_code)
        assert answer.get_json()['code'] == 'auth_required'


# ---------------------------------------------------------------- indexes

def test_the_indexes_the_queries_need_are_created(client):
    main.create_indexes()

    plans = main.mongo.db.community_plans.index_information()
    files = main.mongo.db['fs.files'].index_information()
    typing = main.mongo.db.community_typing.index_information()

    assert any(
        info.get('key') == [('owner', 1), ('updated_at', -1)]
        for info in plans.values()
    )

    assert any(
        info.get('key') == [('metadata.username', 1)]
        for info in files.values()
    )

    assert any(
        'expireAfterSeconds' in info
        for info in typing.values()
    )


def test_media_is_not_kept_by_a_shared_cache(client):
    # A year in the CDN outlived the account that uploaded the picture: the
    # bytes were deleted and the edge kept serving them.
    user = make_user('leaver')

    uploaded = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(PNG), 'pic.png')},
        content_type='multipart/form-data',
        headers=auth(user)
    ).get_json()

    response = client.get('/api/community/media/' + uploaded['file_id'])

    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'private, max-age=300'
