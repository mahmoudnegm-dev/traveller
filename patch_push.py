import io
import ast

PATH = '/tmp/traveller/main.py'
text = io.open(PATH, encoding='utf-8', newline='').read()


def patch(old, new, label):
    global text
    assert text.count(old) == 1, (label, text.count(old))
    text = text.replace(old, new)


# ---------------------------------------------------------------- the library
patch(
    "from datetime import datetime, timedelta, timezone\r\n",
    "from datetime import datetime, timedelta, timezone\r\n"
    "\r\n"
    "# Web Push is optional: without the library or the keys the site runs\r\n"
    "# exactly as before and the endpoints say push is not configured.\r\n"
    "try:\r\n"
    "\r\n"
    "    from pywebpush import webpush, WebPushException\r\n"
    "\r\n"
    "except Exception:\r\n"
    "\r\n"
    "    webpush = None\r\n"
    "\r\n"
    "    class WebPushException(Exception):\r\n"
    "\r\n"
    "        response = None\r\n",
    'import',
)

BLOCK = (
    "\r\n"
    "# ============================================================\r\n"
    "# 59c. PUSH NOTIFICATIONS\r\n"
    "# ============================================================\r\n"
    "\r\n"
    "PUSH_COLLECTION = 'community_push_subscriptions'\r\n"
    "\r\n"
    "# Five devices is a person, not a fleet.\r\n"
    "MAX_PUSH_DEVICES = 5\r\n"
    "\r\n"
    "# The kinds worth a buzz on the phone: things done to you, not the whole\r\n"
    "# room talking.\r\n"
    "PUSH_KINDS = (\r\n"
    "    'follow',\r\n"
    "    'comment',\r\n"
    "    'reply',\r\n"
    "    'mention',\r\n"
    "    'message',\r\n"
    "    'friend_request',\r\n"
    "    'friend_accepted',\r\n"
    "    'group_added',\r\n"
    "    'group_review',\r\n"
    "    'appeal_result',\r\n"
    "    'contest_result',\r\n"
    "    'contest_announcement',\r\n"
    "    'announcement'\r\n"
    ")\r\n"
    "\r\n"
    "\r\n"
    "def push_settings():\r\n"
    '    """The VAPID keys, read from the environment. No key, no push."""\r\n'
    "    public = (os.environ.get('VAPID_PUBLIC_KEY') or '').strip()\r\n"
    "    private = (os.environ.get('VAPID_PRIVATE_KEY') or '').strip()\r\n"
    "    subject = (\r\n"
    "        os.environ.get('VAPID_SUBJECT')\r\n"
    "        or 'mailto:admin@smart-traveller.app'\r\n"
    "    ).strip()\r\n"
    "\r\n"
    "    return {\r\n"
    '        "enabled": bool(webpush and public and private),\r\n'
    '        "public": public,\r\n'
    '        "private": private,\r\n'
    '        "subject": subject\r\n'
    "    }\r\n"
    "\r\n"
    "\r\n"
    "def push_send(username, title, body, url='/community.html'):\r\n"
    '    """One push per device this account has, and the dead ones cleared.\r\n'
    "\r\n"
    "    Never raises: a push that fails must not take the notification down with\r\n"
    "    it, because the notification itself is already saved.\r\n"
    '    """\r\n'
    "    settings = push_settings()\r\n"
    "\r\n"
    "    if not settings['enabled'] or not username:\r\n"
    "\r\n"
    "        return 0\r\n"
    "\r\n"
    "    rows = list(\r\n"
    "        mongo.db[PUSH_COLLECTION].find({\"username\": username})\r\n"
    "    )\r\n"
    "\r\n"
    "    sent = 0\r\n"
    "    dead = []\r\n"
    "\r\n"
    "    for row in rows:\r\n"
    "\r\n"
    "        subscription = row.get('subscription') or {}\r\n"
    "\r\n"
    "        try:\r\n"
    "\r\n"
    "            webpush(\r\n"
    "                subscription_info=subscription,\r\n"
    "                data=json.dumps({\r\n"
    '                    "title": title,\r\n'
    '                    "body": body,\r\n'
    '                    "url": url\r\n'
    "                }),\r\n"
    "                vapid_private_key=settings['private'],\r\n"
    "                vapid_claims={\"sub\": settings['subject']},\r\n"
    "                timeout=5\r\n"
    "            )\r\n"
    "\r\n"
    "            sent += 1\r\n"
    "\r\n"
    "        except WebPushException as push_error:\r\n"
    "\r\n"
    "            status = getattr(\r\n"
    "                getattr(push_error, 'response', None),\r\n"
    "                'status_code',\r\n"
    "                None\r\n"
    "            )\r\n"
    "\r\n"
    "            # 404 and 410 mean the browser threw the subscription away.\r\n"
    "            if status in (404, 410):\r\n"
    "\r\n"
    "                dead.append(row['_id'])\r\n"
    "\r\n"
    "            else:\r\n"
    "\r\n"
    "                print('[push] refused', status)\r\n"
    "\r\n"
    "        except Exception as push_error:\r\n"
    "\r\n"
    "            print('[push] failed', repr(push_error)[:120])\r\n"
    "\r\n"
    "    if dead:\r\n"
    "\r\n"
    "        mongo.db[PUSH_COLLECTION].delete_many({\"_id\": {\"$in\": dead}})\r\n"
    "\r\n"
    "    return sent\r\n"
    "\r\n"
    "\r\n"
    "def push_for_notification(user, kind, actor, extra):\r\n"
    '    """The line a phone shows for one saved notification."""\r\n'
    "    if kind not in PUSH_KINDS:\r\n"
    "\r\n"
    "        return 0\r\n"
    "\r\n"
    "    preview = (extra or {}).get('preview') or (extra or {}).get('text') or ''\r\n"
    "\r\n"
    "    body = ('%s: %s' % (actor, kind))\r\n"
    "\r\n"
    "    if preview:\r\n"
    "\r\n"
    "        body = '%s: %s' % (actor, str(preview)[:120])\r\n"
    "\r\n"
    "    return push_send(user, 'Smart Traveller', body)\r\n"
    "\r\n"
)

