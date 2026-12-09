"""A challenge that is nearly over says so once.

Nothing runs on a timer. The list the page already reads answers the question,
so the first time a member looks at a challenge with a day left the bell says
so, and it never says it twice for the same challenge.
"""

from datetime import timedelta

from conftest import auth, main, make_user


def challenge(created_by='boss', hours_left=5, status='open', title='Three swims'):
    doc = {
        'title': title,
        'body': 'Swim three times this week',
        'kind': 'custom',
        'target': 3,
        'reward': 'A badge',
        'status': status,
        'starts_at': main.utc_now() - timedelta(days=1),
        'ends_at': main.utc_now() + timedelta(hours=hours_left),
        'created_by': created_by,
        'created_at': main.utc_now(),
    }

    result = main.mongo.db.community_challenges.insert_one(doc)

    return str(result.inserted_id)


def listing(client, user):
    response = client.get('/api/community/challenges', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def notices(client, user):
    response = client.get('/api/community/notifications', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_a_challenge_ending_today_is_announced_once(client):
    make_user('boss', role='admin')
    member = make_user('ending_member')
    challenge_id = challenge()

    listing(client, member)

    told = [row for row in notices(client, member) if row['kind'] == 'challenge_ending']

    assert len(told) == 1
    assert told[0]['challenge_id'] == challenge_id

    listing(client, member)
    listing(client, member)

    told = [row for row in notices(client, member) if row['kind'] == 'challenge_ending']

    assert len(told) == 1
    assert main.mongo.db.community_notifications.count_documents(
        {'kind': 'challenge_ending'}
    ) == 1


def test_a_challenge_with_days_left_says_nothing(client):
    make_user('boss', role='admin')
    member = make_user('ending_member')
    challenge(hours_left=72)

    listing(client, member)

    assert [row for row in notices(client, member)
            if row['kind'] == 'challenge_ending'] == []


def test_a_closed_challenge_says_nothing(client):
    make_user('boss', role='admin')
    member = make_user('ending_member')
    challenge(hours_left=2, status='closed')

    listing(client, member)

    assert [row for row in notices(client, member)
            if row['kind'] == 'challenge_ending'] == []


def test_the_person_who_opened_it_does_not_tell_himself(client):
    member = make_user('ending_member', role='admin')
    challenge(created_by='ending_member')

    listing(client, member)

    assert [row for row in notices(client, member)
            if row['kind'] == 'challenge_ending'] == []


def test_a_signed_out_reader_is_turned_away_and_told_nothing(client):
    challenge()

    response = client.get('/api/community/challenges')

    assert response.status_code == 401
    assert main.mongo.db.community_notifications.count_documents({}) == 0


def test_the_notice_can_be_muted(client):
    make_user('boss', role='admin')
    member = make_user('ending_member')
    challenge()

    main.mongo.db.users.update_one(
        {'username': 'ending_member'},
        {'$set': {'notification_prefs': {'challenge_ending': False}}},
    )

    listing(client, member)

    assert [row for row in notices(client, member)
            if row['kind'] == 'challenge_ending'] == []
