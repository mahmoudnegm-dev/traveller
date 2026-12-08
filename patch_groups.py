import io

PATH = '/tmp/traveller/main.py'
text = io.open(PATH, encoding='utf-8', newline='').read()


def patch(old, new, label):
    global text
    assert text.count(old) == 1, (label, text.count(old))
    text = text.replace(old, new)


# 1. the status the queue keeps, and the two helpers around it
patch(
    "ROOM_KINDS = (ROOM_KIND_GROUP, ROOM_KIND_DM, ROOM_KIND_SUPPORT)\r\n",
    "ROOM_KINDS = (ROOM_KIND_GROUP, ROOM_KIND_DM, ROOM_KIND_SUPPORT)\r\n"
    "\r\n"
    "GROUP_STATUS_PENDING = 'pending'\r\n"
    "GROUP_STATUS_APPROVED = 'approved'\r\n"
    "GROUP_STATUS_REJECTED = 'rejected'\r\n"
    "GROUP_STATUSES = (\r\n"
    "    GROUP_STATUS_PENDING,\r\n"
    "    GROUP_STATUS_APPROVED,\r\n"
    "    GROUP_STATUS_REJECTED\r\n"
    ")\r\n"
    "\r\n"
    "\r\n"
    "def group_status(room):\r\n"
    '    """A group is live unless it says otherwise.\r\n'
    "\r\n"
    "    Rows written before the review queue existed have no status, and they\r\n"
    "    were already live, so a missing status reads as approved.\r\n"
    '    """\r\n'
    "    status = (room.get('status') or '').strip()\r\n"
    "\r\n"
    "    return status if status in GROUP_STATUSES else GROUP_STATUS_APPROVED\r\n"
    "\r\n"
    "\r\n"
    "def backfill_group_status():\r\n"
    '    """Every group that existed before the queue was already live."""\r\n'
    "    result = mongo.db.custom_rooms.update_many(\r\n"
    '        {"kind": ROOM_KIND_GROUP, "status": {"$exists": False}},\r\n'
    '        {"$set": {"status": GROUP_STATUS_APPROVED}}\r\n'
    "    )\r\n"
    "\r\n"
    "    return result.modified_count\r\n",
    'constants',
)

# 2. run the backfill with the other one
patch(
    "    backfill_room_kinds()\r\n",
    "    backfill_room_kinds()\r\n"
    "    backfill_group_status()\r\n",
    'startup',
)

# 3. the response carries the status
patch(
    '        "is_owner": room.get(\'creator\') == viewer,\r\n'
    '        "created_at": forum_time(room.get(\'created_at\'))\r\n',
    '        "is_owner": room.get(\'creator\') == viewer,\r\n'
    '        "status": group_status(room),\r\n'
    '        "created_at": forum_time(room.get(\'created_at\'))\r\n',
    'response',
)

# 4. a new group waits for review unless staff made it
patch(
    '            "kind": ROOM_KIND_GROUP,\r\n'
    '            "privacy": privacy,\r\n',
    '            "kind": ROOM_KIND_GROUP,\r\n'
    '            "privacy": privacy,\r\n'
    '            "status": (\r\n'
    '                GROUP_STATUS_APPROVED\r\n'
    '                if is_staff(\r\n'
    '                    mongo.db.users.find_one({"username": me})\r\n'
    '                )\r\n'
    '                else GROUP_STATUS_PENDING\r\n'
    '            ),\r\n',
    'create',
)

# 5. a pending group is not in anybody else's list
patch(
    '            rows = list(\r\n'
    '                mongo.db.custom_rooms.find({\r\n'
    '                    "$or": [\r\n'
    '                        {"privacy": "open"},\r\n'
    '                        {"members": me}\r\n'
    '                    ]\r\n'
    '                }).sort([("created_at", -1), ("_id", -1)]).limit(100)\r\n'
    '            )\r\n',
    '            rows = list(\r\n'
    '                mongo.db.custom_rooms.find({\r\n'
    '                    "$and": [\r\n'
    '                        {"$or": [\r\n'
    '                            {"privacy": "open"},\r\n'
    '                            {"members": me}\r\n'
    '                        ]},\r\n'
    '                        {"$or": [\r\n'
    '                            {"status": {\r\n'
    '                                "$nin": [\r\n'
    '                                    GROUP_STATUS_PENDING,\r\n'
    '                                    GROUP_STATUS_REJECTED\r\n'
    '                                ]\r\n'
    '                            }},\r\n'
    '                            {"creator": me}\r\n'
    '                        ]}\r\n'
    '                    ]\r\n'
    '                }).sort([("created_at", -1), ("_id", -1)]).limit(100)\r\n'
    '            )\r\n',
    'listing',
)

