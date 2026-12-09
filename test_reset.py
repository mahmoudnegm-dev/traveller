"""The reset flow end to end, in process: no SMTP, no network.

The mail sender is replaced so the token it would have posted is captured here,
then the same token is used to set a new password and sign in with it. Every
call has an expected status now, so this file reports a pass or a fail instead
of printing whatever came back.
"""
import io, os, types, json
import gridfs, mongomock
from mongomock.gridfs import enable_gridfs_integration

enable_gridfs_integration()

# The checks below run against a module built from this file's own
# environment. Everything they write is put back before the module body ends,
# so the next test file in the same pytest process starts clean.
_ENV_SNAPSHOT = dict(os.environ)

os.environ.setdefault('MONGO_URI', 'mongodb://127.0.0.1:1/traveller_local?serverSelectionTimeoutMS=50')
os.environ.setdefault('SECRET_KEY', 'local-secret')
os.environ.setdefault('GROQ_API_KEY', 'gsk_test')
os.environ.setdefault('ADMIN_USERNAMES', 'local_admin')

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, 'main.py')
source = io.open(SOURCE, encoding='utf-8').read()
module = types.ModuleType('traveller_main')
module.__file__ = SOURCE
exec(compile(source, SOURCE, 'exec'), module.__dict__)

class FakeMongo(object):
    def __init__(self):
        self.db = mongomock.MongoClient().db

module.mongo = FakeMongo()
module.fs = gridfs.GridFS(module.mongo.db)

sent = []

def fake_mail(to_address, username, token):
    sent.append({'to': to_address, 'username': username, 'token': token})
    return True

module.send_reset_mail = fake_mail
# Recovery stays off unless a transport is configured, so the script says one is.
module.mail_configured = lambda: True
app = module.app
client = app.test_client()

checks = []

def show(label, response, expect, extra=''):
    body = response.get_json(silent=True)
    print('%-42s %s %s %s' % (label, response.status_code, json.dumps(body)[:90] if body else '', extra))
    checks.append((label, response.status_code, expect))
    return body

show('register', client.post('/register', json={
    'username': 'local_a', 'email': 'local_a@example.com', 'password': 'Old-Pass-1!'
}), 201)
show('login with the old password', client.post('/login', json={
    'email': 'local_a@example.com', 'password': 'Old-Pass-1!'
}), 200)
show('forgot: unknown address', client.post('/svc/auth/forgot-password', json={'email': 'nobody@example.com'}), 200)
show('forgot: real address', client.post('/svc/auth/forgot-password', json={'email': 'local_a@example.com'}), 200, 'mails=%d' % len(sent))

token = sent[0]['token'] if sent else ''
print('token captured:', bool(token), 'length', len(token))

show('reset with a made-up token', client.post('/svc/auth/reset-password', json={'token': 'nope', 'password': 'New-Pass-2!'}), 400)
show('reset with a short password', client.post('/svc/auth/reset-password', json={'token': token, 'password': 'short'}), 400)
show('reset for real', client.post('/svc/auth/reset-password', json={'token': token, 'password': 'New-Pass-2!'}), 200)
show('reset again with the same token', client.post('/svc/auth/reset-password', json={'token': token, 'password': 'Third-Pass-3!'}), 400)
show('login with the old password', client.post('/login', json={
    'email': 'local_a@example.com', 'password': 'Old-Pass-1!'
}), 401)
show('login with the new password', client.post('/login', json={
    'email': 'local_a@example.com', 'password': 'New-Pass-2!'
}), 200)

# One reset mail, one token, and it cannot be spent twice.
if sent:
    checks.append(('one reset mail went out', 1, len(sent)))

failures = [(label, got, want) for (label, got, want) in checks if got != want]

# Put the environment back the way pytest found it.
os.environ.clear()
os.environ.update(_ENV_SNAPSHOT)


def test_reset_flow():
    assert not failures, failures


if __name__ == '__main__':
    raise SystemExit(1 if failures else 0)
