"""Create the indexes the idempotency reservation table needs.

Additive only: it creates one collection and two indexes. It reads and writes no
existing collection, and it can be run before or after the new code is deployed
(the code works without the unique index; the index only makes the race safe).

Run:
    python migrations/001_idempotency_keys.py            # apply
    python migrations/001_idempotency_keys.py --rollback # undo

Rollback drops the reservation collection and nothing else. Dropping it loses
only in-flight retry records: a client that retries after the drop does the work
again, which is the behaviour the site had before this feature existed.

Environment: reads MONGO_URI the same way the API does.
"""
import os
import sys

from pymongo import ASCENDING, MongoClient

COLLECTION = 'idempotency_keys'


def connect():
    uri = os.environ.get('MONGO_URI')
    if not uri:
        raise SystemExit('MONGO_URI is not set.')
    return MongoClient(uri)


def apply(db):
    coll = db[COLLECTION]
    created = []
    created.append(coll.create_index('expires_at', expireAfterSeconds=0,
                                     name='idempotency_ttl'))
    created.append(coll.create_index([('scope', ASCENDING), ('key', ASCENDING)],
                                     unique=True, name='idempotency_scope_key'))
    return created


def rollback(db):
    db[COLLECTION].drop()
    return 'dropped ' + COLLECTION


def main(argv):
    db = connect().get_default_database()
    if '--rollback' in argv:
        print(rollback(db))
        return 0
    for name in apply(db):
        print('index ready:', name)
    print('done. No existing collection was read or written.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
