import io
import ast

PATH = '/tmp/traveller/main.py'
text = io.open(PATH, encoding='utf-8', newline='').read()


def patch(old, new, label):
    global text
    assert text.count(old) == 1, (label, text.count(old))
    text = text.replace(old, new)


BLOCK = (
    "\r\n"
    "# ============================================================\r\n"
    "# 59b. BADGES\r\n"
    "# ============================================================\r\n"
    "\r\n"
    "BADGE_COLLECTION = 'community_badges'\r\n"
    "\r\n"
    "# A badge is earned by a count, never handed out by hand: the rule is the\r\n"
    "# badge, so the catalogue is the source of truth and a row only records the\r\n"
    "# day it was reached.\r\n"
    "BADGE_CATALOGUE = (\r\n"
    '    {"id": "first_post", "metric": "posts", "threshold": 1},\r\n'
    '    {"id": "storyteller", "metric": "stories", "threshold": 5},\r\n'
    '    {"id": "prolific", "metric": "posts", "threshold": 25},\r\n'
    '    {"id": "helper", "metric": "comments", "threshold": 50},\r\n'
    '    {"id": "contestant", "metric": "contests", "threshold": 1},\r\n'
    '    {"id": "champion", "metric": "contest_wins", "threshold": 1},\r\n'
    '    {"id": "quizzer", "metric": "quiz_answers", "threshold": 10},\r\n'
    '    {"id": "gamer", "metric": "game_rounds", "threshold": 25}\r\n'
    ")\r\n"
    "\r\n"
    "BADGE_IDS = tuple(badge['id'] for badge in BADGE_CATALOGUE)\r\n"
    "\r\n"
    "\r\n"
    "def badge_metrics(username):\r\n"
    '    """The counts the badge rules read, all in one place."""\r\n'
    "    posts = mongo.db.community_posts\r\n"
    "\r\n"
    "    return {\r\n"
    '        "posts": posts.count_documents(\r\n'
    '            {"username": username, "kind": "post"}\r\n'
    "        ),\r\n"
    '        "stories": posts.count_documents(\r\n'
    '            {"username": username, "kind": "story"}\r\n'
    "        ),\r\n"
    '        "comments": mongo.db.community_post_comments.count_documents(\r\n'
    '            {"username": username}\r\n'
    "        ),\r\n"
    '        "contests": mongo.db[CONTEST_ENTRIES_COLLECTION].count_documents(\r\n'
    '            {"username": username}\r\n'
    "        ),\r\n"
    '        "contest_wins": mongo.db[CONTESTS_COLLECTION].count_documents(\r\n'
    '            {"winner": username}\r\n'
    "        ),\r\n"
    '        "quiz_answers": mongo.db[QUIZ_ANSWERS_COLLECTION].count_documents(\r\n'
    '            {"username": username}\r\n'
    "        ),\r\n"
    '        "game_rounds": mongo.db[GAMES_COLLECTION].count_documents(\r\n'
    '            {"username": username}\r\n'
    "        )\r\n"
    "    }\r\n"
    "\r\n"
    "\r\n"
    "def earned_badges(metrics):\r\n"
    '    """The badges a set of counts has reached."""\r\n'
    "    earned = []\r\n"
    "\r\n"
    "    for badge in BADGE_CATALOGUE:\r\n"
    "\r\n"
    "        if metrics.get(badge['metric'], 0) >= badge['threshold']:\r\n"
    "\r\n"
    "            earned.append(badge['id'])\r\n"
    "\r\n"
    "    return earned\r\n"
    "\r\n"
    "\r\n"
    "def refresh_badges(username, announce=True):\r\n"
    '    """Record the badges the counts now earn, and the day each was reached.\r\n'
    "\r\n"
    "    A badge is never taken away here: it records something that happened,\r\n"
    "    not a live score, so deleting a post later does not erase the day it was\r\n"
    "    earned.\r\n"
    '    """\r\n'
    "    if not username:\r\n"
    "\r\n"
    "        return []\r\n"
    "\r\n"
    "    metrics = badge_metrics(username)\r\n"
    "    held = set(\r\n"
    "        row.get('badge')\r\n"
    "        for row in mongo.db[BADGE_COLLECTION].find(\r\n"
    '            {"username": username}, {"badge": 1}\r\n'
    "        )\r\n"
    "    )\r\n"
    "\r\n"
    "    fresh = []\r\n"
    "\r\n"
    "    for badge in earned_badges(metrics):\r\n"
    "\r\n"
    "        if badge in held:\r\n"
    "\r\n"
    "            continue\r\n"
    "\r\n"
    "        mongo.db[BADGE_COLLECTION].insert_one({\r\n"
    '            "username": username,\r\n'
    '            "badge": badge,\r\n'
    '            "awarded_at": utc_now()\r\n'
    "        })\r\n"
    "\r\n"
    "        fresh.append(badge)\r\n"
    "\r\n"
    "    if fresh and announce:\r\n"
    "\r\n"
    "        notify(\r\n"
    "            username,\r\n"
    "            'achievement',\r\n"
    "            BADGE_ANNOUNCER,\r\n"
    '            text=fresh[0],\r\n'
    '            badge=fresh[0]\r\n'
    "        )\r\n"
    "\r\n"
    "    return fresh\r\n"
    "\r\n"
    "\r\n"
    "def badges_for(username):\r\n"
    '    """The catalogue with what this account reached, for the profile card."""\r\n'
    "    held = {\r\n"
    "        row.get('badge'): row\r\n"
    "        for row in mongo.db[BADGE_COLLECTION].find(\r\n"
    '            {"username": username}\r\n'
    "        )\r\n"
    "    }\r\n"
    "\r\n"
    "    metrics = badge_metrics(username)\r\n"
    "\r\n"
    "    rows = []\r\n"
    "\r\n"
    "    for badge in BADGE_CATALOGUE:\r\n"
    "\r\n"
    "        info = held.get(badge['id']) or {}\r\n"
    "\r\n"
    "        rows.append({\r\n"
    '            "badge": badge[\'id\'],\r\n'
    '            "metric": badge[\'metric\'],\r\n'
    '            "threshold": badge[\'threshold\'],\r\n'
    '            "progress": metrics.get(badge[\'metric\'], 0),\r\n'
    '            "earned": bool(info),\r\n'
    '            "earned_at": iso_utc(info.get(\'awarded_at\'))\r\n'
    "            if info.get('awarded_at') else None\r\n"
    "        })\r\n"
    "\r\n"
    "    return rows\r\n"
    "\r\n"
)

