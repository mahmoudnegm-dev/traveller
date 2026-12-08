"""The rest of the profile the brief asks for: cover, interests, places, privacy."""

from conftest import auth, make_user


def test_the_owner_writes_and_reads_the_whole_profile(client):
    mona = make_user('mona')

    saved = client.post('/api/update-profile', json={
        'cover_image': 'https://example.com/cover.jpg',
        'interests': ['History', 'Diving'],
        'favorite_destinations': ['Luxor', 'Siwa'],
        'visited_places': ['Aswan', 'Alexandria'],
        'privacy': 'private',
    }, headers=auth(mona))

    assert saved.status_code == 200, saved.get_json()

    profile = client.get('/api/profile', headers=auth(mona)).get_json()['profile']

    assert profile['cover_image'] == 'https://example.com/cover.jpg'
    assert profile['interests'] == ['History', 'Diving']
    assert profile['favorite_destinations'] == ['Luxor', 'Siwa']
    assert profile['visited_places'] == ['Aswan', 'Alexandria']
    assert profile['privacy'] == 'private'


def test_a_fresh_account_reads_as_public_and_empty(client):
    sam = make_user('sam')

    profile = client.get('/api/profile', headers=auth(sam)).get_json()['profile']

    assert profile['privacy'] == 'public'
    assert profile['cover_image'] == ''
    assert profile['interests'] == []
    assert profile['favorite_destinations'] == []
    assert profile['visited_places'] == []


def test_labels_are_trimmed_and_repeats_dropped(client):
    mona = make_user('mona')

    client.post('/api/update-profile', json={
        'interests': ['  Diving ', 'diving', 'History', '   '],
    }, headers=auth(mona))

    profile = client.get('/api/profile', headers=auth(mona)).get_json()['profile']

    assert profile['interests'] == ['Diving', 'History']


def test_privacy_only_takes_public_or_private(client):
    mona = make_user('mona')

    bad = client.post('/api/update-profile', json={'privacy': 'secret'},
                      headers=auth(mona))

    assert bad.status_code == 400
    assert bad.get_json()['field'] == 'privacy'
    assert client.get('/api/profile', headers=auth(mona)).get_json()[
        'profile']['privacy'] == 'public'


def test_a_list_that_is_not_a_list_is_refused(client):
    mona = make_user('mona')

    bad = client.post('/api/update-profile', json={'interests': 'History'},
                      headers=auth(mona))

    assert bad.status_code == 400
    assert bad.get_json()['field'] == 'interests'


def test_too_many_entries_are_refused(client):
    mona = make_user('mona')

    bad = client.post('/api/update-profile',
                      json={'visited_places': ['place %d' % i for i in range(41)]},
                      headers=auth(mona))

    assert bad.status_code == 400
    assert bad.get_json()['field'] == 'visited_places'


def test_a_cover_that_is_not_an_address_is_refused(client):
    mona = make_user('mona')

    bad = client.post('/api/update-profile',
                      json={'cover_image': 'javascript:alert(1)'},
                      headers=auth(mona))

    assert bad.status_code == 400
    assert bad.get_json()['field'] == 'cover_image'


def test_the_fields_belong_to_the_signed_in_account_only(client):
    mona = make_user('mona')
    sam = make_user('sam')

    client.post('/api/update-profile', json={'interests': ['Diving']},
                headers=auth(mona))

    sam_profile = client.get('/api/profile', headers=auth(sam)).get_json()['profile']

    assert sam_profile['interests'] == []
