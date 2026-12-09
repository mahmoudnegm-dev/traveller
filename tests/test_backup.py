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
    admin = make_user('boss', role='super_admin')
    seed()

    response = client.get('/api/admin/storage', headers=auth(admin))

    assert response.status_code == 200
    storage = response.get_json()['storage']
    assert storage['media_files'] == 1
    assert storage['media_bytes'] == 4096
    assert storage['collections']['community_posts'] == 1


def test_the_export_is_one_gzipped_file_with_the_rows(client):
    admin = make_user('boss', role='super_admin')
    seed()

    response = client.get('/api/admin/backup/export', headers=auth(admin))

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'application/gzip'
    assert 'attachment' in response.headers['Content-Disposition']

    payload = json.loads(gzip.decompress(response.data).decode('utf-8'))
    assert payload['taken_at']
    bodies = [row.get('body') for row in payload['collections']['community_posts']]
    assert 'Sunset over the Nile.' in bodies


def test_the_daily_cron_is_gone(client):
    # Nothing takes a copy on a schedule any more: the route the scheduler
    # called is not part of the app.
    assert client.get('/api/cron/backup').status_code == 404
    assert client.get('/api/cron/backup', headers={'x-vercel-cron': '1'}).status_code == 404


def test_kept_copies_cannot_be_listed_or_downloaded(client):
    boss = make_user('boss_two', role='super_admin')

    assert client.get('/api/admin/backups', headers=auth(boss)).status_code == 404
    assert client.get('/api/admin/backups/6b18e7feb80f808d8005e810',
                      headers=auth(boss)).status_code == 404


def test_the_export_keeps_nothing_on_the_server(client):
    boss = make_user('boss_three', role='super_admin')
    seed()

    assert client.get('/api/admin/backup/export', headers=auth(boss)).status_code == 200

    assert main.mongo.db['backups'].count_documents({}) == 0


def test_the_copies_the_cron_left_behind_are_cleared_once(client):
    main.mongo.db['backups'].insert_one({
        'day': '2026-12-09',
        'taken_at': main.utc_now(),
        'bytes': 2624,
        'gz': b'x'
    })
    main.mongo.db['cron_calls'].insert_one({'ip': '1.2.3.4', 'at': main.utc_now()})
    main._retired_backup_copies_cleared['done'] = False

    boss = make_user('boss_four', role='super_admin')
    assert client.get('/api/admin/storage', headers=auth(boss)).status_code == 200

    assert main.mongo.db['backups'].count_documents({}) == 0
    assert main.mongo.db['cron_calls'].count_documents({}) == 0
    assert main._retired_backup_copies_cleared['done'] is True

    # It is a one-time clean-up, not a delete on every request.
    main.mongo.db['backups'].insert_one({'day': '2026-12-10', 'gz': b'y'})
    assert client.get('/api/admin/storage', headers=auth(boss)).status_code == 200
    assert main.mongo.db['backups'].count_documents({}) == 1
