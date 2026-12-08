"""Badges are earned by a count, and the day is kept.

The catalogue is the rule: each badge names one count and the number that
earns it. Nothing is handed out by hand, a badge is never taken back when the
count falls, and the profile reads the whole catalogue so a person can see how
far the next one is.
"""

from conftest import auth, main, make_user


def badges(client, user, name=None):
    target = name or user['username']

    return client.get('/api/community/badges/' + target, headers=auth(user)).get_json()


def earned(client, user, name=None):
    body = badges(client, user, name)

    return [row['badge'] for row in body['badges'] if row['earned']]


def write(client, user, body='A note from the road'):
    return client.post('/api/community/posts',
                       json={"kind": "post", "body": body},
                       headers=auth(user))


def staff(name='staffer'):
    return make_user(name, role='admin')


def test_a_new_account_has_the_whole_catalogue_and_none_of_it(client):
    user = make_user('nour')

    body = badges(client, user)

    assert body['status'] == 'success'
    assert len(body['badges']) == len(main.BADGE_CATALOGUE)
    assert body['count'] == 0
    assert all(row['earned'] is False for row in body['badges'])
    assert [row['badge'] for row in body['badges']] == list(main.BADGE_IDS)


def test_the_first_post_earns_its_badge_with_a_date(client):
    user = make_user('nour')

    write(client, user)

    body = badges(client, user)
    row = [item for item in body['badges'] if item['badge'] == 'first_post'][0]

    assert row['earned'] is True
    assert row['earned_at']
    assert body['count'] == 1


def test_a_badge_is_recorded_once(client):
    user = make_user('nour')

    write(client, user)
    first = [row for row in badges(client, user)['badges'] if row['badge'] == 'first_post'][0]

    write(client, user, 'Another note')
    second = [row for row in badges(client, user)['badges'] if row['badge'] == 'first_post'][0]

    assert first['earned_at'] == second['earned_at']
    assert main.mongo.db[main.BADGE_COLLECTION].count_documents(
        {"username": 'nour', "badge": 'first_post'}
    ) == 1


def test_the_progress_shows_how_far_the_next_badge_is(client):
    user = make_user('nour')

    write(client, user)

    row = [item for item in badges(client, user)['badges'] if item['badge'] == 'prolific'][0]

    assert row['metric'] == 'posts'
    assert row['threshold'] == 25
    assert row['progress'] == 1
    assert row['earned'] is False


def test_a_high_count_earns_the_hard_badge(client):
    user = make_user('nour')

    for number in range(25):
        main.mongo.db.community_posts.insert_one({
            "username": "nour",
            "kind": "post",
            "body": "Note %d" % number,
            "created_at": main.utc_now(),
            "hidden": False
        })

    main.refresh_badges('nour', announce=False)

    assert 'prolific' in earned(client, user)


def test_each_count_feeds_its_own_badge(client):
    user = make_user('nour')

    main.mongo.db.community_post_comments.insert_one(
        {"username": "nour", "post_id": "p", "body": "Nice"}
    )
    main.mongo.db[main.QUIZ_ANSWERS_COLLECTION].insert_one(
        {"username": "nour", "quiz_id": "q1", "correct": True}
    )
    main.mongo.db[main.CONTESTS_COLLECTION].insert_one(
        {"contest_id": "c1", "winner": "nour"}
    )

    main.refresh_badges('nour', announce=False)

    body = badges(client, user)

    progress = {row['metric']: row['progress'] for row in body['badges']}

    assert progress['comments'] == 1
    assert progress['quiz_answers'] == 1
    assert progress['contest_wins'] == 1
    assert 'champion' in earned(client, user)


def test_a_badge_is_not_taken_back_when_the_posts_go(client):
    user = make_user('nour')

    write(client, user)

    main.mongo.db.community_posts.delete_many({"username": "nour"})

    assert 'first_post' in earned(client, user)


def test_badges_belong_to_one_account(client):
    writer = make_user('nour')
    other = make_user('hoda')

    write(client, writer)

    assert earned(client, other, 'hoda') == []
    assert 'first_post' in earned(client, other, 'nour')


def test_a_missing_account_is_a_404(client):
    user = make_user('nour')

    assert client.get('/api/community/badges/nobody',
                      headers=auth(user)).status_code == 404


def test_the_admin_catalogue_counts_holders(client):
    user = make_user('nour')
    admin = staff()

    write(client, user)

    body = client.get('/api/admin/badges', headers=auth(admin)).get_json()

    rows = {row['badge']: row for row in body['badges']}

    assert rows['first_post']['awarded'] == 1
    assert rows['prolific']['awarded'] == 0
    assert rows['prolific']['threshold'] == 25


def test_only_staff_read_the_admin_catalogue(client):
    user = make_user('nour')

    assert client.get('/api/admin/badges', headers=auth(user)).status_code == 403


def test_a_badge_does_not_double_the_notification(client):
    # The post already tells whoever needs to know; a badge on the profile is
    # a record, not a second alert for the same write.
    user = make_user('nour')

    write(client, user)

    rows = client.get('/api/community/notifications',
                      headers=auth(user)).get_json()['data']

    assert rows == []
    assert 'first_post' in earned(client, user)


def test_purging_an_account_removes_its_badges(client):
    user = make_user('nour')

    write(client, user)

    assert main.mongo.db[main.BADGE_COLLECTION].count_documents({"username": "nour"}) == 1

    removed = main.purge_account(user)

    assert removed['badges'] == 1
    assert main.mongo.db[main.BADGE_COLLECTION].count_documents({"username": "nour"}) == 0
