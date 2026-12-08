"""Tags on posts, and what staff can do about one.

A tag is a word after a #. It is indexed when the post is written and again
when it is edited, it feeds the trending list and its own page, and staff can
switch one off without touching what anybody wrote.
"""

from conftest import auth, main, make_user


def write(client, user, body, kind='post'):
    return client.post('/api/community/posts',
                       json={"kind": kind, "body": body},
                       headers=auth(user))


def post_tags(client, user, body):
    data = write(client, user, body).get_json()['data']

    return data['hashtags']


def staff(name='staffer'):
    return make_user(name, role='admin')


def trending(client, user):
    body = client.get('/api/community/hashtags', headers=auth(user)).get_json()

    return [(row['tag'], row['posts']) for row in body['hashtags']]


def tag_page(client, user, tag):
    return client.get('/api/community/hashtags/' + tag, headers=auth(user))


def block(client, admin, tag, blocked=True, reason=''):
    return client.post('/api/admin/hashtags/' + tag + '/blocked',
                       json={"blocked": blocked, "reason": reason},
                       headers=auth(admin))


def test_a_post_keeps_its_tags_once_each_and_lowercased(client):
    user = make_user('nour')

    assert post_tags(client, user, 'Sailing the #Nile with #Cairo friends #Cairo') == ['nile', 'cairo']


def test_a_tag_ends_at_punctuation(client):
    user = make_user('nour')

    assert post_tags(client, user, 'Hello #cairo, and #nile. Also #aswan!') == ['cairo', 'nile', 'aswan']


def test_an_arabic_tag_works_the_same(client):
    user = make_user('nour')

    assert post_tags(client, user, 'رحلة في #اسوان النهاردة') == ['اسوان']


def test_a_post_keeps_at_most_ten_tags(client):
    user = make_user('nour')

    body = ' '.join('#tag%d' % number for number in range(15))

    assert len(post_tags(client, user, body)) == 10


def test_a_tag_needs_letters_and_digits(client):
    user = make_user('nour')

    # A bare # and a hash followed by punctuation are not tags.
    assert post_tags(client, user, 'a # on its own and #, and #! too') == []


def test_trending_counts_the_last_thirty_days(client):
    user = make_user('nour')
    other = make_user('other')

    write(client, user, 'Diving in #dahab')
    write(client, other, 'Again #dahab')
    write(client, user, 'Cycling in #cairo')

    rows = trending(client, other)

    assert rows[0] == ('dahab', 2)
    assert ('cairo', 1) in rows


def test_a_hidden_post_is_not_counted(client):
    user = make_user('nour')

    post = write(client, user, 'Something #rude').get_json()['data']

    main.mongo.db.community_posts.update_one(
        {"_id": main.safe_object_id(post['post_id'])},
        {"$set": {"hidden": True}}
    )

    assert trending(client, user) == []


def test_a_tag_page_lists_the_posts_that_carry_it(client):
    user = make_user('nour')

    wanted = write(client, user, 'Diving in #dahab').get_json()['data']['post_id']
    write(client, user, 'Cycling in #cairo')

    body = tag_page(client, user, 'dahab').get_json()

    assert body['tag'] == 'dahab'
    assert [row['post_id'] for row in body['posts']] == [wanted]


def test_a_tag_page_takes_the_hash_too(client):
    user = make_user('nour')

    write(client, user, 'Diving in #dahab')

    assert tag_page(client, user, '%23dahab').status_code == 200


def test_a_tag_page_leaves_out_a_hidden_post(client):
    owner = make_user('owner')
    reader = make_user('reader')

    post = write(client, owner, 'Diving in #dahab').get_json()['data']

    main.mongo.db.community_posts.update_one(
        {"_id": main.safe_object_id(post['post_id'])},
        {"$set": {"hidden": True}}
    )

    assert tag_page(client, reader, 'dahab').get_json()['posts'] == []
    # Its author still finds it there.
    assert len(tag_page(client, owner, 'dahab').get_json()['posts']) == 1


def test_editing_a_post_reindexes_its_tags(client):
    user = make_user('nour')

    post = write(client, user, 'Diving in #dahab').get_json()['data']

    client.put('/api/community/posts/' + post['post_id'],
                 json={"body": 'Now cycling in #cairo'},
                 headers=auth(user))

    assert tag_page(client, user, 'dahab').get_json()['posts'] == []

    after = tag_page(client, user, 'cairo').get_json()['posts']

    assert [row['post_id'] for row in after] == [post['post_id']]


def test_staff_can_switch_a_tag_off_and_back_on(client):
    user = make_user('nour')
    admin = staff()

    post = write(client, user, 'Diving in #dahab').get_json()['data']

    off = block(client, admin, 'dahab', reason='Spam wave')

    assert off.status_code == 200

    refused = tag_page(client, user, 'dahab')

    assert refused.status_code == 404
    assert refused.get_json()['code'] == 'hashtag_blocked'
    assert trending(client, user) == []

    row = main.mongo.db.community_posts.find_one(
        {"_id": main.safe_object_id(post['post_id'])}
    )

    assert row['hashtags'] == []
    # The words are exactly what he wrote.
    assert row['body'] == 'Diving in #dahab'

    back = block(client, admin, 'dahab', blocked=False)

    assert back.status_code == 200
    assert len(tag_page(client, user, 'dahab').get_json()['posts']) == 1


def test_only_staff_switch_tags_off(client):
    user = make_user('nour')

    refused = block(client, user, 'dahab')

    assert refused.status_code == 403


def test_switching_a_tag_off_needs_a_yes_or_no(client):
    admin = staff()

    missing = client.post('/api/admin/hashtags/dahab/blocked',
                          json={}, headers=auth(admin))

    assert missing.status_code == 400
    assert missing.get_json()['field'] == 'blocked'


def test_the_admin_list_says_which_tags_are_off(client):
    user = make_user('nour')
    admin = staff()

    write(client, user, 'Diving in #dahab and #cairo')

    block(client, admin, 'cairo', reason='Not a place tag')

    body = client.get('/api/admin/hashtags', headers=auth(admin)).get_json()

    rows = {row['tag']: row for row in body['hashtags']}

    assert rows['dahab']['posts'] == 1
    assert rows['dahab']['blocked'] is False
    assert rows['cairo']['blocked'] is True
    assert rows['cairo']['reason'] == 'Not a place tag'


def test_a_switch_off_is_audited(client):
    admin = staff()

    block(client, admin, 'dahab', reason='Spam wave')

    logged = main.mongo.db[main.AUDIT_COLLECTION].find_one(
        {"action": "hashtags.blocked"}
    )

    assert logged is not None
    assert logged['detail']['tag'] == 'dahab'
    assert logged['detail']['blocked'] is True


def test_an_old_post_gets_its_tags_from_the_backfill(client):
    user = make_user('nour')

    main.mongo.db.community_posts.insert_one({
        "username": "nour",
        "kind": "post",
        "title": "Old",
        "body": "Written before the index #aswan",
        "room": None,
        "created_at": main.utc_now(),
        "hidden": False
    })

    assert main.backfill_post_hashtags() == 1

    row = main.mongo.db.community_posts.find_one({"body": "Written before the index #aswan"})

    assert row['hashtags'] == ['aswan']

    # A second run finds nothing left to do.
    assert main.backfill_post_hashtags() == 0
