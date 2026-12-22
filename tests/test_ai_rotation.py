"""The model chain: failover happens before an answer exists, and never after.

The router used to be two Groq models behind two keys, and this file used to test
that rotation key by key. It is now one ordered chain built from whatever
providers are configured (Groq, OpenRouter, Cloudflare, Z.AI, Gemini), and the
guarantees worth pinning are the ones a caller can see:

  * a 429 on one entry moves to the next entry in the chain
  * an entry that answers is the entry that gets returned, named
  * nothing left to try answers 503 `all_models_busy`, never a half answer
  * a non-quota refusal (400) comes straight back instead of being retried

These tests replace the older key-by-key ones, which asserted a design the code
no longer has: they monkeypatched module-level keys that the chain no longer
reads, so they failed against correct code.
"""
import pytest

from conftest import main


class Answer:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = {}

    def json(self):
        return self._payload


ENTRY_A = {'model': 'openai/gpt-oss-120b', 'provider': 'groq', 'rpm': 10, 'rpd': 100, 'long_ok': False}
ENTRY_B = {'model': 'qwen/qwen3.8-27b', 'provider': 'groq', 'rpm': 10, 'rpd': 100, 'long_ok': True}
ENTRY_C = {'model': '@cf/openai/gpt-oss-120b', 'provider': 'cloudflare', 'rpm': 20, 'rpd': 200, 'long_ok': True}


@pytest.fixture()
def router(monkeypatch):
    """A router with no timers, no counters and a chain we choose per test."""
    calls = {'models': [], 'chain': [ENTRY_A, ENTRY_B], 'answers': {}}

    monkeypatch.setattr(main, 'llm_chain', lambda task: list(calls['chain']))
    monkeypatch.setattr(main, 'llm_available', lambda entry, budget: (True, 'ok'))
    monkeypatch.setattr(main, 'llm_count', lambda entry: None)
    monkeypatch.setattr(main, 'llm_ok', lambda entry: None)
    monkeypatch.setattr(main, 'llm_fail', lambda *a, **k: None)
    monkeypatch.setattr(main, 'llm_cool', lambda *a, **k: None)

    def fake_call(entry, body, timeout, route):
        calls['models'].append(entry['model'])
        answer, text = calls['answers'].get(entry['model'], (Answer(429, {'error': {'message': 'rate limit'}}), ''))
        return answer, text, entry['model']

    monkeypatch.setattr(main, 'llm_call', fake_call)
    return calls


def ask(route='chat', body=None):
    return main.llm_post(body or {'messages': [{'role': 'user', 'content': 'hi'}]}, route, 10)


def test_a_quota_refusal_moves_to_the_next_entry(router):
    router['answers'][ENTRY_B['model']] = (Answer(200), '{"days": []}')
    response, served = ask()
    assert response.status_code == 200
    assert served == ENTRY_B['model']
    assert router['models'] == [ENTRY_A['model'], ENTRY_B['model']]


def test_the_entry_that_answers_is_the_one_named(router):
    router['answers'][ENTRY_A['model']] = (Answer(200), '{"days": []}')
    response, served = ask()
    assert response.status_code == 200
    assert served == ENTRY_A['model']
    # the second entry was never asked: failover is only before an answer
    assert router['models'] == [ENTRY_A['model']]


def test_every_entry_spent_answers_503_and_names_no_model(router):
    response, served = ask()
    assert response.status_code == 503
    assert served == 'none'
    assert response.json()['error']['code'] == 'all_models_busy'
    assert router['models'] == [ENTRY_A['model'], ENTRY_B['model']]


def test_a_refusal_that_is_not_a_quota_comes_straight_back(router):
    router['answers'][ENTRY_A['model']] = (Answer(400, {'error': {'message': 'bad request'}}), '')
    response, served = ask()
    assert response.status_code == 400
    assert served == ENTRY_A['model']
    # a bad request is the caller's, so the chain is not walked
    assert router['models'] == [ENTRY_A['model']]


def test_a_third_provider_joins_the_same_chain(router):
    router['chain'] = [ENTRY_A, ENTRY_B, ENTRY_C]
    router['answers'][ENTRY_C['model']] = (Answer(200), '{"days": []}')
    response, served = ask()
    assert response.status_code == 200
    assert served == ENTRY_C['model']
    assert router['models'] == [ENTRY_A['model'], ENTRY_B['model'], ENTRY_C['model']]


def test_an_entry_that_is_not_ready_is_skipped_without_a_call(router, monkeypatch):
    monkeypatch.setattr(
        main, 'llm_available',
        lambda entry, budget: (entry['model'] != ENTRY_A['model'], 'cooling')
    )
    router['answers'][ENTRY_B['model']] = (Answer(200), '{"days": []}')
    response, served = ask()
    assert response.status_code == 200
    assert router['models'] == [ENTRY_B['model']]
