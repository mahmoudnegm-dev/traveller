"""The API on this machine, against an in-memory database, so the chat can be
walked through end to end before anything is deployed."""
import io, os, types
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

# The local harness never sends real mail: it records the reset link the server
# would have posted, so the browser test can open it.
class _FakeAnswer(object):
    status_code = 200
    text = 'OK'


def _fake_post(url, **kwargs):
    if 'emailjs' in str(url) or 'brevo' in str(url):
        params = (kwargs.get('json') or {}).get('template_params') or {}
        link = params.get('reset_link')
        if link:
            io.open('/tmp/reset-link.txt', 'w', encoding='utf-8').write(link)
        return _FakeAnswer()
    raise RuntimeError('network is off in the local harness')


module.requests.post = _fake_post

module.app.run(host='127.0.0.1', port=5001, debug=False, use_reloader=False)
