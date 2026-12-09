"""Travel buddies: a trip somebody wants company on, and the door to it.

A request says where, roughly when, how long, how much, what they like doing
and how many people. Other travellers ask to come along, the poster answers,
and an accepted ask opens one private chat between the two. Nothing in a
request may carry a phone number, an address or a link.
"""

from conftest import auth, main, make_user


def body(**over):
    data = {
        "destination": "Luxor and Aswan",
        "when_text": "the second week of March",
        "duration_days": 5,
        "budget": "5k_15k",
        "style": "cultural",
        "interests": ["temples", "Nile cruises"],
        "participants": 3,
        "description": "Looking for two people who like old stones and slow boats.",
    }
    data.update(over)
    return data


def post_buddy(client, user, **over):
    return client.post('/api/community/buddies', json=body(**over),
                       headers=auth(user))


def make_buddy(client, user, **over):
    response = post_buddy(client, user, **over)
    assert response.status_code == 201, response.get_json()
    return response.get_json()['data']['buddy_id']


def test_a_request_carries_the_whole_trip(client):
    owner = make_user('owner')

    made = post_buddy(client, owner)

    assert made.status_code == 201, made.get_json()

    data = made.get_json()['data']

    assert data['destination'] == 'Luxor and Aswan'
    assert data['duration_days'] == 5
    assert data['budget'] == '5k_15k'
    assert data['style'] == 'cultural'
    assert data['interests'] == ['temples', 'Nile cruises']
    assert data['participants'] == 3
    assert data['status'] == 'open'
    assert data['is_mine'] is True


def test_a_request_needs_the_parts_that_make_it_usable(client):
    owner = make_user('owner')

    assert post_buddy(client, owner, destination='').status_code == 400
    assert post_buddy(client, owner, when_text='').status_code == 400
    assert post_buddy(client, owner, duration_days=0).status_code == 400
    assert post_buddy(client, owner, duration_days=400).status_code == 400
    assert post_buddy(client, owner, participants=0).status_code == 400
    assert post_buddy(client, owner, participants=50).status_code == 400
    assert post_buddy(client, owner, budget='whatever').status_code == 400
    assert post_buddy(client, owner, style='whatever').status_code == 400

    anonymous = client.post('/api/community/buddies', json=body())
    assert anonymous.status_code == 401


def test_contact_details_and_links_stay_out(client):
    owner = make_user('owner')

    email = post_buddy(client, owner, description='write to me at a@b.com')
    assert email.status_code == 400
    assert email.get_json()['field'] == 'description'

    phone = post_buddy(client, owner, description='call 0100 123 4567 any time')
    assert phone.status_code == 400

    link = post_buddy(client, owner, description='see https://example.com/trip')
    assert link.status_code == 400


def test_the_list_shows_open_requests_and_can_be_narrowed(client):
    owner = make_user('owner')
    other = make_user('other')

    make_buddy(client, owner, destination='Siwa', style='adventure',
               budget='under_5k')
    make_buddy(client, other, destination='Alexandria', style='relaxed',
               budget='15k_30k')

    everything = client.get('/api/community/buddies', headers=auth(owner))
    assert everything.status_code == 200
    assert everything.get_json()['count'] == 2

    narrowed = client.get('/api/community/buddies?destination=siwa',
                          headers=auth(owner))
    assert [row['destination'] for row in narrowed.get_json()['data']] == ['Siwa']

    by_style = client.get('/api/community/buddies?style=relaxed',
                          headers=auth(owner))
    assert [row['destination'] for row in by_style.get_json()['data']] == ['Alexandria']

    assert client.get('/api/community/buddies?style=swimming',
                      headers=auth(owner)).status_code == 400


def test_a_closed_request_leaves_the_list_and_takes_no_more_asks(client):
    owner = make_user('owner')
    friend = make_user('friend')

    buddy = make_buddy(client, owner)

    closed = client.delete('/api/community/buddies/' + buddy,
                           headers=auth(owner))
    assert closed.status_code == 200
    assert closed.get_json()['data']['status'] == 'closed'

    assert client.get('/api/community/buddies',
                      headers=auth(friend)).get_json()['count'] == 0

    late = client.post('/api/community/buddies/' + buddy + '/interest',
                       json={}, headers=auth(friend))
    assert late.status_code == 409


