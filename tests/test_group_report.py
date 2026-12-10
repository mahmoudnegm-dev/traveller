"""Reporting a whole group, not just one message in it."""

from conftest import auth, main, make_user


def make_group(client, owner, name='nile explorers'):
    response = client.post(
        '/api/community/groups',
        json={
            'room_name': name,
            'description': 'people who walk the corniche',
            'privacy': 'open'
        },
        headers=auth(owner)
    )

    assert response.status_code == 201, response.get_json()

    room_id = response.get_json()['data']['room_id']

    # A group made by an ordinary account waits for review; a test is not
    # about that queue, so it is approved here.
    main.mongo.db.custom_rooms.update_one(
        {'room_id': room_id},
        {'$set': {'status': main.GROUP_STATUS_APPROVED}}
    )

    return room_id


def test_a_member_reports_a_group(client):
    owner = make_user('owner')
    member = make_user('member')

    room_id = make_group(client, owner)

    joined = client.post(
        '/api/community/groups/%s/join' % room_id,
        headers=auth(member)
    )

    assert joined.status_code == 200, joined.get_json()

    response = client.post(
        '/api/community/report-chat',
        json={
            'target_type': 'group',
            'target_id': room_id,
            'reason': 'selling trips that do not exist',
            'kind': 'problem'
        },
        headers=auth(member)
    )

    assert response.status_code == 201, response.get_json()

    row = main.mongo.db[main.CHAT_REPORTS_COLLECTION].find_one({
        'target_type': 'group'
    })

    assert row['target_id'] == room_id
    assert row['target_user'] == 'owner'
    assert row['room'] == room_id
    assert row['room_name'] == 'nile explorers'
    assert row['member_count'] == 2
    assert row['reporter'] == 'member'
    assert row['excerpt'] == 'people who walk the corniche'


def test_the_admin_queue_shows_what_was_reported(client):
    admin = make_user('admin', role='admin')
    owner = make_user('owner')
    member = make_user('member')

    room_id = make_group(client, owner)

    client.post(
        '/api/community/groups/%s/join' % room_id,
        headers=auth(member)
    )

    client.post(
        '/api/community/report-chat',
        json={
            'target_type': 'group',
            'target_id': room_id,
            'reason': 'spam in every thread',
            'kind': 'problem'
        },
        headers=auth(member)
    )

    queue = client.get(
        '/api/admin/chat-reports',
        headers=auth(admin)
    ).get_json()

    assert queue['count'] == 1
    assert queue['reports'][0]['target_type'] == 'group'
    assert queue['reports'][0]['room_name'] == 'nile explorers'
    assert queue['reports'][0]['member_count'] == 2


def test_an_outsider_cannot_report_a_group(client):
    owner = make_user('owner')
    outsider = make_user('outsider')

    room_id = make_group(client, owner)

    response = client.post(
        '/api/community/report-chat',
        json={
            'target_type': 'group',
            'target_id': room_id,
            'reason': 'I do not like the name',
            'kind': 'problem'
        },
        headers=auth(outsider)
    )

    assert response.status_code == 403
    assert response.get_json()['code'] == 'not_a_member'


def test_an_owner_cannot_report_his_own_group(client):
    owner = make_user('owner')

    room_id = make_group(client, owner)

    response = client.post(
        '/api/community/report-chat',
        json={
            'target_type': 'group',
            'target_id': room_id,
            'reason': 'mine',
            'kind': 'problem'
        },
        headers=auth(owner)
    )

    assert response.status_code == 400


def test_the_same_report_twice_is_one_report(client):
    owner = make_user('owner')
    member = make_user('member')

    room_id = make_group(client, owner)

    client.post(
        '/api/community/groups/%s/join' % room_id,
        headers=auth(member)
    )

    body = {
        'target_type': 'group',
        'target_id': room_id,
        'reason': 'still spam',
        'kind': 'problem'
    }

    first = client.post(
        '/api/community/report-chat',
        json=body,
        headers=auth(member)
    )

    second = client.post(
        '/api/community/report-chat',
        json=body,
        headers=auth(member)
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.get_json()['already_reported'] is True
    assert main.mongo.db[main.CHAT_REPORTS_COLLECTION].count_documents(
        {'target_type': 'group'}
    ) == 1


def test_a_group_that_is_not_there_is_refused(client):
    member = make_user('member')

    response = client.post(
        '/api/community/report-chat',
        json={
            'target_type': 'group',
            'target_id': 'room_1700000000_abcdef',
            'reason': 'nothing',
            'kind': 'problem'
        },
        headers=auth(member)
    )

    assert response.status_code == 404
    assert response.get_json()['code'] == 'no_such_group'
