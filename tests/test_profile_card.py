"""The card somebody else sees: picture, country and a few words about them."""

from conftest import auth, make_user


def test_the_card_carries_the_country_and_the_description(client):
    mona = make_user('mona')
    reader = make_user('reader')

    saved = client.post('/api/update-profile',
                        json={'country': 'Egypt', 'bio': 'Chasing cheap flights.'},
                        headers=auth(mona))
    assert saved.status_code == 200, saved.get_json()

    card = client.get('/api/community/users/mona', headers=auth(reader)).get_json()

    assert card['country'] == 'Egypt'
    assert card['bio'] == 'Chasing cheap flights.'
    assert card['username'] == 'mona'
    # Nothing private rides along: no phone key at all for an ordinary account.
    assert 'phone' not in card


def test_an_account_without_a_description_reads_as_empty(client):
    sam = make_user('sam')
    reader = make_user('reader')

    card = client.get('/api/community/users/sam', headers=auth(reader)).get_json()

    assert card['bio'] == ''
    assert card['country'] == ''
