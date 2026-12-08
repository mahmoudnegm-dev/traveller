"""A read-only look at the traveller database, for the owner to run.

Nothing here writes unless --delete-orphans is passed, and that flag only ever
removes GridFS files no row points at.

    MONGO_URI='mongodb+srv://...' python3 scripts/db_audit.py
    MONGO_URI='mongodb+srv://...' python3 scripts/db_audit.py --delete-orphans
"""

import argparse
import os
import re
import sys

from bson.objectid import ObjectId
from pymongo import MongoClient

# The indexes create_indexes() in main.py puts in place.
EXPECTED = {
    'users': [('username', 1), ('email', 1)],
    'community_messages': [
        ('room', 1), ('room', 1), ('room', 1), ('message', 'text')
    ],
    'custom_rooms': [('room_id', 1)],
    'community_presence': [('username', 1)],
    'password_resets': [('token_hash', 1), ('expires_at', 1)],
    'community_typing': [('room', 1), ('updated_at', 1)],
    'community_posts': [('created_at', 1), ('username', 1)],
    'community_post_comments': [('post_id', 1), ('username', 1)],
    'community_follows': [('follower', 1), ('following', 1)],
    'community_notifications': [('user', 1)],
    'community_plans': [('owner', 1)],
    'fs.files': [('metadata.username', 1)],
}

MEDIA_ID = re.compile(r'/api/community/media/([0-9a-f]{24})')


def object_id(value):
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def media_ids(db):
    """Every GridFS id a row still points at."""
    ids = set()

    for row in db.community_messages.find({}, {'file_url': 1}):
        match = MEDIA_ID.search(str(row.get('file_url') or ''))
        if match:
            ids.add(match.group(1))

    for row in db.community_posts.find({}, {'media': 1}):
        for item in (row.get('media') or []):
            match = MEDIA_ID.search(str((item or {}).get('url') or ''))
            if match:
                ids.add(match.group(1))

    for row in db.users.find({}, {'profile_pic': 1}):
        match = MEDIA_ID.search(str(row.get('profile_pic') or ''))
        if match:
            ids.add(match.group(1))

    return ids


def report(db, delete_orphans):
    print('== counts')
    for name in sorted(db.list_collection_names()):
        print('%-28s %d' % (name, db[name].estimated_document_count()))

    print()
    print('== indexes')
    for name, wanted in sorted(EXPECTED.items()):
        try:
            info = db[name].index_information()
        except Exception as error:
            print('%-28s ? %s' % (name, error))
            continue

        keys = [tuple(entry.get('key')) for entry in info.values()]
        missing = [want for want in wanted if want not in keys]
        ttl = [entry.get('expireAfterSeconds') for entry in info.values()
               if 'expireAfterSeconds' in entry]

        print('%-28s %d indexes%s%s' % (
            name,
            len(info),
            '' if not missing else '  MISSING ' + str(missing),
            '' if not ttl else '  ttl=' + str(ttl)
        ))

    print()
    print('== files no row points at')
    referenced = media_ids(db)
    orphans = []
    for row in db['fs.files'].find({}, {'_id': 1, 'filename': 1,
                                        'metadata': 1, 'length': 1}):
        if str(row['_id']) not in referenced:
            orphans.append(row)

    for row in orphans:
        owner = (row.get('metadata') or {}).get('username')
        print('  %s  %6s bytes  %-20s owner=%s' % (
            row['_id'], row.get('length'), (row.get('filename') or '')[:20],
            owner))

    print('  total %d' % len(orphans))

    if delete_orphans and orphans:
        for row in orphans:
            db['fs.files'].delete_one({'_id': row['_id']})
            db['fs.chunks'].delete_many({'files_id': row['_id']})
        print('  deleted %d' % len(orphans))
    elif orphans:
        print('  nothing deleted; pass --delete-orphans to remove them')

    print()
    print('== rows whose account is gone')
    names = {row.get('username') for row in db.users.find({}, {'username': 1})}
    checks = [
        ('community_messages', 'username'),
        ('community_posts', 'username'),
        ('community_post_comments', 'username'),
        ('community_plans', 'owner'),
        ('community_follows', 'follower'),
        ('community_notifications', 'user'),
    ]

    for collection, field in checks:
        stale = db[collection].count_documents({field: {'$nin': list(names)}})
        print('%-28s %-10s %d' % (collection, field, stale))

    print()
    print('== room members that are not accounts')
    stale_members = 0
    for row in db.custom_rooms.find({}, {'members': 1}):
        stale_members += len([m for m in (row.get('members') or [])
                              if m not in names])
    print('  %d' % stale_members)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--delete-orphans', action='store_true')
    parser.add_argument('--uri', default=os.environ.get('MONGO_URI'))
    args = parser.parse_args()

    if not args.uri:
        print('Set MONGO_URI, or pass --uri.', file=sys.stderr)
        return 2

    client = MongoClient(args.uri, serverSelectionTimeoutMS=8000)
    db = client.get_default_database()

    print('database %s on %s' % (db.name, client.address))
    print()
    report(db, args.delete_orphans)

    return 0


if __name__ == '__main__':
    sys.exit(main())
