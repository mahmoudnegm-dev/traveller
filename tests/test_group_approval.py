"""A member's new group waits for staff review.

The brief asks for group creation to pass a moderator before the group goes
live. Until someone approves it only the owner can see it, nobody can join it,
and the decision comes back to the creator as a notification.
"""

from conftest import auth, main, make_user


def create_group(client, user, name='Cairo cyclists', privacy=None,
                 description=''):
    body = {"room_name": name}

    if privacy:
        body["privacy"] = privacy

    if description:
        body["description"] = description

    return client.post('/api/community/groups', json=body, headers=auth(user))


def room_id_of(client, user, **kwargs):
    return create_group(client, user, **kwargs).get_json()['data']['room_id']


def review(client, staff, room_id, decision='approve', note=None):
    body = {"decision": decision}

    if note is not None:
        body["note"] = note

    return client.post('/api/admin/groups/' + room_id + '/review',
                       json=body, headers=auth(staff))


def staff_user(name='staffer'):
    return make_user(name, role='admin')


def listed_ids(client, user):
    body = client.get('/api/community/groups', headers=auth(user)).get_json()

    return [row['room_id'] for row in body['data']]


def notices(client, user):
    return client.get('/api/community/notifications',
                      headers=auth(user)).get_json()['data']


def test_a_group_from_a_member_waits_for_review(client):
    owner = make_user('owner')

    created = create_group(client, owner)

    assert created.status_code == 201

    data = created.get_json()['data']

    assert data['status'] == main.GROUP_STATUS_PENDING
    # The owner still sees his own group, so he knows it went somewhere.
    assert room_id_of(client, owner, name='Second') in listed_ids(client, owner)


def test_a_group_that_waits_is_not_in_anybody_elses_list(client):
    owner = make_user('owner')
    other = make_user('other')

    waiting = room_id_of(client, owner, privacy='open',
                         description='Anyone cycling this week')
    live = room_id_of(client, owner, name='Approved one', privacy='open',
                       description='Approved and open')
    review(client, staff_user(), live)

    ids = listed_ids(client, other)

    assert live in ids
    assert waiting not in ids


def test_a_group_from_staff_is_live_at_once(client):
    staff = staff_user()
    other = make_user('other')

    created = create_group(client, staff, name='Staff room', privacy='open',
                           description='Made by the team')

    assert created.status_code == 201

    room_id = created.get_json()['data']['room_id']

    assert created.get_json()['data']['status'] == main.GROUP_STATUS_APPROVED
    assert room_id in listed_ids(client, other)


def test_nobody_joins_a_group_that_is_still_waiting(client):
    owner = make_user('owner')
    other = make_user('other')

    waiting = room_id_of(client, owner, privacy='open',
                         description='Anyone cycling this week')

    joined = client.post('/api/community/groups/' + waiting + '/join',
                         headers=auth(other))

    assert joined.status_code == 403
    assert joined.get_json()['code'] == 'group_pending'
    assert waiting not in listed_ids(client, other)


def test_an_open_group_on_the_shelf_stays_off_it_until_approved(client):
    owner = make_user('owner')

    waiting = room_id_of(client, owner, privacy='open',
                         description='Anyone cycling this week')

    opened = client.post('/api/community/room/' + waiting + '/public',
                         json={"public": True}, headers=auth(owner))

    assert opened.status_code == 200

    shelf = client.get('/api/community/public-groups',
                       headers=auth(make_user('other'))).get_json()

    assert waiting not in [row['room_id'] for row in shelf]

    review(client, staff_user(), waiting)

    shelf = client.get('/api/community/public-groups',
                       headers=auth(make_user('third'))).get_json()

    assert waiting in [row['room_id'] for row in shelf]


