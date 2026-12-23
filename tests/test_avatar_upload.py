"""The profile picture: one file, its own room, replaced when it changes."""
import io

from conftest import main, make_user, auth


def jpeg(size):
    """A JPEG of the requested size: the bytes start like a photo."""

    head = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00'
    return head + b'\x00' * max(0, size - len(head))


def signed_in():
    user = make_user('avatar_user')
    return user, auth(user)


def upload(client, headers, data, name='photo.jpg'):
    return client.post(
        '/api/profile/avatar',
        data={'file': (io.BytesIO(data), name)},
        headers=headers,
        content_type='multipart/form-data'
    )


def test_a_three_megabyte_photo_is_stored_and_saved_on_the_profile(client):
    user, headers = signed_in()

    response = upload(client, headers, jpeg(3 * 1024 * 1024))

    assert response.status_code == 201, response.get_json()

    body = response.get_json()

    assert body['file_url'].startswith('/api/community/media/')
    assert body['file_type'] == 'image/jpeg'

    media = client.get(body['file_url'])
    assert media.status_code == 200
    assert media.headers['Content-Type'] == 'image/jpeg'

    profile = client.get('/api/profile', headers=headers).get_json()['profile']
    assert profile['profile_pic'] == body['file_url']


def test_the_picture_does_not_spend_the_chat_file_quota(client):
    user, headers = signed_in()

    before = main.chat_media_quota_left('avatar_user')

    upload(client, headers, jpeg(3 * 1024 * 1024))

    assert main.chat_media_quota_left('avatar_user') == before == main.CHAT_MEDIA_USER_QUOTA_BYTES


def test_a_new_picture_replaces_the_old_file(client):
    user, headers = signed_in()

    first = upload(client, headers, jpeg(2 * 1024 * 1024)).get_json()['file_url']
    second = upload(client, headers, jpeg(2 * 1024 * 1024)).get_json()['file_url']

    assert first != second
    assert client.get(first).status_code == 404
    assert client.get(second).status_code == 200

    avatars = [row for row in main.mongo.db['fs.files'].find({})
               if (row.get('metadata') or {}).get('kind') == 'avatar']
    assert len(avatars) == 1


def test_a_picture_that_was_a_chat_file_before_is_cleared_away(client):
    user, headers = signed_in()

    chat = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(jpeg(1024 * 1024)), 'old.jpg')},
        headers=headers,
        content_type='multipart/form-data'
    ).get_json()

    client.post('/api/update-profile', json={'profile_pic': chat['file_url']}, headers=headers)

    assert client.get(chat['file_url']).status_code == 200

    upload(client, headers, jpeg(1024 * 1024))

    assert client.get(chat['file_url']).status_code == 404


def test_something_that_is_not_a_picture_is_refused(client):
    user, headers = signed_in()

    response = upload(client, headers, b'%PDF-1.4 not a picture at all')

    assert response.status_code == 400
    assert response.get_json()['code'] == 'unsupported_file_type'


def test_a_picture_over_the_limit_is_refused(client):
    user, headers = signed_in()

    response = upload(client, headers, jpeg(main.AVATAR_MAX_BYTES + 1))

    assert response.status_code == 413
    assert response.get_json()['code'] == 'file_too_large'


def test_changing_a_picture_needs_an_account(client):
    response = client.post(
        '/api/profile/avatar',
        data={'file': (io.BytesIO(jpeg(1024)), 'photo.jpg')},
        content_type='multipart/form-data'
    )

    assert response.status_code == 401
    assert response.get_json()['code'] == 'auth_required'
