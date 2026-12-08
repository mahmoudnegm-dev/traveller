"""Push to the phone, and what happens when it is not set up.

Web Push needs two keys on the server. Without them nothing changes: the site
works, the endpoints say so, and no notification tries to reach a device. With
them, every notification that matters to one person also lands on the devices
that person registered, and a device the browser threw away is cleaned up.
"""

import pytest

from conftest import auth, main, make_user


class FakeResponse(object):
    def __init__(self, status_code):
        self.status_code = status_code


class FakePushException(Exception):
    def __init__(self, status_code=None):
        Exception.__init__(self, 'push failed')
        self.response = FakeResponse(status_code) if status_code else None


class Recorder(object):
    """Stands in for the network: records what would have been sent."""

    def __init__(self):
        self.calls = []
        self.fail_with = None

    def __call__(self, **kwargs):
        if self.fail_with is not None:
            raise self.fail_with
        self.calls.append(kwargs)
        return True


@pytest.fixture()
def push(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(main, 'webpush', recorder)
    monkeypatch.setattr(main, 'WebPushException', FakePushException)
    monkeypatch.setenv('VAPID_PUBLIC_KEY', 'public-key-for-tests')
    monkeypatch.setenv('VAPID_PRIVATE_KEY', 'private-key-for-tests')
    return recorder


def subscription(endpoint='https://push.example/abc'):
    return {"endpoint": endpoint, "keys": {"p256dh": 'p256dh-key', "auth": 'auth-key'}}


def subscribe(client, user, endpoint='https://push.example/abc'):
    return client.post('/api/community/push/subscribe',
                       json={"subscription": subscription(endpoint)},
                       headers=auth(user))


def test_without_keys_push_says_so(client, monkeypatch):
    monkeypatch.delenv('VAPID_PUBLIC_KEY', raising=False)
    monkeypatch.delenv('VAPID_PRIVATE_KEY', raising=False)

    user = make_user('nour')

    body = client.get('/api/community/push/key', headers=auth(user)).get_json()

    assert body['enabled'] is False
    assert body['public_key'] == ''


def test_the_key_endpoint_hands_out_the_public_key(client, push):
    user = make_user('nour')

    body = client.get('/api/community/push/key', headers=auth(user)).get_json()

    assert body['enabled'] is True
    assert body['public_key'] == 'public-key-for-tests'


def test_the_key_endpoint_needs_a_signed_in_account(client):
    assert client.get('/api/community/push/key').status_code == 401


def test_a_device_is_remembered_once(client, push):
    user = make_user('nour')

    assert subscribe(client, user).status_code == 200
    assert subscribe(client, user).status_code == 200

    rows = list(main.mongo.db[main.PUSH_COLLECTION].find({"username": 'nour'}))

    assert len(rows) == 1
    assert rows[0]['subscription']['keys']['p256dh'] == 'p256dh-key'


def test_junk_is_refused(client, push):
    user = make_user('nour')

    missing = client.post('/api/community/push/subscribe',
                          json={"subscription": {"endpoint": 'https://push.example/x'}},
                          headers=auth(user))

    assert missing.status_code == 400
    assert missing.get_json()['field'] == 'subscription'

    insecure = subscribe(client, user, endpoint='http://push.example/abc')

    assert insecure.status_code == 400


def test_an_account_has_a_limit_of_devices(client, push):
    user = make_user('nour')

    for number in range(main.MAX_PUSH_DEVICES):
        assert subscribe(client, user, 'https://push.example/%d' % number).status_code == 200

    refused = subscribe(client, user, 'https://push.example/one-too-many')

    assert refused.status_code == 400
    assert refused.get_json()['code'] == 'too_many_devices'


def test_a_device_can_be_forgotten(client, push):
    user = make_user('nour')

    subscribe(client, user)
    subscribe(client, user, 'https://push.example/second')

    removed = client.delete('/api/community/push/subscribe',
                            json={"subscription": subscription()},
                            headers=auth(user))

    assert removed.status_code == 200
    assert removed.get_json()['removed'] == 1
    assert main.mongo.db[main.PUSH_COLLECTION].count_documents({"username": 'nour'}) == 1


def test_a_notification_reaches_every_device(client, push):
    make_user('nour')
    hoda = make_user('hoda')

    subscribe(client, hoda, 'https://push.example/hoda-1')

    main.notify('hoda', 'comment', 'nour', preview='Nice picture')

    assert len(push.calls) == 1
    assert 'Nice picture' in push.calls[0]['data']


def test_a_quiet_kind_never_reaches_a_device(client, push):
    make_user('hoda')

    main.notify('hoda', 'reaction', 'nour', preview='x')

    assert push.calls == []


def test_a_dead_device_is_forgotten(client, push):
    hoda = make_user('hoda')

    subscribe(client, hoda, 'https://push.example/hoda-1')

    push.fail_with = FakePushException(410)

    main.notify('hoda', 'comment', 'nour', preview='Nice picture')

    assert main.mongo.db[main.PUSH_COLLECTION].count_documents({"username": 'hoda'}) == 0


def test_the_test_route_sends_to_your_own_devices(client, push):
    user = make_user('nour')

    subscribe(client, user)

    sent = client.post('/api/community/push/test', headers=auth(user))

    assert sent.status_code == 200
    assert sent.get_json()['sent'] == 1
    assert len(push.calls) == 1


def test_the_test_route_says_so_when_push_is_off(client, monkeypatch):
    monkeypatch.delenv('VAPID_PUBLIC_KEY', raising=False)
    monkeypatch.delenv('VAPID_PRIVATE_KEY', raising=False)

    user = make_user('nour')

    refused = client.post('/api/community/push/test', headers=auth(user))

    assert refused.status_code == 503
    assert refused.get_json()['code'] == 'push_not_configured'


def test_purging_an_account_removes_its_devices(client, push):
    user = make_user('nour')

    subscribe(client, user)

    removed = main.purge_account(user)

    assert removed['push_devices'] == 1
    assert main.mongo.db[main.PUSH_COLLECTION].count_documents({"username": 'nour'}) == 0