patch(
    "BADGE_COLLECTION = 'community_badges'\r\n",
    BLOCK + "\r\nBADGE_COLLECTION = 'community_badges'\r\n",
    'push block',
)

# notify() sends the push after the row is saved
patch(
    "    mongo.db[NOTIFICATION_COLLECTION].insert_one(row)\r\n"
    "\r\n"
    "    return row\r\n",
    "    mongo.db[NOTIFICATION_COLLECTION].insert_one(row)\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        push_for_notification(user, kind, actor, extra)\r\n"
    "\r\n"
    "    except Exception as push_error:\r\n"
    "\r\n"
    "        print('[push] could not send', repr(push_error)[:120])\r\n"
    "\r\n"
    "    return row\r\n",
    'notify hook',
)

# an account's devices go with it
patch(
    "    removed['badges'] = mongo.db[BADGE_COLLECTION].delete_many(\r\n"
    '        {"username": username}\r\n'
    "    ).deleted_count\r\n",
    "    removed['badges'] = mongo.db[BADGE_COLLECTION].delete_many(\r\n"
    '        {"username": username}\r\n'
    "    ).deleted_count\r\n"
    "\r\n"
    "    removed['push_devices'] = mongo.db[PUSH_COLLECTION].delete_many(\r\n"
    '        {"username": username}\r\n'
    "    ).deleted_count\r\n",
    'purge',
)

