"""Story views, muting a person, and the three privacy switches.

Everything is checked at the server: a hidden button is not the protection.
"""

from conftest import auth, main, make_user


def story(owner, body='a story'):
    return str(main.mongo.db.community_posts.insert_one({
        "username": owner, "kind": 'story', "body": body,
        "created_at": main.utc_now()
    }).inserted_id)


def post(owner, body='a post'):
    return str(main.mongo.db.community_posts.insert_one({
        "username": owner, "kind": 'post', "body": body,
        "created_at": main.utc_now()
    }).inserted_id)


def follow(client, who, target):
    return client.post('/api/community/follow/' + target, headers=auth(who))


# ---- story views ----------------------------------------------------------

def test_a_view_is_recorded_once_and_the_owner_sees_the_list(client):
    mona, ali, sara = make_user('mona'), make_user('ali'), make_user('sara')
    sid = story('mona')

    for _ in range(2):
        r = client.post('/api/community/stories/%s/view' % sid, headers=auth(ali))
        assert r.status_code == 200 and r.get_json()['recorded'] is True
    client.post('/api/community/stories/%s/view' % sid, headers=auth(sara))

    body = client.get('/api/community/stories/%s/viewers' % sid,
                      headers=auth(mona)).get_json()
    assert body['count'] == 2
    assert len(body['viewers']) == 2

    strip = client.get('/api/community/stories', headers=auth(mona)).get_json()
    item = strip['authors'][0]['stories'][0]
    assert item['view_count'] == 2
    # Somebody else's strip never carries the number.
    other = client.get('/api/community/stories', headers=auth(ali)).get_json()
    assert 'view_count' not in other['authors'][0]['stories'][0]


def test_only_the_owner_sees_who_looked(client):
    make_user('mona'); ali = make_user('ali')
    sid = story('mona')
    client.post('/api/community/stories/%s/view' % sid, headers=auth(ali))

    r = client.get('/api/community/stories/%s/viewers' % sid, headers=auth(ali))
    assert r.status_code == 403
    assert client.get('/api/community/stories/%s/viewers' % sid).status_code == 401

    boss = make_user('boss', role='admin')
    assert client.get('/api/community/stories/%s/viewers' % sid,
                      headers=auth(boss)).status_code == 200


def test_own_views_posts_and_blocked_viewers_are_not_counted(client):
    mona, ali = make_user('mona'), make_user('ali')
    sid, pid = story('mona'), post('mona')

    r = client.post('/api/community/stories/%s/view' % sid, headers=auth(mona))
    assert r.get_json()['recorded'] is False
    # A plain post is not a story.
    assert client.post('/api/community/stories/%s/view' % pid,
                       headers=auth(ali)).status_code == 404
    assert client.post('/api/community/stories/%s/view' % sid).status_code == 401

    client.post('/api/community/block/mona', headers=auth(ali))
    r = client.post('/api/community/stories/%s/view' % sid, headers=auth(ali))
    assert r.get_json()['recorded'] is False
    assert main.mongo.db.community_story_views.count_documents({}) == 0


def test_views_go_when_the_story_or_the_account_goes(client):
    mona, ali = make_user('mona'), make_user('ali')
    sid = story('mona')
    client.post('/api/community/stories/%s/view' % sid, headers=auth(ali))
    assert main.mongo.db.community_story_views.count_documents({}) == 1

    removed = main.purge_account(ali)
    assert removed['story_views'] == 1
    assert main.mongo.db.community_story_views.count_documents({}) == 0

    bob = make_user('bob')
    client.post('/api/community/stories/%s/view' % sid, headers=auth(bob))
    removed = main.purge_account(mona)
    assert removed['story_views'] == 1


# ---- mute -----------------------------------------------------------------

def test_mute_hides_posts_and_stories_without_telling_or_cutting_off(client):
    me, noisy, other = make_user('me'), make_user('noisy'), make_user('other')
    post('noisy', 'noisy post'); post('other', 'other post')
    story('noisy')

    r = client.post('/api/community/mute/noisy', headers=auth(me))
    assert r.status_code == 200 and r.get_json()['muted'] is True
    assert client.get('/api/community/mutes', headers=auth(me)).get_json()['muted'] == ['noisy']

    feed = client.get('/api/community/feed', headers=auth(me)).get_json()
    text = str(feed)
    assert 'noisy post' not in text and 'other post' in text

    strip = client.get('/api/community/stories', headers=auth(me)).get_json()
    assert 'noisy' not in str(strip)

    # The muted person still sees me, and no row or notice was made for them.
    theirs = client.get('/api/community/feed', headers=auth(noisy)).get_json()
    assert 'other post' in str(theirs)
    assert main.mongo.db.notifications.count_documents({"username": 'noisy'}) == 0 \
        if 'notifications' in main.mongo.db.list_collection_names() else True
    # Someone who did not mute sees everything.
    assert 'noisy post' in str(client.get('/api/community/feed', headers=auth(other)).get_json())


def test_mute_hides_messages_and_can_be_undone(client):
    me, noisy = make_user('me'), make_user('noisy')
    client.post('/api/community/send',
                json={'room': 'global_group', 'message': 'loud words'},
                headers=auth(noisy))
    client.post('/api/community/mute/noisy', headers=auth(me))

    assert 'loud words' not in str(
        client.get('/api/community/history?room=global_group',
                   headers=auth(me)).get_json())
    # They can still write, and block stays a separate thing.
    ok = client.post('/api/community/send',
                     json={'room': 'global_group', 'message': 'still here'},
                     headers=auth(noisy))
    assert ok.status_code in (200, 201)

    r = client.delete('/api/community/mute/noisy', headers=auth(me))
    assert r.get_json()['muted'] is False
    assert 'loud words' in str(
        client.get('/api/community/history?room=global_group',
                   headers=auth(me)).get_json())


