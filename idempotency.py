"""Idempotent writes and version-checked updates for the API.

A phone on a weak connection retries. Today every retry is a second write: two
messages, two saved plans, two of anything the retry touched. The fix is the one
the HTTP spec already describes: the client sends an `Idempotency-Key` with a
write, and the same key with the same body answers with the first answer instead
of doing the work again.

What this module owns:

  * one collection, `idempotency_keys`, keyed by (scope, key)
  * a request fingerprint, so a key reused with a different body is refused
    rather than answered with an answer to a different question
  * the reservation: the first request claims the key, and a request that fails
    with a server error releases it so the client may retry
  * a TTL index, so the collection cannot grow without bound

What it does not own: which routes are worth protecting. The caller installs it
and every mutating route with the header gets the behaviour, unchanged routes
without the header behave exactly as before.

The TTL is enforced by MongoDB's own background sweep. A mongomock database does
not run that sweep, so tests can prove the index exists and the field is set but
not that a record disappears on its own.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from flask import g, jsonify, request

COLLECTION = 'idempotency_keys'
DEFAULT_TTL_HOURS = 24
MAX_STORED_BODY = 256 * 1024
HEADER = 'Idempotency-Key'
MUTATING = ('POST', 'PUT', 'PATCH', 'DELETE')

# Routes where a retry is the user's own choice and a replay would be wrong:
# signing in again should sign in again, not return the first token.
SKIP_PREFIXES = (
    '/api/auth/login',
    '/api/auth/register',
    '/api/auth/logout',
    '/api/admin/login',
)


def _now():
    return datetime.now(timezone.utc)


def fingerprint(payload):
    """A stable digest of what the request asked for.

    The body decides: the same key with a different body is a client bug, and
    answering it with the first response would hand back the wrong answer.
    """
    if payload is None:
        payload = b''
    if isinstance(payload, str):
        payload = payload.encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


class Store:
    """The reservation table, one document per (scope, key)."""

    def __init__(self, mongo, ttl_hours=DEFAULT_TTL_HOURS):
        self.collection = mongo.db[COLLECTION]
        self.ttl_hours = ttl_hours

    def ensure_indexes(self):
        # The TTL is what keeps this collection small: a key matters only as long
        # as a client might still retry with it.
        self.collection.create_index('expires_at', expireAfterSeconds=0)
        self.collection.create_index([('scope', 1), ('key', 1)], unique=True)
        return True

    def begin(self, scope, key, body_hash):
        """Claim the key, or report what already happened with it.

        Returns one of:
          ('new', None)                    this request does the work
          ('replay', record)               answer from the stored response
          ('conflict', None)               the key was used for another body
          ('in_flight', None)              the first request has not answered yet
        """
        now = _now()
        expires = now + timedelta(hours=self.ttl_hours)
        doc = {
            'scope': scope,
            'key': key,
            'body_hash': body_hash,
            'state': 'in_flight',
            'created_at': now,
            'expires_at': expires,
        }
        try:
            self.collection.insert_one(doc)
            return 'new', None
        except Exception:
            pass  # duplicate key: somebody already claimed it

        existing = self.collection.find_one({'scope': scope, 'key': key})
        if not existing:
            # Lost a race with an expiring record; try once more.
            try:
                self.collection.insert_one(doc)
                return 'new', None
            except Exception:
                existing = self.collection.find_one({'scope': scope, 'key': key})
                if not existing:
                    return 'new', None
        if existing.get('body_hash') != body_hash:
            return 'conflict', existing
        if existing.get('state') == 'done':
            return 'replay', existing
        return 'in_flight', existing

    def finish(self, scope, key, status_code, body):
        if body is not None and len(body) > MAX_STORED_BODY:
            # Too big to hand back later: keep the key but do not pretend to
            # have an answer. A retry does the work again, which is the old
            # behaviour and never the wrong answer.
            self.release(scope, key)
            return False
        self.collection.update_one(
            {'scope': scope, 'key': key},
            {'$set': {
                'state': 'done',
                'status_code': status_code,
                'body': body,
                'finished_at': _now(),
            }},
        )
        return True

    def release(self, scope, key):
        self.collection.delete_one({'scope': scope, 'key': key})


def _scope():
    """The key space. A key is unique per route, not per site."""
    rule = request.url_rule
    path = rule.rule if rule is not None else request.path
    return request.method + ' ' + path


def _skip():
    if request.method not in MUTATING:
        return True
    if not request.headers.get(HEADER):
        return True
    for prefix in SKIP_PREFIXES:
        if request.path.startswith(prefix):
            return True
    return False


def install(app, mongo, ttl_hours=DEFAULT_TTL_HOURS):
    """Wire the behaviour into an app without touching any route body."""
    store = Store(mongo, ttl_hours=ttl_hours)
    app.extensions['idempotency'] = store

    @app.before_request
    def _idempotency_begin():
        if _skip():
            return None
        key = (request.headers.get(HEADER) or '').strip()
        if not key or len(key) > 200:
            return jsonify({'message': 'Idempotency-Key is not usable.', 'code': 'bad_idempotency_key'}), 400
        scope = _scope()
        body_hash = fingerprint(request.get_data(cache=True))
        state, record = store.begin(scope, key, body_hash)
        if state == 'conflict':
            return jsonify({
                'message': 'This Idempotency-Key was already used for a different request.',
                'code': 'idempotency_conflict',
            }), 409
        if state == 'replay':
            response = jsonify(record.get('body'))
            response.status_code = record.get('status_code') or 200
            response.headers['Idempotent-Replay'] = 'true'
            return response
        if state == 'in_flight':
            # The first request is still running. The client should ask again
            # shortly rather than start a second write.
            response = jsonify({'message': 'That request is still being processed.', 'code': 'in_flight'})
            response.status_code = 409
            response.headers['Retry-After'] = '1'
            return response
        g.idem = {'scope': scope, 'key': key, 'store': store}
        return None

    @app.after_request
    def _idempotency_finish(response):
        state = g.get('idem')
        if not state:
            return response
        if response.status_code >= 500:
            # The work may or may not have happened, so the key is freed and the
            # client is allowed to retry. A 5xx is never replayed as an answer.
            state['store'].release(state['scope'], state['key'])
            return response
        if response.mimetype != 'application/json':
            state['store'].release(state['scope'], state['key'])
            return response
        try:
            body = response.get_json(silent=True)
        except Exception:
            body = None
        state['store'].finish(state['scope'], state['key'], response.status_code, body)
        return response

    return store


# ---------------------------------------------------------------------------
# Versioning
# ---------------------------------------------------------------------------

def etag_of(document):
    """A stable tag for one revision of one document."""
    if not document:
        return None
    raw = json.dumps(
        {k: str(v) for k, v in document.items() if k in ('_id', 'version', 'updated_at')},
        sort_keys=True,
    )
    return 'W/"' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32] + '"'


def version_ok(document, if_match):
    """Whether the client is updating the revision it last saw.

    A request without the header is allowed: the current pages do not send one
    yet, and refusing them would break every existing client. Once a page sends
    `If-Match`, a stale value is refused with 412 instead of overwriting
    somebody else's change.
    """
    if not if_match:
        return True
    if if_match.strip() == '*':
        return True
    current = etag_of(document)
    return current is not None and if_match.strip() == current


def bump(document):
    """The fields an update sets so the next ETag differs."""
    return {'version': int(document.get('version') or 0) + 1, 'updated_at': _now()}


def version_error():
    return jsonify({
        'message': 'This record changed since you loaded it. Reload and try again.',
        'code': 'version_conflict',
    }), 412