ROUTES = (
    "@app.route('/api/community/push/key', methods=['GET'])\r\n"
    "def push_key():\r\n"
    '    """The public key the browser subscribes with, and whether push is on."""\r\n'
    "    if not actor_username():\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "error",\r\n'
    '            "message": "Sign in first.",\r\n'
    '            "code": "auth_required"\r\n'
    "        }), 401\r\n"
    "\r\n"
    "    settings = push_settings()\r\n"
    "\r\n"
    "    return jsonify({\r\n"
    '        "status": "success",\r\n'
    '        "enabled": settings["enabled"],\r\n'
    '        "public_key": settings["public"]\r\n'
    "    }), 200\r\n"
    "\r\n"
    "\r\n"
    "@app.route(\r\n"
    "    '/api/community/push/subscribe',\r\n"
    "    methods=['POST', 'DELETE', 'OPTIONS']\r\n"
    ")\r\n"
    "def push_subscribe():\r\n"
    '    """Remember one browser, or forget it."""\r\n'
    "    if request.method == 'OPTIONS':\r\n"
    "\r\n"
    "        return make_response('', 204)\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        me = actor_username()\r\n"
    "\r\n"
    "        if not me:\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "Sign in first.",\r\n'
    '                "code": "auth_required"\r\n'
    "            }), 401\r\n"
    "\r\n"
    "        data = request.get_json(silent=True) or {}\r\n"
    "        subscription = data.get('subscription') or {}\r\n"
    "        endpoint = (subscription.get('endpoint') or '').strip()\r\n"
    "\r\n"
    "        if request.method == 'DELETE':\r\n"
    "\r\n"
    "            if not endpoint:\r\n"
    "\r\n"
    "                return jsonify({\r\n"
    '                    "status": "error",\r\n'
    '                    "message": "endpoint is required.",\r\n'
    '                    "field": "endpoint"\r\n'
    "                }), 400\r\n"
    "\r\n"
    "            removed = mongo.db[PUSH_COLLECTION].delete_many({\r\n"
    '                "username": me,\r\n'
    '                "subscription.endpoint": endpoint\r\n'
    "            }).deleted_count\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "success",\r\n'
    '                "removed": removed\r\n'
    "            }), 200\r\n"
    "\r\n"
    "        keys = subscription.get('keys') or {}\r\n"
    "\r\n"
    "        if (\r\n"
    "            not endpoint.startswith('https://')\r\n"
    "            or not keys.get('p256dh')\r\n"
    "            or not keys.get('auth')\r\n"
    "            or len(endpoint) > 500\r\n"
    "        ):\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "That is not a push subscription.",\r\n'
    '                "field": "subscription"\r\n'
    "            }), 400\r\n"
    "\r\n"
    "        clean = {\r\n"
    '            "endpoint": endpoint,\r\n'
    '            "keys": {\r\n'
    '                "p256dh": str(keys.get("p256dh")),\r\n'
    '                "auth": str(keys.get("auth"))\r\n'
    "            }\r\n"
    "        }\r\n"
    "\r\n"
    "        existing = mongo.db[PUSH_COLLECTION].find_one({\r\n"
    '            "subscription.endpoint": endpoint\r\n'
    "        })\r\n"
    "\r\n"
    "        if not existing:\r\n"
    "\r\n"
    "            devices = mongo.db[PUSH_COLLECTION].count_documents(\r\n"
    '                {"username": me}\r\n'
    "            )\r\n"
    "\r\n"
    "            if devices >= MAX_PUSH_DEVICES:\r\n"
    "\r\n"
    "                return jsonify({\r\n"
    '                    "status": "error",\r\n'
    '                    "message": "That is as many devices as one account may have.",\r\n'
    '                    "code": "too_many_devices"\r\n'
    "                }), 400\r\n"
    "\r\n"
    "        mongo.db[PUSH_COLLECTION].update_one(\r\n"
    '            {"subscription.endpoint": endpoint},\r\n'
    "            {\"$set\": {\r\n"
    '                "username": me,\r\n'
    '                "subscription": clean,\r\n'
    '                "user_agent": (request.headers.get(\'User-Agent\') or \'\')[:200],\r\n'
    '                "created_at": utc_now()\r\n'
    "            }},\r\n"
    "            upsert=True\r\n"
    "        )\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "subscribed": True\r\n'
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
    "@app.route('/api/community/push/test', methods=['POST', 'OPTIONS'])\r\n"
    "def push_test():\r\n"
    '    """A line to your own devices, to prove the phone is listening."""\r\n'
    "    if request.method == 'OPTIONS':\r\n"
    "\r\n"
    "        return make_response('', 204)\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        me = actor_username()\r\n"
    "\r\n"
    "        if not me:\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "Sign in first.",\r\n'
    '                "code": "auth_required"\r\n'
    "            }), 401\r\n"
    "\r\n"
    "        if not push_settings()['enabled']:\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "Push is not configured on this server.",\r\n'
    '                "code": "push_not_configured"\r\n'
    "            }), 503\r\n"
    "\r\n"
    "        sent = push_send(\r\n"
    "            me,\r\n"
    "            'Smart Traveller',\r\n"
    "            'Push is on for this device.'\r\n"
    "        )\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "sent": sent\r\n'
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
)

patch(
    "@app.route('/api/community/badges/<username>', methods=['GET'])\r\n",
    ROUTES + "@app.route('/api/community/badges/<username>', methods=['GET'])\r\n",
    'push routes',
)

io.open(PATH, 'w', encoding='utf-8', newline='').write(text)
ast.parse(io.open(PATH, encoding='utf-8').read())
print('push patched')
