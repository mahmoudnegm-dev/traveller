"""The profile's country and description, written by the member."""

from conftest import auth, main, make_user


def test_a_member_saves_a_country_and_a_description(client):
    user = make_user('travellerbio')

    out = client.post(
        '/api/update-profile',
        headers=auth(user),
        json={'country': 'Germany', 'bio': 'Two weeks in Cairo, first time.'}
    )

    assert out.status_code == 200

    row = main.mongo.db.users.find_one({'username': 'travellerbio'})

    assert row['country'] == 'Germany'
    assert row['bio'] == 'Two weeks in Cairo, first time.'


def test_the_card_the_community_reads_carries_both(client):
    user = make_user('travellercard')
    client.post('/api/update-profile', headers=auth(user),
                json={'country': 'Spain', 'bio': 'Looking for a guide in Luxor.'})

    card = client.get('/api/community/users/travellercard', headers=auth(user))

    assert card.status_code == 200
    body = card.get_json()
    assert body.get('country') == 'Spain'
    assert body.get('bio') == 'Looking for a guide in Luxor.'


def test_a_description_that_is_too_long_is_refused(client):
    user = make_user('travellerlong')

    out = client.post('/api/update-profile', headers=auth(user),
                      json={'bio': 'x' * 5000})

    assert out.status_code == 400
    assert out.get_json().get('field') == 'bio'
