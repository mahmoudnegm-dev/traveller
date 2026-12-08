"""The spec's performance bullets, as tests that can fail.

Feed loading, pagination, media delivery and concurrent readers are checked
against a real seeded set rather than a single row, so a change that turns one
query into N shows up here as time or as a wrong page.
"""

import io
import threading
import time

from conftest import auth, main, make_user

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 128


def write(client, user, count):
    """A real set of rows: the first few through the API, the rest straight in,
    because writing 300 posts through one address is itself rate limited."""
    through_api = min(count, 20)

    for i in range(through_api):
        response = client.post(
            '/api/community/posts',
            json={'kind': 'post', 'title': 'Post %d' % i, 'body': 'Body %d' % i},
            headers=auth(user),
        )
        assert response.status_code in (200, 201), response.get_json()

    for i in range(count - through_api):
        main.mongo.db.community_posts.insert_one({
            'post_id': '%024x' % (900000 + i),
            'username': 'writer',
            'kind': 'post',
            'title': 'Seed %d' % i,
            'body': 'Seeded body %d' % i,
            'media': [],
            'created_at': main.utc_now(),
        })


def test_a_full_feed_page_comes_back_quickly(client):
    user = make_user('writer')
    write(client, user, 300)

    started = time.perf_counter()
    response = client.get(
        '/api/community/posts',
        query_string={'limit': 20},
        headers=auth(user),
    )
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    assert len(response.get_json()['data']) == 20
    assert elapsed < 2.0, 'one feed page took %.2fs over 300 posts' % elapsed


def test_the_next_page_carries_on_where_the_last_one_stopped(client):
    user = make_user('writer')
    write(client, user, 40)

    first = client.get('/api/community/posts', query_string={'limit': 20}, headers=auth(user)).get_json()['data']
    last = first[-1]

    second = client.get(
        '/api/community/posts',
        query_string={'limit': 20, 'before': last['created_at'], 'before_id': last['post_id']},
        headers=auth(user),
    ).get_json()['data']

    first_ids = {row['post_id'] for row in first}
    second_ids = {row['post_id'] for row in second}

    assert len(first) == 20
    assert len(second) == 20
    assert not (first_ids & second_ids), 'the second page repeated a post'


def test_media_comes_back_as_the_file_that_went_up(client):
    user = make_user('sharer')
    uploaded = client.post(
        '/api/community/upload',
        data={'file': (io.BytesIO(PNG), 'pic.png')},
        content_type='multipart/form-data',
        headers=auth(user),
    )

    assert uploaded.status_code in (200, 201), uploaded.get_json()
    file_id = uploaded.get_json()['file_id']

    started = time.perf_counter()
    served = client.get('/api/community/media/' + file_id)
    elapsed = time.perf_counter() - started

    assert served.status_code == 200
    assert served.data == PNG
    assert 'image/png' in served.headers.get('Content-Type', '')
    assert elapsed < 1.0


def test_eight_readers_at_once_all_get_the_feed(client):
    user = make_user('writer')
    write(client, user, 20)

    token = auth(user)
    answers = []
    lock = threading.Lock()

    def read():
        worker = main.app.test_client()
        response = worker.get('/api/community/posts', query_string={'limit': 10}, headers=token)
        with lock:
            answers.append(response.status_code)

    threads = [threading.Thread(target=read) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert answers == [200] * 8


def test_the_notification_list_answers_the_limit_it_was_given(client):
    user = make_user('busy')
    for i in range(5):
        main.mongo.db.community_notifications.insert_one({
            'username': 'busy',
            'kind': 'test',
            'text': 'note %d' % i,
            'created_at': main.utc_now(),
        })

    started = time.perf_counter()
    response = client.get('/api/community/notifications', query_string={'limit': 2}, headers=auth(user))
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    assert len(response.get_json()['data']) <= 2
    assert elapsed < 1.0
