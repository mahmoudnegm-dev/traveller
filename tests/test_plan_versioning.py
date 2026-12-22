"""Two people editing one saved plan must not overwrite each other.

The version is the plan's own revision. A page that read a plan sends the tag it
read with its edit; if the plan moved on, the edit is refused with 412 instead of
replacing the newer text. A page that sends no tag - every page that exists
today - keeps working exactly as before, which is the first test here.

These run on mongomock with isolated fixtures.
"""
from conftest import auth, main, make_user

PLAN = {"trip_title": "Five days in Aswan", "days": [{"day": 1, "title": "Aswan"}]}
REQUEST = {"prompt": "Aswan for five days", "model": "openai/gpt-oss-120b"}


def create(client, user):
    response = client.post('/api/plans', json={"plan": PLAN, "request": REQUEST},
                           headers=auth(user))
    assert response.status_code == 201
    return response.get_json()['data']['plan_id']


def read(client, user, plan_id):
    return client.get('/api/plans/' + plan_id, headers=auth(user))


def edit(client, user, plan_id, plan=None, if_match=None):
    headers = dict(auth(user))
    if if_match:
        headers['If-Match'] = if_match
    return client.put('/api/plans/' + plan_id,
                      json={"plan": plan or {"trip_title": "Edited"}, "request": REQUEST},
                      headers=headers)


def test_an_old_client_without_a_tag_still_edits(client):
    user = make_user('planner')
    plan_id = create(client, user)

    answer = edit(client, user, plan_id)

    assert answer.status_code == 200
    assert answer.get_json()['data']['plan']['trip_title'] == 'Edited'


def test_a_read_answers_with_the_revision_tag(client):
    user = make_user('planner')
    plan_id = create(client, user)

    answer = read(client, user, plan_id)

    assert answer.status_code == 200
    tag = answer.headers.get('ETag')
    assert tag and tag.startswith('W/"')


def test_an_edit_that_started_from_the_current_revision_is_accepted(client):
    user = make_user('planner')
    plan_id = create(client, user)
    tag = read(client, user, plan_id).headers['ETag']

    answer = edit(client, user, plan_id, if_match=tag)

    assert answer.status_code == 200
    # the plan moved on, so the answer carries a different tag
    assert answer.headers['ETag'] != tag


def test_an_edit_from_a_stale_revision_is_refused(client):
    user = make_user('planner')
    plan_id = create(client, user)
    stale = read(client, user, plan_id).headers['ETag']

    # somebody else saves in between
    assert edit(client, user, plan_id).status_code == 200

    answer = edit(client, user, plan_id, if_match=stale)

    assert answer.status_code == 412
    assert answer.get_json()['code'] == 'version_conflict'

    # and the newer text is still there, not overwritten
    current = read(client, user, plan_id).get_json()['data']['plan']
    assert current['trip_title'] == 'Edited'


def test_the_version_moves_by_one_on_every_save(client):
    user = make_user('planner')
    plan_id = create(client, user)

    edit(client, user, plan_id)
    first = main.mongo.db.community_plans.find_one({'_id': main.safe_object_id(plan_id)})
    edit(client, user, plan_id)
    second = main.mongo.db.community_plans.find_one({'_id': main.safe_object_id(plan_id)})

    assert int(second.get('version') or 0) == int(first.get('version') or 0) + 1
