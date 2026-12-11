"""Premium: four limits the server enforces, and the grant that lifts them.

The paywall lives here, not in the page. A free account is refused with one
shape - 403, `code: premium_required`, the feature and the limit - and the
site only explains it. An account on Premium passes, except where Premium has
an allowance of its own, which answers `daily_limit` instead of asking for an
upgrade nobody can buy.
"""

import pytest

from conftest import auth, main, make_user


def make_premium(username, days=None):
    """An account on Premium, granted the way the admin route grants it."""
    user = make_user(username)

    main.mongo.db.users.update_one(
        {'username': username},
        {'$set': {
            'tier': 'premium',
            'tier_since': main.utc_now(),
            'tier_source': 'manual',
            'tier_ends_at': main.utc_now() + main.timedelta(days=days)
            if days else None
        }}
    )

    return user


def save_plan(client, user, days=3, title='Aswan'):
    return client.post(
        '/api/plans',
        json={
            'title': title,
            'request': {'city': 'Aswan', 'days': days},
            'plan': {'days': [{'day': 1}]}
        },
        headers=auth(user)
    )


def post_story(client, user, body='nile at dusk'):
    return client.post(
        '/api/community/posts',
        json={'kind': 'story', 'body': body},
        headers=auth(user)
    )


@pytest.fixture()
def forward_ok(monkeypatch):
    """The assistant itself is not under test here: only its door is."""
    def forward(route):
        return {'status': 'success', 'route': route}, 200

    monkeypatch.setattr(main, 'ai_forward', forward)


def chat(client, user):
    # The per-IP burst limit is ten a minute, which is the door in front of
    # the account allowance; clearing it here is the test standing in for
    # time passing between messages.
    main.AI_RATE_BUCKETS.clear()

    return client.post(
        '/api/ai/chat',
        json={'messages': [{'role': 'user', 'content': 'where to eat in aswan'}]},
        headers=auth(user)
    )


# --------------------------------------------------------------- saved plans

def test_a_free_account_saves_three_plans_and_is_refused_the_fourth(client):
    user = make_user('free_planner')

    for index in range(3):
        saved = save_plan(client, user, title='plan %d' % index)
        assert saved.status_code == 201, saved.get_json()

    refused = save_plan(client, user, title='one too many')

    assert refused.status_code == 403
    body = refused.get_json()
    assert body['code'] == 'premium_required'
    assert body['feature'] == 'saved_plans'
    assert body['limit'] == 3


def test_premium_saves_past_the_third_plan(client):
    user = make_premium('premium_planner')

    for index in range(5):
        saved = save_plan(client, user, title='plan %d' % index)
        assert saved.status_code == 201, saved.get_json()


def test_the_refusal_keeps_the_saved_plans_where_they_were(client):
    user = make_user('keeper')

    for index in range(3):
        save_plan(client, user, title='plan %d' % index)

    save_plan(client, user, title='refused')

    listed = client.get('/api/plans', headers=auth(user))

    assert listed.status_code == 200
    assert listed.get_json()['count'] == 3


# ------------------------------------------------------------------ plan days

def test_a_free_plan_longer_than_five_days_is_refused(client):
    user = make_user('short_trip')

    refused = save_plan(client, user, days=6)

    assert refused.status_code == 403
    body = refused.get_json()
    assert body['code'] == 'premium_required'
    assert body['feature'] == 'plan_days'
    assert body['limit'] == 5


def test_five_days_is_still_free(client):
    user = make_user('five_days')

    assert save_plan(client, user, days=5).status_code == 201


def test_premium_saves_a_ten_day_plan(client):
    user = make_premium('long_trip')

    assert save_plan(client, user, days=10).status_code == 201


def test_premium_stops_at_fourteen_days(client):
    user = make_premium('very_long_trip')

    refused = save_plan(client, user, days=15)

    assert refused.status_code == 403
    body = refused.get_json()
    assert body['feature'] == 'plan_days'
    assert body['limit'] == 14
    # Premium is the top tier, so this is the end of the plan, not a wall an
    # upgrade would take down.
    assert body['code'] == 'limit_reached'


def test_a_free_account_over_the_day_cap_is_still_offered_the_upgrade(client):
    user = make_user('short_trip_again')

    refused = save_plan(client, user, days=6)

    assert refused.get_json()['code'] == 'premium_required'
    assert refused.get_json()['limit'] == 5


