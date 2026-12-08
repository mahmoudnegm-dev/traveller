"""Groups you fill with people you chose, the support thread, and reports
made from inside the chat."""

from conftest import auth, main, make_user


def test_a_group_is_the_people_its_maker_chose(client):
    maker = make_user('maker')
    friend = make_user('friend')
    stranger = make_user('stranger')

    made = client.post('/api/community/create-room',
                       json={'room_name': 'Aswan in March',
                             'members': ['friend', 'friend', '']},
                       headers=auth(maker))
    assert made.status_code == 201, made.get_json()
    body = made.get_json()
    room = body['room_id']
    assert body['members'] == ['maker', 'friend']
    assert body['is_group'] is True

    # The two of them use it; nobody else can walk in by name.
    assert client.post('/api/community/send',
                       json={'room': room, 'message': 'who is in?'},
                       headers=auth(maker)).status_code in (200, 201)
    assert client.get('/api/community/history?room=' + room,
                      headers=auth(friend)).status_code == 200
    refused = client.get('/api/community/history?room=' + room,
                         headers=auth(stranger))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_a_member'
    joined = client.post('/api/community/join-room',
                         json={'room_id': room}, headers=auth(stranger))
    assert joined.status_code == 403
    assert main.mongo.db.custom_rooms.find_one(
        {'room_id': room})['members'] == ['maker', 'friend']


def test_a_group_only_takes_real_members(client):
    maker = make_user('maker_two')

    missing = client.post('/api/community/create-room',
                          json={'room_name': 'ghost room',
                                'members': ['nobody_here']},
                          headers=auth(maker))
    assert missing.status_code == 400
    assert main.mongo.db.custom_rooms.count_documents({}) == 0

    # A one-person room is not a group.
    alone = client.post('/api/community/create-room',
                        json={'room_name': 'just me'}, headers=auth(maker))
    assert alone.get_json()['is_group'] is False


def test_support_is_one_account_answered_from_the_admin_side(client):
    admin = make_user('admin_support', role='admin')
    person = make_user('traveller')

    opened = client.post('/api/community/support-open', headers=auth(person))
    assert opened.status_code == 200, opened.get_json()
    room = opened.get_json()['room_id']
    assert opened.get_json()['support']['name'] == main.SUPPORT_NAME

    # The same person gets the same thread every time.
    again = client.post('/api/community/support-open', headers=auth(person))
    assert again.get_json()['room_id'] == room

    said = client.post('/api/community/send',
                       json={'room': room, 'message': 'my booking is wrong'},
                       headers=auth(person))
    assert said.status_code in (200, 201), said.get_json()

    # It is in the list of people to chat with.
    people = client.get('/api/community/users', headers=auth(person)).get_json()
    assert any(p['username'] == main.SUPPORT_USERNAME for p in people)

    threads = client.get('/api/admin/support/threads', headers=auth(admin))
    assert threads.status_code == 200
    rows = threads.get_json()['threads']
    assert len(rows) == 1
    assert rows[0]['username'] == 'traveller'
    assert rows[0]['waiting'] is True

    answer = client.post('/api/admin/support/reply',
                         json={'room': room, 'message': 'Fixed it for you.'},
                         headers=auth(admin))
    assert answer.status_code == 201, answer.get_json()
    assert answer.get_json()['message_row']['username'] == main.SUPPORT_USERNAME

    after = client.get('/api/admin/support/threads', headers=auth(admin)).get_json()
    assert after['threads'][0]['waiting'] is False

    history = client.get('/api/community/history?room=' + room,
                         headers=auth(person)).get_json()
    assert [row['username'] for row in history] == [
        'traveller', main.SUPPORT_USERNAME
    ]

    # Only an admin answers as support.
    assert client.post('/api/admin/support/reply',
                       json={'room': room, 'message': 'let me in'},
                       headers=auth(person)).status_code == 403
    assert client.get('/api/admin/support/threads',
                      headers=auth(person)).status_code == 403


def test_a_report_from_the_chat_reaches_the_admin(client):
    admin = make_user('admin_report', role='admin')
    person = make_user('reporter')
    other = make_user('reported')

    assert client.post('/api/community/send',
                       json={'room': 'global_group', 'message': 'meet me offline'},
                       headers=auth(other)).status_code in (200, 201)
    rows = client.get('/api/community/history?room=global_group',
                      headers=auth(person)).get_json()
    msg_id = rows[-1]['msg_id']

    made = client.post('/api/community/report-chat',
                       json={'target_type': 'message', 'target_id': msg_id,
                             'kind': 'security',
                             'reason': 'asking people to move off the app'},
                       headers=auth(person))
    assert made.status_code == 201, made.get_json()
    report_id = made.get_json()['report_id']

    # The same complaint twice is the same complaint.
    twice = client.post('/api/community/report-chat',
                        json={'target_type': 'message', 'target_id': msg_id,
                              'kind': 'security', 'reason': 'again'},
                        headers=auth(person))
    assert twice.status_code == 200
    assert twice.get_json()['already_reported'] is True

    queue = client.get('/api/admin/chat-reports', headers=auth(admin)).get_json()
    assert queue['count'] == 1
    row = queue['reports'][0]
    assert row['kind'] == 'security'
    assert row['target_user'] == 'reported'
    assert row['room'] == 'global_group'
    assert 'meet me offline' in row['excerpt']

    closed = client.post('/api/admin/chat-reports/%s/resolve' % report_id,
                         json={'action': 'actioned'}, headers=auth(admin))
    assert closed.status_code == 200
    assert client.get('/api/admin/chat-reports',
                      headers=auth(admin)).get_json()['count'] == 0
    assert client.get('/api/admin/chat-reports?status=all',
                      headers=auth(admin)).get_json()['count'] == 1

    # A plain member has no queue.
    assert client.get('/api/admin/chat-reports',
                      headers=auth(person)).status_code == 403


def test_a_report_needs_a_real_target_and_a_reason(client):
    person = make_user('careful')

    assert client.post('/api/community/report-chat',
                       json={'target_type': 'post', 'target_id': 'x',
                             'reason': 'why'}, headers=auth(person)).status_code == 400
    assert client.post('/api/community/report-chat',
                       json={'target_type': 'user', 'target_id': 'careful',
                             'reason': 'me'}, headers=auth(person)).status_code == 400
    assert client.post('/api/community/report-chat',
                       json={'target_type': 'message', 'target_id': 'msg_nope',
                             'reason': 'why'}, headers=auth(person)).status_code == 404
    assert client.post('/api/community/report-chat',
                       json={'target_type': 'user', 'target_id': 'careful'},
                       headers=auth(person)).status_code == 400


def test_asking_for_the_badge_reaches_the_admin(client):
    admin = make_user('admin_badge', role='admin')
    person = make_user('hopeful')

    asked = client.post('/api/community/request-verification',
                        json={'reason': 'I run the Egypt guides page.'},
                        headers=auth(person))
    assert asked.status_code == 201, asked.get_json()

    twice = client.post('/api/community/request-verification',
                        json={'reason': 'again'}, headers=auth(person))
    assert twice.status_code == 200
    assert twice.get_json()['already_requested'] is True

    queue = client.get('/api/admin/verification-requests',
                       headers=auth(admin)).get_json()
    assert queue['count'] == 1
    assert queue['requests'][0]['username'] == 'hopeful'
    assert 'guides page' in queue['requests'][0]['reason']

    assert client.get('/api/admin/verification-requests',
                      headers=auth(person)).status_code == 403
