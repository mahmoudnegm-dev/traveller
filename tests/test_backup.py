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


def seed_a_post(body='Sunset over the Nile.'):
    main.mongo.db.community_posts.insert_one({
        'username': 'nour',
        'body': body,
        'kind': 'post',
        'created_at': main.utc_now()
    })


def test_the_daily_cron_takes_one_copy_a_day(client):
    seed_a_post()

    first = client.get('/api/cron/backup')
    second = client.get('/api/cron/backup')

    assert first.status_code == 201
    assert first.get_json()['skipped'] is False
    assert second.status_code == 200
    assert second.get_json()['skipped'] is True
    assert main.mongo.db['backups'].count_documents({}) == 1


def test_only_the_newest_fourteen_copies_are_kept(client):
    for day in range(1, 16):
        main.mongo.db['backups'].insert_one({
            'day': '2026-11-%02d' % day,
            'taken_at': main.datetime(2026, 11, day, 3, 0),
            'bytes': 10,
            'rows': 1,
            'collections': 1,
            'gz': b'x'
        })

    response = client.get('/api/cron/backup')

    assert response.status_code == 201
    kept = list(main.mongo.db['backups'].find({}, {'day': 1}).sort('taken_at', -1))
    assert len(kept) == 14
    days = [row['day'] for row in kept]
    assert '2026-11-01' not in days
    assert '2026-11-02' not in days


def test_an_admin_can_list_and_download_a_kept_copy(client):
    admin = make_user('boss', role='admin')
    seed_a_post()
    client.get('/api/cron/backup')

    listing = client.get('/api/admin/backups', headers=auth(admin)).get_json()

    assert listing['count'] == 1
    copy_id = listing['backups'][0]['id']

    download = client.get('/api/admin/backups/' + copy_id, headers=auth(admin))

    assert download.status_code == 200
    assert download.headers['Content-Type'] == 'application/gzip'
    payload = json.loads(gzip.decompress(download.data).decode('utf-8'))
    bodies = [row.get('body') for row in payload['collections']['community_posts']]
    assert 'Sunset over the Nile.' in bodies


def test_a_member_cannot_read_the_kept_copies(client):
    member = make_user('nour')
    seed_a_post()
    client.get('/api/cron/backup')

    assert client.get('/api/admin/backups', headers=auth(member)).status_code == 403
    assert client.get('/api/admin/backups/6b186a810ba7694a329190a7', headers=auth(member)).status_code == 403


def test_the_cron_closes_when_a_secret_is_set(client, monkeypatch):
    monkeypatch.setenv('CRON_SECRET', 'a-long-random-secret')

    closed = client.get('/api/cron/backup')
    opened = client.get('/api/cron/backup', headers={'Authorization': 'Bearer a-long-random-secret'})

    assert closed.status_code == 403
    assert opened.status_code == 201
