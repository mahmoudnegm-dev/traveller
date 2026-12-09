"""The travel games: five games, one round a day, points into the leaderboard."""

from conftest import auth, main, make_user


def test_the_five_games_are_listed(client):
    mona = make_user('mona')

    body = client.get('/api/community/games', headers=auth(mona)).get_json()

    keys = [game['key'] for game in body['games']]
    assert keys == ['guess_the_place', 'egypt_history', 'tourism_knowledge', 'daily_puzzle']
    assert body['daily_quiz']['key'] == 'egypt_quiz'
    assert all(game['questions'] == 5 for game in body['games'])
    assert all(game['points_per_correct'] == 10 for game in body['games'])
    assert all(game['played'] is False for game in body['games'])


def test_a_round_never_ships_its_answers(client):
    mona = make_user('mona')

    body = client.get('/api/community/games/guess_the_place', headers=auth(mona)).get_json()

    assert len(body['questions']) == 5
    for question in body['questions']:
        assert 'answer' not in question
        assert len(question['options']) == 4


def test_an_unknown_game_is_a_404(client):
    mona = make_user('mona')

    assert client.get('/api/community/games/nope', headers=auth(mona)).status_code == 404
    assert client.post('/api/community/games/nope/answer',
                       json={'answers': [0, 0, 0, 0, 0]},
                       headers=auth(mona)).status_code == 404


def test_a_short_answer_list_is_refused(client):
    mona = make_user('mona')

    bad = client.post('/api/community/games/egypt_history/answer',
                      json={'answers': [0, 0]}, headers=auth(mona))

    assert bad.status_code == 400


def test_an_answer_outside_the_options_is_refused(client):
    mona = make_user('mona')

    bad = client.post('/api/community/games/egypt_history/answer',
                      json={'answers': [0, 0, 0, 0, 99]}, headers=auth(mona))

    assert bad.status_code == 400


def test_a_finished_round_scores_and_pays_once(client):
    mona = make_user('mona')

    first = client.post('/api/community/games/tourism_knowledge/answer',
                        json={'answers': [0, 1, 1, 0, 0]}, headers=auth(mona))

    assert first.status_code == 201, first.get_json()
    body = first.get_json()
    assert body['total'] == 5
    assert len(body['answers']) == 5
    # the score is the number of answers that matched the server's key
    assert body['score'] == sum(
        1 for picked, key in zip(body['choices'], body['answers']) if picked == key
    )
    assert body['points'] == body['score'] * 10

    again = client.post('/api/community/games/tourism_knowledge/answer',
                        json={'answers': [0, 0, 0, 0, 0]}, headers=auth(mona))

    assert again.status_code == 409


def test_after_playing_the_round_shows_the_answers(client):
    mona = make_user('mona')

    client.post('/api/community/games/daily_puzzle/answer',
                json={'answers': [0, 0, 0, 0, 0]}, headers=auth(mona))

    body = client.get('/api/community/games/daily_puzzle', headers=auth(mona)).get_json()

    assert body['played'] is True
    assert all('answer' in question for question in body['questions'])


def test_game_points_reach_the_leaderboard(client):
    mona = make_user('mona')

    played = client.post('/api/community/games/guess_the_place/answer',
                         json={'answers': [0, 0, 0, 0, 0]}, headers=auth(mona)).get_json()

    board = client.get('/api/community/leaderboard', headers=auth(mona)).get_json()

    assert board['me']['games'] == 1
    assert board['me']['points'] == played['points']


def test_cups_start_empty_and_fill_from_the_record(client):
    mona = make_user('mona')

    before = client.get('/api/community/cups', headers=auth(mona)).get_json()
    assert all(cup['earned'] is False for cup in before['cups'])
    assert before['points'] == 0

    client.post('/api/community/games/guess_the_place/answer',
                json={'answers': [0, 0, 0, 0, 0]}, headers=auth(mona))

    after = client.get('/api/community/cups', headers=auth(mona)).get_json()
    cups = {cup['key']: cup for cup in after['cups']}

    assert cups['game_player']['progress'] == 1
    assert cups['game_player']['target'] == 10
    # the first cup needs a single point, and a finished round may have none
    assert cups['first_points']['earned'] is (after['points'] > 0)


def test_cups_of_another_member_are_readable(client):
    mona = make_user('mona')
    sam = make_user('sam')

    body = client.get('/api/community/cups/mona', headers=auth(sam)).get_json()

    assert body['username'] == 'mona'
    assert len(body['cups']) == len(main.CUP_RULES)
