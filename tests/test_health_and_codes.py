"""What the deployment says about itself, and the keys a page can translate.

Two small promises. `/health` never says "ok" when startup could not prepare
the database, because a missing index answers requests like a healthy one.
And the errors a person actually sees carry a `code`, so the page can show
them in their own language instead of the English the server wrote.
"""

import pytest

from conftest import auth, main, make_user


@pytest.fixture(autouse=True)
def no_import_time_problems():
    """Importing the module tries the real database; a test starts clean."""
    main.STARTUP_PROBLEMS.clear()

    yield

    main.STARTUP_PROBLEMS.clear()


def sign_up(client, username, email, password='secret123'):
    return client.post('/register', json={
        'username': username, 'email': email, 'password': password
    })


def test_health_says_ok_when_startup_prepared_everything(client):
    answered = client.get('/health')

    assert answered.status_code == 200, answered.get_json()
    body = answered.get_json()
    # The mail check rides along as its own flag; it does not decide health.
    assert body.pop('mail', None) is not None
    assert body == {'status': 'ok', 'problems': []}


def test_health_says_degraded_and_names_the_problem(client):
    main.STARTUP_PROBLEMS.append('OperationFailure: index build failed')

    try:
        answered = client.get('/health')

        assert answered.status_code == 503, answered.get_json()
        body = answered.get_json()
        assert body['status'] == 'degraded'
        assert body['problems'] == ['OperationFailure: index build failed']
    finally:
        main.STARTUP_PROBLEMS.clear()


def test_a_problem_description_never_carries_a_database_address(client):
    problem = main.describe_problem(
        Exception('could not connect to mongodb://user:pw@host/db in 30s')
    )

    assert 'mongodb://' not in problem
    assert 'user:pw' not in problem
    assert 'could not connect to' in problem


def test_a_wrong_password_answers_with_a_code(client):
    make_user('code_user')

    refused = client.post('/login', json={'username': 'code_user',
                                          'password': 'not-it'})

    assert refused.status_code == 401
    assert refused.get_json()['code'] == 'bad_credentials'


def test_an_address_that_cannot_be_an_address_answers_with_a_code(client):
    refused = sign_up(client, 'code_mail', 'not-an-address')

    assert refused.status_code == 400
    assert refused.get_json()['code'] == 'invalid_email'


def test_a_taken_email_and_a_taken_name_are_told_apart(client):
    make_user('code_first', email='code.first@example.com')

    same_email = sign_up(client, 'code_other', 'code.first@example.com')
    assert same_email.status_code == 409
    assert same_email.get_json()['code'] == 'email_taken'

    same_name = sign_up(client, 'code_first', 'code.other@example.com')
    assert same_name.status_code == 409
    assert same_name.get_json()['code'] == 'username_taken'


def test_a_rename_to_a_taken_name_answers_with_a_code(client):
    make_user('code_owner')
    make_user('code_taken')
    owner = main.mongo.db.users.find_one({'username': 'code_owner'})

    refused = client.post('/api/update-profile',
                          json={'username': 'code_taken'},
                          headers=auth(owner))

    assert refused.status_code == 409, refused.get_json()
    assert refused.get_json()['code'] == 'username_taken'
