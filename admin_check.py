import json, urllib.request, urllib.error
API='http://127.0.0.1:5001'
def call(path, token=None, method='GET', body=None):
    req=urllib.request.Request(API+path, method=method)
    req.add_header('accept','application/json')
    if token: req.add_header('Authorization','Bearer '+token)
    data=None
    if body is not None:
        data=json.dumps(body).encode(); req.add_header('content-type','application/json')
    try:
        with urllib.request.urlopen(req, data) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b'{}')
        except Exception: return e.code, {}
    except Exception as e:
        return 0, {'error':str(e)[:80]}

def register(name):
    call('/register','POST',None) if False else None
    return call('/register', None, 'POST', {'username':name,'email':name+'@example.com','password':'Local-Pass-1!'})

for n in ('local_admin','local_a','local_b'):
    register(n)
def login(name):
    st, body = call('/login', None, 'POST', {'email':name+'@example.com','password':'Local-Pass-1!'})
    return body.get('token'), body.get('user_id')

t_admin, id_admin = login('local_admin')
for _t in (login('local_a')[0], login('local_b')[0]):
    call('/api/community/accept-rules', _t, 'POST', {})
t_a, id_a = login('local_a')
t_b, id_b = login('local_b')

rows=[]
def check(label, path, token, method='GET', body=None, expect=200):
    st, resp = call(path, token, method, body)
    rows.append((label, st, st in (expect, 201) or st==expect, str(resp)[:90]))

# a member writes, then asks for the badge
check('member sends', '/api/community/send', t_a, 'POST', {'room':'global_group','username':'local_a','message':'hello from a'}, 201)
check('member asks for badge', '/api/community/request-verification', t_b, 'POST', {'reason':'I write the guides'}, 201)
check('member opens support', '/api/community/support-open', t_b, 'POST', {}, 200)
st, sup = call('/api/community/support-open', t_b, 'POST', {})
room = sup.get('room_id')
check('b sends after accepting rules', '/api/community/send', t_b, 'POST', {'room':'global_group','username':'local_b','message':'hello from b'}, 201)
check('member writes to support', '/api/community/send', t_b, 'POST', {'room':room,'username':'local_b','message':'help me'}, 201)

# the admin side
check('admin sees verification requests', '/api/admin/verification-requests', t_admin)
check('admin grants the badge', '/api/admin/verification/local_b/grant', t_admin, 'POST', {'reason':'checked the guides'}, 200)
check('admin sees support threads', '/api/admin/support/threads', t_admin)
check('admin answers support', '/api/admin/support/reply', t_admin, 'POST', {'room':room,'message':'on it'}, 201)
check('admin bans', '/api/admin/users/local_b/ban', t_admin, 'POST', {'reason':'testing'}, 200)
check('banned sign-in is refused', '/login', None, 'POST', {'email':'local_b@example.com','password':'Local-Pass-1!'}, 403)
check('admin unbans', '/api/admin/users/local_b/unban', t_admin, 'POST', {}, 200)
check('admin chat reports', '/api/admin/chat-reports', t_admin)
check('admin reports queue', '/api/admin/reports', t_admin)

# a normal member on the same routes
for path, method, body in (
    ('/api/admin/verification-requests','GET',None),
    ('/api/admin/support/threads','GET',None),
    ('/api/admin/chat-reports','GET',None),
    ('/api/admin/reports','GET',None),
    ('/api/admin/users/local_admin/ban','POST',{'reason':'nope'}),
    ('/api/admin/users/local_admin/remove-from-community','POST',{}),
):
    check('member blocked: '+path, path, t_a, method, body, 403)

# the badge shows on the message the member wrote after the grant
st, rows_hist = call('/api/community/history?room=global_group&username=local_a&limit=5', t_a)
badge = [(r['username'], r.get('verified')) for r in rows_hist] if isinstance(rows_hist,list) else rows_hist
for r in rows: print(('PASS' if r[2] else 'FAIL'), r[0], r[1], r[3][:70])
print('history_verified:', badge)