def test_only_the_poster_closes_a_request(client):
    owner = make_user('owner')
    friend = make_user('friend')

    buddy = make_buddy(client, owner)

    refused = client.delete('/api/community/buddies/' + buddy,
                            headers=auth(friend))
    assert refused.status_code == 403


def test_asking_twice_is_asking_once(client):
    owner = make_user('owner')
    friend = make_user('friend')

    buddy = make_buddy(client, owner)

    first = client.post('/api/community/buddies/' + buddy + '/interest',
                        json={"note": "I know a good boat."}, headers=auth(friend))
    assert first.status_code == 200
    assert first.get_json()['data']['my_interest'] == 'pending'

    again = client.post('/api/community/buddies/' + buddy + '/interest',
                        json={"note": "Still keen."}, headers=auth(friend))
    assert again.status_code == 200

    rows = list(main.mongo.db[main.BUDDY_INTERESTS_COLLECTION].find(
        {"buddy_id": buddy, "username": 'friend'}
    ))
    assert len(rows) == 1


def test_you_cannot_ask_your_own_request(client):
    owner = make_user('owner')

    buddy = make_buddy(client, owner)

    refused = client.post('/api/community/buddies/' + buddy + '/interest',
                          json={}, headers=auth(owner))

    assert refused.status_code == 400


def test_a_note_may_not_carry_contact_details(client):
    owner = make_user('owner')
    friend = make_user('friend')

    buddy = make_buddy(client, owner)

    refused = client.post('/api/community/buddies/' + buddy + '/interest',
                          json={"note": "my number is 01001234567"},
                          headers=auth(friend))

    assert refused.status_code == 400
    assert refused.get_json()['field'] == 'note'


def test_only_the_poster_reads_who_asked(client):
    owner = make_user('owner')
    friend = make_user('friend')
    stranger = make_user('stranger')

    buddy = make_buddy(client, owner)
    client.post('/api/community/buddies/' + buddy + '/interest',
                json={"note": "Me."}, headers=auth(friend))

    as_poster = client.get('/api/community/buddies/' + buddy + '/interests',
                           headers=auth(owner))
    assert as_poster.status_code == 200
    assert [row['username'] for row in as_poster.get_json()['data']] == ['friend']
    assert as_poster.get_json()['data'][0]['note'] == 'Me.'

    assert client.get('/api/community/buddies/' + buddy + '/interests',
                      headers=auth(stranger)).status_code == 403


def test_accepting_opens_one_private_chat_between_the_two(client):
    owner = make_user('owner')
    friend = make_user('friend')

    buddy = make_buddy(client, owner)
    client.post('/api/community/buddies/' + buddy + '/interest',
                json={}, headers=auth(friend))

    decided = client.post(
        '/api/community/buddies/' + buddy + '/interests/friend',
        json={"action": "accept"}, headers=auth(owner)
    )

    assert decided.status_code == 200, decided.get_json()

    room_id = decided.get_json()['room_id']
    assert room_id

    room = main.mongo.db.custom_rooms.find_one({"room_id": room_id})
    assert sorted(room['members']) == ['friend', 'owner']

    # The chat is theirs: both can open it, and nobody else can.
    assert client.get('/api/community/room/' + room_id,
                      headers=auth(friend)).status_code == 200
    assert client.get('/api/community/room/' + room_id,
                      headers=auth(make_user('outsider'))).status_code == 403


def test_declining_opens_nothing(client):
    owner = make_user('owner')
    friend = make_user('friend')

    buddy = make_buddy(client, owner)
    client.post('/api/community/buddies/' + buddy + '/interest',
                json={}, headers=auth(friend))

    decided = client.post(
        '/api/community/buddies/' + buddy + '/interests/friend',
        json={"action": "decline"}, headers=auth(owner)
    )

    assert decided.status_code == 200
    assert decided.get_json()['room_id'] is None

    asked = main.mongo.db[main.BUDDY_INTERESTS_COLLECTION].find_one(
        {"buddy_id": buddy, "username": 'friend'}
    )
    assert asked['status'] == 'declined'


