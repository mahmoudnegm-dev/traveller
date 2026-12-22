"""The daily quiz in the language the screen is showing.

The question is written once in each language, and a question that has no
Arabic falls back to English rather than showing an empty card.
"""

import pytest

from conftest import auth, main, make_user


def test_every_quiz_question_has_an_arabic_wording():
    for question in main.QUIZ_QUESTIONS:
        assert question.get('question_ar'), question['question']
        assert len(question.get('options_ar') or []) == len(question['options'])
        assert all(option.strip() for option in question['options_ar'])


def test_the_answer_index_still_points_at_the_same_option():
    """Arabic reorders nothing: the answer is an index, not a word."""

    for question in main.QUIZ_QUESTIONS:
        assert 0 <= question['answer'] < len(question['options'])
        assert len(question['options_ar']) == len(question['options'])


def test_the_endpoint_answers_in_arabic_when_asked(client):
    user = make_user('nour')

    body = client.get('/api/community/quiz?lang=ar', headers=auth(user)).get_json()

    assert body['status'] == 'success'
    assert any('\u0600' <= ch <= '\u06ff' for ch in body['question'])


def test_the_endpoint_answers_in_english_by_default(client):
    user = make_user('nour')

    body = client.get('/api/community/quiz', headers=auth(user)).get_json()

    assert body['status'] == 'success'
    assert not any('\u0600' <= ch <= '\u06ff' for ch in body['question'])


def test_a_question_without_arabic_still_answers(client, monkeypatch):
    monkeypatch.setattr(main, 'QUIZ_QUESTIONS', [{
        'question': 'Only English here?',
        'options': ['Yes', 'No'],
        'answer': 0,
        'place': 'Somewhere'
    }])

    user = make_user('nour')

    body = client.get('/api/community/quiz?lang=ar', headers=auth(user)).get_json()

    assert body['question'] == 'Only English here?'
    assert body['options'] == ['Yes', 'No']
