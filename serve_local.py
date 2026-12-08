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
module.app.run(host='127.0.0.1', port=5001, debug=False, use_reloader=False)
