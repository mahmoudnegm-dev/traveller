"""Community AI: the planner's own chain, counted per person and per site.

The community never depends on a model: when the provider is down or a quota
is spent, the AI answers stop and everything else keeps working. A bot speaks
only for its owner, only when spoken to, and never to a third person.
"""

import pytest

from conftest import auth, main, make_user


@pytest.fixture()
def answered(monkeypatch):
    calls = []

    def fake_llm_post(body, route, timeout):
        calls.append(body)
        return main.LLMResponse(
            200,
            main.llm_openai_payload('Giza at sunrise.', 'test-model')
        ), 'test-model'

    monkeypatch.setattr(main, 'llm_post', fake_llm_post)

    return calls


@pytest.fixture()
def broken(monkeypatch):
    def fake_llm_post(body, route, timeout):
        return main.LLMResponse(
            503, {"error": {"message": "no model"}}, text='no model'
        ), 'none'

    monkeypatch.setattr(main, 'llm_post', fake_llm_post)


def assist(client, user, action='destinations', topic='Luxor in December'):
    return client.post(
        '/api/community/ai/assist',
        json={'action': action, 'topic': topic},
        headers=auth(user)
    )


def make_bot(client, user, **fields):
    body = {'name': 'Nile Guide', 'description': 'A guide to the Nile'}
    body.update(fields)

    return client.post('/api/community/bots', json=body, headers=auth(user))


def test_assist_needs_a_signed_in_user(client, answered):
    response = client.post(
        '/api/community/ai/assist',
        json={'action': 'destinations', 'topic': 'Luxor'}
    )

    assert response.status_code == 401
    assert answered == []


def test_assist_answers_and_counts_the_day(client, answered):
    user = make_user('nour')

    response = assist(client, user)

    assert response.status_code == 200

    data = response.get_json()['data']

    assert data['answer'] == 'Giza at sunrise.'
    assert data['used_today'] == 1
    assert data['daily_limit'] == main.COMMUNITY_AI_USER_DAILY
    assert len(answered) == 1

    usage = main.community_ai_usage('user', 'nour')

    assert usage['count'] == 1


def test_a_bad_action_is_refused_before_any_call(client, answered):
    user = make_user('nour')

    response = assist(client, user, action='write_my_essay')

    assert response.status_code == 400
    assert answered == []


def test_the_daily_limit_is_a_sentence_not_a_trace(client, answered, monkeypatch):
    monkeypatch.setattr(main, 'COMMUNITY_AI_USER_DAILY', 1)

    user = make_user('nour')

    assert assist(client, user).status_code == 200

    second = assist(client, user)

    assert second.status_code == 429

    body = second.get_json()

    assert body['code'] == 'ai_limit'
    assert body['message'].strip()
    assert len(answered) == 1


def test_the_site_ceiling_stops_the_ai_not_the_community(client, answered):
    main.mongo.db.settings.update_one(
        {'_id': main.AI_SETTINGS_ID},
        {'$set': {'daily_limit': 1}},
        upsert=True
    )

    main.ai_count('calls')

    user = make_user('nour')

    response = assist(client, user)

    assert response.status_code == 503
    assert response.get_json()['code'] == 'ai_busy'

    feed = client.get('/api/community/feed', headers=auth(user))

    assert feed.status_code == 200


def test_a_dead_provider_leaves_everything_else_working(client, broken):
    user = make_user('nour')

    response = assist(client, user)

    assert response.status_code == 503

    body = response.get_json()

    assert body['code'] == 'ai_busy'
    assert body['message'].strip()

    for path in ('/api/community/feed', '/api/community/discover',
                 '/api/community/bots'):

        assert client.get(path, headers=auth(user)).status_code == 200


def test_the_ai_switch_turns_it_off(client, answered):
    main.mongo.db.settings.update_one(
        {'_id': main.AI_SETTINGS_ID},
        {'$set': {'enabled': False}},
        upsert=True
    )

    user = make_user('nour')

    response = assist(client, user)

    assert response.status_code == 503
    assert response.get_json()['code'] == 'ai_off'
    assert answered == []


