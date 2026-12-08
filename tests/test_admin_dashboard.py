"""The admin dashboard: analytics, games, groups, stories and the AI switches.

Every route here answers an admin and refuses a member, and every change is
read back through the route that uses it, so a tab is never just a button.
"""

from conftest import auth, main, make_user


def admin(name='boss'):
    return make_user(name, role='admin')


def test_a_member_cannot_open_any_dashboard_route(client):
    mona = make_user('mona')

    for path in ('/api/admin/analytics', '/api/admin/games', '/api/admin/groups',
                 '/api/admin/stories', '/api/admin/ai'):
        assert client.get(path, headers=auth(mona)).status_code == 403, path

    assert client.post('/api/admin/games/rules',
                       json={'points_per_correct': 20},
                       headers=auth(mona)).status_code == 403
    assert client.post('/api/admin/ai', json={'enabled': False},
                       headers=auth(mona)).status_code == 403
    assert client.post('/api/admin/groups/r1/closed', json={'closed': True},
                       headers=auth(mona)).status_code == 403


def test_analytics_counts_the_rows_that_exist(client):
    boss = admin()
    mona = make_user('mona')

    main.mongo.db.community_posts.insert_one({
        "username": 'mona', "kind": 'post', "body": 'a post',
        "created_at": main.utc_now()
    })
    main.mongo.db.community_posts.insert_one({
        "username": 'mona', "kind": 'story', "body": 'a story',
        "created_at": main.utc_now()
    })
    main.mongo.db.community_messages.insert_one({
        "username": 'mona', "room": 'global_group', "message": 'hello',
        "created_at": main.utc_now()
    })
    main.mongo.db[main.REPORTS_COLLECTION].insert_one({
        "status": 'open', "target_type": 'post', "target_id": 'x',
        "reporter": 'mona', "reason": 'spam', "created_at": main.utc_now()
    })

    body = client.get('/api/admin/analytics', headers=auth(boss)).get_json()

    assert body['status'] == 'success'
    assert body['content']['posts'] == 1
    assert body['content']['stories'] == 1
    assert body['content']['messages'] == 1
    assert body['users']['total'] == 2
    assert body['users']['active_today'] == 1
    assert body['users']['admins'] == 1
    assert body['moderation']['reports_open'] == 1


def test_the_panel_reads_the_bank_and_the_rules(client):
    boss = admin()

    body = client.get('/api/admin/games', headers=auth(boss)).get_json()

    assert body['rules'] == {'points_per_correct': 10, 'questions_per_round': 5}
    guess = [game for game in body['games'] if game['game'] == 'guess_the_place'][0]
    assert guess['custom'] is False
    assert len(guess['questions']) == 10
    assert 'answer' in guess['questions'][0]


def test_the_rules_reach_the_round_that_is_played(client):
    boss = admin()
    mona = make_user('mona')

    saved = client.post('/api/admin/games/rules',
                        json={'points_per_correct': 25, 'questions_per_round': 3},
                        headers=auth(boss))

    assert saved.status_code == 200
    assert saved.get_json()['rules'] == {'points_per_correct': 25, 'questions_per_round': 3}

    listed = client.get('/api/community/games', headers=auth(mona)).get_json()
    assert all(game['questions'] == 3 for game in listed['games'])
    assert all(game['points_per_correct'] == 25 for game in listed['games'])

    key = main.game_round_questions('guess_the_place', main.quiz_day())
    played = client.post('/api/community/games/guess_the_place/answer',
                         json={'answers': [question['answer'] for question in key]},
                         headers=auth(mona))

    assert played.status_code == 201, played.get_json()
    assert played.get_json()['total'] == 3
    assert played.get_json()['points'] == 75


def test_a_rule_outside_its_range_is_refused(client):
    boss = admin()

    for payload, field in (({'points_per_correct': 0}, 'points_per_correct'),
                           ({'questions_per_round': 99}, 'questions_per_round'),
                           ({'points_per_correct': 'ten'}, 'points_per_correct')):
        answer = client.post('/api/admin/games/rules', json=payload, headers=auth(boss))
        assert answer.status_code == 400, payload
        assert answer.get_json()['field'] == field


def test_a_new_question_joins_the_bank_and_can_be_taken_out(client):
    boss = admin()

    added = client.post('/api/admin/games/guess_the_place/questions',
                        json={'question': 'I am the red granite obelisk still standing in Luxor.',
                              'options': ['Karnak', 'Luxor Temple', 'Edfu', 'Philae'],
                              'answer': 1},
                        headers=auth(boss))

    assert added.status_code == 200, added.get_json()
    assert added.get_json()['count'] == 11
    assert main.mongo.db[main.GAME_QUESTIONS_COLLECTION].count_documents(
        {'game': 'guess_the_place'}) == 11

    removed = client.post('/api/admin/games/guess_the_place/questions/0/remove',
                          headers=auth(boss))

    assert removed.status_code == 200
    rows = list(main.mongo.db[main.GAME_QUESTIONS_COLLECTION]
                .find({'game': 'guess_the_place'}).sort([('position', 1)]))
    assert [row['position'] for row in rows] == list(range(10))

    reset = client.post('/api/admin/games/guess_the_place/reset', headers=auth(boss))

    assert reset.status_code == 200
    assert len(reset.get_json()['questions']) == 10
    assert main.mongo.db[main.GAME_QUESTIONS_COLLECTION].count_documents(
        {'game': 'guess_the_place'}) == 0


