import io
import ast

PATH = '/tmp/traveller/main.py'
text = io.open(PATH, encoding='utf-8', newline='').read()


def patch(old, new, label):
    global text
    assert text.count(old) == 1, (label, text.count(old))
    text = text.replace(old, new)


COMMUNITY = (
    "@app.route(\r\n"
    "    '/api/community/hashtags',\r\n"
    "    methods=['GET', 'OPTIONS']\r\n"
    ")\r\n"
    "def community_hashtags():\r\n"
    '    """What the community is writing about: the tags used most in 30 days."""\r\n'
    "    if request.method == 'OPTIONS':\r\n"
    "\r\n"
    "        return make_response('', 204)\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        if not actor_username():\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "Sign in to see the tags.",\r\n'
    '                "code": "auth_required"\r\n'
    "            }), 401\r\n"
    "\r\n"
    "        since = utc_now() - timedelta(days=30)\r\n"
    "        off = blocked_hashtags()\r\n"
    "        counts = {}\r\n"
    "\r\n"
    "        for row in mongo.db.community_posts.find(\r\n"
    '            {\r\n'
    '                "created_at": {"$gte": since},\r\n'
    '                "hidden": {"$ne": True},\r\n'
    '                "hashtags": {"$exists": True}\r\n'
    '            },\r\n'
    '            {"hashtags": 1}\r\n'
    "        ).limit(5000):\r\n"
    "\r\n"
    "            for tag in (row.get('hashtags') or []):\r\n"
    "\r\n"
    "                if tag in off:\r\n"
    "\r\n"
    "                    continue\r\n"
    "\r\n"
    "                counts[tag] = counts.get(tag, 0) + 1\r\n"
    "\r\n"
    "        rows = sorted(\r\n"
    "            counts.items(),\r\n"
    "            key=lambda item: (-item[1], item[0])\r\n"
    "        )[:20]\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "count": len(rows),\r\n'
    '            "hashtags": [\r\n'
    '                {"tag": tag, "posts": number}\r\n'
    "                for tag, number in rows\r\n"
    "            ]\r\n"
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
    "@app.route(\r\n"
    "    '/api/community/hashtags/<tag>',\r\n"
    "    methods=['GET', 'OPTIONS']\r\n"
    ")\r\n"
    "def community_hashtag_posts(tag):\r\n"
    '    """The posts that carry one tag, under the same rules as the feed."""\r\n'
    "    if request.method == 'OPTIONS':\r\n"
    "\r\n"
    "        return make_response('', 204)\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        if not actor_username():\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "Sign in to see the tags.",\r\n'
    '                "code": "auth_required"\r\n'
    "            }), 401\r\n"
    "\r\n"
    "        clean = (tag or '').strip().lstrip('#').lower()\r\n"
    "\r\n"
    "        if not clean or len(clean) > MAX_HASHTAG_LENGTH or not re.match(\r\n"
    "            r'^\\w+$', clean\r\n"
    "        ):\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "That is not a tag.",\r\n'
    '                "field": "tag"\r\n'
    "            }), 400\r\n"
    "\r\n"
    "        if clean in blocked_hashtags():\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "This tag is not available.",\r\n'
    '                "code": "hashtag_blocked"\r\n'
    "            }), 404\r\n"
    "\r\n"
    "        limit = normalize_limit(\r\n"
    "            request.args.get('limit', 20),\r\n"
    "            default=20,\r\n"
    "            maximum=50\r\n"
    "        )\r\n"
    "\r\n"
    "        query = visible_post_query()\r\n"
    "        query[\"hashtags\"] = clean\r\n"
    "\r\n"
    "        rows = list(\r\n"
    "            mongo.db.community_posts.find(query).sort(\r\n"
    "                [(\"created_at\", -1), (\"_id\", -1)]\r\n"
    "            ).limit(limit)\r\n"
    "        )\r\n"
    "\r\n"
    "        viewer = getattr(g, 'current_user', None)\r\n"
    "        viewer_name = viewer.get('username') if viewer else None\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "tag": clean,\r\n'
    '            "count": len(rows),\r\n'
    '            "posts": [\r\n'
    "                build_post_response(row, viewer_name)\r\n"
    "                for row in rows\r\n"
    "            ]\r\n"
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
)

