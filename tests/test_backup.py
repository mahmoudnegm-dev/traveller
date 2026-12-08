"""Storage numbers and the one-file backup, both admin only."""

import gzip
import json

from conftest import auth, main, make_user


def seed():
    main.mongo.db.community_posts.insert_one({
        'username': 'nour',
        'body': 'Sunset over the Nile.',
        'kind': 'post',
        'created_at': main.utc_now()
    })
    main.mongo.db['fs.files'].insert_one({
        'filename': 'sunset.png',
        'length': 4096,
        'metadata': {'username': 'nour'}
    })


def test_a_regular_member_cannot_read_the_storage_numbers(client):
    user = make_user('nour')

    assert client.get('/api/admin/storage', headers=auth(user)).status_code == 403
    assert client.get('/api/admin/backup/export', headers=auth(user)).status_code == 403


def test_storage_says_how_much_is_media(client):
    admin = make_user('boss', role='admin')
    seed()

    response = client.get('/api/admin/storage', headers=auth(admin))

    assert response.status_code == 200
    storage = response.get_json()['storage']
    assert storage['media_files'] == 1
    assert storage['media_bytes'] == 4096
    assert storage['collections']['community_posts'] == 1


def test_the_export_is_one_gzipped_file_with_the_rows(client):
    admin = make_user('boss', role='admin')
    seed()

    response = client.get('/api/admin/backup/export', headers=auth(admin))

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'application/gzip'
    assert 'attachment' in response.headers['Content-Disposition']

    payload = json.loads(gzip.decompress(response.data).decode('utf-8'))
    assert payload['taken_at']
    bodies = [row.get('body') for row in payload['collections']['community_posts']]
    assert 'Sunset over the Nile.' in bodies
