"""Saved plans: his own documents, nobody else's.

A plan he generated comes back to him with the request that made it, so he can
reopen it and carry on editing. These tests hold the two promises that matter:
only the owner can read or change a plan, and closing an account takes its
plans with it.
"""

from conftest import auth, main, make_user

PLAN = {
    "trip_title": "Seven days in Egypt",
    "days": [
        {"day": 1, "title": "Cairo", "activities": [{"time": "09:00", "place": "Khan el-Khalili"}]}
    ]
}

REQUEST = {
    "prompt": "7 days, family of 4, Cairo Luxor Aswan",
    "model": "openai/gpt-oss-120b"
}


def create(client, user, body=None):
    return client.post('/api/plans', json=body or {"plan": PLAN, "request": REQUEST},
                       headers=auth(user))


def test_a_plan_is_saved_with_the_request_that_made_it(client):
    user = make_user('planner')

    response = create(client, user)

    assert response.status_code == 201

    data = response.get_json()['data']

    assert data['title'] == 'Seven days in Egypt'
    assert data['plan'] == PLAN
    assert data['request'] == REQUEST
    assert data['plan_id']


def test_a_title_can_be_given_and_is_kept(client):
    user = make_user('planner')

    body = {"plan": PLAN, "request": REQUEST, "title": "Egypt, March"}

    assert create(client, user, body).get_json()['data']['title'] == 'Egypt, March'


def test_a_plan_without_a_title_still_gets_a_name(client):
    user = make_user('planner')

    data = create(client, user, {"plan": "Day 1: Cairo. Day 2: Luxor."}).get_json()['data']

    assert data['title'] == 'Untitled plan'


def test_my_plans_are_listed_newest_change_first(client):
    user = make_user('planner')

    first = create(client, user).get_json()['data']
    second = create(client, user, {"plan": {"title": "Second trip"}}).get_json()['data']

    listed = client.get('/api/plans', headers=auth(user)).get_json()

    assert listed['count'] == 2
    assert [row['plan_id'] for row in listed['data']] == [second['plan_id'], first['plan_id']]
    # The list is a summary, not the whole document.
    assert 'plan' not in listed['data'][0]

    # Editing the older one brings it to the top.
    client.patch('/api/plans/' + first['plan_id'],
                 json={"plan": {"title": "First trip, edited"}}, headers=auth(user))

    again = client.get('/api/plans', headers=auth(user)).get_json()

    assert again['data'][0]['plan_id'] == first['plan_id']
    assert again['data'][0]['title'] == 'First trip, edited'


def test_one_plan_comes_back_whole_to_its_owner(client):
    user = make_user('planner')

    created = create(client, user).get_json()['data']

    fetched = client.get('/api/plans/' + created['plan_id'], headers=auth(user))

    assert fetched.status_code == 200
    assert fetched.get_json()['data']['plan'] == PLAN


def test_a_plan_is_edited_in_place(client):
    user = make_user('planner')

    created = create(client, user).get_json()['data']

    edited_plan = dict(PLAN, trip_title="Seven days in Egypt, revised")

    updated = client.patch('/api/plans/' + created['plan_id'],
                           json={"plan": edited_plan, "request": REQUEST},
                           headers=auth(user))

    assert updated.status_code == 200
    assert updated.get_json()['data']['title'] == 'Seven days in Egypt, revised'
    assert updated.get_json()['data']['plan'] == edited_plan
    assert updated.get_json()['data']['updated_at'] >= created['updated_at']


def test_a_plan_is_deleted(client):
    user = make_user('planner')

    created = create(client, user).get_json()['data']

    gone = client.delete('/api/plans/' + created['plan_id'], headers=auth(user))

    assert gone.status_code == 200
    assert gone.get_json()['data']['deleted'] is True
    assert client.get('/api/plans/' + created['plan_id'], headers=auth(user)).status_code == 404
    assert client.get('/api/plans', headers=auth(user)).get_json()['count'] == 0


def test_another_account_cannot_read_change_or_delete_my_plan(client):
    owner = make_user('planner')
    stranger = make_user('stranger')

    created = create(client, owner).get_json()['data']
    url = '/api/plans/' + created['plan_id']

    assert client.get(url, headers=auth(stranger)).status_code == 404
    assert client.patch(url, json={"plan": {"title": "hijacked"}},
                        headers=auth(stranger)).status_code == 404
    assert client.delete(url, headers=auth(stranger)).status_code == 404

    # And mine is untouched.
    mine = client.get(url, headers=auth(owner)).get_json()['data']
    assert mine['plan'] == PLAN

    # A stranger's list does not show it either.
    assert client.get('/api/plans', headers=auth(stranger)).get_json()['count'] == 0


def test_signed_out_is_refused_on_every_plan_route(client):
    owner = make_user('planner')
    created = create(client, owner).get_json()['data']
    url = '/api/plans/' + created['plan_id']

    assert client.get('/api/plans').status_code == 401
    assert client.post('/api/plans', json={"plan": PLAN}).status_code == 401
    assert client.get(url).status_code == 401
    assert client.patch(url, json={"plan": PLAN}).status_code == 401
    assert client.delete(url).status_code == 401


def test_a_body_without_a_plan_is_refused(client):
    user = make_user('planner')

    response = client.post('/api/plans', json={"request": REQUEST}, headers=auth(user))

    assert response.status_code == 400
    assert response.get_json()['field'] == 'plan'


def test_a_plan_id_that_is_not_an_id_is_refused(client):
    user = make_user('planner')

    response = client.get('/api/plans/not-an-id', headers=auth(user))

    assert response.status_code == 400


def test_closing_an_account_takes_its_plans(client):
    user = make_user('planner')
    create(client, user)

    assert main.mongo.db.community_plans.count_documents({}) == 1

    document = main.mongo.db.users.find_one({"username": "planner"})

    removed = main.purge_account(document)

    assert removed['plans'] == 1
    assert main.mongo.db.community_plans.count_documents({}) == 0
