"""The list of people who are here leaves out an account with nothing in it.

A sign-up that never went further is not somebody to start a chat with, so it
does not sit in the list next to the people who are actually here. A verified
account stays, and so does one that has written anything.
"""

from conftest import auth, main, make_user


def names(client, viewer):
    return [row['username'] for row in
            client.get('/api/community/users', headers=auth(viewer)).get_json()]


def test_an_empty_unverified_account_is_not_in_the_list(client):
    viewer = make_user('viewer')
    make_user('passer_by')

    assert 'passer_by' not in names(client, viewer)


def test_a_verified_account_stays_in_the_list(client):
    viewer = make_user('viewer')
    make_user('quiet')
    main.mongo.db.users.update_one({'username': 'quiet'},
                                   {'$set': {'verified': True}})

    assert 'quiet' in names(client, viewer)


def test_an_unverified_account_with_words_stays_in_the_list(client):
    viewer = make_user('viewer')
    talker = make_user('talker')
    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'hello'},
                headers=auth(talker))

    assert 'talker' in names(client, viewer)
