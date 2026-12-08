"""The travel game: one question a day, one answer each, points for being right."""

from conftest import auth, main, make_user


def today(client, user):
    return client.get('/api/community/quiz', headers=auth(user)).get_json()


def right_answer(client, user):
    """The answer, which the server only tells you once you have played."""
    day = today(client, user)['day']
    question = main.quiz_question_for(day)
    return question['answer']


def test_the_question_hides_its_answer_until_you_play(client):
    mona = make_user('mona')

    body = today(client, mona)

    assert body['question']
    assert len(body['options']) == 4
    assert body['answer'] is None
    assert body['answered'] is False


def test_the_right_answer_scores_and_shows_on_the_leaderboard(client):
    mona = make_user('mona')
    answer = right_answer(client, mona)

    played = client.post('/api/community/quiz/answer',
                         json={'choice': answer}, headers=auth(mona))

    assert played.status_code == 201, played.get_json()
    assert played.get_json()['correct'] is True
    assert played.get_json()['points'] == main.QUIZ_POINTS

    after = today(client, mona)
    assert after['answered'] is True
    assert after['answer'] == answer

    board = client.get('/api/community/leaderboard', headers=auth(mona)).get_json()
    assert board['me']['quizzes'] == 1
    assert board['me']['points'] == main.QUIZ_POINTS


def test_a_wrong_answer_scores_nothing_but_still_tells_you_the_answer(client):
    mona = make_user('mona')
    answer = right_answer(client, mona)
    wrong = (answer + 1) % 4

    played = client.post('/api/community/quiz/answer',
                         json={'choice': wrong}, headers=auth(mona))

    assert played.status_code == 201
    assert played.get_json()['correct'] is False
    assert played.get_json()['answer'] == answer
    assert played.get_json()['points'] == 0

    board = client.get('/api/community/leaderboard', headers=auth(mona)).get_json()
    assert board['me']['points'] == 0


def test_you_play_once_a_day(client):
    mona = make_user('mona')
    answer = right_answer(client, mona)

    assert client.post('/api/community/quiz/answer', json={'choice': answer},
                       headers=auth(mona)).status_code == 201

    again = client.post('/api/community/quiz/answer', json={'choice': answer},
                        headers=auth(mona))

    assert again.status_code == 409
    assert main.mongo.db.community_quiz_answers.count_documents(
        {'username': 'mona'}) == 1


def test_a_choice_outside_the_answers_is_refused(client):
    mona = make_user('mona')

    assert client.post('/api/community/quiz/answer', json={'choice': 9},
                       headers=auth(mona)).status_code == 400
    assert client.post('/api/community/quiz/answer', json={},
                       headers=auth(mona)).status_code == 400


def test_purging_an_account_takes_its_played_days(client):
    mona = make_user('mona')
    answer = right_answer(client, mona)
    client.post('/api/community/quiz/answer', json={'choice': answer}, headers=auth(mona))

    removed = main.purge_account(mona)

    assert removed['quiz_answers'] == 1
