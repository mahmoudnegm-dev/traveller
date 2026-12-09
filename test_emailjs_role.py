"""EmailJS reset wiring and the stored admin role, in process."""
import io, os, types, json
import gridfs, mongomock
from mongomock.gridfs import enable_gridfs_integration
enable_gridfs_integration()

# The checks below run against a module built from this file's own
# environment. Everything they write is put back before the module body
# ends, so the next test file in the same pytest process starts clean.
_ENV_SNAPSHOT = dict(os.environ)

os.environ.setdefault('MONGO_URI','mongodb://127.0.0.1:1/traveller_local?serverSelectionTimeoutMS=50')
os.environ.setdefault('SECRET_KEY','local-secret')
os.environ.setdefault('GROQ_API_KEY','gsk_test')
os.environ.setdefault('ADMIN_USERNAMES','local_admin')
os.environ.pop('SMTP_HOST',None); os.environ.pop('BREVO_API_KEY',None)
os.environ['EMAILJS_PRIVATE_KEY']='test-private-key'
HERE=os.path.dirname(os.path.abspath(__file__)); SOURCE=os.path.join(HERE,'main.py')
module=types.ModuleType('traveller_main'); module.__file__=SOURCE
exec(compile(io.open(SOURCE,encoding='utf-8').read(),SOURCE,'exec'),module.__dict__)
class FakeMongo:
    def __init__(self): self.db=mongomock.MongoClient().db
module.mongo=FakeMongo(); module.fs=gridfs.GridFS(module.mongo.db)

posts=[]
class FakeResp:
    status_code=200
    text='OK'
def fake_post(url, **kw):
    posts.append((url, kw.get('json')))
    return FakeResp()
module.requests.post=fake_post
client=module.app.test_client()
ok=bad=0
def check(label, cond, extra=''):
    global ok,bad
    if cond: ok+=1; print('  ok   ',label,extra)
    else: bad+=1; print('  FAIL ',label,extra)

# register + login: the env name becomes a stored role
r=client.post('/register',json={'username':'local_admin','email':'local_admin@example.com','password':'TestPass1234','country':'Egypt'})
check('register',r.status_code==201,r.status_code)
r=client.post('/login',json={'username':'local_admin','password':'TestPass1234'})
token=r.get_json()['token']
check('login',r.status_code==200)
doc=module.mongo.db.users.find_one({'username':'local_admin'})
check('login wrote role=admin onto the account',doc.get('role')=='admin',doc.get('role'))
r=client.get('/svc/me',headers={'Authorization':'Bearer '+token})
check('/svc/me reports admin',r.get_json()['user'].get('role')=='admin',r.get_json()['user'].get('role'))
r=client.get('/api/admin/reports',headers={'Authorization':'Bearer '+token})
check('admin route opens with the stored role',r.status_code==200,r.status_code)
# a rename keeps the permission
client.post('/api/update-profile',json={'username':'smart_traveller_admin','display_name':'Smart Traveller Admin'},headers={'Authorization':'Bearer '+token})
r=client.get('/api/admin/reports',headers={'Authorization':'Bearer '+token})
check('admin route still opens after the rename',r.status_code==200,r.status_code)

# forgot password goes out through EmailJS
r=client.post('/svc/auth/forgot-password',json={'email':'local_admin@example.com'})
check('forgot-password accepted',r.status_code==200,r.get_json().get('message','')[:60])
# Two mails leave this run: the registration code, then the reset link. The
# reset is the one this check is about, so it is found by its template rather
# than by position.
check('two EmailJS calls: the signup code, then the reset',len(posts)==2,len(posts))
url,payload=next(((u,p) for (u,p) in posts if p.get('template_id')=='template_din5e95'),('',{}))
check('posted to api.emailjs.com',url.startswith('https://api.emailjs.com'),url)
check('service id',payload.get('service_id')=='service_2iqruip',payload.get('service_id'))
check('public key',payload.get('user_id')=='QDJfboXBljO5dFA7P',payload.get('user_id'))
check('the reset template that exists',payload.get('template_id')=='template_din5e95',payload.get('template_id'))
check('private key travels as accessToken',payload.get('accessToken')=='test-private-key',bool(payload.get('accessToken')))
link=(payload.get('template_params') or {}).get('reset_link','')
check('reset link in the template params','token=' in link,link[:80])
check('to_email is the account',(payload.get('template_params') or {}).get('to_email')=='local_admin@example.com')
signup=[p for (u,p) in posts if p.get('template_id')!='template_din5e95']
check('the signup mail went out on its own template',len(signup)==1,[p.get('template_id') for p in signup])
check('the signup mail carries no reset link','token=' not in str((signup[0].get('template_params') or {}) if signup else ''))
print('\n%d ok, %d failed'%(ok,bad))
if __name__ == '__main__':
    raise SystemExit(1 if bad else 0)



# Put the environment back the way pytest found it.
os.environ.clear()
os.environ.update(_ENV_SNAPSHOT)


def test_emailjs_role():
    """Collected by pytest: the checks above run at import, this reports them."""
    assert bad == 0, '%d of %d emailjs/role checks failed' % (bad, ok + bad)

