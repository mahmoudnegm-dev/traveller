"""Hearts on a story: one per person, told once, and gone with the story.

A story is the one place a like is a small thing, so the rules are tight: a
person either likes it or does not, the same call takes the heart back, the
owner hears about it once however many times it goes on and off, and a story
on a closed profile cannot be touched by a stranger holding its id.
"""

from datetime import timedelta

from conftest import auth, main, make_user


def new_story(client, user, title='Sunset over the Nile'):
    response = client.post(
        '/api/community/posts',
        json={'kind': 'story', 'title': title, 'body': 'A story worth a heart'},
        headers=auth(user),
    )
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()['data']['post_id']


def like(client, user, story_id):
    return client.post(
        '/api/community/stories/%s/like' % story_id,
        headers=auth(user),
    )


def notices(client, user):
    response = client.get('/api/community/notifications', headers=auth(user))
    assert response.status_code == 200, response.get_json()
    return response.get_json()['data']


def test_a_like_lands_and_the_same_call_takes_it_off(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')
    story_id = new_story(client, owner)

    first = like(client, reader, story_id)

    assert first.status_code == 200, first.get_json()
    body = first.get_json()
    assert body['ok'] is True
    assert body['liked'] is True
    assert body['count'] == 1

    second = like(client, reader, story_id)

    assert second.status_code == 200, second.get_json()
    assert second.get_json()['liked'] is False
    assert second.get_json()['count'] == 0

    assert main.mongo.db.community_story_likes.count_documents(
        {'story_id': story_id}
    ) == 0


def test_two_people_make_two_hearts(client):
    owner = make_user('story_owner')
    one = make_user('story_one')
    two = make_user('story_two')
    story_id = new_story(client, owner)

    like(client, one, story_id)
    last = like(client, two, story_id)

    assert last.get_json()['count'] == 2
    assert main.mongo.db.community_story_likes.count_documents(
        {'story_id': story_id}
    ) == 2


def test_the_owner_is_told_once_however_often_it_is_liked(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')
    story_id = new_story(client, owner)

    like(client, reader, story_id)
    like(client, reader, story_id)
    like(client, reader, story_id)

    told = [row for row in notices(client, owner) if row['kind'] == 'story_reaction']

    assert len(told) == 1
    assert told[0]['actor']['username'] == 'story_reader'
    assert told[0]['post_id'] == story_id


def test_liking_your_own_story_tells_nobody(client):
    owner = make_user('story_owner')
    story_id = new_story(client, owner)

    response = like(client, owner, story_id)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['count'] == 1
    assert notices(client, owner) == []


def test_a_story_on_a_closed_profile_is_out_of_reach(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')
    story_id = new_story(client, owner)

    main.mongo.db.users.update_one(
        {'username': 'story_owner'},
        {'$set': {'privacy_settings': {'profile_visibility': 'followers'}}},
    )

    response = like(client, reader, story_id)

    assert response.status_code == 403, response.get_json()
    assert response.get_json()['code'] == 'forbidden'
    assert main.mongo.db.community_story_likes.count_documents({}) == 0


def test_a_story_that_is_not_there_is_404(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')

    missing = like(client, reader, '64b7f0c2a1b2c3d4e5f60718')
    assert missing.status_code == 404

    nonsense = like(client, reader, 'not-an-id')
    assert nonsense.status_code == 404

    story_id = new_story(client, owner)
    deleted = client.delete('/api/community/posts/' + story_id, headers=auth(owner))
    assert deleted.status_code in (200, 204), deleted.get_json()

    gone = like(client, reader, story_id)
    assert gone.status_code == 404


def test_a_story_that_has_ended_is_404(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')
    story_id = new_story(client, owner)

    main.mongo.db.community_posts.update_one(
        {'_id': main.safe_object_id(story_id)},
        {'$set': {'expires_at': main.utc_now() - timedelta(minutes=1)}},
    )

    assert like(client, reader, story_id).status_code == 404


def test_signing_out_is_401(client):
    owner = make_user('story_owner')
    story_id = new_story(client, owner)

    response = client.post('/api/community/stories/%s/like' % story_id)

    assert response.status_code == 401


def test_the_hearts_go_when_the_story_goes(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')
    story_id = new_story(client, owner)

    like(client, reader, story_id)
    assert main.mongo.db.community_story_likes.count_documents({}) == 1

    client.delete('/api/community/posts/' + story_id, headers=auth(owner))

    assert main.mongo.db.community_story_likes.count_documents({}) == 0


def test_the_hearts_go_when_the_account_closes(client):
    owner = make_user('story_owner')
    reader = make_user('story_reader')
    story_id = new_story(client, owner)

    like(client, reader, story_id)

    response = client.delete('/api/account', headers=auth(reader))

    assert response.status_code == 200, response.get_json()
    assert main.mongo.db.community_story_likes.count_documents({}) == 0
    assert main.mongo.db.community_posts.find_one(
        {'_id': main.safe_object_id(story_id)}
    ) is not None
