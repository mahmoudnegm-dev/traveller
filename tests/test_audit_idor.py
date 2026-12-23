"""Cross-account access probes: objects created by one account must not be
readable or writable by another. Records a matrix to /tmp/audit_idor.json."""
import json
import os

from conftest import main, make_user, auth

OUT = []


def rec(name, got, want_ok, extra=None):
    OUT.append({'check': name, 'status': got.status_code,
                'leaked': extra, 'ok': got.status_code in want_ok})


def test_idor_matrix(client):
    a = make_user('usera')
    b = make_user('userb')
    ha, hb = auth(a), auth(b)
    now = main.utc_now()

    # --- a private post owned by A -------------------------------------
    post = main.mongo.db.community_posts.insert_one({
        'username': 'usera', 'kind': 'post', 'title': 'A hidden title',
        'body': 'A-SECRET-BODY', 'hidden': True, 'media': [],
        'created_at': now, 'comment_count': 0, 'reactions': {}
    }).inserted_id
    r = client.get('/api/community/posts/%s' % post, headers=hb)
    body = r.get_data(as_text=True)
    rec('GET hidden post of A as B', r, (403, 404), 'A-SECRET-BODY' in body)
    r = client.put('/api/community/posts/%s' % post, json={'body': 'hijacked'}, headers=hb)
    rec('PUT post of A as B', r, (403, 404))
    r = client.delete('/api/community/posts/%s' % post, headers=hb)
    rec('DELETE post of A as B', r, (403, 404))

    # --- a saved plan owned by A ---------------------------------------
    plan = main.mongo.db.community_plans.insert_one({
        'owner': 'usera', 'title': 'A trip', 'plan': {'days': []},
        'created_at': now, 'updated_at': now, 'shared': False
    }).inserted_id
    r = client.get('/api/plans/%s' % plan, headers=hb)
    rec('GET plan of A as B', r, (403, 404), 'A trip' in r.get_data(as_text=True))
    r = client.put('/api/plans/%s' % plan, json={'title': 'x'}, headers=hb)
    rec('PUT plan of A as B', r, (403, 404))
    r = client.delete('/api/plans/%s' % plan, headers=hb)
    rec('DELETE plan of A as B', r, (403, 404))

    # --- notifications and history are per-account ---------------------
    main.mongo.db.community_notifications.insert_one({
        'username': 'usera', 'text': 'A-NOTIF', 'created_at': now, 'read': False
    })
    r = client.get('/api/community/notifications', headers=hb)
    rec('GET notifications of A as B', r, (200,), 'A-NOTIF' in r.get_data(as_text=True))

    # --- a DM between A and B must not be readable by a third account ---
    c = make_user('userc')
    hc = auth(c)
    main.mongo.db.community_messages.insert_one({
        'room': 'usera|userb', 'room_kind': 'dm', 'sender': 'usera',
        'text': 'A-DM-SECRET', 'created_at': now, 'recipient': 'userb'
    })
    r = client.get('/api/community/history?room=usera|userb', headers=hc)
    rec('GET DM history as C', r, (200, 403, 404), 'A-DM-SECRET' in r.get_data(as_text=True))

    # --- assistant history is per-account ------------------------------
    main.mongo.db.chat_history.insert_one({
        'owner': 'usera', 'role': 'user', 'text': 'A-AI-SECRET', 'created_at': now
    })
    r = client.get('/api/ai/chat/history', headers=hb)
    rec('GET AI history of A as B', r, (200,), 'A-AI-SECRET' in r.get_data(as_text=True))

    # --- a story viewer list is private to the author -------------------
    story = main.mongo.db.community_posts.insert_one({
        'username': 'usera', 'kind': 'story', 'body': 's', 'visibility': 'private',
        'created_at': now, 'reactions': {}
    }).inserted_id
    r = client.get('/api/community/stories/%s/viewers' % story, headers=hb)
    rec('GET story viewers of A as B', r, (403, 404))

    with open('/tmp/audit_idor.json', 'w') as fh:
        json.dump(OUT, fh, indent=1)
    bad = [row for row in OUT if not row['ok'] or row.get('leaked')]
    assert not bad, bad