def test_only_the_poster_answers_an_ask(client):
    owner = make_user('owner')
    friend = make_user('friend')
    stranger = make_user('stranger')

    buddy = make_buddy(client, owner)
    client.post('/api/community/buddies/' + buddy + '/interest',
                json={}, headers=auth(friend))

    refused = client.post(
        '/api/community/buddies/' + buddy + '/interests/friend',
        json={"action": "accept"}, headers=auth(stranger)
    )

    assert refused.status_code == 403
    assert main.mongo.db[main.BUDDY_INTERESTS_COLLECTION].find_one(
        {"buddy_id": buddy, "username": 'friend'})['status'] == 'pending'


def test_answering_someone_who_never_asked_is_a_404(client):
    owner = make_user('owner')
    buddy = make_buddy(client, owner)

    answered = client.post(
        '/api/community/buddies/' + buddy + '/interests/nobody',
        json={"action": "accept"}, headers=auth(owner)
    )

    assert answered.status_code == 404


def test_mine_lists_my_requests_and_my_asks(client):
    owner = make_user('owner')
    friend = make_user('friend')

    mine = make_buddy(client, owner, destination='Aswan')
    theirs = make_buddy(client, friend, destination='Sinai')

    client.post('/api/community/buddies/' + theirs + '/interest',
                json={}, headers=auth(owner))

    listing = client.get('/api/community/buddies/mine', headers=auth(owner))

    assert listing.status_code == 200
    assert [row['buddy_id'] for row in listing.get_json()['mine']] == [mine]
    assert [row['buddy_id'] for row in listing.get_json()['asked']] == [theirs]
    assert listing.get_json()['asked'][0]['my_interest'] == 'pending'


def test_a_missing_request_is_a_404(client):
    owner = make_user('owner')

    assert client.get('/api/community/buddies/6b1913791977d00f5b8bf778',
                      headers=auth(owner)).status_code == 404
    assert client.post('/api/community/buddies/nonsense/interest',
                       json={}, headers=auth(owner)).status_code == 404


def test_closing_an_account_takes_its_trips_and_its_asks(client):
    owner = make_user('owner')
    leaver = make_user('leaver')

    kept_trip = make_buddy(client, owner, destination='Aswan')
    gone_trip = make_buddy(client, leaver, destination='Sinai')

    # Each asks about the other's trip, so both directions are on the table.
    client.post('/api/community/buddies/' + gone_trip + '/interest',
                json={}, headers=auth(owner))
    client.post('/api/community/buddies/' + kept_trip + '/interest',
                json={}, headers=auth(leaver))

    closed = client.delete('/api/account', headers=auth(leaver))

    assert closed.status_code == 200, closed.get_json()
    removed = closed.get_json()['removed']

    assert removed['buddy_requests'] == 1
    assert removed['buddy_asks_made'] == 1
    assert removed['buddy_asks_under_own_trips'] == 1

    # The trip that stays has no ask left from an account that is gone.
    assert main.mongo.db[main.BUDDY_COLLECTION].find_one(
        {'_id': main.safe_object_id(gone_trip)}) is None
    assert main.mongo.db[main.BUDDY_INTERESTS_COLLECTION].count_documents(
        {'buddy_id': kept_trip}) == 0
    assert main.mongo.db[main.BUDDY_COLLECTION].count_documents(
        {'_id': main.safe_object_id(kept_trip)}) == 1


def test_the_chat_goes_when_the_last_person_in_it_closes_their_account(client):
    owner = make_user('owner')
    guest = make_user('guest')

    trip = make_buddy(client, owner)
    client.post('/api/community/buddies/' + trip + '/interest', json={},
                headers=auth(guest))
    accepted = client.post(
        '/api/community/buddies/' + trip + '/interests/guest',
        json={'action': 'accept'}, headers=auth(owner))
    assert accepted.status_code == 200, accepted.get_json()
    room_id = accepted.get_json()['room_id']

    # The owner goes first. The guest is still in the chat, so it stays.
    client.delete('/api/account', headers=auth(owner))
    assert main.mongo.db.custom_rooms.find_one({'room_id': room_id}) is not None

    closed = client.delete('/api/account', headers=auth(guest))

    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()['removed']['empty_rooms'] >= 1
    assert main.mongo.db.custom_rooms.find_one({'room_id': room_id}) is None
