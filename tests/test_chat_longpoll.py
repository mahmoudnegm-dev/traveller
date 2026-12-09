"""The chat asks once and waits, instead of asking every couple of seconds.

A held request costs one function call where a fast poll costs one every
couple of seconds, and function calls are the first thing the free plan runs
out of. These tests pin the contract the client relies on: the held route
answers with the same list /messages/new returns, it answers at once when
something is already there, it answers empty when nothing happened, and it
never holds longer than the cap no matter what the caller asks for.
"""

import json
import threading
import time

from conftest import auth, main, make_user


def send(client, user, text, room='global_group'):
    posted = client.post('/api/community/send',
                         json={'room': room, 'message': text},
                         headers=auth(user))
    assert posted.status_code in (200, 201), posted.get_json()
    return posted.get_json()


def wait(client, user, after, hold=None):
    path = '/api/community/messages/wait?room=global_group&after=' + after
    if hold is not None:
        path += '&hold=' + str(hold)
    return client.get(path, headers=auth(user))


def test_the_held_route_needs_a_timestamp(client):
    user = make_user('waiter')

    refused = client.get('/api/community/messages/wait?room=global_group',
                         headers=auth(user))

    assert refused.status_code == 400
    assert 'after' in refused.get_json()['message']


def test_a_message_that_is_already_there_comes_back_at_once(client):
    user = make_user('waiter_two')
    before = main.iso_utc(main.utc_now())
    send(client, user, 'first light')

    started = time.time()
    answer = wait(client, user, before, hold=5)

    assert answer.status_code == 200
    assert time.time() - started < 2
    rows = answer.get_json()
    assert len(rows) == 1
    assert 'first light' in json.dumps(rows)


def test_nothing_happening_returns_an_empty_list_after_the_hold(client):
    user = make_user('waiter_three')

    started = time.time()
    answer = wait(client, user, main.iso_utc(main.utc_now()), hold=0.4)

    assert answer.status_code == 200
    assert answer.get_json() == []
    assert time.time() - started >= 0.3
    assert time.time() - started < 3


def test_a_message_that_lands_during_the_hold_is_returned(client):
    user = make_user('waiter_four')
    after = main.iso_utc(main.utc_now())

    def later():
        time.sleep(0.5)
        with main.app.test_client() as other:
            send(other, user, 'while you waited')

    thread = threading.Thread(target=later)
    started = time.time()
    thread.start()
    answer = wait(client, user, after, hold=4)
    thread.join()

    assert answer.status_code == 200
    rows = answer.get_json()
    assert len(rows) == 1
    assert 'while you waited' in json.dumps(rows)
    assert time.time() - started < 3


def test_the_hold_never_runs_longer_than_the_cap(client, monkeypatch):
    monkeypatch.setattr(main, 'LONGPOLL_HOLD_SECONDS', 1)
    user = make_user('waiter_five')

    started = time.time()
    answer = wait(client, user, main.iso_utc(main.utc_now()), hold=60)

    assert answer.status_code == 200
    assert time.time() - started < 3


def test_the_cap_stays_under_the_shortest_function_limit():
    # Vercel's oldest build shape cuts a function off at ten seconds.
    assert 0 < main.LONGPOLL_HOLD_SECONDS <= 10
    assert 0 < main.LONGPOLL_STEP_SECONDS <= main.LONGPOLL_HOLD_SECONDS


def test_a_reader_who_has_not_accepted_the_rules_can_still_wait(client):
    user = make_user('waiter_six', accepted=False)
    send(client, make_user('waiter_six_friend'), 'hello room')

    answer = wait(client, user, main.iso_utc(main.utc_now()), hold=0.3)

    assert answer.status_code == 200