# 6. nobody joins a group that is waiting or was turned down
patch(
    "        if room.get('closed'):\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "This group is closed by the admins.",\r\n'
    '                "code": "group_closed"\r\n'
    "            }), 403\r\n",
    "        if room.get('closed'):\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "This group is closed by the admins.",\r\n'
    '                "code": "group_closed"\r\n'
    "            }), 403\r\n"
    "\r\n"
    "        waiting = group_status(room)\r\n"
    "\r\n"
    "        if waiting != GROUP_STATUS_APPROVED and room.get('creator') != me:\r\n"
    "\r\n"
    "            return jsonify({\r\n"
    '                "status": "error",\r\n'
    '                "message": "This group is waiting for review.",\r\n'
    '                "code": (\r\n'
    '                    "group_pending"\r\n'
    '                    if waiting == GROUP_STATUS_PENDING\r\n'
    '                    else "group_rejected"\r\n'
    '                )\r\n'
    "            }), 403\r\n",
    'join',
)

# 7. the admin list says which groups are waiting
patch(
    '            "closed": bool(row.get(\'closed\')),\r\n'
    '            "hidden": bool(row.get(\'hidden\')),\r\n',
    '            "closed": bool(row.get(\'closed\')),\r\n'
    '            "hidden": bool(row.get(\'hidden\')),\r\n'
    '            "status": group_status(row),\r\n',
    'admin rows',
)

# 8. the review route
patch(
    "@app.route('/api/admin/groups', methods=['GET'])\r\n",
    "@app.route(\r\n"
    "    '/api/admin/groups/<room_id>/review',\r\n"
    "    methods=['POST', 'OPTIONS']\r\n"
    ")\r\n"
    "def admin_group_review(room_id):\r\n"
    '    """Approve a group that was waiting, or turn it down with a reason."""\r\n'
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
    "    row = room_row_or_none(room_id)\r\n"
    "\r\n"
    "    if not row:\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "error",\r\n'
    '            "message": "That group does not exist."\r\n'
    "        }), 404\r\n"
    "\r\n"
    "    data = request.get_json(silent=True) or {}\r\n"
    "    decision = (data.get('decision') or '').strip()\r\n"
    "\r\n"
    "    if decision not in ('approve', 'reject'):\r\n"
    "\r\n"
    "        return jsonify({\r\n"
    '            "status": "error",\r\n'
    '            "message": "decision is approve or reject.",\r\n'
    '            "field": "decision"\r\n'
    "        }), 400\r\n"
    "\r\n"
    "    note = (data.get('note') or '').strip()[:400]\r\n"
    "    status = (\r\n"
    "        GROUP_STATUS_APPROVED\r\n"
    "        if decision == 'approve'\r\n"
    "        else GROUP_STATUS_REJECTED\r\n"
    "    )\r\n"
    "\r\n"
    "    mongo.db.custom_rooms.update_one(\r\n"
    '        {"room_id": room_id},\r\n'
    '        {"$set": {\r\n'
    '            "status": status,\r\n'
    '            "reviewed_by": admin.get(\'username\'),\r\n'
    '            "reviewed_at": utc_now(),\r\n'
    '            "review_note": note\r\n'
    "        }}\r\n"
    "    )\r\n"
    "\r\n"
    "    notify(\r\n"
    "        row.get('creator'),\r\n"
    "        'group_review',\r\n"
    "        admin.get('username'),\r\n"
    '        room_id=room_id,\r\n'
    '        room_name=row.get(\'room_name\') or \'\',\r\n'
    '        decision=decision,\r\n'
    '        note=note\r\n'
    "    )\r\n"
    "\r\n"
    "    audit(admin, 'groups.review', row, {\r\n"
    '        "decision": decision,\r\n'
    '        "note": note\r\n'
    "    })\r\n"
    "\r\n"
    "    updated = mongo.db.custom_rooms.find_one({\"room_id\": room_id})\r\n"
    "\r\n"
    "    return jsonify({\r\n"
    '        "status": "success",\r\n'
    '        "data": build_group_response(updated, admin.get(\'username\'))\r\n'
    "    }), 200\r\n"
    "\r\n"
    "\r\n"
    "@app.route('/api/admin/groups', methods=['GET'])\r\n",
    'review route',
)

# 9. the creator hears about the decision
patch(
    "    'group_added',\r\n"
    "    'group_joined',\r\n",
    "    'group_added',\r\n"
    "    'group_joined',\r\n"
    "    'group_review',\r\n",
    'notification kind',
)

io.open(PATH, 'w', encoding='utf-8', newline='').write(text)

import ast
ast.parse(io.open(PATH, encoding='utf-8').read())
print('group review queue patched')