patch(
    "MAX_LEVELS = 10\r\n",
    "MAX_LEVELS = 10\r\n" + BLOCK,
    'badge block',
)

# who the achievement line comes from
patch(
    "BADGE_IDS = tuple(badge['id'] for badge in BADGE_CATALOGUE)\r\n",
    "BADGE_IDS = tuple(badge['id'] for badge in BADGE_CATALOGUE)\r\n"
    "\r\n"
    "# A badge is the community's own news, not another member's doing.\r\n"
    "BADGE_ANNOUNCER = 'Smart Traveller'\r\n",
    'announcer',
)

# awards happen when someone writes, not only when a page is opened
patch(
    "        flag_if_spam('post', str(result.inserted_id), user.get('username'), body)\r\n",
    "        flag_if_spam('post', str(result.inserted_id), user.get('username'), body)\r\n"
    "\r\n"
    "        try:\r\n"
    "\r\n"
    "            refresh_badges(user.get('username'))\r\n"
    "\r\n"
    "        except Exception as badge_error:\r\n"
    "\r\n"
    "            print('[badges] could not refresh', badge_error)\r\n",
    'award on write',
)

# the new collection is part of an account's purge
patch(
    "    removed['quiz_answers'] = mongo.db[QUIZ_ANSWERS_COLLECTION].delete_many(\r\n"
    '        {"username": username}\r\n'
    "    ).deleted_count\r\n",
    "    removed['quiz_answers'] = mongo.db[QUIZ_ANSWERS_COLLECTION].delete_many(\r\n"
    '        {"username": username}\r\n'
    "    ).deleted_count\r\n"
    "\r\n"
    "    removed['badges'] = mongo.db[BADGE_COLLECTION].delete_many(\r\n"
    '        {"username": username}\r\n'
    "    ).deleted_count\r\n",
    'purge',
)

ROUTES = (
    "@app.route('/api/community/badges/<username>', methods=['GET'])\r\n"
    "def community_badges(username):\r\n"
    '    """The badge catalogue, with what this account has reached."""\r\n'
    "    try:\r\n"
    "\r\n"
    "        viewer = actor_username()\r\n"
    "\r\n"
    "        if not viewer:\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "Sign in to see the badges.",\r\n'
    '                "code": "auth_required"\r\n'
    "            }), 401\r\n"
    "\r\n"
    "        clean = (username or '').strip()\r\n"
    "\r\n"
    "        person = mongo.db.users.find_one({\"username\": clean})\r\n"
    "\r\n"
    "        if not person:\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "That account does not exist."\r\n'
    "            }), 404\r\n"
    "\r\n"
    "        # Reading the badges is what records a new one, so a person who\r\n"
    "        # reaches a count on another surface still gets the date.\r\n"
    "        refresh_badges(clean, announce=False)\r\n"
    "\r\n"
    "        rows = badges_for(clean)\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "username": clean,\r\n'
    '            "count": len([row for row in rows if row[\'earned\']]),\r\n'
    '            "badges": rows\r\n'
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
    "@app.route('/api/admin/badges', methods=['GET'])\r\n"
    "def admin_badges():\r\n"
    '    """The catalogue and how many accounts carry each badge."""\r\n'
    "    staff, error = moderator_or_forbidden()\r\n"
    "\r\n"
    "    if error:\r\n"
    "\r\n"
    "        return error\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        rows = []\r\n"
    "\r\n"
    "        for badge in BADGE_CATALOGUE:\r\n"
    "\r\n"
    "            rows.append({\r\n"
    '                "badge": badge[\'id\'],\r\n'
    '                "metric": badge[\'metric\'],\r\n'
    '                "threshold": badge[\'threshold\'],\r\n'
    '                "awarded": mongo.db[BADGE_COLLECTION].count_documents(\r\n'
    "                    {\"badge\": badge['id']}\r\n"
    "                )\r\n"
    "            })\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "count": len(rows),\r\n'
    '            "badges": rows\r\n'
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
)

patch(
    "@app.route('/api/admin/comments', methods=['GET'])\r\n",
    ROUTES + "@app.route('/api/admin/comments', methods=['GET'])\r\n",
    'badge routes',
)

io.open(PATH, 'w', encoding='utf-8', newline='').write(text)
ast.parse(io.open(PATH, encoding='utf-8').read())
print('badges patched')
