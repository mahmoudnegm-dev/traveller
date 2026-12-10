"""The two limits that keep the free plan alive: how much one upload may weigh,
and how full the cluster may get before the owner is told.

The photo is shrunk in the browser, so what reaches this code is normally a few
hundred KB. These tests are about the backstop, which is the part that has to
hold when a browser sends something else.
"""

import io

from conftest import auth, main, make_user

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


class FakeCluster(object):
    """Just enough of the driver for database_storage() to answer."""

    def __init__(self, stats):
        self.stats = stats
        self.db = self

    def command(self, name):

        assert name == 'dbStats'

        if isinstance(self.stats, Exception):

            raise self.stats

        return self.stats


def upload(client, user, payload, name='photo.png'):

    return client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(payload), name)},
        content_type='multipart/form-data',
        headers=auth(user)
    )


# ------------------------------------------------------------------ the cap

def test_one_chat_file_may_not_weigh_more_than_ten_megabytes():
    # A phone video and a PDF do not fit in the picture cap, so the chat has
    # its own: 10 MB a file, 25 MB an account.
    assert main.CHAT_MEDIA_MAX_BYTES == 10 * 1024 * 1024
    assert main.CHAT_MEDIA_USER_QUOTA_BYTES == 25 * 1024 * 1024


def test_a_group_picture_keeps_the_smaller_cap():
    # A group's picture is shrunk in the browser and is not a chat file.
    assert main.MAX_UPLOAD_BYTES == 2 * 1024 * 1024


def test_the_limit_reads_the_way_a_person_says_it():
    assert main.upload_size_label() == '2 MB'
    assert main.upload_size_label(512) == '512 bytes'
    assert main.upload_size_label(1536) == '2 KB'
    assert main.upload_size_label(5 * 1024 * 1024) == '5 MB'


def test_an_upload_over_the_chat_cap_is_refused_and_told_the_limit(client):
    user = make_user('uploader')

    response = upload(client, user, PNG + b'\x00' * (11 * 1024 * 1024))

    assert response.status_code == 413
    assert '10 MB' in response.get_json()['message']
    assert main.mongo.db['fs.files'].count_documents({}) == 0


def test_an_upload_under_the_limit_still_goes_through(client):
    user = make_user('uploader')

    response = upload(client, user, PNG + b'\x00' * (1024 * 1024))

    assert response.status_code == 201
    assert main.mongo.db['fs.files'].count_documents({}) == 1


# -------------------------------------------------------------- the space

def test_the_space_is_read_from_the_cluster(monkeypatch):
    monkeypatch.setattr(
        main,
        'mongo',
        FakeCluster({'dataSize': 200 * 1024 * 1024, 'indexSize': 20 * 1024 * 1024})
    )

    storage = main.database_storage()

    assert storage['used_bytes'] == 220 * 1024 * 1024
    assert storage['limit_bytes'] == 512 * 1024 * 1024
    assert storage['percent'] == 43.0
    assert storage['warn'] is False


def test_seventy_percent_is_where_the_warning_starts(monkeypatch):
    limit = main.STORAGE_LIMIT_BYTES
    under = int(limit * 0.699)
    over = int(limit * 0.71)

    monkeypatch.setattr(main, 'mongo', FakeCluster({'dataSize': under, 'indexSize': 0}))
    assert main.database_storage()['warn'] is False

    monkeypatch.setattr(main, 'mongo', FakeCluster({'dataSize': over, 'indexSize': 0}))
    assert main.database_storage()['warn'] is True


def test_a_cluster_that_will_not_say_is_not_a_warning(monkeypatch):
    monkeypatch.setattr(main, 'mongo', FakeCluster(Exception('not allowed')))

    assert main.database_storage() is None


def test_the_owner_sees_the_space_and_a_plain_admin_does_not(client, monkeypatch):
    monkeypatch.setattr(
        main,
        'database_storage',
        lambda: {
            'used_bytes': 400 * 1024 * 1024,
            'limit_bytes': 512 * 1024 * 1024,
            'percent': 78.1,
            'warn': True
        }
    )

    owner = make_user('boss', role='super_admin')
    staff = make_user('staff', role='admin')

    mine = client.get('/api/admin/analytics', headers=auth(owner))
    theirs = client.get('/api/admin/analytics', headers=auth(staff))

    assert mine.status_code == 200
    assert mine.get_json()['storage']['warn'] is True
    assert theirs.status_code == 200
    assert 'storage' not in theirs.get_json()


def test_a_member_never_reaches_the_numbers(client):
    member = make_user('mona')

    response = client.get('/api/admin/analytics', headers=auth(member))

    assert response.status_code in (401, 403)
