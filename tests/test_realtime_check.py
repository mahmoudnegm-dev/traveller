"""The relay's door, and the one call that feeds it.

The live channel adds no rules of its own. These tests pin the two things the
backend owes it: a way to turn a session token into the name a socket is
tagged with (and the people that reader must not be shown), and one publish
after a message is saved. Everything else about the chat stays where it is.
"""

from conftest import auth, main, make_user


def test_the_door_needs_a_token(client):
    refused = client.post('/api/realtime/check', json={'room': 'global_group'})

    assert refused.status_code == 401
    assert refused.get_json()['code'] == 'auth_required'


def test_a_signed_in_caller_gets_its_own_name(client):
    user = make_user('socket_one')

    answer = client.post('/api/realtime/check',
                         json={'room': 'global_group'},
                         headers=auth(user))

    assert answer.status_code == 200
    body = answer.get_json()
    assert body['ok'] is True
    assert body['username'] == 'socket_one'
    assert isinstance(body['hidden'], list)


def test_a_blocked_person_is_named_in_the_hidden_list(client):
    user = make_user('socket_two')
    other = make_user('blocked_person')

    blocked = client.post('/api/community/block/blocked_person',
                          json={},
                          headers=auth(user))
    assert blocked.status_code in (200, 201), blocked.get_json()

    answer = client.post('/api/realtime/check',
                         json={'room': 'global_group'},
                         headers=auth(user))

    assert 'blocked_person' in answer.get_json()['hidden']


def test_a_saved_message_is_published_once(client, monkeypatch):
    user = make_user('socket_three')
    seen = []

    def spy(room, event='message', message=None):
        seen.append({'room': room, 'event': event, 'message': message})
        return True

    monkeypatch.setattr(main.realtime, 'publish', spy)

    posted = client.post('/api/community/send',
                         json={'room': 'global_group', 'message': 'live now'},
                         headers=auth(user))

    assert posted.status_code == 201
    assert len(seen) == 1
    assert seen[0]['room'] == 'global_group'
    assert seen[0]['event'] == 'message'
    assert seen[0]['message']['msg_id']
    assert seen[0]['message']['message'] == 'live now'


def test_a_relay_that_is_down_does_not_fail_the_send(client, monkeypatch):
    user = make_user('socket_four')

    monkeypatch.setenv('REALTIME_PUBLISH_URL', 'http://127.0.0.1:1/publish')
    monkeypatch.setenv('REALTIME_PUBLISH_SECRET', 'x' * 40)

    posted = client.post('/api/community/send',
                         json={'room': 'global_group', 'message': 'still saved'},
                         headers=auth(user))

    assert posted.status_code == 201
    assert posted.get_json()['data']['message'] == 'still saved'
