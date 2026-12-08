"""The reset flow end to end, in process: no SMTP, no network.

The mail sender is replaced so the token it would have posted is captured here,
then the same token is used to set a new password and sign in with it.
"""
import io, os, types, json
import gridfs, mongomock
from mongomock.gridfs import enable_gridfs_integration

enable_gridfs_integration()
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
app = module.app
client = app.test_client()

def show(label, response, extra=''):
    body = response.get_json(silent=True)
    print('%-42s %s %s %s' % (label, response.status_code, json.dumps(body)[:90] if body else '', extra))
    return body

show('register', client.post('/register', json={
    'username': 'local_a', 'email': 'local_a@example.com', 'password': 'Old-Pass-1!'
}))
show('login with the old password', client.post('/login', json={
    'email': 'local_a@example.com', 'password': 'Old-Pass-1!'
}))
show('forgot: unknown address', client.post('/svc/auth/forgot-password', json={'email': 'nobody@example.com'}))
show('forgot: real address', client.post('/svc/auth/forgot-password', json={'email': 'local_a@example.com'}), 'mails=%d' % len(sent))

token = sent[0]['token'] if sent else ''
print('token captured:', bool(token), 'length', len(token))

show('reset with a made-up token', client.post('/svc/auth/reset-password', json={'token': 'nope', 'password': 'New-Pass-2!'}))
show('reset with a short password', client.post('/svc/auth/reset-password', json={'token': token, 'password': 'short'}))
show('reset for real', client.post('/svc/auth/reset-password', json={'token': token, 'password': 'New-Pass-2!'}))
show('reset again with the same token', client.post('/svc/auth/reset-password', json={'token': token, 'password': 'Third-Pass-3!'}))
show('login with the old password', client.post('/login', json={
    'email': 'local_a@example.com', 'password': 'Old-Pass-1!'
}))
show('login with the new password', client.post('/login', json={
    'email': 'local_a@example.com', 'password': 'New-Pass-2!'
}))