def test_a_question_with_one_option_is_refused(client):
    boss = admin()

    for payload in ({'question': 'Only one choice here', 'options': ['solo'], 'answer': 0},
                    {'question': 'Duplicated options here', 'options': ['a', 'a'], 'answer': 0},
                    {'question': 'Answer outside the list', 'options': ['a', 'b'], 'answer': 5},
                    {'question': 'ok text', 'options': ['a', 'b'], 'answer': True}):
        answer = client.post('/api/admin/games/guess_the_place/questions',
                             json=payload, headers=auth(boss))
        assert answer.status_code == 400, payload


def test_closing_a_group_stops_new_members(client):
    boss = admin()
    mona = make_user('mona')
    other = make_user('other')
    third = make_user('third')

    main.mongo.db.custom_rooms.insert_one({
        "room_id": 'r1', "room_name": 'Cairo walkers', "creator": 'mona',
        "kind": "group",
        "members": ['mona'], "is_public": True, "privacy": 'open',
        "created_at": main.utc_now()
    })

    assert client.post('/api/community/groups/r1/join',
                       headers=auth(other)).status_code == 200

    closed = client.post('/api/admin/groups/r1/closed',
                         json={'closed': True}, headers=auth(boss))

    assert closed.status_code == 200
    assert client.post('/api/community/groups/r1/join',
                       headers=auth(third)).status_code == 403

    listed = client.get('/api/admin/groups', headers=auth(boss)).get_json()
    assert listed['groups'][0]['closed'] is True
    assert listed['groups'][0]['member_count'] == 2

    reopened = client.post('/api/admin/groups/r1/closed',
                           json={'closed': False}, headers=auth(boss))

    assert reopened.status_code == 200
    assert client.post('/api/community/groups/r1/join',
                       headers=auth(third)).status_code == 200


def test_a_group_moderator_is_added_and_removed(client):
    boss = admin()
    mona = make_user('mona')
    guide = make_user('guide')

    main.mongo.db.custom_rooms.insert_one({
        "room_id": 'r2', "room_name": 'Aswan', "creator": 'mona',
        "members": ['mona'], "privacy": 'open', "created_at": main.utc_now()
    })

    added = client.post('/api/admin/groups/r2/moderator',
                        json={'username': 'guide'}, headers=auth(boss))

    assert added.status_code == 200
    assert added.get_json()['moderators'] == ['guide']

    missing = client.post('/api/admin/groups/r2/moderator',
                          json={'username': 'nobody'}, headers=auth(boss))
    assert missing.status_code == 404

    removed = client.delete('/api/admin/groups/r2/moderator',
                            json={'username': 'guide'}, headers=auth(boss))

    assert removed.status_code == 200
    assert removed.get_json()['moderators'] == []


def test_the_story_list_shows_stories_only(client):
    boss = admin()

    main.mongo.db.community_posts.insert_one({
        "username": 'mona', "kind": 'story', "body": 'Sunset over the Nile',
        "created_at": main.utc_now()
    })
    main.mongo.db.community_posts.insert_one({
        "username": 'mona', "kind": 'post', "body": 'A long post',
        "created_at": main.utc_now()
    })

    body = client.get('/api/admin/stories', headers=auth(boss)).get_json()

    assert body['count'] == 1
    assert body['stories'][0]['body'] == 'Sunset over the Nile'


def test_the_ai_switch_really_stops_the_assistant(client):
    boss = admin()
    mona = make_user('mona')

    off = client.post('/api/admin/ai',
                      json={'enabled': False,
                            'fallback_message': 'Paused for maintenance.'},
                      headers=auth(boss))

    assert off.status_code == 200

    refused = client.post('/api/ai/chat',
                          json={'messages': [{'role': 'user', 'content': 'hi'}]},
                          headers=auth(mona))

    assert refused.status_code == 503
    assert refused.get_json()['error']['message'] == 'Paused for maintenance.'

    one_feature = client.post('/api/admin/ai',
                              json={'enabled': True, 'features': {'chat': False}},
                              headers=auth(boss))

    assert one_feature.status_code == 200

    still_refused = client.post('/api/ai/chat',
                                json={'messages': [{'role': 'user', 'content': 'hi'}]},
                                headers=auth(mona))

    assert still_refused.status_code == 503

    read = client.get('/api/admin/ai', headers=auth(boss)).get_json()

    assert read['enabled'] is True
    assert read['features']['chat'] is False
    assert read['features']['places'] is True
    assert read['usage']['day'] == main.quiz_day()


def test_a_bad_ai_setting_is_refused(client):
    boss = admin()

    for payload, field in (({'enabled': 'yes'}, 'enabled'),
                           ({'features': {'nope': True}}, 'features'),
                           ({'daily_limit': -5}, 'daily_limit'),
                           ({'fallback_message': '  '}, 'fallback_message')):
        answer = client.post('/api/admin/ai', json=payload, headers=auth(boss))
        assert answer.status_code == 400, payload
        assert answer.get_json()['field'] == field
