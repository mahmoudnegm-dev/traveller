"""Polls: one vote per person, counted from the rows, idempotent on the way in.

What is pinned here:

1. A poll is a post, with its question and options validated on the way in.
2. Voting twice - a double tap, a retry, a second tab - is one vote and a
   200, never an error and never a second row.
3. Changing your mind moves the count; the total stays the number of people.
4. A closed poll refuses new votes, and deleting the post takes its votes.
"""

from conftest import auth, main, make_user


def write_poll(client, user, options=('Cairo', 'Luxor'), closes_at=None):
    payload = {
        'kind': 'poll',
        'poll': {
            'question': 'Where next?',
            'options': list(options)
        }
    }

    if closes_at:
        payload['poll']['closes_at'] = closes_at

    return client.post(
        '/api/community/posts', json=payload, headers=auth(user)
    )


def vote(client, user, post_id, option):
    return client.post(
        '/api/community/polls/%s/vote' % post_id,
        json={'option': option},
        headers=auth(user)
    )


def test_a_poll_is_a_post_with_its_options(client):
    writer = make_user('poll_writer')

    response = write_poll(client, writer)

    assert response.status_code == 201, response.get_json()

    made = response.get_json()['data']

    assert made['kind'] == 'poll'
    assert made['poll']['question'] == 'Where next?'
    assert [option['key'] for option in made['poll']['options']] == ['o1', 'o2']
    assert made['poll']['total_votes'] == 0
    assert made['poll']['my_vote'] is None


def test_voting_twice_is_one_vote_and_a_200(client):
    writer = make_user('poll_once')
    reader = make_user('poll_reader')

    post_id = write_poll(client, writer).get_json()['data']['post_id']

    first = vote(client, reader, post_id, 'o1')
    second = vote(client, reader, post_id, 'o1')

    assert first.status_code == 200
    assert second.status_code == 200

    poll = second.get_json()['data']

    assert poll['options'][0]['votes'] == 1
    assert poll['total_votes'] == 1
    assert poll['my_vote'] == 'o1'

    assert main.mongo.db.community_poll_votes.count_documents(
        {'post_id': post_id}
    ) == 1


def test_changing_a_vote_moves_the_count(client):
    writer = make_user('poll_change')
    reader = make_user('poll_changer')

    post_id = write_poll(client, writer).get_json()['data']['post_id']

    vote(client, reader, post_id, 'o1')
    changed = vote(client, reader, post_id, 'o2').get_json()['data']

    assert changed['options'][0]['votes'] == 0
    assert changed['options'][1]['votes'] == 1
    assert changed['total_votes'] == 1
    assert changed['my_vote'] == 'o2'


def test_two_people_and_the_share(client):
    writer = make_user('poll_pair_writer')
    one = make_user('poll_pair_one')
    two = make_user('poll_pair_two')

    post_id = write_poll(client, writer).get_json()['data']['post_id']

    vote(client, one, post_id, 'o1')
    poll = vote(client, two, post_id, 'o1').get_json()['data']

    assert poll['total_votes'] == 2
    assert poll['options'][0]['votes'] == 2
    assert poll['options'][0]['share'] == 100


def test_a_closed_poll_refuses_and_an_unknown_option_is_a_400(client):
    writer = make_user('poll_closed_writer')
    reader = make_user('poll_closed_reader')

    closed = write_poll(
        client, writer, closes_at='2020-01-01T00:00:00+00:00'
    ).get_json()['data']

    assert vote(client, reader, closed['post_id'], 'o1').status_code == 409

    open_poll = write_poll(client, writer).get_json()['data']

    assert vote(client, reader, open_poll['post_id'], 'o9').status_code == 400


def test_a_poll_needs_two_options(client):
    writer = make_user('poll_thin')

    assert write_poll(client, writer, options=('Cairo',)).status_code == 400


def test_voting_on_something_that_is_not_a_poll_is_a_400(client):
    writer = make_user('poll_plain')
    reader = make_user('poll_plain_reader')

    made = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'body': 'just words'},
        headers=auth(writer)
    ).get_json()['data']

    assert vote(client, reader, made['post_id'], 'o1').status_code == 400


def test_deleting_a_poll_takes_its_votes(client):
    writer = make_user('poll_delete')
    reader = make_user('poll_delete_reader')

    post_id = write_poll(client, writer).get_json()['data']['post_id']

    vote(client, reader, post_id, 'o1')

    assert client.delete(
        '/api/community/posts/%s' % post_id, headers=auth(writer)
    ).status_code == 200

    assert main.mongo.db.community_poll_votes.count_documents(
        {'post_id': post_id}
    ) == 0


def test_closing_an_account_takes_the_votes_it_cast(client):
    writer = make_user('poll_purge_writer')
    reader = make_user('poll_purge_reader')

    post_id = write_poll(client, writer).get_json()['data']['post_id']

    vote(client, reader, post_id, 'o2')

    removed = main.purge_account(reader)

    assert removed['feed_poll_votes'] == 1

    poll = client.get(
        '/api/community/polls/%s' % post_id, headers=auth(writer)
    ).get_json()['data']

    assert poll['total_votes'] == 0


def test_one_person_voting_in_both_kinds_of_poll_loses_both(client):
    """A chat-room poll is a message and a feed poll is a post: two rows in two
    collections. Closing an account has to empty both, and the report has to
    name them separately - a single key lets the second count overwrite the
    first, which is what happened when these two branches met."""

    author = make_user('both_polls_author')
    voter = make_user('both_polls_voter')

    post_id = write_poll(client, author).get_json()['data']['post_id']
    assert vote(client, voter, post_id, 'o1').status_code == 200

    created = client.post(
        '/api/community/poll/create',
        json={
            'room': main.GLOBAL_ROOM,
            'question': 'Nile at sunset?',
            'options': ['yes', 'no']
        },
        headers=auth(author)
    )
    assert created.status_code in (200, 201), created.get_json()
    msg_id = created.get_json()['data']['msg_id']

    voted = client.post(
        '/api/community/poll/vote',
        json={'msg_id': msg_id, 'option_ids': ['option_1']},
        headers=auth(voter)
    )
    assert voted.status_code == 200, voted.get_json()

    removed = main.purge_account(voter)

    assert removed['feed_poll_votes'] == 1
    assert removed['poll_votes'] == 1
    assert main.mongo.db.community_poll_votes.count_documents(
        {'username': 'both_polls_voter'}) == 0

    row = main.mongo.db.community_messages.find_one(
        {'_id': main.safe_object_id(msg_id)})
    assert 'both_polls_voter' not in (row.get('poll_votes') or {})
