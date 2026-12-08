"""Closing an account takes every file it uploaded, not only the attached ones.

An upload is served by its id, so the URL is a capability. If the bytes stay
after the account is gone, anyone holding that link keeps downloading a file
belonging to a person who asked to be deleted.
"""

import io

from conftest import auth, main, make_user

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


def upload(client, user, name='pic.png'):
    return client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(PNG), name)},
        content_type='multipart/form-data',
        headers=auth(user)
    )


def media(client, file_id):
    return client.get('/api/community/media/' + file_id)


def test_an_unattached_upload_is_served_while_the_account_lives(client):
    user = make_user('leaver')

    body = upload(client, user).get_json()

    assert body['status'] == 'success'
    assert media(client, body['file_id']).status_code == 200


def test_closing_the_account_removes_the_unattached_upload(client):
    user = make_user('leaver')

    file_id = upload(client, user).get_json()['file_id']

    assert main.mongo.db.fs.files.count_documents({}) == 1

    closed = client.delete('/api/account', json={'password': 'secret123'},
                           headers=auth(user))

    assert closed.status_code == 200
    assert closed.get_json()['removed']['unattached_files'] == 1

    # Nothing left in GridFS, and the link that used to work is dead.
    assert main.mongo.db.fs.files.count_documents({}) == 0
    assert main.mongo.db.fs.chunks.count_documents({}) == 0
    assert media(client, file_id).status_code == 404


def test_another_accounts_upload_survives(client):
    leaver = make_user('leaver')
    keeper = make_user('keeper')

    mine = upload(client, leaver).get_json()['file_id']
    theirs = upload(client, keeper, 'keep.png').get_json()['file_id']

    assert client.delete('/api/account', json={'password': 'secret123'},
                         headers=auth(leaver)).status_code == 200

    assert media(client, mine).status_code == 404
    assert media(client, theirs).status_code == 200
    assert main.mongo.db.fs.files.count_documents({}) == 1
