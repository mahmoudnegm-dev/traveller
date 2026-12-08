"""Key rotation and the model fallback: a spent allowance costs a retry.

Groq answers 429 when a key has spent its day, and it counts that day per
organisation and per model. So the proxy tries the other key first, then the
same request once on the smaller model, which carries its own allowance.
Anything that is not a 429 is the caller's and comes straight back.
"""

import pytest

from conftest import main

PRIMARY = 'openai/gpt-oss-120b'
FALLBACK = 'openai/gpt-oss-20b'


class Answer:
    def __init__(self, status_code, content='{"days": []}', finish_reason='stop'):
        self.status_code = status_code
        self.content = content
        self.finish_reason = finish_reason

    def json(self):
        if self.status_code == 200:
            return {
                "choices": [{
                    "message": {"content": self.content},
                    "finish_reason": self.finish_reason
                }]
            }
        if self.status_code == 429:
            return {
                "error": {
                    "message": "Rate limit reached for model on requests per day."
                }
            }
        return {"error": {"message": "Bad request."}}


class Upstream:
    """Stands in for Groq: a status per model, per key, or one for everything."""

    def __init__(self, by_key=None, by_model=None, default=200,
                 content='{"days": []}', finish_reason='stop'):
        self.by_key = by_key or {}
        self.by_model = by_model or {}
        self.default = default
        self.content = content
        self.finish_reason = finish_reason
        self.keys = []
        self.models = []
        self.bodies = []
        self.calls = 0

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls += 1
        key = (headers or {}).get('Authorization', '')
        model = (json or {}).get('model')
        self.keys.append(key)
        self.models.append(model)
        self.bodies.append(json or {})
        status = self.by_model.get(model, self.by_key.get(key, self.default))
        return Answer(status, self.content, self.finish_reason)


@pytest.fixture()
def keys(monkeypatch):
    """Two keys wired, distinct, and nothing else in the chain."""
    monkeypatch.setattr(main, 'GROQ_API_KEY_CHAT', 'gsk_chat_key')
    monkeypatch.setattr(main, 'GROQ_API_KEY_PLACES', 'gsk_places_key')
    monkeypatch.setattr(main, 'GROQ_EXTRA_KEYS', ())
    main.AI_RATE_BUCKETS.clear()
    return 'gsk_chat_key', 'gsk_places_key'


@pytest.fixture()
def upstream(monkeypatch):
    fake = Upstream()
    monkeypatch.setattr(main.requests, 'post', fake.post)
    return fake


def plan(client, body=None):
    return client.post('/api/ai/chat', json=body or {
        "messages": [{"role": "user", "content": "plan a trip"}]
    })


def test_quota_on_the_first_key_falls_through_to_the_second(client, keys, upstream):
    chat_key, places_key = keys
    upstream.by_key = {'Bearer ' + chat_key: 429}

    response = plan(client)

    assert response.status_code == 200
    assert upstream.keys == ['Bearer ' + chat_key, 'Bearer ' + places_key]
    assert upstream.models == [PRIMARY, PRIMARY]


def test_every_key_spent_falls_over_to_the_fallback_model_once(client, keys, upstream):
    upstream.default = 429

    response = plan(client)

    # Both keys, both models, then the router has nothing left and says so.
    assert response.status_code == 503
    assert upstream.calls == 4
    assert upstream.models == [PRIMARY, PRIMARY, FALLBACK, FALLBACK]


def test_the_fallback_gets_the_same_prompt_and_budget(client, keys, upstream):
    upstream.by_model = {PRIMARY: 429}

    response = plan(client, {
        "messages": [{"role": "user", "content": "plan a trip"}],
        "max_tokens": 6000
    })

    assert response.status_code == 200
    fallback_body = upstream.bodies[-1]
    assert fallback_body['model'] == FALLBACK
    assert fallback_body['max_tokens'] == 6000
    assert fallback_body['messages'] == [
        {"role": "user", "content": "plan a trip"}
    ]


def test_the_primary_model_is_named_when_it_answers(client, keys, upstream):
    response = plan(client)

    assert response.headers['X-AI-Model'] == PRIMARY
    assert upstream.calls == 1


