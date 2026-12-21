"""One chat between two people, however it was started.

Connect made a brand-new room every time somebody pressed "New chat". Two
people who each started a chat with the other ended up writing into two
different rooms, and neither saw what the other said: the words were in the
room on the sender's own list, not the one the reader opened.

This module is loaded at the end of main.py. It does not change any view
that already exists; it wraps three of them and adds what was missing:

* the room list folds duplicate one-to-one rooms together, keeping the
  oldest one and moving the messages of the others into it (moved, never
  deleted), so a pair has one conversation;
* creating a one-to-one chat answers with the room the pair already has;
* every room in the list carries what the page needs to draw it: its kind,
  the other person, the last message, and how many messages wait unread;
* the unread count only counts what the account can actually see. A new
  account sees the public group from the moment it joined, so counting the
  messages before that left a badge over an empty room.
"""

from datetime import datetime


MERGED_INTO = 'merged_into'
DELIVERY_COLLECTION = 'community_delivery_state'
PREVIEW_LIMIT = 70


def install_dm_rooms(app, mongo, global_room, utc_now, live_message_filter,
                     get_community_joined_at, room_kind_of, actor_username,
                     main_module=None):
    """Wrap the room views. Returns the endpoints that were wrapped.

    `main_module` is the module the API lives in. It is used for two things
    that are decisions about the whole community rather than about one room:

    * the public group is one conversation for every member, so the cutoff
      that hid what was said before somebody joined is switched off. All
      three read paths call `get_community_joined_at` for that room only, so
      switching it off there turns it off in all three and nowhere else;
    * the member list is every account that finished signing up, not only
      the ones that happen to have posted something already.
    """

    if main_module is not None:
        main_module.get_community_joined_at = lambda username: None

    def _members(row):
        return [str(name) for name in ((row or {}).get('members') or []) if name]

    def _is_dm(row):
        row = row or {}
        if row.get('is_public') or row.get('is_support'):
            return False
        members = _members(row)
        if len(members) != 2:
            return False
        return room_kind_of(row) == 'dm'

    def _pair(row):
        return sorted(name.strip().lower() for name in _members(row))

    def _when(row):
        value = (row or {}).get('created_at')
        return value if isinstance(value, datetime) else datetime.min

    def _dm_group(row):
        """Every one-to-one room between these same two people."""
        members = _members(row)
        if len(members) != 2:
            return []
        wanted = set(_pair(row))
        found = []
        for other in mongo.db.custom_rooms.find({'members': {'$all': members}}):
            if other.get(MERGED_INTO) or not _is_dm(other):
                continue
            if set(_pair(other)) == wanted:
                found.append(other)
        return found

    def _merge(row):
        """Leave one room for the pair, and answer with its id."""
        members = _members(row)
        group = _dm_group(row)
        if not group:
            return (row or {}).get('room_id')

        # The oldest room is the one everybody keeps, so two sides merging at
        # the same moment land on the same room instead of swapping.
        group.sort(key=lambda item: (_when(item), str(item.get('_id'))))
        keep = group[0]
        keep_id = keep.get('room_id')
        if not keep_id:
            return (row or {}).get('room_id')

        everybody = []
        for item in group:
            for name in _members(item):
                if name not in everybody:
                    everybody.append(name)

        for other in group[1:]:
            other_id = other.get('room_id')
            if not other_id or other_id == keep_id:
                continue
            mongo.db.community_messages.update_many(
                {'room': other_id}, {'$set': {'room': keep_id}}
            )
            mongo.db[DELIVERY_COLLECTION].delete_many({'room': other_id})
            mongo.db.custom_rooms.update_one(
                {'room_id': other_id},
                {'$set': {MERGED_INTO: keep_id, 'closed': True}}
            )

        if not keep.get(MERGED_INTO):
            mongo.db.custom_rooms.update_one(
                {'room_id': keep_id},
                {'$set': {
                    'members': everybody,
                    'kind': 'dm',
                    'is_group': False,
                    'dm_key': '|'.join(_pair(row)),
                }}
            )

        return keep_id

    def _preview(row):
        text = str(row.get('message') or '').strip()
        if text:
            return text[:PREVIEW_LIMIT]
        kind = row.get('message_type') or ''
        if kind == 'audio' or str(row.get('file_type') or '').startswith('audio/'):
            return 'Voice note'
        if kind == 'image' or str(row.get('file_type') or '').startswith('image/'):
            return 'Photo'
        if kind == 'video' or str(row.get('file_type') or '').startswith('video/'):
            return 'Video'
        if row.get('file_name'):
            return str(row.get('file_name'))[:PREVIEW_LIMIT]
        return ''

    def _last_message(room_id):
        row = mongo.db.community_messages.find_one(
            {'room': room_id, 'deleted': {'$ne': True},
             '$and': [live_message_filter()]},
            sort=[('created_at', -1), ('_id', -1)]
        )
        if not row:
            return '', None
        return _preview(row), row.get('created_at')

    def _unread_map(username, room_ids):
        """How many messages in each room this account has not read yet."""
        out = {}
        if not username or not room_ids:
            return out

        rooms = [room for room in room_ids if room and room != global_room]
        base = {
            'username': {'$ne': username},
            '$or': [
                {'read_by': {'$exists': False}},
                {'read_by': {'$nin': [username]}},
            ],
        }

        def run(target, extra=None):
            if not target:
                return
            match = dict(base)
            match['room'] = {'$in': target}
            stages = [{'$match': match}]
            if extra:
                stages.append({'$match': extra})
            stages.append({'$match': live_message_filter()})
            stages.append({'$group': {'_id': '$room', 'count': {'$sum': 1}}})
            for row in mongo.db.community_messages.aggregate(stages):
                out[row['_id']] = int(row.get('count') or 0)

        run(rooms)

        # The public group counts from the beginning: every member can read
        # all of it, so every unread message in it is one they can open.
        if global_room in room_ids:
            run([global_room])

        return out

    def _users_view(original):
        """Everybody who is here, not only the people who already posted."""

        def view(*args, **kwargs):
            username = actor_username()
            if not username:
                return original(*args, **kwargs)

            try:
                default_pic = getattr(main_module, 'DEFAULT_PROFILE_PIC',
                                      'static/uploads/default.jpg') if main_module else 'static/uploads/default.jpg'
                rows = mongo.db.users.find(
                    {
                        'community_left': {'$ne': True},
                        'banned': {'$ne': True},
                    },
                    {'username': 1, 'profile_pic': 1, 'verified': 1,
                     'email_verified': 1, '_id': 0}
                )

                people = []
                for row in rows:
                    name = row.get('username')
                    if not name:
                        continue
                    # A sign-up that never confirmed its address is not
                    # somebody to start a chat with; a confirmed one is,
                    # whether or not it has written anything yet.
                    if row.get('email_verified') is False and not row.get('verified'):
                        continue
                    people.append({
                        'username': name,
                        'profile_pic': row.get('profile_pic') or default_pic,
                        'verified': bool(row.get('verified')),
                    })

                people.sort(key=lambda person: person['username'].lower())

                return people[:300], 200
            except Exception:
                return original(*args, **kwargs)

        return view

    def _body(resp):
        """(json body, status) for whatever a view returned."""
        status = 200
        body = resp
        if isinstance(resp, tuple):
            body = resp[0]
            if len(resp) > 1 and isinstance(resp[1], int):
                status = resp[1]
        if hasattr(body, 'get_json'):
            try:
                body = body.get_json()
            except Exception:
                return None, status
        if isinstance(body, (dict, list)):
            return body, status
        return None, status

    def _describe(item, doc, unread):
        members = _members(doc)
        row = dict(item)
        row['members'] = members
        row['member_count'] = len(members)
        row['kind'] = room_kind_of(doc)
        row['is_group'] = row['kind'] != 'dm'
        if row['kind'] == 'dm':
            me = (actor_username() or '').lower()
            others = [name for name in members if name.lower() != me]
            row['other'] = others[0] if others else (members[0] if members else '')
        row['unread'] = int(unread.get(row.get('room_id')) or 0)
        if not row.get('last_message'):
            preview, when = _last_message(row.get('room_id'))
            if preview:
                row['last_message'] = preview
                row['last_at'] = when.isoformat() if isinstance(when, datetime) else None
        return row

    def _rooms_view(original):
        def view(*args, **kwargs):
            resp = original(*args, **kwargs)
            body, status = _body(resp)
            if status != 200 or not isinstance(body, list):
                return resp

            try:
                kept = []
                for item in body:
                    room_id = (item or {}).get('room_id')
                    if not room_id:
                        continue
                    doc = mongo.db.custom_rooms.find_one({'room_id': room_id})
                    if not doc or doc.get(MERGED_INTO):
                        continue
                    if _is_dm(doc):
                        keep_id = _merge(doc)
                        if keep_id and keep_id != room_id:
                            continue
                        doc = mongo.db.custom_rooms.find_one({'room_id': room_id}) or doc
                    kept.append((item, doc))

                unread = _unread_map(actor_username(), [item.get('room_id') for item, _ in kept])

                return [_describe(item, doc, unread) for item, doc in kept], 200
            except Exception:
                return resp

        return view

    def _create_view(original):
        def view(*args, **kwargs):
            resp = original(*args, **kwargs)
            body, status = _body(resp)
            if status not in (200, 201) or not isinstance(body, dict):
                return resp

            room_id = body.get('room_id')
            if not room_id or body.get('is_public'):
                return resp

            try:
                doc = mongo.db.custom_rooms.find_one({'room_id': room_id})
                if not doc or not _is_dm(doc):
                    return resp
                keep_id = _merge(doc)
                if keep_id and keep_id != room_id:
                    keep = mongo.db.custom_rooms.find_one({'room_id': keep_id}) or {}
                    body['room_id'] = keep_id
                    body['room_name'] = keep.get('room_name') or body.get('room_name')
                    body['reused'] = True
                body['kind'] = 'dm'
                body['is_group'] = False
            except Exception:
                return resp

            return body, status

        return view

    def _unread_view(original):
        def view(*args, **kwargs):
            resp = original(*args, **kwargs)
            body, status = _body(resp)
            if status != 200 or not isinstance(body, dict):
                return resp

            try:
                username = actor_username()
                rooms = [global_room]
                for row in mongo.db.custom_rooms.find(
                    {'$or': [{'members': username}, {'creator': username}],
                     MERGED_INTO: {'$exists': False}},
                    {'room_id': 1}
                ):
                    if row.get('room_id'):
                        rooms.append(row['room_id'])
                counts = _unread_map(username, rooms)
                counts = {room: n for room, n in counts.items() if n}
                body['counts'] = counts
                body['total'] = sum(counts.values())
            except Exception:
                return resp

            return body, status

        return view

    wrapped = []
    for name, builder in (
        ('get_custom_rooms', _rooms_view),
        ('create_custom_room', _create_view),
        ('get_unread_counts', _unread_view),
        ('get_community_users', _users_view),
    ):
        original = app.view_functions.get(name)
        if original is None:
            continue
        app.view_functions[name] = builder(original)
        wrapped.append(name)

    return wrapped
