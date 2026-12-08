"""Saved posts: private to one account, one row per person per post.

What is pinned here:

1. Saving twice is saving once, and the database is what makes that true.
2. The saved list is the caller's own, computed from the token.
3. A deleted post leaves no saved row behind, and closing an account takes
   everything it saved.
"""

from conftest import auth, main, make_user


def write_post(client, user, body='text'):
    return client.post(
        '/api/community/posts',
        json={'kind': 'post', 'body': body},
        headers=auth(user)
    ).get_json()['data']


def test_saving_twice_saves_once_and_the_list_is_private(client):
    me = make_user('saver')
    other = make_user('other_saver')

    made = write_post(client, me, 'save me')

    for _ in range(3):

        response = client.post(
            '/api/community/posts/%s/save' % made['post_id'],
            headers=auth(me)
        )

        assert response.status_code == 200
        assert response.get_json()['saved'] is True

    assert main.mongo.db.community_saved_posts.count_documents(
        {'username': 'saver'}
    ) == 1

    mine = client.get(
        '/api/community/feed?scope=saved', headers=auth(me)
    ).get_json()

    assert [row['post_id'] for row in mine['data']] == [made['post_id']]
    assert mine['data'][0]['saved'] is True

    theirs = client.get(
        '/api/community/feed?scope=saved', headers=auth(other)
    ).get_json()

    assert theirs['data'] == []


def test_unsaving_takes_it_off_the_list(client):
    me = make_user('unsaver')

    made = write_post(client, me, 'let me go')

    client.post(
        '/api/community/posts/%s/save' % made['post_id'], headers=auth(me)
    )

    response = client.delete(
        '/api/community/posts/%s/save' % made['post_id'], headers=auth(me)
    )

    assert response.status_code == 200
    assert response.get_json()['saved'] is False

    rows = client.get(
        '/api/community/feed?scope=saved', headers=auth(me)
    ).get_json()['data']

    assert rows == []


def test_deleting_a_post_leaves_no_saved_row(client):
    me = make_user('deleter')

    made = write_post(client, me, 'gone soon')

    client.post(
        '/api/community/posts/%s/save' % made['post_id'], headers=auth(me)
    )

    assert client.delete(
        '/api/community/posts/%s' % made['post_id'], headers=auth(me)
    ).status_code == 200

    assert main.mongo.db.community_saved_posts.count_documents(
        {'post_id': made['post_id']}
    ) == 0


def test_saving_something_that_is_not_there_is_404(client):
    me = make_user('lost')

    response = client.post(
        '/api/community/posts/aaaaaaaaaaaaaaaaaaaaaaaa/save',
        headers=auth(me)
    )

    assert response.status_code == 404


def test_saving_needs_a_signed_in_caller(client):
    me = make_user('anon_saver')

    made = write_post(client, me, 'not for strangers')

    assert client.post(
        '/api/community/posts/%s/save' % made['post_id']
    ).status_code == 401


def test_closing_an_account_takes_what_it_saved(client):
    me = make_user('closer')
    other = make_user('writer')

    made = write_post(client, other, 'someone else wrote this')

    client.post(
        '/api/community/posts/%s/save' % made['post_id'], headers=auth(me)
    )

    removed = main.purge_account(me)

    assert removed['saved_posts'] == 1
    assert main.mongo.db.community_saved_posts.count_documents(
        {'username': 'closer'}
    ) == 0

    # The post itself belongs to someone else and stays exactly as it was.
    assert main.mongo.db.community_posts.count_documents(
        {'_id': main.safe_object_id(made['post_id'])}
    ) == 1
