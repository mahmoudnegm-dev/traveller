"""One account per person, whatever case they type.

A row keeps the username and the email exactly as the person typed them, and
carries two lowercase keys beside them: `username_lc` and `email_lc`. Every
sign-in and every lookup by name reads those keys, so "Ahmed" at sign-up and
"ahmed" or "AHMED" at sign-in reach the same row. Rows written before the keys
existed get them on the first lookup that needs them, and at startup.
"""

from conftest import auth, main, make_user


def sign_up(client, username, email, password='secret123'):
    return client.post('/register', json={
        'username': username,
        'email': email,
        'password': password
    })


def sign_in(client, **body):
    return client.post('/login', json=body)


def test_registration_keeps_the_name_and_stores_the_lowercase_keys(client):
    made = sign_up(client, 'Ahmed_Test', 'Ahmed.Test@Example.COM')

    assert made.status_code == 201, made.get_json()
    assert made.get_json()['email_verified'] is False

    row = main.mongo.db.users.find_one({'username_lc': 'ahmed_test'})
    assert row is not None
    assert row['username'] == 'Ahmed_Test'
    assert row['email'] == 'Ahmed.Test@Example.COM'
    assert row['username_lc'] == 'ahmed_test'
    assert row['email_lc'] == 'ahmed.test@example.com'


def test_every_casing_of_the_username_signs_in(client):
    sign_up(client, 'Ahmed', 'ahmed@example.com')

    for typed in ('ahmed', 'AHMED', 'Ahmed', 'aHmEd'):
        signed = sign_in(client, username=typed, password='secret123')

        assert signed.status_code == 200, (typed, signed.get_json())
        # The account answers with the name it was created with.
        assert signed.get_json()['username'] == 'Ahmed'
        assert signed.get_json()['token']


def test_the_email_signs_in_whatever_its_case(client):
    sign_up(client, 'sara_x', 'Sara.X@Example.com')

    for typed in ('sara.x@example.com', 'SARA.X@EXAMPLE.COM',
                  'Sara.X@Example.com'):
        signed = sign_in(client, email=typed, password='secret123')

        assert signed.status_code == 200, (typed, signed.get_json())


def test_an_account_made_before_the_keys_existed_still_signs_in(client):
    # A row written before the lowercase keys existed: no `_lc` fields at all.
    make_user('Legacy_User', email='Legacy@Example.com')
    assert main.mongo.db.users.find_one({'username_lc': 'legacy_user'}) is None

    by_name = sign_in(client, username='legacy_user', password='secret123')

    assert by_name.status_code == 200, by_name.get_json()
    assert by_name.get_json()['username'] == 'Legacy_User'

    # The first lookup that needed it wrote the keys, so the next one is indexed.
    row = main.mongo.db.users.find_one({'username': 'Legacy_User'})
    assert row['username_lc'] == 'legacy_user'
    assert row['email_lc'] == 'legacy@example.com'

    by_email = sign_in(client, email='legacy@example.com', password='secret123')
    assert by_email.status_code == 200, by_email.get_json()


def test_the_backfill_gives_old_rows_their_keys(client):
    make_user('Old_One', email='Old.One@Example.com')
    make_user('old_two', email='old.two@example.com')

    assert main.backfill_identity_keys() == 2

    rows = {row['username']: row for row in main.mongo.db.users.find({})}
    assert rows['Old_One']['username_lc'] == 'old_one'
    assert rows['Old_One']['email_lc'] == 'old.one@example.com'
    assert rows['old_two']['username_lc'] == 'old_two'

    # Running it again changes nothing.
    assert main.backfill_identity_keys() == 0


def test_the_backfill_leaves_a_case_clash_alone(client):
    # Two rows differing only in case, which the app no longer creates: the
    # first keeps the key and the other stays reachable by its email.
    make_user('Twin', email='twin.one@example.com')
    make_user('twin', email='twin.two@example.com')

    main.backfill_identity_keys()

    taken = main.mongo.db.users.find_one({'username': 'Twin'})
    other = main.mongo.db.users.find_one({'username': 'twin'})

    assert taken['username_lc'] == 'twin'
    assert 'username_lc' not in other
    assert other['email_lc'] == 'twin.two@example.com'

    signed = sign_in(client, email='twin.two@example.com', password='secret123')
    assert signed.status_code == 200, signed.get_json()


def test_a_second_sign_up_differing_only_in_case_is_refused(client):
    sign_up(client, 'Omar', 'omar@example.com')

    again = sign_up(client, 'OMAR', 'OMAR@EXAMPLE.COM')

    assert again.status_code == 409
    assert main.mongo.db.users.count_documents({}) == 1


def test_the_wrong_password_is_still_refused(client):
    sign_up(client, 'nour', 'nour@example.com')

    refused = sign_in(client, username='NOUR', password='not-it')

    assert refused.status_code == 401
    assert refused.get_json()['message'] == 'Invalid credentials'


def test_a_group_invite_finds_the_member_whatever_the_case(client):
    owner = make_user('group_owner')
    make_user('Guest_User')

    room_id = 'room_case_invite'
    main.mongo.db.custom_rooms.insert_one({
        'room_id': room_id,
        'room_name': 'Cairo notes',
        'creator': owner['username'],
        'members': [owner['username']],
        'created_at': main.utc_now(),
    })

    invited = client.post('/api/community/groups/%s/invite' % room_id,
                          json={'username': 'guest_user'},
                          headers=auth(owner))

    assert invited.status_code == 201, invited.get_json()

    # The owner typed in another case is still the owner, not a stranger.
    again = client.post('/api/community/groups/%s/invite' % room_id,
                        json={'username': 'GROUP_OWNER'},
                        headers=auth(owner))

    assert again.status_code == 409, again.get_json()
    assert again.get_json()['code'] == 'already_member'


def test_a_member_profile_is_found_whatever_the_case(client):
    make_user('Profile_Owner')
    reader = make_user('profile_reader')

    found = client.get('/api/profile/PROFILE_OWNER', headers=auth(reader))

    assert found.status_code == 200, found.get_json()
    assert found.get_json()['profile']['username'] == 'Profile_Owner'
