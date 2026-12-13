"""A public group: the one room anybody may walk into, and the page before
the page the chat opens on."""

from conftest import auth, main, make_user


def test_a_public_group_is_open_and_says_what_it_is_for(client):
    maker = make_user('public_maker')

    made = client.post('/api/community/create-room',
                       json={'room_name': 'Nile tips',
                             'is_public': True,
                             'description': 'Everything about the Nile.'},
                       headers=auth(maker))
    assert made.status_code == 201, made.get_json()
    body = made.get_json()
    assert body['is_public'] is True
    assert body['description'] == 'Everything about the Nile.'

    listed = client.get('/api/community/public-groups', headers=auth(maker))
    assert listed.status_code == 200
    rows = listed.get_json()
    rows = rows.get('data') if isinstance(rows, dict) else rows
    assert [row['room_id'] for row in rows] == [body['room_id']]


def test_a_public_group_needs_a_description_and_a_short_name(client):
    maker = make_user('public_rules')

    no_reason = client.post('/api/community/create-room',
                            json={'room_name': 'Open room', 'is_public': True},
                            headers=auth(maker))
    assert no_reason.status_code == 400
    assert no_reason.get_json()['field'] == 'description'

    long_reason = client.post('/api/community/create-room',
                              json={'room_name': 'Open room',
                                    'is_public': True,
                                    'description': 'x' * 201},
                              headers=auth(maker))
    assert long_reason.status_code == 400
    assert long_reason.get_json()['field'] == 'description'

    long_name = client.post('/api/community/create-room',
                            json={'room_name': 'n' * 61,
                                  'is_public': True,
                                  'description': 'Fine.'},
                            headers=auth(maker))
    assert long_name.status_code == 400
    assert long_name.get_json()['field'] == 'room_name'

    assert main.mongo.db.custom_rooms.count_documents({}) == 0


def test_a_stranger_joins_a_public_group_and_can_talk_in_it(client):
    maker = make_user('public_host')
    stranger = make_user('public_guest')

    made = client.post('/api/community/create-room',
                       json={'room_name': 'Luxor now',
                             'is_public': True,
                             'description': 'Luxor, today.'},
                       headers=auth(maker))
    room = made.get_json()['room_id']

    # The open room is listed for somebody who is not in it yet.
    listed = client.get('/api/community/public-groups', headers=auth(stranger)).get_json()
    rows = listed.get('data') if isinstance(listed, dict) else listed
    assert rows[0]['joined'] is False

    joined = client.post('/api/community/join-room',
                         json={'room_id': room},
                         headers=auth(stranger))
    assert joined.status_code == 200, joined.get_json()

    said = client.post('/api/community/send',
                       json={'room': room, 'message': 'I am here too'},
                       headers=auth(stranger))
    assert said.status_code in (200, 201), said.get_json()

    history = client.get('/api/community/history?room=' + room,
                         headers=auth(maker)).get_json()
    assert [row['message'] for row in history] == ['I am here too']


def test_a_private_group_still_refuses_a_stranger(client):
    maker = make_user('private_host')
    stranger = make_user('private_guest')

    friend = make_user('private_friend')

    made = client.post('/api/community/create-room',
                       json={'room_name': 'Just us', 'members': ['private_friend']},
                       headers=auth(maker))
    room = made.get_json()['room_id']

    refused = client.post('/api/community/join-room',
                          json={'room_id': room},
                          headers=auth(stranger))
    assert refused.status_code == 403
    assert refused.get_json()['code'] == 'not_a_member'


def test_history_hands_back_the_page_before_the_oldest_one(client):
    maker = make_user('pager')

    made = client.post('/api/community/create-room',
                       json={'room_name': 'Long talk'},
                       headers=auth(maker))
    room = made.get_json()['room_id']

    for index in range(6):
        sent = client.post('/api/community/send',
                           json={'room': room, 'message': 'm%d' % index},
                           headers=auth(maker))
        assert sent.status_code in (200, 201)

    newest = client.get('/api/community/history?room=' + room + '&limit=2',
                        headers=auth(maker)).get_json()
    assert [row['message'] for row in newest] == ['m4', 'm5']

    before = newest[0]['created_at']
    older = client.get('/api/community/history?room=' + room + '&limit=2&before=' + before,
                       headers=auth(maker)).get_json()
    assert [row['message'] for row in older] == ['m2', 'm3']

    oldest = older[0]['created_at']
    first = client.get('/api/community/history?room=' + room + '&limit=2&before=' + oldest,
                       headers=auth(maker)).get_json()
    assert [row['message'] for row in first] == ['m0', 'm1']

    nothing = client.get('/api/community/history?room=' + room + '&limit=2&before=' + first[0]['created_at'],
                         headers=auth(maker)).get_json()
    assert nothing == []
