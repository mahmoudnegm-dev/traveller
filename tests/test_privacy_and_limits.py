"""What a card carries, and what one caller may spend.

A member's card has no phone key at all: only the support account publishes
the line it answers on. The list of people who are here says who they are and
nothing about when each one last moved. The AI doors count a minute and an
hour per address, hold one ceiling for the whole site, and refuse a message
that is really a document. A ban appeal is counted per account as well as per
address, so guessing one password from many addresses runs out.
"""

import pytest

from conftest import auth, main, make_user


# ------------------------------------------------------------
# 1. the card
# ------------------------------------------------------------

def test_a_members_card_has_no_phone_key(client):
    make_user('mona')
    reader = make_user('reader')

    card = client.get(
        '/api/community/users/mona', headers=auth(reader)
    ).get_json()

    assert card['status'] == 'success'
    assert card['username'] == 'mona'
    assert 'phone' not in card


def test_only_the_support_card_publishes_a_line(client):
    make_user('support', role='service')
    main.mongo.db.users.update_one(
        {'username': 'support'},
        {'$set': {'phone': '+20 100 000 0000'}}
    )
    reader = make_user('reader')

    card = client.get(
        '/api/community/users/support', headers=auth(reader)
    ).get_json()

    assert card['phone'] == '+20 100 000 0000'


# ------------------------------------------------------------
# 2. the list of people who are here
# ------------------------------------------------------------

def test_the_people_list_carries_no_last_seen(client):
    viewer = make_user('viewer')
    make_user('quiet')
    main.mongo.db.users.update_one(
        {'username': 'quiet'},
        {'$set': {'verified': True, 'online': True, 'last_seen': main.utc_now()}}
    )

    rows = client.get('/api/community/users', headers=auth(viewer)).get_json()

    assert rows

    for row in rows:
        assert 'online' not in row
        assert 'last_seen' not in row
        assert set(row) == {'username', 'profile_pic', 'verified'}


# ------------------------------------------------------------
# 3. the AI doors
# ------------------------------------------------------------

class FakeUpstream:
    """Stands in for a provider and remembers what it was handed."""

    def __init__(self):
        self.sent = None
        self.status_code = 200

    def json(self):
        return {
            "choices": [{
                "message": {"content": "ok"},
                "finish_reason": "stop"
            }]
        }


@pytest.fixture()
def upstream(monkeypatch):
    fake = FakeUpstream()
    main.AI_RATE_BUCKETS.clear()

    def post(url, json=None, headers=None, timeout=None):
        fake.sent = {"url": url, "body": json, "timeout": timeout}
        return fake

    monkeypatch.setattr(main.requests, 'post', post)

    return fake


def chat(client, body):
    return client.post('/api/ai/chat', json=body)


def test_a_minute_of_calls_is_capped(client, upstream):
    body = {"messages": [{"role": "user", "content": "plan a trip"}]}

    for _ in range(main.AI_RATE_LIMIT):
        assert chat(client, body).status_code == 200

    refused = chat(client, body)

    assert refused.status_code == 429
    assert refused.get_json()['error']['code'] == 'rate_limited'


def test_an_hour_of_calls_is_capped(client, upstream, monkeypatch):
    # The minute window is not the subject here.
    monkeypatch.setattr(main, 'AI_RATE_LIMIT', 1000)
    monkeypatch.setattr(main, 'AI_HOURLY_LIMIT', 3)

    body = {"messages": [{"role": "user", "content": "hi"}]}

    for _ in range(3):
        assert chat(client, body).status_code == 200

    assert chat(client, body).status_code == 429


def test_the_upstream_wait_is_bounded(client):
    assert main.AI_UPSTREAM_TIMEOUT == 20


def test_a_message_longer_than_the_cap_is_refused(client, upstream):
    pasted = 'x' * (main.AI_MAX_MESSAGE_CHARS + 1)

    response = chat(client, {"messages": [{"role": "user", "content": pasted}]})

    assert response.status_code == 400
    assert response.get_json()['field'] == 'messages'
    assert upstream.sent is None


def test_a_system_prompt_may_be_longer_than_a_message(client, upstream):
    response = chat(client, {"messages": [
        {"role": "system", "content": 'y' * 5000},
        {"role": "user", "content": "plan a trip"}
    ]})

    assert response.status_code == 200


def test_the_daily_ceiling_cannot_be_raised_past_its_cap(client):
    main.mongo.db.settings.insert_one(
        {'_id': main.AI_SETTINGS_ID, 'daily_limit': 100000}
    )

    assert main.ai_settings()['daily_limit'] == main.AI_GLOBAL_DAILY_LIMIT


# ------------------------------------------------------------
# 4. ban appeals, counted per account
# ------------------------------------------------------------

def test_appeals_for_one_account_are_capped_across_addresses(client):
    admin = make_user('boss', role='admin')
    make_user('trouble')

    client.post(
        '/api/admin/users/trouble/ban',
        json={'reason': 'spam'},
        headers=auth(admin)
    )

    for hop in range(5):
        tried = client.post(
            '/api/community/appeals/ban',
            json={'username': 'trouble', 'password': 'wrong-one',
                  'reason': 'please'},
            headers={'X-Forwarded-For': '10.0.0.%d' % (hop + 1)}
        )
        assert tried.status_code == 401

    blocked = client.post(
        '/api/community/appeals/ban',
        json={'username': 'trouble', 'password': 'wrong-one',
              'reason': 'please'},
        headers={'X-Forwarded-For': '10.0.0.99'}
    )

    assert blocked.status_code == 429


def test_the_right_password_still_files_an_appeal(client):
    admin = make_user('boss', role='admin')
    make_user('trouble')

    client.post(
        '/api/admin/users/trouble/ban',
        json={'reason': 'spam'},
        headers=auth(admin)
    )

    filed = client.post(
        '/api/community/appeals/ban',
        json={'username': 'trouble', 'password': 'secret123',
              'reason': 'It was a mistake.'}
    )

    assert filed.status_code == 201
