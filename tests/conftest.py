import io
import os
import sys
import types

import gridfs
import mongomock
import pytest
from mongomock.gridfs import enable_gridfs_integration

# Lets the real gridfs code work against the in-memory database.
enable_gridfs_integration()

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, '..', 'main.py')

# Set before importing: the app reads its configuration at import time.
os.environ.setdefault('MONGO_URI', 'mongodb://127.0.0.1:1/traveller_test'
                                  '?serverSelectionTimeoutMS=50')
os.environ.setdefault('SECRET_KEY', 'test-secret-key')
os.environ.setdefault('GROQ_API_KEY', 'gsk_test')

class FakeMongo(object):
    """Stands in for the PyMongo handle: same .db, an in-memory database."""

    def __init__(self):
        self.db = mongomock.MongoClient().db


def load_main():
    source = io.open(SOURCE, encoding='utf-8').read()

    module = types.ModuleType('traveller_main')
    module.__file__ = SOURCE
    exec(compile(source, SOURCE, 'exec'), module.__dict__)

    module.mongo = FakeMongo()
    module.fs = gridfs.GridFS(module.mongo.db)

    return module


main = load_main()


@pytest.fixture()
def app():
    main.app.config['TESTING'] = True
    return main.app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture(autouse=True)
def fresh_state():
    """A clean database and empty rate-limit buckets for every test."""
    main.mongo = FakeMongo()
    main.fs = gridfs.GridFS(main.mongo.db)

    for bucket in (
        main.LOGIN_BUCKETS,
        main.REGISTER_BUCKETS,
        main.UPLOAD_BUCKETS,
        main.AI_RATE_BUCKETS,
        main.FORGOT_BUCKETS,
        main.FORGOT_EMAIL_BUCKETS,
        main.RESET_BUCKETS,
        main.FORUM_POST_BUCKETS,
        main.FORUM_COMMENT_BUCKETS,
        main.FOLLOW_BUCKETS,
        main.FEEDBACK_BUCKETS,
        main.APPEAL_BUCKETS
    ):
        bucket.clear()

    yield


def make_user(username, email=None, password='secret123', role=None,
              accepted=True):
    user = {
        "username": username,
        "email": email or (username + '@example.com'),
        "password": main.bcrypt.generate_password_hash(password).decode('utf-8'),
        "profile_pic": main.DEFAULT_PROFILE_PIC,
        "community_joined_at": main.utc_now(),
        "created_at": main.utc_now()
    }

    # Signing up walks a person through the rules, so a test account has
    # agreed to them unless the test says otherwise.
    if accepted:
        user['rules_version'] = main.RULES_VERSION
        user['rules_accepted_at'] = main.utc_now()

    if role:
        user['role'] = role

    result = main.mongo.db.users.insert_one(user)
    user['_id'] = result.inserted_id

    return user


def token_for(user):
    return main.issue_auth_token(user)


def auth(user):
    return {'Authorization': 'Bearer ' + token_for(user)}
