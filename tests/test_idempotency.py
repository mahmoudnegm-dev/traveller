"""Tests for idempotency and versioning.

They run on mongomock with isolated fixtures: no network, no real database, and
nothing written outside the test process. What they cannot prove is stated in
the report as Not Tested: the TTL sweep, real unique-index behaviour under
concurrent writers, and replica-set write concerns.
"""
import json
import sys
from pathlib import Path

import mongomock
import pytest
from flask import Flask, jsonify

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import idempotency  # noqa: E402


class _Shim:
    """What the module expects from flask_pymongo's PyMongo object."""

    def __init__(self, client):
        self.db = client.db


@pytest.fixture()
def app():
    client = mongomock.MongoClient()
    mongo = _Shim(client)
    app = Flask(__name__)
    calls = {'count': 0}

    @app.route('/api/things', methods=['POST'])
    def create_thing():
        calls['count'] += 1
        payload = json.loads(idempotency.request.get_data() or b'{}')
        return jsonify({'id': 'thing-1', 'echo': payload.get('name'), 'call': calls['count']}), 201

    @app.route('/api/boom', methods=['POST'])
    def boom():
        calls['count'] += 1
        return jsonify({'message': 'upstream failed'}), 503

    @app.route('/api/binary', methods=['POST'])
    def binary():
        calls['count'] += 1
        return app.response_class(b'raw-bytes', mimetype='application/octet-stream')

    store = idempotency.install(app, mongo)
    store.ensure_indexes()
    app.extensions['test_calls'] = calls
    app.extensions['test_client_db'] = client
    return app


def post(app, path, body=None, key=None):
    client = app.test_client()
    headers = {'Content-Type': 'application/json'}
    if key:
        headers[idempotency.HEADER] = key
    return client.post(path, data=json.dumps(body or {}), headers=headers)


def test_without_key_every_request_writes(app):
    first = post(app, '/api/things', {'name': 'cairo'})
    second = post(app, '/api/things', {'name': 'cairo'})
    assert first.status_code == 201 and second.status_code == 201
    assert app.extensions['test_calls']['count'] == 2


def test_same_key_same_body_replays_first_answer(app):
    first = post(app, '/api/things', {'name': 'cairo'}, key='k-1')
    second = post(app, '/api/things', {'name': 'cairo'}, key='k-1')
    assert first.status_code == 201
    assert second.status_code == 201
    assert second.headers.get('Idempotent-Replay') == 'true'
    assert first.get_json() == second.get_json()
    # the handler ran once: the retry did not create a second thing
    assert app.extensions['test_calls']['count'] == 1


def test_same_key_different_body_is_refused(app):
    post(app, '/api/things', {'name': 'cairo'}, key='k-2')
    other = post(app, '/api/things', {'name': 'aswan'}, key='k-2')
    assert other.status_code == 409
    assert other.get_json()['code'] == 'idempotency_conflict'
    assert app.extensions['test_calls']['count'] == 1


def test_server_error_releases_the_key(app):
    first = post(app, '/api/boom', {}, key='k-3')
    second = post(app, '/api/boom', {}, key='k-3')
    assert first.status_code == 503 and second.status_code == 503
    # a 5xx is never replayed: the work may not have happened
    assert app.extensions['test_calls']['count'] == 2
    assert second.headers.get('Idempotent-Replay') is None


def test_non_json_response_is_not_stored(app):
    first = post(app, '/api/binary', {}, key='k-4')
    second = post(app, '/api/binary', {}, key='k-4')
    assert first.status_code == 200 and second.status_code == 200
    assert app.extensions['test_calls']['count'] == 2


def test_record_carries_an_expiry_and_the_ttl_index_exists(app):
    post(app, '/api/things', {'name': 'cairo'}, key='k-5')
    coll = app.extensions['test_client_db'].db['idempotency_keys']
    doc = coll.find_one({'key': 'k-5'})
    assert doc['state'] == 'done'
    assert doc['expires_at'] is not None
    assert doc['status_code'] == 201
    info = coll.index_information()
    assert any(entry.get('expireAfterSeconds') == 0 for entry in info.values())
    assert any(entry.get('unique') for entry in info.values())


def test_two_routes_do_not_share_a_key(app):
    post(app, '/api/things', {}, key='shared')
    post(app, '/api/boom', {}, key='shared')
    # different scope, so the second route is not answered with the first one's body
    assert app.extensions['test_calls']['count'] == 2


def test_version_helpers():
    doc = {'_id': 'p1', 'version': 2, 'updated_at': '2026-12-22T00:00:00+00:00'}
    tag = idempotency.etag_of(doc)
    assert tag and tag.startswith('W/"')
    assert idempotency.version_ok(doc, None) is True          # no header: allowed
    assert idempotency.version_ok(doc, '*') is True           # wildcard: allowed
    assert idempotency.version_ok(doc, tag) is True           # current revision
    assert idempotency.version_ok(doc, 'W/"stale"') is False  # stale: refused
    bumped = idempotency.bump(doc)
    assert bumped['version'] == 3
    assert idempotency.etag_of({**doc, **bumped}) != tag
