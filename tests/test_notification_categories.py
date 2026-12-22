"""The four switches the app shows, and what each one actually silences.

The screen offers messages, trips, community and safety. Behind it the server
knows twenty-six kinds of notification. These tests hold the two together: a
kind belongs to exactly one switch, a switch that is off means nothing inside
it is written or pushed, and the platform's own announcement survives all four.
"""

import pytest

from conftest import auth, main, make_user


def get_prefs(client, user):
    return client.get(
        '/api/community/notifications/prefs', headers=auth(user)
    )


def set_categories(client, user, categories):
    return client.post(
        '/api/community/notifications/prefs',
        json={'categories': categories},
        headers=auth(user)
    )


def set_kinds(client, user, prefs):
    return client.post(
        '/api/community/notifications/prefs',
        json={'prefs': prefs},
        headers=auth(user)
    )


def notices(client, user):
    body = client.get(
        '/api/community/notifications', headers=auth(user)
    ).get_json()

    return body['data'], body['unread']


def make_post(client, user, body='A post about Aswan'):
    return client.post(
        '/api/community/posts',
        json={'kind': 'post', 'body': body},
        headers=auth(user)
    ).get_json()['data']['post_id']


def comment_on(client, post_id, user, body='Lovely place.'):
    return client.post(
        '/api/community/posts/' + post_id + '/comments',
        json={'body': body},
        headers=auth(user)
    )


def open_room(one, two, room='dm_nour_hala'):
    main.mongo.db.custom_rooms.insert_one({
        'room_id': room,
        'room_name': one + ' and ' + two,
        'creator': one,
        'members': [one, two],
        'is_group': False,
        'created_at': main.utc_now()
    })

    return room


# ------------------------------------------------------------ the mapping

def test_every_kind_belongs_to_exactly_one_switch():
    grouped = []

    for name, kinds in main.NOTIFICATION_CATEGORIES:
        grouped.extend(kinds)

    # A kind in two switches would make one of them lie about what it turns off.
    assert len(grouped) == len(set(grouped))

    assert set(grouped) | set(main.NOTIFICATION_ALWAYS) == set(
        main.NOTIFICATION_KINDS
    )


def test_the_switches_are_the_four_the_app_shows():
    assert [name for name, _ in main.NOTIFICATION_CATEGORIES] == [
        'messages', 'community', 'safety', 'trips'
    ]


def test_every_kind_the_code_actually_sends_has_a_switch():
    """A kind written by a route but missing here would be unmutable."""

    import re

    source = open(main.__file__, encoding='utf-8').read()

    used = set(
        re.findall(
            r"\bnotify(?:_message_once|_staff)?\(\s*(?:\n\s*)?[^,\n]+,\s*"
            r"(?:\n\s*)?'([a-z_]+)'",
            source
        )
    )

    grouped = set()

    for _, kinds in main.NOTIFICATION_CATEGORIES:
        grouped.update(kinds)

    # The announcement is not in a switch on purpose: the platform always speaks.
    assert used - grouped - set(main.NOTIFICATION_ALWAYS) == set()


# ------------------------------------------------------------ the switches

def test_all_four_start_on(client):
    user = make_user('nour')

    body = get_prefs(client, user).get_json()

    assert body['categories'] == {
        'messages': True, 'community': True, 'safety': True, 'trips': True
    }
    assert body['category_kinds']['community']
    assert 'comment' in body['category_kinds']['community']


def test_switching_community_off_silences_every_kind_inside_it(client):
    owner = make_user('nour')
    reader = make_user('hala')

    post_id = make_post(client, owner)

    assert set_categories(client, owner, {'community': False}).status_code == 200

    comment_on(client, post_id, reader)

    rows, unread = notices(client, owner)

    community = set(main.CATEGORY_KINDS['community'])

    assert [row for row in rows if row['kind'] in community] == []
    assert unread == 0

    assert set_categories(client, owner, {'community': True}).status_code == 200

    comment_on(client, post_id, reader, 'And the food is good.')

    rows, unread = notices(client, owner)

    assert [row for row in rows if row['kind'] == 'comment']
    assert unread >= 1


def test_a_silenced_switch_writes_nothing_and_pushes_nothing(client, monkeypatch):
    """The filter has to run before the write, not after it."""

    sent = []

    monkeypatch.setattr(
        main, 'push_send',
        lambda *args, **kwargs: sent.append(args) or 1
    )

    owner = make_user('nour')
    reader = make_user('hala')

    post_id = make_post(client, owner)

    set_categories(client, owner, {'community': False})

    before = main.mongo.db[main.NOTIFICATION_COLLECTION].count_documents(
        {'user': 'nour'}
    )

    comment_on(client, post_id, reader)

    after = main.mongo.db[main.NOTIFICATION_COLLECTION].count_documents(
        {'user': 'nour'}
    )

    assert after == before
    assert sent == []


def test_the_messages_switch_silences_a_direct_message(client):
    one = make_user('nour')
    two = make_user('hala')

    room = open_room('nour', 'hala')

    assert set_categories(client, two, {'messages': False}).status_code == 200

    response = client.post(
        '/api/community/send',
        json={'room': room, 'message': 'Are you going to Luxor?'},
        headers=auth(one)
    )

    assert response.status_code == 201

    rows, unread = notices(client, two)

    assert [row for row in rows if row['kind'] == 'message'] == []
    assert unread == 0

    set_categories(client, two, {'messages': True})

    client.post(
        '/api/community/send',
        json={'room': room, 'message': 'The train leaves at six.'},
        headers=auth(one)
    )

    rows, _ = notices(client, two)

    assert [row for row in rows if row['kind'] == 'message']


def test_an_announcement_survives_all_four_switches(client):
    admin = make_user('boss', role='admin')
    user = make_user('nour')

    assert set_categories(client, user, {
        'messages': False, 'community': False, 'safety': False, 'trips': False
    }).status_code == 200

    response = client.post(
        '/api/admin/announcements',
        json={'text': 'The Nile cruise season opens on Sunday.'},
        headers=auth(admin)
    )

    assert response.status_code == 200

    rows, _ = notices(client, user)

    assert [row for row in rows if row['kind'] == 'announcement']


def test_an_unknown_switch_is_refused(client):
    user = make_user('nour')

    response = set_categories(client, user, {'everything': False})

    assert response.status_code == 400
    assert 'Unknown switch' in response.get_json()['message']


def test_an_empty_switch_payload_is_refused(client):
    user = make_user('nour')

    assert set_categories(client, user, {}).status_code == 400


def test_a_switch_reads_off_when_one_kind_inside_it_is_off(client):
    """Turning a single kind off by hand must not leave its switch claiming on."""

    user = make_user('nour')

    assert set_kinds(client, user, {'comment': False}).status_code == 200

    body = get_prefs(client, user).get_json()

    assert body['categories']['community'] is False
    assert body['prefs']['comment'] is False


def test_a_switch_writes_the_kinds_under_it(client):
    user = make_user('nour')

    set_categories(client, user, {'messages': False})

    body = get_prefs(client, user).get_json()

    for kind in main.CATEGORY_KINDS['messages']:
        assert body['prefs'][kind] is False

    # And nothing outside it moved.
    for kind in main.CATEGORY_KINDS['community']:
        assert body['prefs'][kind] is True


def test_a_safety_switch_can_be_turned_off(client):
    user = make_user('nour')

    assert set_categories(client, user, {'safety': False}).status_code == 200

    assert main.notification_allowed('nour', 'appeal_result') is False
    assert main.notification_allowed('nour', 'comment') is True
