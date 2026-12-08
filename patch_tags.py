import io
import ast

PATH = '/tmp/traveller/main.py'
text = io.open(PATH, encoding='utf-8', newline='').read()


def patch(old, new, label):
    global text
    assert text.count(old) == 1, (label, text.count(old))
    text = text.replace(old, new)


# ---------------------------------------------------------------- 1. helpers
HELPERS = (
    "# ============================================================\r\n"
    "# 4c. HASHTAGS\r\n"
    "# ============================================================\r\n"
    "\r\n"
    "# A tag is a word after a #. Letters and digits only, in any script, so\r\n"
    "# Arabic tags work the same as English ones. Punctuation ends a tag, which\r\n"
    "# is what stops \"#tag,\" from becoming \"tag,\".\r\n"
    "HASHTAG_PATTERN = re.compile(r'#(\\w{1,%d})' % MAX_HASHTAG_LENGTH, re.UNICODE)\r\n"
    "\r\n"
    "HASHTAG_COLLECTION = 'community_hashtags'\r\n"
    "\r\n"
    "\r\n"
    "def extract_hashtags(text):\r\n"
    '    """The tags in a piece of text, lowercased, once each, in order."""\r\n'
    "    found = []\r\n"
    "\r\n"
    "    for match in HASHTAG_PATTERN.finditer(text or ''):\r\n"
    "\r\n"
    "        tag = match.group(1).strip('_').lower()\r\n"
    "\r\n"
    "        if tag and tag not in found:\r\n"
    "\r\n"
    "            found.append(tag)\r\n"
    "\r\n"
    "    return found[:MAX_HASHTAGS]\r\n"
    "\r\n"
    "\r\n"
    "def blocked_hashtags():\r\n"
    '    """The tags an admin has switched off."""\r\n'
    "    return set(\r\n"
    "        row.get('tag')\r\n"
    "        for row in mongo.db[HASHTAG_COLLECTION].find(\r\n"
    "            {\"blocked\": True}, {\"tag\": 1}\r\n"
    "        )\r\n"
    "    )\r\n"
    "\r\n"
    "\r\n"
    "def hashtags_for(*parts):\r\n"
    '    """The tags a post keeps: what it says, minus the ones staff switched off.\r\n'
    "\r\n"
    "    A blocked tag is not indexed, so it stops trending and its page stops\r\n"
    "    listing anything. The words the author wrote are never rewritten.\r\n"
    '    """\r\n'
    "    off = blocked_hashtags()\r\n"
    "\r\n"
    "    tags = []\r\n"
    "\r\n"
    "    for part in parts:\r\n"
    "\r\n"
    "        for tag in extract_hashtags(part):\r\n"
    "\r\n"
    "            if tag not in off and tag not in tags:\r\n"
    "\r\n"
    "                tags.append(tag)\r\n"
    "\r\n"
    "    return tags[:MAX_HASHTAGS]\r\n"
    "\r\n"
    "\r\n"
    "def backfill_post_hashtags(limit=2000):\r\n"
    '    """Index the tags on posts written before the index existed."""\r\n'
    "    rows = list(mongo.db.community_posts.find(\r\n"
    '        {"hashtags": {"$exists": False}},\r\n'
    '        {"body": 1}\r\n'
    "    ).limit(limit))\r\n"
    "\r\n"
    "    changed = 0\r\n"
    "\r\n"
    "    for row in rows:\r\n"
    "\r\n"
    "        mongo.db.community_posts.update_one(\r\n"
    "            {\"_id\": row['_id']},\r\n"
    '            {"$set": {"hashtags": hashtags_for(row.get(\'body\'))}}\r\n'
    "        )\r\n"
    "\r\n"
    "        changed += 1\r\n"
    "\r\n"
    "    return changed\r\n"
    "\r\n"
    "\r\n"
)

patch(
    "# Try creating indexes without breaking startup.\r\n",
    HELPERS + "# Try creating indexes without breaking startup.\r\n",
    'helpers',
)

# constants used by the helpers, above them
patch(
    "GROUP_STATUS_PENDING = 'pending'\r\n",
    "MAX_HASHTAGS = 10\r\n"
    "MAX_HASHTAG_LENGTH = 40\r\n"
    "\r\n"
    "GROUP_STATUS_PENDING = 'pending'\r\n",
    'constants',
)

# ------------------------------------------------- 2. startup: index + backfill
patch(
    "    backfill_room_kinds()\r\n"
    "    backfill_group_status()\r\n",
    "    backfill_room_kinds()\r\n"
    "    backfill_group_status()\r\n"
    "    backfill_post_hashtags()\r\n"
    "    mongo.db.community_posts.create_index('hashtags')\r\n",
    'startup',
)

# ------------------------------------------------- 3. the response carries them
patch(
    '        "room": post.get(\'room\'),\r\n'
    '        "created_at": forum_time(post.get(\'created_at\')),\r\n',
    '        "room": post.get(\'room\'),\r\n'
    '        "hashtags": post.get(\'hashtags\') or [],\r\n'
    '        "created_at": forum_time(post.get(\'created_at\')),\r\n',
    'response',
)

# ------------------------------------------------- 4. index them when written
patch(
    '            "reactions": {},\r\n'
    '            "media": media\r\n'
    '        }\r\n'
    '\r\n'
    '        if poll:\r\n',
    '            "reactions": {},\r\n'
    '            "media": media,\r\n'
    '            "hashtags": hashtags_for(body)\r\n'
    '        }\r\n'
    '\r\n'
    '        if poll:\r\n',
    'create',
)

# ------------------------------------------------- 5. and again when edited
patch(
    "            changes['body'] = body\r\n",
    "            changes['body'] = body\r\n"
    "            changes['hashtags'] = hashtags_for(body)\r\n",
    'edit',
)

io.open(PATH, 'w', encoding='utf-8', newline='').write(text)
ast.parse(io.open(PATH, encoding='utf-8').read())
print('hashtags: helpers, index, create, edit patched')
