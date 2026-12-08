"""The AI proxy: what it forwards upstream, and what it says came back.

The truncation that killed the planner was not the model. It was this route
capping max_tokens at 1000 while the model spent most of that budget on
reasoning, so the JSON came back cut in half. These tests pin the forwarding
so that cannot quietly come back.
"""

import pytest

from conftest import main


class FakeUpstream:
    """Stands in for Groq and remembers the body it was handed."""

    def __init__(self, payload=None, status_code=200):
        self.sent = None
        self.status_code = status_code
        self._payload = payload or {
            "choices": [{
                "message": {"content": "{\"days\": []}"},
                "finish_reason": "stop"
            }],
            "usage": {"completion_tokens": 12}
        }

    def json(self):
        return self._payload


@pytest.fixture()
def upstream(monkeypatch):
    fake = FakeUpstream()
    main.AI_RATE_BUCKETS.clear()

    def post(url, json=None, headers=None, timeout=None):
        fake.sent = {"url": url, "body": json, "headers": headers}
        return fake

    monkeypatch.setattr(main.requests, 'post', post)
    return fake


def chat(client, body):
    return client.post('/api/ai/chat', json=body)


def test_default_ceiling_is_big_enough_for_a_whole_itinerary(client, upstream):
    response = chat(client, {"messages": [{"role": "user", "content": "plan a trip"}]})

    assert response.status_code == 200
    assert upstream.sent['body']['max_tokens'] == 8000


def test_callers_max_tokens_is_forwarded_not_crushed(client, upstream):
    response = chat(client, {
        "messages": [{"role": "user", "content": "plan a trip"}],
        "max_tokens": 6000
    })

    assert response.status_code == 200
    assert upstream.sent['body']['max_tokens'] == 6000


def test_max_tokens_above_the_cap_is_clamped(client, upstream):
    chat(client, {"messages": [{"role": "user", "content": "x"}], "max_tokens": 999999})

    assert upstream.sent['body']['max_tokens'] == 16000


@pytest.mark.parametrize('bad', ['lots', 0, -5, ''])
def test_nonsense_max_tokens_is_refused(client, upstream, bad):
    response = chat(client, {"messages": [{"role": "user", "content": "x"}], "max_tokens": bad})

    assert response.status_code == 400
    assert response.get_json()['field'] == 'max_tokens'
    assert upstream.sent is None


def test_json_mode_is_forwarded(client, upstream):
    response = chat(client, {
        "messages": [{"role": "user", "content": "x"}],
        "response_format": {"type": "json_object"}
    })

    assert response.status_code == 200
    assert upstream.sent['body']['response_format'] == {"type": "json_object"}


def test_unknown_response_format_is_refused(client, upstream):
    response = chat(client, {
        "messages": [{"role": "user", "content": "x"}],
        "response_format": {"type": "yaml"}
    })

    assert response.status_code == 400
    assert upstream.sent is None


def test_reasoning_is_cheap_by_default_and_can_be_raised(client, upstream):
    chat(client, {"messages": [{"role": "user", "content": "x"}]})
    assert upstream.sent['body']['reasoning_effort'] == 'low'

    chat(client, {"messages": [{"role": "user", "content": "x"}], "reasoning_effort": "medium"})
    assert upstream.sent['body']['reasoning_effort'] == 'medium'


def test_unknown_reasoning_effort_is_refused(client, upstream):
    response = chat(client, {
        "messages": [{"role": "user", "content": "x"}],
        "reasoning_effort": "maximum"
    })

    assert response.status_code == 400
    assert upstream.sent is None


def test_finish_reason_and_content_length_come_back(client, upstream):
    upstream._payload = {
        "choices": [{
            "message": {"content": '{"days": [1, 2]}'},
            "finish_reason": "length"
        }]
    }

    body = chat(client, {"messages": [{"role": "user", "content": "x"}]}).get_json()

    assert body['finish_reason'] == 'length'
    assert body['content_length'] == len('{"days": [1, 2]}')
    assert body['max_tokens'] == 8000
    assert body['reasoning_effort'] == 'low'
    # The upstream body itself is still there, untouched.
    assert body['choices'][0]['message']['content'] == '{"days": [1, 2]}'


def test_places_still_forces_json_mode(client, upstream):
    response = client.post('/api/ai/places', json={"messages": [{"role": "user", "content": "x"}]})

    assert response.status_code == 200
    assert upstream.sent['body']['response_format'] == {"type": "json_object"}


def test_upstream_failure_keeps_its_message(client, upstream, monkeypatch):
    fake = FakeUpstream({"error": {"message": "model overloaded"}}, status_code=503)

    monkeypatch.setattr(main.requests, 'post', lambda *a, **k: fake)

    response = chat(client, {"messages": [{"role": "user", "content": "x"}]})

    assert response.status_code == 503
    # Every provider is down, so the caller gets the one sentence the router
    # promises instead of whichever provider failed last.
    assert 'busy' in response.get_json()['error']['message'].lower()

@pytest.mark.parametrize('message', [
    {},
    {"role": "user"},
    {"role": "user", "content": ""},
    {"role": "user", "content": "   "},
    "hello",
])
def test_a_message_with_no_words_fails_before_the_upstream(client, upstream, message):
    """An incomplete call is answered here, not left hanging on the model."""

    response = client.post('/api/ai/places', json={"messages": [message]})

    assert response.status_code == 400
    assert response.get_json()['field'] == 'messages'
    assert upstream.sent is None
