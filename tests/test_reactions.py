"""One reaction per person per post, and the count follows the change.

The reaction is a map keyed by username on the post itself, so a person
cannot hold two reactions at once and a change cannot leave the old one
counted. These tests pin that behaviour where it is easy to break: changing
your mind, tapping the same reaction again, and two people reacting at once.
"""

from conftest import auth, make_user


def write_post(client, user, body='text'):
    return client.post(
        '/api/community/posts',
        json={'kind': 'post', 'body': body},
        headers=auth(user)
    ).get_json()['data']


def react(client, user, post_id, emoji):
    response = client.post(
        '/api/community/posts/%s/react' % post_id,
        json={'reaction': emoji},
        headers=auth(user)
    )

    assert response.status_code == 200, response.get_json()

    return response.get_json()['data']


def test_changing_a_reaction_moves_the_count_instead_of_adding(client):
    writer = make_user('react_writer')
    reader = make_user('react_reader')

    made = write_post(client, writer)

    first = react(client, reader, made['post_id'], '\u2764\ufe0f')

    assert first['reaction_counts'] == {'\u2764\ufe0f': 1}
    assert first['my_reaction'] == '\u2764\ufe0f'

    second = react(client, reader, made['post_id'], '\U0001f525')

    assert second['reaction_counts'] == {'\U0001f525': 1}
    assert second['my_reaction'] == '\U0001f525'


def test_the_same_reaction_twice_takes_it_off(client):
    writer = make_user('toggle_writer')
    reader = make_user('toggle_reader')

    made = write_post(client, writer)

    react(client, reader, made['post_id'], '\U0001f44d')
    after = react(client, reader, made['post_id'], '\U0001f44d')

    assert after['reaction_counts'] == {}
    assert after['my_reaction'] is None


def test_two_people_one_each_and_one_changes(client):
    writer = make_user('pair_writer')
    one = make_user('pair_one')
    two = make_user('pair_two')

    made = write_post(client, writer)

    react(client, one, made['post_id'], '\u2764\ufe0f')
    both = react(client, two, made['post_id'], '\u2764\ufe0f')

    assert both['reaction_counts'] == {'\u2764\ufe0f': 2}

    changed = react(client, one, made['post_id'], '\U0001f602')

    assert changed['reaction_counts'] == {'\u2764\ufe0f': 1, '\U0001f602': 1}

    # And the viewer's own reaction is theirs, not the last writer's.
    mine = client.get(
        '/api/community/posts/%s' % made['post_id'], headers=auth(two)
    ).get_json()['data']

    assert mine['my_reaction'] == '\u2764\ufe0f'


def test_tapping_many_times_never_counts_twice(client):
    writer = make_user('spam_writer')
    reader = make_user('spam_reader')

    made = write_post(client, writer)

    for _ in range(5):
        react(client, reader, made['post_id'], '\U0001f600')

    final = react(client, reader, made['post_id'], '\U0001f600')

    assert final['reaction_counts'] == {}
    assert final['my_reaction'] is None