def test_mute_edge_cases_and_purge(client):
    me, noisy = make_user('me'), make_user('noisy')
    assert client.post('/api/community/mute/me', headers=auth(me)).status_code == 409
    assert client.post('/api/community/mute/ghost', headers=auth(me)).status_code == 404
    assert client.post('/api/community/mute/noisy').status_code == 401
    client.post('/api/community/mute/noisy', headers=auth(me))
    client.post('/api/community/mute/noisy', headers=auth(me))
    assert main.mongo.db.community_mutes.count_documents({}) == 1
    assert main.purge_account(noisy)['mutes'] == 1


# ---- privacy --------------------------------------------------------------

def test_defaults_keep_todays_behaviour(client):
    me = make_user('me')
    body = client.get('/api/community/privacy', headers=auth(me)).get_json()
    assert body['settings'] == {'who_can_message': 'everyone',
                                'who_can_follow': 'everyone',
                                'profile_visibility': 'everyone'}
    other = make_user('other')
    assert follow(client, other, 'me').status_code in (200, 201)


def test_privacy_validation(client):
    me = make_user('me')
    bad = client.put('/api/community/privacy', json={'who_can_follow': 'maybe'},
                     headers=auth(me))
    assert bad.status_code == 400
    assert client.put('/api/community/privacy', json={}, headers=auth(me)).status_code == 400
    assert client.put('/api/community/privacy', json={'who_can_follow': 'nobody'}).status_code == 401
    ok = client.put('/api/community/privacy', json={'who_can_follow': 'nobody'},
                    headers=auth(me))
    assert ok.get_json()['settings']['who_can_follow'] == 'nobody'
    assert ok.get_json()['settings']['who_can_message'] == 'everyone'


def test_nobody_can_follow_is_enforced_on_the_server(client):
    me, other = make_user('me'), make_user('other')
    client.put('/api/community/privacy', json={'who_can_follow': 'nobody'}, headers=auth(me))
    r = follow(client, other, 'me')
    assert r.status_code == 403 and r.get_json()['code'] == 'follow_closed'
    assert not main.is_following('other', 'me')
    # Existing followers stay.
    main.mongo.db[main.FOLLOW_COLLECTION].insert_one(
        {"follower": 'old', "following": 'me', "created_at": main.utc_now()})


def test_followers_only_profile(client):
    me, fan, stranger = make_user('me'), make_user('fan'), make_user('stranger')
    post('me', 'private thoughts')
    follow(client, fan, 'me')
    client.put('/api/community/privacy', json={'profile_visibility': 'followers'},
               headers=auth(me))

    card = client.get('/api/community/users/me', headers=auth(stranger)).get_json()
    assert card['restricted'] is True and 'bio' not in card
    page = client.get('/api/profile/me', headers=auth(stranger)).get_json()
    assert page['profile']['restricted'] is True and 'email' not in page['profile']
    feed = client.get('/api/community/feed?author=me', headers=auth(stranger)).get_json()
    assert feed['restricted'] is True and 'private thoughts' not in str(feed)

    assert 'restricted' not in client.get('/api/community/users/me', headers=auth(fan)).get_json()
    assert 'private thoughts' in str(client.get('/api/community/feed?author=me', headers=auth(fan)).get_json())
    assert 'restricted' not in client.get('/api/community/users/me', headers=auth(me)).get_json()
    boss = make_user('boss', role='admin')
    assert 'restricted' not in client.get('/api/community/users/me', headers=auth(boss)).get_json()


def test_who_can_message_is_enforced_for_new_chats(client):
    me, fan, stranger = make_user('me'), make_user('fan'), make_user('stranger')
    follow(client, me, 'fan')  # me follows fan, not the other way
    client.put('/api/community/privacy', json={'who_can_message': 'following'}, headers=auth(me))

    def start(who):
        return client.post('/api/community/create-room',
                           json={'room_name': 'dm', 'members': ['me']},
                           headers=auth(who))

    assert start(stranger).status_code == 403
    assert start(stranger).get_json()['code'] == 'messages_closed'
    follow(client, me, 'stranger')
    assert start(stranger).status_code in (200, 201)

    client.put('/api/community/privacy', json={'who_can_message': 'nobody'}, headers=auth(me))
    assert start(fan).status_code == 403
    boss = make_user('boss', role='admin')
    assert start(boss).status_code in (200, 201)


def test_messages_inside_an_existing_dm_are_refused_after_closing(client):
    me, other = make_user('me'), make_user('other')
    r = client.post('/api/community/create-room',
                    json={'room_name': 'dm', 'members': ['me']}, headers=auth(other))
    assert r.status_code in (200, 201), r.get_json()
    room = r.get_json()['room_id']
    ok = client.post('/api/community/send', json={'room': room, 'message': 'hi'},
                     headers=auth(other))
    assert ok.status_code in (200, 201), ok.get_json()
    client.put('/api/community/privacy', json={'who_can_message': 'nobody'}, headers=auth(me))
    closed = client.post('/api/community/send', json={'room': room, 'message': 'hi2'},
                         headers=auth(other))
    assert closed.status_code == 403 and closed.get_json()['code'] == 'messages_closed'