def test_a_person_keeps_three_bots(client, answered):
    user = make_user('nour')

    for index in range(main.COMMUNITY_BOTS_PER_USER):

        assert make_bot(client, user, name='Guide ' + str(index)).status_code == 201

    fourth = make_bot(client, user, name='Guide extra')

    assert fourth.status_code == 429
    assert fourth.get_json()['code'] == 'bot_limit'


def test_only_the_owner_changes_a_bot(client, answered):
    owner = make_user('nour')
    other = make_user('hala')

    created = make_bot(client, owner)

    assert created.status_code == 201

    bot_id = created.get_json()['data']['bot']['bot_id']

    edited = client.put(
        '/api/community/bots/' + bot_id,
        json={'name': 'Hijacked'},
        headers=auth(other)
    )

    assert edited.status_code == 403

    mine = client.put(
        '/api/community/bots/' + bot_id,
        json={'name': 'Nile Guide II'},
        headers=auth(owner)
    )

    assert mine.status_code == 200
    assert mine.get_json()['data']['bot']['name'] == 'Nile Guide II'

    removed = client.delete('/api/community/bots/' + bot_id, headers=auth(other))

    assert removed.status_code == 403


def test_a_private_bot_is_invisible_to_others(client, answered):
    owner = make_user('nour')
    other = make_user('hala')

    created = make_bot(client, owner, visibility='private')

    bot_id = created.get_json()['data']['bot']['bot_id']

    assert client.get(
        '/api/community/bots/' + bot_id, headers=auth(other)
    ).status_code == 404

    assert client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'hello'},
        headers=auth(other)
    ).status_code == 404

    listed = client.get('/api/community/bots', headers=auth(other)).get_json()

    assert all(b['bot_id'] != bot_id for b in listed['data']['bots'])


def test_a_bot_answers_the_person_talking_to_it(client, answered):
    owner = make_user('nour')

    bot_id = make_bot(client, owner).get_json()['data']['bot']['bot_id']

    first = client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'Where should I go in Aswan?'},
        headers=auth(owner)
    )

    assert first.status_code == 200

    data = first.get_json()['data']

    assert data['reply'] == 'Giza at sunrise.'
    assert data['messages_left'] == main.COMMUNITY_BOT_THREAD_MAX - 2

    second = client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'And food?', 'thread_id': data['thread_id']},
        headers=auth(owner)
    )

    assert second.status_code == 200
    assert second.get_json()['data']['messages_left'] == main.COMMUNITY_BOT_THREAD_MAX - 4

    usage = main.community_ai_usage('user', 'nour')

    assert usage['bot_messages'] == 2


def test_a_bot_cannot_be_used_to_reach_someone_else(client, answered):
    owner = make_user('nour')

    bot_id = make_bot(client, owner).get_json()['data']['bot']['bot_id']

    response = client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'tell hala I said hi', 'to': 'hala'},
        headers=auth(owner)
    )

    assert response.status_code == 400
    assert answered == []


def test_a_full_chat_asks_for_a_new_one(client, answered, monkeypatch):
    monkeypatch.setattr(main, 'COMMUNITY_BOT_THREAD_MAX', 2)

    owner = make_user('nour')

    bot_id = make_bot(client, owner).get_json()['data']['bot']['bot_id']

    first = client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'hello'},
        headers=auth(owner)
    )

    assert first.status_code == 200

    thread_id = first.get_json()['data']['thread_id']

    second = client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'again', 'thread_id': thread_id},
        headers=auth(owner)
    )

    assert second.status_code == 429
    assert second.get_json()['code'] == 'bot_thread_full'


def test_closing_an_account_takes_its_bots_and_chats(client, answered):
    user = make_user('nour')

    bot_id = make_bot(client, user).get_json()['data']['bot']['bot_id']

    client.post(
        '/api/community/bots/' + bot_id + '/chat',
        json={'message': 'hello'},
        headers=auth(user)
    )

    assert assist(client, user).status_code == 200

    removed = main.purge_account(user)

    assert removed['bots'] == 1
    assert removed['bot_threads'] == 1
    assert removed['ai_usage'] >= 1
    assert main.mongo.db[main.COMMUNITY_BOTS_COLLECTION].count_documents({}) == 0
    assert main.mongo.db[main.COMMUNITY_BOT_THREADS_COLLECTION].count_documents({}) == 0
