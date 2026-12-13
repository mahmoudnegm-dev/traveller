"""The frames a room gets besides a new message: typing, and the ticks.

Every publish here is captured instead of sent, so the test says what the room
would hear without a relay being up. The database is the truth either way; the
frames are the courtesy on top.
"""

import pytest

from conftest import auth, main, make_user


@pytest.fixture()
def frames(monkeypatch):
    seen = []

    def fake(room, event='message', message=None):
        seen.append({'room': room, 'event': event, 'message': message})
        return True

    monkeypatch.setattr(main.realtime, 'publish', fake)
    return seen


def events(frames, name):
    return [f for f in frames if f['event'] == name]


def group(client, maker, other):
    made = client.post('/api/community/create-room',
                       json={'room_name': 'Aswan live',
                             'members': [other['username']]},
                       headers=auth(maker))
    assert made.status_code == 201, made.get_json()
    return made.get_json()['room_id']


def test_typing_reaches_the_room_once_per_change(client, frames):
    maker = make_user('typing_maker')
    friend = make_user('typing_friend')
    room = group(client, maker, friend)

    first = client.post('/api/community/typing',
                        json={'room': room, 'is_typing': True},
                        headers=auth(maker))
    assert first.status_code == 200
    said = events(frames, 'typing')
    assert len(said) == 1
    assert said[0]['room'] == room
    assert said[0]['message'] == {'username': 'typing_maker', 'is_typing': True}

    # The page repeats this while the person keeps typing; a repeat is not news.
    client.post('/api/community/typing',
                json={'room': room, 'is_typing': True},
                headers=auth(maker))
    assert len(events(frames, 'typing')) == 1

    stopped = client.post('/api/community/typing',
                          json={'room': room, 'is_typing': False},
                          headers=auth(maker))
    assert stopped.status_code == 200
    said = events(frames, 'typing')
    assert len(said) == 2
    assert said[1]['message'] == {'username': 'typing_maker', 'is_typing': False}


def test_typing_in_the_open_room_is_published_too(client, frames):
    person = make_user('open_typer')

    client.post('/api/community/typing',
                json={'room': main.GLOBAL_ROOM, 'is_typing': True},
                headers=auth(person))

    said = events(frames, 'typing')
    assert len(said) == 1
    assert said[0]['room'] == main.GLOBAL_ROOM


def test_a_read_receipt_moves_the_group_but_not_the_open_room(client, frames):
    maker = make_user('read_maker')
    friend = make_user('read_friend')
    room = group(client, maker, friend)

    sent = client.post('/api/community/send',
                       json={'room': room, 'message': 'read me'},
                       headers=auth(maker))
    assert sent.status_code in (200, 201)

    read = client.post('/api/community/read',
                       json={'room': room},
                       headers=auth(friend))
    assert read.status_code == 200

    said = events(frames, 'read')
    assert len(said) == 1
    assert said[0]['room'] == room
    assert said[0]['message']['username'] == 'read_friend'
    assert isinstance(said[0]['message']['upto_ms'], int)

    # The open room carries no ticks, so a reader there publishes nothing.
    before = len(events(frames, 'read'))
    client.post('/api/community/read',
                json={'room': main.GLOBAL_ROOM},
                headers=auth(friend))
    assert len(events(frames, 'read')) == before


def test_delivery_is_published_when_the_cursor_moves_only(client, frames):
    maker = make_user('deliver_maker')
    friend = make_user('deliver_friend')
    room = group(client, maker, friend)

    client.post('/api/community/send',
                json={'room': room, 'message': 'one'},
                headers=auth(maker))
    client.post('/api/community/send',
                json={'room': room, 'message': 'two'},
                headers=auth(maker))

    after = '2000-01-01T00:00:00Z'
    first = client.get('/api/community/messages/new?room=' + room + '&after=' + after,
                       headers=auth(friend))
    assert first.status_code == 200
    said = events(frames, 'delivered')
    assert len(said) == 1
    assert said[0]['message']['username'] == 'deliver_friend'
    assert isinstance(said[0]['message']['upto_ms'], int)

    # The same messages again move nothing, so the room hears nothing.
    client.get('/api/community/messages/new?room=' + room + '&after=' + after,
               headers=auth(friend))
    assert len(events(frames, 'delivered')) == 1


def test_the_open_room_publishes_the_message_and_no_ticks(client, frames):
    person = make_user('open_sender')

    client.post('/api/community/send',
                json={'room': main.GLOBAL_ROOM, 'message': 'hello all'},
                headers=auth(person))

    assert len(events(frames, 'message')) == 1
    assert events(frames, 'delivered') == []
    assert events(frames, 'read') == []


def test_a_relay_that_is_down_costs_the_message_nothing(client, monkeypatch):
    person = make_user('relay_down')

    # A relay that is unreachable answers False, it never raises.
    monkeypatch.setattr(main.realtime, 'publish', lambda *a, **k: False)

    sent = client.post('/api/community/send',
                       json={'room': main.GLOBAL_ROOM, 'message': 'still saved'},
                       headers=auth(person))
    assert sent.status_code in (200, 201)
    assert main.mongo.db.community_messages.count_documents(
        {'username': 'relay_down'}) == 1

    typed = client.post('/api/community/typing',
                        json={'room': main.GLOBAL_ROOM, 'is_typing': True},
                        headers=auth(person))
    assert typed.status_code == 200


def test_publish_itself_never_raises(monkeypatch):
    # The module's own promise: a bad address is a quiet False, not an error
    # in the middle of saving a message.
    monkeypatch.setenv('REALTIME_PUBLISH_URL', 'http://127.0.0.1:1/publish')
    monkeypatch.setenv('REALTIME_PUBLISH_SECRET', 'test-secret')

    assert main.realtime.publish(main.GLOBAL_ROOM, 'typing', {'is_typing': True}) is False
