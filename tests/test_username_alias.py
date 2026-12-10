"""An old username still lands on the account that had it."""

from conftest import auth, main, make_user


def rename(client, user, new_name):
    return client.post(
        '/api/update-profile',
        json={'username': new_name},
        headers=auth(user)
    )


def test_an_old_name_lands_on_the_renamed_account(client):
    user = make_user('ahmed')

    renamed = rename(client, user, 'ahmed_nile')

    assert renamed.status_code == 200, renamed.get_json()

    old = client.get('/api/profile/ahmed', headers=auth(user))

    assert old.status_code == 200, old.get_json()

    profile = old.get_json()['profile']

    assert profile['username'] == 'ahmed_nile'
    assert profile['redirected_from'] == 'ahmed'

    # The new name is the one that resolves as itself.
    new = client.get('/api/profile/ahmed_nile', headers=auth(user))

    assert new.get_json()['profile']['redirected_from'] is None


def test_the_lookup_key_follows_the_name(client):
    user = make_user('ahmed')

    rename(client, user, 'ahmed_nile')

    row = main.mongo.db.users.find_one({'username': 'ahmed_nile'})

    assert row['username_lc'] == 'ahmed_nile'

    # The old name is not the account's own key any more, so a second account
    # cannot inherit it and the lookup falls back to the history.
    assert main.mongo.db.users.find_one({'username_lc': 'ahmed'}) is None


def test_the_old_name_is_kept_on_the_account(client):
    user = make_user('ahmed')

    rename(client, user, 'ahmed_nile')

    mine = client.get('/api/profile', headers=auth(user)).get_json()

    assert mine['profile']['former_usernames'] == ['ahmed']


def test_a_retired_name_cannot_be_taken_at_signup(client):
    user = make_user('ahmed')

    rename(client, user, 'ahmed_nile')

    response = client.post('/register', json={
        'username': 'ahmed',
        'email': 'someone@example.com',
        'password': 'secret123'
    })

    assert response.status_code == 409
    assert response.get_json()['code'] == 'username_retired'


def test_a_retired_name_cannot_be_taken_by_a_rename(client):
    first = make_user('ahmed')
    second = make_user('other')

    rename(client, first, 'ahmed_nile')

    response = rename(client, second, 'ahmed')

    assert response.status_code == 409
    assert response.get_json()['code'] == 'username_retired'


def test_a_name_can_be_kept_by_renaming_only_its_case(client):
    user = make_user('ahmed')

    response = rename(client, user, 'Ahmed')

    assert response.status_code == 200, response.get_json()

    row = main.mongo.db.users.find_one({'username': 'Ahmed'})

    assert row is not None


def test_the_signup_form_can_ask_without_signing_in(client):
    taken = make_user('ahmed')
    renamed = make_user('mona')

    rename(client, renamed, 'mona_nile')

    assert client.get(
        '/api/community/username-available?username=ahmed'
    ).get_json()['reason'] == 'taken'

    assert client.get(
        '/api/community/username-available?username=mona'
    ).get_json()['reason'] == 'retired'

    free = client.get(
        '/api/community/username-available?username=brand_new'
    ).get_json()

    assert free['available'] is True
    assert free['reason'] is None

    assert client.get(
        '/api/community/username-available?username=admin'
    ).get_json()['reason'] == 'reserved'

    assert client.get(
        '/api/community/username-available?username=a'
    ).get_json()['reason'] == 'invalid'


def test_a_strangers_card_resolves_through_the_old_name_too(client):
    user = make_user('ahmed')
    other = make_user('other')

    rename(client, user, 'ahmed_nile')

    card = client.get(
        '/api/community/users/ahmed',
        headers=auth(other)
    )

    assert card.status_code == 200, card.get_json()
    assert card.get_json()['username'] == 'ahmed_nile'