def test_approval_opens_the_door_and_tells_the_creator(client):
    owner = make_user('owner')
    other = make_user('other')
    staff = staff_user()

    waiting = room_id_of(client, owner, privacy='open',
                         description='Anyone cycling this week')

    decided = review(client, staff, waiting)

    assert decided.status_code == 200
    assert decided.get_json()['data']['status'] == main.GROUP_STATUS_APPROVED

    assert waiting in listed_ids(client, other)

    joined = client.post('/api/community/groups/' + waiting + '/join',
                         headers=auth(other))

    assert joined.status_code == 200

    heard = [row for row in notices(client, owner) if row['kind'] == 'group_review']

    assert len(heard) == 1
    assert heard[0]['actor']['username'] == 'staffer'


def test_a_refusal_keeps_the_group_shut_and_says_why(client):
    owner = make_user('owner')
    other = make_user('other')

    waiting = room_id_of(client, owner, privacy='open',
                         description='Anyone cycling this week')

    refused = review(client, staff_user(), waiting, decision='reject',
                     note='The name is too close to an existing group')

    assert refused.status_code == 200
    assert refused.get_json()['data']['status'] == main.GROUP_STATUS_REJECTED

    assert waiting not in listed_ids(client, other)
    # The owner keeps seeing it, so the refusal is not a silent disappearance.
    assert waiting in listed_ids(client, owner)

    row = main.mongo.db.custom_rooms.find_one({"room_id": waiting})

    assert row['review_note'] == 'The name is too close to an existing group'
    assert row['reviewed_by'] == 'staffer'
    assert row['reviewed_at'] is not None

    joined = client.post('/api/community/groups/' + waiting + '/join',
                         headers=auth(other))

    assert joined.status_code == 403
    assert joined.get_json()['code'] == 'group_rejected'


def test_only_staff_can_decide(client):
    owner = make_user('owner')
    member = make_user('member')

    waiting = room_id_of(client, owner)

    refused = review(client, member, waiting)

    assert refused.status_code == 403

    row = main.mongo.db.custom_rooms.find_one({"room_id": waiting})

    assert row['status'] == main.GROUP_STATUS_PENDING


def test_a_decision_must_be_approve_or_reject(client):
    owner = make_user('owner')
    staff = staff_user()

    waiting = room_id_of(client, owner)

    bad = review(client, staff, waiting, decision='maybe')

    assert bad.status_code == 400
    assert bad.get_json()['field'] == 'decision'

    missing = client.post('/api/admin/groups/' + waiting + '/review',
                          json={}, headers=auth(staff))

    assert missing.status_code == 400

    nowhere = review(client, staff, 'room-does-not-exist')

    assert nowhere.status_code == 404


def test_the_decision_is_audited(client):
    owner = make_user('owner')

    waiting = room_id_of(client, owner)

    review(client, staff_user(), waiting, decision='reject', note='Duplicate')

    logged = main.mongo.db[main.AUDIT_COLLECTION].find_one(
        {"action": "groups.review"}
    )

    assert logged is not None
    assert logged['actor_username'] == 'staffer'
    assert logged['detail']['decision'] == 'reject'
    assert logged['detail']['note'] == 'Duplicate'


def test_the_admin_list_says_which_groups_wait(client):
    owner = make_user('owner')
    staff = staff_user()

    waiting = room_id_of(client, owner)
    live = room_id_of(client, owner, name='Live one')
    review(client, staff, live)

    body = client.get('/api/admin/groups', headers=auth(staff)).get_json()

    statuses = {row['room_id']: row['status'] for row in body['groups']}

    assert statuses[waiting] == main.GROUP_STATUS_PENDING
    assert statuses[live] == main.GROUP_STATUS_APPROVED


def test_a_group_from_before_the_queue_stays_live(client):
    # Every group written before this feature was already live; the backfill
    # must not take them down.
    main.mongo.db.custom_rooms.insert_one({
        "room_id": "old-room",
        "room_name": "Older than the queue",
        "creator": "someone",
        "members": ["someone"],
        "kind": main.ROOM_KIND_GROUP,
        "privacy": "open",
        "description": "Made last month",
        "created_at": main.utc_now()
    })

    assert main.backfill_group_status() == 1

    row = main.mongo.db.custom_rooms.find_one({"room_id": "old-room"})

    assert row['status'] == main.GROUP_STATUS_APPROVED

    # And a second run changes nothing.
    assert main.backfill_group_status() == 0