def test_premium_stories_keep_the_daily_code(client):
    user = make_premium('story_cap')

    for index in range(3):
        assert post_story(client, user, body='s%d' % index).status_code == 201

    refused = post_story(client, user, body='fourth')

    assert refused.status_code == 429
    assert refused.get_json()['code'] == 'daily_limit'
    assert refused.get_json()['limit'] == 3


def test_the_day_cap_also_holds_when_a_saved_plan_is_updated(client):
    user = make_user('editor')

    saved = save_plan(client, user, days=3)
    plan_id = saved.get_json()['data']['plan_id']

    refused = client.put(
        '/api/plans/%s' % plan_id,
        json={
            'title': 'Aswan',
            'request': {'city': 'Aswan', 'days': 9},
            'plan': {'days': [{'day': 1}]}
        },
        headers=auth(user)
    )

    assert refused.status_code == 403
    assert refused.get_json()['feature'] == 'plan_days'


def test_a_save_with_no_day_count_is_left_alone(client):
    user = make_user('no_days')

    saved = client.post(
        '/api/plans',
        json={'title': 'notes', 'plan': 'two days by the river'},
        headers=auth(user)
    )

    assert saved.status_code == 201


# ------------------------------------------------------------------ assistant

def test_a_free_account_gets_twenty_assistant_messages_a_day(client, forward_ok):
    user = make_user('chatty')

    for _ in range(20):
        assert chat(client, user).status_code == 200

    refused = chat(client, user)

    assert refused.status_code == 403
    body = refused.get_json()
    assert body['code'] == 'premium_required'
    assert body['feature'] == 'assistant_messages'
    assert body['limit'] == 20


def test_premium_has_no_assistant_cap(client, forward_ok):
    user = make_premium('very_chatty')

    for _ in range(25):
        assert chat(client, user).status_code == 200


def test_a_visitor_with_no_account_still_gets_the_assistant(client, forward_ok):
    main.AI_RATE_BUCKETS.clear()

    response = client.post(
        '/api/ai/chat',
        json={'messages': [{'role': 'user', 'content': 'hello'}]}
    )

    assert response.status_code == 200


def test_a_visitor_with_no_account_gets_twenty_a_day(client, forward_ok):
    for _ in range(20):
        main.AI_RATE_BUCKETS.clear()

        assert client.post(
            '/api/ai/chat',
            json={'messages': [{'role': 'user', 'content': 'hello'}]}
        ).status_code == 200

    main.AI_RATE_BUCKETS.clear()

    refused = client.post(
        '/api/ai/chat',
        json={'messages': [{'role': 'user', 'content': 'again'}]}
    )

    assert refused.status_code == 429
    body = refused.get_json()
    assert body['code'] == 'daily_limit'
    assert body['feature'] == 'assistant_messages'
    assert body['limit'] == 20


def test_the_assistant_allowance_belongs_to_the_account(client, forward_ok):
    user = make_user('counted')

    for _ in range(20):
        chat(client, user)

    other = make_user('someone_else')

    assert chat(client, other).status_code == 200


# -------------------------------------------------------------------- stories

def test_a_free_account_posts_one_story_a_day(client):
    user = make_user('storyteller')

    assert post_story(client, user).status_code == 201

    refused = post_story(client, user, body='second')

    assert refused.status_code == 403
    body = refused.get_json()
    assert body['code'] == 'premium_required'
    assert body['feature'] == 'stories'
    assert body['limit'] == 1


def test_a_story_refusal_does_not_stop_a_plain_post(client):
    user = make_user('poster')

    post_story(client, user)

    posted = client.post(
        '/api/community/posts',
        json={'kind': 'post', 'title': 'a question', 'body': 'where to stay?'},
        headers=auth(user)
    )

    assert posted.status_code == 201


def test_premium_posts_three_stories_then_today_is_spent(client):
    user = make_premium('premium_storyteller')

    for index in range(3):
        posted = post_story(client, user, body='story %d' % index)
        assert posted.status_code == 201, posted.get_json()

    refused = post_story(client, user, body='fourth')

    assert refused.status_code == 429
    body = refused.get_json()
    assert body['code'] == 'daily_limit'
    assert body['feature'] == 'stories'
    assert body['limit'] == 3


