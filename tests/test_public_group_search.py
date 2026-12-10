"""Finding a public group by its name or its description.

The directory lists the biggest groups. The search is the other half: a word,
a crawl over every public group, and a page at a time so a caller can walk the
whole result instead of trusting one capped list.
"""

from conftest import auth, main, make_user


def group(client, owner, name, description='', members=('friend',), public=True):
    for person in members:

        if main.mongo.db.users.find_one({'username': person}) is None:
            make_user(person)

    created = client.post(
        '/api/community/create-room',
        json={'room_name': name, 'members': list(members)},
        headers=auth(owner)
    )

    assert created.status_code == 201, created.get_json()

    room_id = created.get_json()['room_id']

    main.mongo.db.custom_rooms.update_one(
        {'room_id': room_id},
        {'$set': {
            'description': description,
            'is_public': public,
            'status': main.GROUP_STATUS_APPROVED
        }}
    )

    return room_id


def search(client, user, **params):
    return client.get(
        '/api/community/public-groups/search',
        query_string=params,
        headers=auth(user)
    )


def test_a_word_in_the_name_finds_the_group(client):
    owner = make_user('searcher')

    aswan = group(client, owner, 'aswan weekends', 'the high dam and the nile')
    group(client, owner, 'cairo walks', 'downtown and the museum')

    body = search(client, owner, q='aswan').get_json()

    assert body['total'] == 1
    assert body['groups'][0]['room_id'] == aswan
    assert body['groups'][0]['room_name'] == 'aswan weekends'


def test_a_word_in_the_description_finds_it_too(client):
    owner = make_user('searcher_two')

    group(client, owner, 'nile trips', 'sailing at sunset with feluccas')

    body = search(client, owner, q='felucca').get_json()

    assert body['total'] == 1
    assert body['groups'][0]['room_name'] == 'nile trips'


def test_the_search_ignores_case(client):
    owner = make_user('searcher_three')

    group(client, owner, 'Red Sea Divers', 'sharm and hurghada')

    assert search(client, owner, q='RED SEA').get_json()['total'] == 1


def test_a_private_group_is_never_in_the_answer(client):
    owner = make_user('searcher_four')

    group(client, owner, 'secret aswan plan', 'aswan', public=False)

    assert search(client, owner, q='aswan').get_json()['total'] == 0


def test_a_name_match_comes_before_a_description_match(client):
    owner = make_user('searcher_five')

    group(client, owner, 'cairo walks', 'aswan is far')
    named = group(client, owner, 'aswan weekends', 'the high dam')

    body = search(client, owner, q='aswan').get_json()

    assert body['groups'][0]['room_id'] == named


def test_the_answer_is_a_page_that_says_where_the_next_one_starts(client):
    owner = make_user('searcher_six')

    for index in range(5):
        group(client, owner, 'luxor trip %d' % index, 'temples')

    first = search(client, owner, q='luxor', limit=2).get_json()

    assert first['count'] == 2
    assert first['total'] == 5
    assert first['has_more'] is True
    assert first['next_offset'] == 2

    second = search(
        client, owner, q='luxor', limit=2, offset=first['next_offset']
    ).get_json()

    assert second['count'] == 2
    assert second['offset'] == 2
    assert second['next_offset'] == 4

    seen = [
        row['room_id'] for row in first['groups'] + second['groups']
    ]

    assert len(set(seen)) == 4

    last = search(client, owner, q='luxor', limit=2, offset=4).get_json()

    assert last['count'] == 1
    assert last['has_more'] is False
    assert last['next_offset'] is None


def test_an_empty_word_lists_the_public_groups(client):
    owner = make_user('searcher_seven')

    group(client, owner, 'one group', '')
    group(client, owner, 'two group', '')

    body = search(client, owner).get_json()

    assert body['total'] == 2
    assert body['query'] == ''


def test_the_page_cannot_ask_for_more_than_fifty(client):
    owner = make_user('searcher_eight')

    body = search(client, owner, q='nothing', limit=5000).get_json()

    assert body['limit'] == main.PUBLIC_GROUP_SEARCH_LIMIT


def test_a_caller_who_is_in_the_group_is_told_so(client):
    owner = make_user('searcher_nine')

    group(client, owner, 'alexandria eats', 'fish and coffee')

    row = search(client, owner, q='alexandria').get_json()['groups'][0]

    assert row['joined'] is True
    assert row['member_count'] >= 2


def test_the_search_is_signed_in_only(client):
    response = client.get('/api/community/public-groups/search')

    assert response.status_code == 401
