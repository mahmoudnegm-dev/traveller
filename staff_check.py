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

for n in ('local_admin','local_a','local_b'):
    call('/register', None, 'POST', {'username':n,'email':n+'@example.com','password':'Local-Pass-1!'})

def login(n):
    st, b = call('/login', None, 'POST', {'email':n+'@example.com','password':'Local-Pass-1!'})
    return b.get('token')

ta=login('local_admin'); t_a=login('local_a'); t_b=login('local_b')
print('1 staff list as admin      ', call('/api/admin/staff', ta)[0])
st, body = call('/api/admin/staff', ta)
print('2 staff rows               ', [(s['username'], s['role'], s['is_env_admin']) for s in body.get('staff', [])])
print('3 moderator role for local_a', call('/api/admin/staff/local_a/role', ta, 'POST', {'role':'moderator'})[0])
print('4 old token of local_a     ', call('/api/community/me', t_a)[0])
t_a2 = login('local_a')
print('5 new token of local_a     ', call('/api/community/me', t_a2)[0])
print('6 moderator on admin route ', call('/api/admin/staff', t_a2)[0], call('/api/admin/staff', t_a2)[1].get('code'))
print('7 demote the last admin    ', call('/api/admin/staff/local_admin/role', ta, 'POST', {'role':'user'}))
print('8 promote local_b to admin ', call('/api/admin/staff/local_b/role', ta, 'POST', {'role':'admin'})[0])
print('9 now demote local_admin   ', call('/api/admin/staff/local_admin/role', ta, 'POST', {'role':'user'})[0])
st, body = call('/api/admin/audit', ta)
print('10 audit as ex-admin       ', st, body.get('code'))
t_b2 = login('local_b')
st, body = call('/api/admin/audit', t_b2)
print('11 audit as new admin      ', st, [(e['action'], e['actor'], e['target']) for e in body.get('entries', [])])
print('12 audit as member         ', call('/api/admin/audit', t_a2)[0])
print('13 bad role                ', call('/api/admin/staff/local_a/role', t_b2, 'POST', {'role':'superuser'})[0])
