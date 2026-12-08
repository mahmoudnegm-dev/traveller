"""The support account: the write behind it, and the shape Mongo accepts."""

from conftest import main


def test_the_write_names_no_field_in_both_operators():
    change = main.support_account_upsert()

    shared = set(change['$set']) & set(change['$setOnInsert'])

    assert shared == set(), (
        'Mongo refuses a path named in both $set and $setOnInsert: %s'
        % sorted(shared)
    )


def test_the_account_is_found_by_its_username():
    change = main.support_account_upsert()

    assert change['$setOnInsert']['username'] == main.SUPPORT_USERNAME
    assert change['$set']['display_name'] == main.SUPPORT_NAME


def test_opening_support_still_answers_with_a_room(client):
    from conftest import auth, make_user

    person = make_user('asksupport')

    first = client.post('/api/community/support-open', headers=auth(person))
    second = client.post('/api/community/support-open', headers=auth(person))

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.get_json()['room_id'] == second.get_json()['room_id']
    assert second.get_json()['support']['username'] == main.SUPPORT_USERNAME