# ----------------------------------------------------------------- the grant

def test_an_admin_grants_premium_and_the_wall_opens(client):
    admin = make_user('boss', role='admin')
    member = make_user('member')

    for index in range(3):
        save_plan(client, member, title='plan %d' % index)

    assert save_plan(client, member, title='blocked').status_code == 403

    granted = client.post(
        '/api/admin/users/%s/premium' % member['_id'],
        json={'reason': 'first paying family', 'days': 30},
        headers=auth(admin)
    )

    assert granted.status_code == 200, granted.get_json()
    assert granted.get_json()['tier'] == 'premium'

    assert save_plan(client, member, title='now it fits').status_code == 201

    record = main.mongo.db.premium_grants.find_one({'username': 'member'})

    assert record['granted_by'] == 'boss'
    assert record['reason'] == 'first paying family'
    assert record['ends_at'] is not None


def test_a_member_cannot_grant_premium(client):
    member = make_user('member')
    other = make_user('other')

    refused = client.post(
        '/api/admin/users/%s/premium' % other['_id'],
        json={'reason': 'please'},
        headers=auth(member)
    )

    assert refused.status_code == 404


def test_a_grant_needs_a_reason(client):
    admin = make_user('boss', role='admin')
    member = make_user('member')

    refused = client.post(
        '/api/admin/users/%s/premium' % member['_id'],
        json={},
        headers=auth(admin)
    )

    assert refused.status_code == 400
    assert refused.get_json()['field'] == 'reason'


def test_an_expired_grant_is_free_again(client):
    user = make_premium('expired', days=-1)

    refused = save_plan(client, user, days=9)

    assert refused.status_code == 403
    assert refused.get_json()['feature'] == 'plan_days'


def test_revoking_premium_puts_the_wall_back(client):
    admin = make_user('boss', role='admin')
    member = make_premium('member')

    revoked = client.post(
        '/api/admin/users/%s/premium/revoke' % member['_id'],
        json={'reason': 'chargeback'},
        headers=auth(admin)
    )

    assert revoked.status_code == 200, revoked.get_json()
    assert revoked.get_json()['tier'] == 'free'

    assert save_plan(client, member, days=9).status_code == 403


def test_the_status_route_tells_the_page_where_the_lines_are(client):
    user = make_user('curious')

    save_plan(client, user, days=3)
    post_story(client, user)

    response = client.get('/api/premium', headers=auth(user))

    assert response.status_code == 200
    body = response.get_json()
    assert body['tier'] == 'free'
    assert body['limits'] == {
        'saved_plans': 3,
        'plan_days': 5,
        'assistant_messages': 20,
        'stories': 1
    }
    assert body['used']['saved_plans'] == 1
    assert body['used']['stories'] == 1


def test_the_profile_says_which_tier_the_account_is_on(client):
    user = make_premium('shown')

    response = client.get('/api/profile', headers=auth(user))

    assert response.status_code == 200
    assert response.get_json()['profile']['tier'] == 'premium'


def test_svc_me_carries_the_tier_the_site_reads(client):
    free_user = make_user('plain')
    premium_user = make_premium('paying', days=3)

    free_me = client.get('/svc/me', headers=auth(free_user)).get_json()['user']
    paid_me = client.get('/svc/me', headers=auth(premium_user)).get_json()['user']

    assert free_me['tier'] == 'free'
    assert free_me['tier_ends_at'] is None

    assert paid_me['tier'] == 'premium'
    assert paid_me['tier_ends_at'].endswith('Z')


def test_an_expired_grant_reads_free_on_svc_me(client):
    user = make_premium('lapsed', days=-1)

    me = client.get('/svc/me', headers=auth(user)).get_json()['user']

    assert me['tier'] == 'free'


def test_the_profile_and_svc_me_agree_on_the_tier(client):
    user = make_premium('both')

    me = client.get('/svc/me', headers=auth(user)).get_json()['user']
    profile = client.get('/api/profile', headers=auth(user)).get_json()['profile']

    assert me['tier'] == profile['tier'] == 'premium'
    assert me['tier_ends_at'] == profile['tier_ends_at']