def test_the_fallback_model_is_named_when_it_answers(client, keys, upstream):
    upstream.by_model = {PRIMARY: 429}

    response = plan(client)

    assert response.status_code == 200
    assert response.headers['X-AI-Model'] == FALLBACK


def test_a_cut_fallback_answer_is_refused_not_retried(client, keys, upstream):
    upstream.by_model = {PRIMARY: 429}
    upstream.finish_reason = 'length'

    response = plan(client)

    assert response.status_code == 502
    assert 'cut short' in response.get_json()['error']['message']
    assert upstream.calls == 3


def test_a_fallback_answer_that_is_not_json_is_refused(client, keys, upstream):
    upstream.by_model = {PRIMARY: 429}
    upstream.content = 'here is your plan, roughly'

    response = plan(client, {
        "messages": [{"role": "user", "content": "plan a trip"}],
        "response_format": {"type": "json_object"}
    })

    assert response.status_code == 502
    assert 'usable' in response.get_json()['error']['message']


def test_a_cut_primary_answer_is_still_forwarded(client, keys, upstream):
    """The gate is for the fallback only: the primary keeps today's behaviour."""
    upstream.finish_reason = 'length'

    response = plan(client)

    assert response.status_code == 200


def test_a_bad_request_is_not_retried_on_another_key(client, keys, upstream):
    upstream.default = 400

    response = plan(client)

    assert response.status_code == 400
    assert upstream.calls == 1


def test_a_key_never_reaches_the_body(client, keys, upstream):
    chat_key, places_key = keys
    upstream.default = 429

    body = plan(client).get_data(as_text=True)

    assert chat_key not in body
    assert places_key not in body


def test_the_routes_own_key_is_tried_first(client, keys, upstream):
    chat_key, places_key = keys

    client.post('/api/ai/places', json={
        "messages": [{"role": "user", "content": "where"}]
    })

    assert upstream.keys[0] == 'Bearer ' + places_key


def test_the_chat_bubble_rotates_too(client, keys, upstream):
    chat_key, places_key = keys
    upstream.by_key = {'Bearer ' + chat_key: 429}

    response = client.post('/chat', json={"message": "hello"})

    assert response.status_code == 200
    assert upstream.keys == ['Bearer ' + chat_key, 'Bearer ' + places_key]


def test_the_chat_bubble_answers_a_spent_quota_with_429(client, keys, upstream):
    upstream.default = 429

    response = client.post('/chat', json={"message": "hello"})

    assert response.status_code == 429
    assert 'daily AI limit' in response.get_json()['message']


def test_the_bubble_runs_on_the_smaller_model(client, keys, upstream):
    client.post('/chat', json={"message": "hello"})

    assert upstream.models == [FALLBACK]


def test_a_spent_bubble_does_not_touch_the_planners_bucket(client, keys, upstream):
    upstream.default = 429

    response = client.post('/chat', json={"message": "hello"})

    assert response.status_code == 429
    assert PRIMARY not in upstream.models


def test_extra_keys_join_the_chain_after_the_route_keys(monkeypatch):
    monkeypatch.setattr(main, 'GROQ_API_KEY_CHAT', 'gsk_chat_key')
    monkeypatch.setattr(main, 'GROQ_API_KEY_PLACES', 'gsk_places_key')
    monkeypatch.setattr(main, 'GROQ_EXTRA_KEYS', ('gsk_third',))

    assert main.groq_key_chain('chat') == [
        'gsk_chat_key', 'gsk_places_key', 'gsk_third'
    ]


def test_one_key_wired_is_tried_once_per_model(client, monkeypatch, upstream):
    monkeypatch.setattr(main, 'GROQ_API_KEY_CHAT', 'gsk_only')
    monkeypatch.setattr(main, 'GROQ_API_KEY_PLACES', 'gsk_only')
    monkeypatch.setattr(main, 'GROQ_EXTRA_KEYS', ())
    main.AI_RATE_BUCKETS.clear()
    upstream.default = 429

    plan(client)

    assert upstream.calls == 2
    assert upstream.models == [PRIMARY, FALLBACK]
