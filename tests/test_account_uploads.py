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


# ---------------------------------------------------------------- the accessor

class StrictCollection(object):
    """A collection that behaves like pymongo's: no dotted subcollections.

    mongomock quietly answers db.fs.files, so a test written against it cannot
    see the difference between the wrong accessor and the right one. Real
    pymongo raises AttributeError there, and that is what took account closing
    down in production. This wrapper delegates the methods the code uses and
    refuses everything else, so the wrong accessor fails here first.
    """

    METHODS = (
        'find', 'find_one', 'insert_one', 'delete_one', 'delete_many',
        'update_one', 'update_many', 'count_documents', 'distinct', 'aggregate'
    )

    def __init__(self, collection):
        object.__setattr__(self, '_collection', collection)

    def __getattr__(self, name):
        if name in StrictCollection.METHODS:
            return getattr(object.__getattribute__(self, '_collection'), name)
        raise AttributeError(
            "'Collection' object has no attribute '%s'" % name
        )


class StrictDatabase(object):
    """db.collection works like pymongo; db.fs.files does not."""

    def __init__(self, database):
        object.__setattr__(self, '_database', database)

    def __getitem__(self, name):
        return StrictCollection(
            object.__getattribute__(self, '_database')[name]
        )

    def __getattr__(self, name):
        return StrictCollection(
            object.__getattribute__(self, '_database')[name]
        )


def test_the_cleanup_reads_gridfs_through_the_real_collection_name(client, monkeypatch):
    user = make_user('leaver')

    file_id = upload(client, user).get_json()['file_id']

    real_db = main.mongo.db

    monkeypatch.setattr(main.mongo, 'db', StrictDatabase(real_db))

    closed = client.delete('/api/account', json={'password': 'secret123'},
                           headers=auth(user))

    # 500 here means the cleanup used an accessor pymongo does not have.
    assert closed.status_code == 200
    assert closed.get_json()['removed']['unattached_files'] == 1
    assert real_db['fs.files'].count_documents({}) == 0
    assert real_db['fs.chunks'].count_documents({}) == 0