ADMIN = (
    "@app.route(\r\n"
    "    '/api/admin/hashtags',\r\n"
    "    methods=['GET']\r\n"
    ")\r\n"
    "def admin_hashtags():\r\n"
    '    """Every tag in use, with the count and whether it is switched off."""\r\n'
    "    admin, error = admin_or_forbidden()\r\n"
    "\r\n"
    "    if error:\r\n"
    "\r\n"
    "        return error\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        counts = {}\r\n"
    "\r\n"
    "        for row in mongo.db.community_posts.find(\r\n"
    "            {}, {\"hashtags\": 1}\r\n"
    "        ).limit(20000):\r\n"
    "\r\n"
    "            for tag in (row.get('hashtags') or []):\r\n"
    "\r\n"
    "                counts[tag] = counts.get(tag, 0) + 1\r\n"
    "\r\n"
    "        switched_off = {\r\n"
    "            row.get('tag'): row\r\n"
    "            for row in mongo.db[HASHTAG_COLLECTION].find(\r\n"
    '                {"blocked": True}\r\n'
    "            )\r\n"
    "        }\r\n"
    "\r\n"
    "        rows = []\r\n"
    "\r\n"
    "        for tag in set(list(counts.keys()) + list(switched_off.keys())):\r\n"
    "\r\n"
    "            info = switched_off.get(tag) or {}\r\n"
    "\r\n"
    "            rows.append({\r\n"
    '                "tag": tag,\r\n'
    '                "posts": counts.get(tag, 0),\r\n'
    '                "blocked": bool(info),\r\n'
    '                "reason": info.get(\'reason\') or \'\',\r\n'
    '                "blocked_by": info.get(\'blocked_by\'),\r\n'
    '                "blocked_at": iso_utc(info.get(\'blocked_at\'))\r\n'
    "                if info.get('blocked_at') else None\r\n"
    "            })\r\n"
    "\r\n"
    "        rows.sort(key=lambda item: (-item['posts'], item['tag']))\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "count": len(rows),\r\n'
    '            "hashtags": rows[:200]\r\n'
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
    "@app.route(\r\n"
    "    '/api/admin/hashtags/<tag>/blocked',\r\n"
    "    methods=['POST', 'OPTIONS']\r\n"
    ")\r\n"
    "def admin_hashtag_blocked(tag):\r\n"
    '    """Switch a tag off, or back on."""\r\n'
    "    if request.method == 'OPTIONS':\r\n"
    "\r\n"
    "        return make_response('', 204)\r\n"
    "\r\n"
    "    admin, error = admin_or_forbidden()\r\n"
    "\r\n"
    "    if error:\r\n"
    "\r\n"
    "        return error\r\n"
    "\r\n"
    "    clean = (tag or '').strip().lstrip('#').lower()\r\n"
    "\r\n"
    "    if not clean or len(clean) > MAX_HASHTAG_LENGTH or not re.match(\r\n"
    "        r'^\\w+$', clean\r\n"
    "    ):\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "error",\r\n'
    '            "message": "That is not a tag.",\r\n'
    '            "field": "tag"\r\n'
    "        }), 400\r\n"
    "\r\n"
    "    data = request.get_json(silent=True) or {}\r\n"
    "    blocked = data.get('blocked')\r\n"
    "\r\n"
    "    if not isinstance(blocked, bool):\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "error",\r\n'
    '            "message": "blocked is true or false.",\r\n'
    '            "field": "blocked"\r\n'
    "        }), 400\r\n"
    "\r\n"
    "    reason = (data.get('reason') or '').strip()[:200]\r\n"
    "\r\n"
    "    try:\r\n"
    "\r\n"
    "        if blocked:\r\n"
    "\r\n"
    "            mongo.db[HASHTAG_COLLECTION].update_one(\r\n"
    '                {"tag": clean},\r\n'
    "                {\"$set\": {\r\n"
    '                    "tag": clean,\r\n'
    '                    "blocked": True,\r\n'
    '                    "reason": reason,\r\n'
    '                    "blocked_by": admin.get(\'username\'),\r\n'
    '                    "blocked_at": utc_now()\r\n'
    "                }},\r\n"
    "                upsert=True\r\n"
    "            )\r\n"
    "\r\n"
    "            # The tag leaves the index on every post that carried it, so it\r\n"
    "            # stops trending and its page stops listing. The words people\r\n"
    "            # wrote are never rewritten.\r\n"
    "            mongo.db.community_posts.update_many(\r\n"
    '                {"hashtags": clean},\r\n'
    '                {"$pull": {"hashtags": clean}}\r\n'
    "            )\r\n"
    "\r\n"
    "        else:\r\n"
    "\r\n"
    "            mongo.db[HASHTAG_COLLECTION].update_one(\r\n"
    '                {"tag": clean},\r\n'
    "                {\"$set\": {\r\n"
    '                    "blocked": False,\r\n'
    '                    "unblocked_by": admin.get(\'username\'),\r\n'
    '                    "unblocked_at": utc_now()\r\n'
    "                }}\r\n"
    "            )\r\n"
    "\r\n"
    "            # Put it back on the posts that still say it.\r\n"
    "            for row in mongo.db.community_posts.find(\r\n"
    "                {\"body\": {\"$regex\": '#' + re.escape(clean)}},\r\n"
    '                {"body": 1}\r\n'
    "            ).limit(5000):\r\n"
    "\r\n"
    "                tags = extract_hashtags(row.get('body'))\r\n"
    "\r\n"
    "                if clean in tags:\r\n"
    "\r\n"
    "                    mongo.db.community_posts.update_one(\r\n"
    '                        {"_id": row[\'_id\']},\r\n'
    '                        {"$set": {"hashtags": tags}}\r\n'
    "                    )\r\n"
    "\r\n"
    "        audit(admin, 'hashtags.blocked', None, {\r\n"
    '            "tag": clean,\r\n'
    '            "blocked": blocked,\r\n'
    '            "reason": reason\r\n'
    "        })\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "success",\r\n'
    '            "tag": clean,\r\n'
    '            "blocked": blocked\r\n'
    "        }), 200\r\n"
    "\r\n"
    "    except Exception as e:\r\n"
    "\r\n"
    "        return server_error(e)\r\n"
    "\r\n"
    "\r\n"
)

patch(
    "@app.route(\r\n"
    "    '/api/community/feed',\r\n",
    COMMUNITY
    + "@app.route(\r\n"
    "    '/api/community/feed',\r\n",
    'community routes',
)

patch(
    "@app.route(\r\n"
    "    '/api/admin/groups/<room_id>/review',\r\n",
    ADMIN
    + "@app.route(\r\n"
    "    '/api/admin/groups/<room_id>/review',\r\n",
    'admin routes',
)

io.open(PATH, 'w', encoding='utf-8', newline='').write(text)
ast.parse(io.open(PATH, encoding='utf-8').read())
print('hashtag routes patched')
