"""The free-model router: the failover table, in process, with no network."""
import io, os, types, json
import gridfs, mongomock
from mongomock.gridfs import enable_gridfs_integration
enable_gridfs_integration()

# The checks below run against a module built from this file's own
# environment. Everything they write is put back before the module body
# ends, so the next test file in the same pytest process starts clean.
_ENV_SNAPSHOT = dict(os.environ)
_ORIGINAL_POST = __import__('requests').post
_ORIGINAL_SLEEP = __import__('time').sleep

os.environ.setdefault('MONGO_URI','mongodb://127.0.0.1:1/traveller_local?serverSelectionTimeoutMS=50')
os.environ.setdefault('SECRET_KEY','local-secret')
os.environ['GEMINI_API_KEY']='gemini-test'
os.environ['GROQ_API_KEY_CHAT']='groq-test'
os.environ['OPENROUTER_API_KEY']='or-test'
os.environ['CLOUDFLARE_ACCOUNT_ID']='cf-account'
os.environ['CLOUDFLARE_AI_TOKEN']='cf-token'
os.environ['COHERE_API_KEY']='cohere-test'
os.environ.pop('ZAI_API_KEY',None)
HERE=os.path.dirname(os.path.abspath(__file__)); SOURCE=os.path.join(HERE,'main.py')
module=types.ModuleType('traveller_main'); module.__file__=SOURCE
exec(compile(io.open(SOURCE,encoding='utf-8').read(),SOURCE,'exec'),module.__dict__)
class FakeMongo:
    def __init__(self): self.db=mongomock.MongoClient().db
module.mongo=FakeMongo(); module.fs=gridfs.GridFS(module.mongo.db)

ok=bad=0
def check(label, cond, extra=''):
    global ok,bad
    if cond: ok+=1; print('  ok   ',label,extra)
    else: bad+=1; print('  FAIL ',label,extra)

class Ans:
    def __init__(self,status,payload=None,text='',headers=None):
        self.status_code=status; self._p=payload or {}; self.text=text or json.dumps(self._p); self.headers=headers or {}
    def json(self): return self._p

def gemini_ok(text):
    return Ans(200,{'candidates':[{'content':{'parts':[{'text':text}]}}]})

script=[]      # list of callables: (url, kwargs) -> Ans or Exception
calls=[]       # (provider, model, payload)
def fake_post(url, **kw):
    calls.append((url, kw.get('json') or {}, kw.get('headers') or {}))
    if not script: raise AssertionError('unexpected call to '+url)
    step=script.pop(0)
    out=step(url, kw)
    if isinstance(out, Exception): raise out
    return out

module.requests.post=fake_post
module.time.sleep=lambda *_: None

def body(max_tokens=1500, messages=None):
    return {'model':'openai/gpt-oss-120b','messages':messages or [{'role':'user','content':'Where in Luxor?'}],'max_tokens':max_tokens,'temperature':0.3,'reasoning_effort':'low'}

def reset_db():
    module.mongo.db[module.LLM_STATE].drop()
    del calls[:]; del script[:]

def by_model(model):
    return [c for c in calls if (c[1].get('model')==model) or (model in c[0])]

print('-- the chain is built from the keys that exist')
chain=[e['model'] for e in module.llm_registry()]
print('    ', chain)
check('chat starts at the Flash-Lite workhorse', module.llm_chain('chat')[0]['model']=='gemini-3.5-flash-lite', module.llm_chain('chat')[0]['model'])
check('the plan order starts at the quality tier', module.llm_chain('plan')[0]['model']=='gemini-3.8-flash', module.llm_chain('plan')[0]['model'])
check('Z.ai is out of the chain', 'glm-4.7-flash' not in chain)
check('Gemma 4 is in the chain', 'gemma-4-31b-it' in chain)

print('-- 1. the first model answers')
reset_db()
script.append(lambda u,k: gemini_ok('Karnak at sunrise'))
resp, model = module.llm_post(body(), 'chat', 35)
check('answered by the Flash-Lite workhorse', model=='gemini-3.5-flash-lite', model)
check('one hop only', len(calls)==1, len(calls))
check('text comes back in OpenAI shape', resp.json()['choices'][0]['message']['content']=='Karnak at sunrise')
check('reasoning_effort never sent to Gemini', 'reasoning_effort' not in (calls[0][1] or {}), list((calls[0][1] or {}).keys())[:6])

print('-- 2. 429 with Retry-After cools that model and moves on')
reset_db()
script.append(lambda u,k: Ans(429,{'error':{'message':'rate'}},headers={'Retry-After':'30'}))
script.append(lambda u,k: gemini_ok('second model answers'))
resp, model = module.llm_post(body(), 'chat', 35)
check('moved to the next model', model=='gemini-3.1-flash-lite', model)
state=module.llm_state('gemini-3.5-flash-lite')
check('cooldown stored', bool(state.get('cooldown_until')), state.get('cooldown_until'))
ready,why=module.llm_available({'model':'gemini-3.5-flash-lite','rpm':15,'rpd':500,'long_ok':True},'short')
check('cooled model is skipped next time', not ready and why=='cooldown_until', why)

print('-- 3. a daily quota stops the model until the provider reset')
reset_db()
script.append(lambda u,k: Ans(429,{'error':{'message':'RESOURCE_EXHAUSTED: per day'}},headers={'X-RateLimit-Reset':'1800000000'}))
script.append(lambda u,k: gemini_ok('ok'))
module.llm_post(body(), 'chat', 35)
state=module.llm_state('gemini-3.5-flash-lite')
check('cooldown points at the reset moment', bool(state.get('cooldown_until')), state.get('cooldown_until'))

print('-- 4. 402 disables the provider for the day')
reset_db()
script.append(lambda u,k: Ans(402,{'error':{'message':'credits'}}))
script.append(lambda u,k: gemini_ok('ok'))
module.llm_post(body(), 'chat', 35)
state=module.llm_state('gemini-3.5-flash-lite')
check('disabled_until set', bool(state.get('disabled_until')), state.get('disabled_until'))

print('-- 5. 5xx gets one retry on the same model, then the next one')
reset_db()
script.append(lambda u,k: Ans(500,{'error':{'message':'boom'}}))
script.append(lambda u,k: Ans(500,{'error':{'message':'boom'}}))
script.append(lambda u,k: gemini_ok('after the retry'))
resp, model = module.llm_post(body(), 'chat', 35)
check('two calls to the first model', len(by_model('gemini-3.5-flash-lite'))==2, len(by_model('gemini-3.5-flash-lite')))
check('then the next model answered', model=='gemini-3.1-flash-lite', model)

print('-- 6. a timeout moves on without waiting')
reset_db()
script.append(lambda u,k: module.requests.Timeout())
script.append(lambda u,k: gemini_ok('quick one'))
resp, model = module.llm_post(body(), 'chat', 35)
check('timeout skipped to the next model', model=='gemini-3.1-flash-lite', model)

print('-- 7. a context-length error shrinks the prompt and retries the same model')
reset_db()
long_ctx='passage '*600
script.append(lambda u,k: Ans(400,{'error':{'message':'context length exceeded'}}))
script.append(lambda u,k: gemini_ok('fits now'))
resp, model = module.llm_post(body(messages=[{'role':'user','content':long_ctx}]), 'chat', 35)
check('same model retried', model=='gemini-3.5-flash-lite', model)
check('two calls to it', len(by_model('gemini-3.5-flash-lite'))==2, len(by_model('gemini-3.5-flash-lite')))
second=[c for c in calls if 'gemini-3.5-flash-lite' in c[0]][1][1]
sent=json.dumps(second)
check('the retry carried a shorter prompt', len(sent) < len(long_ctx), (len(sent), len(long_ctx)))

print('-- 8. an empty 200 is not an answer')
reset_db()
script.append(lambda u,k: Ans(200,{'candidates':[]}))
script.append(lambda u,k: gemini_ok('real answer'))
resp, model = module.llm_post(body(), 'chat', 35)
check('empty answer skipped', model=='gemini-3.1-flash-lite', model)

print('-- 9. three failures open the breaker')
reset_db()
for _ in range(3):
    script.append(lambda u,k: Ans(500,{'error':{'message':'down'}}))
    script.append(lambda u,k: Ans(500,{'error':{'message':'down'}}))
    script.append(lambda u,k: gemini_ok('later'))
    module.llm_post(body(), 'chat', 35)
state=module.llm_state('gemini-3.5-flash-lite')
check('breaker opened', bool(state.get('breaker_until')), state.get('breaker_until'))

print('-- 10. every model exhausted gives one human sentence')
reset_db()
for _ in range(40):
    script.append(lambda u,k: Ans(429,{'error':{'message':'slow down'}},headers={'Retry-After':'60'}))
resp, model = module.llm_post(body(), 'chat', 35)
check('model reported as none', model=='none', model)
check('503 with a readable message', resp.status_code==503 and 'busy' in resp.json()['error']['message'].lower(), resp.json()['error']['message'][:60])

print('-- 11. Groq keeps its own parameters and a small ceiling')
reset_db()
for _ in range(3):
    script.append(lambda u,k: Ans(429,{'error':{'message':'rate'}},headers={'Retry-After':'60'}))
script.append(lambda u,k: Ans(200,{'choices':[{'message':{'content':'groq answer'}}]}))
resp, model = module.llm_post(body(max_tokens=1500), 'chat', 35)
groq_calls=[c for c in calls if 'api.groq.com' in c[0]]
check('groq answered', model=='openai/gpt-oss-120b', model)
if groq_calls:
    sent=groq_calls[-1][1]
    check('the caller ceiling is forwarded, not trimmed', int(sent.get('max_tokens') or 0)==1500, sent.get('max_tokens'))
    check('reasoning_effort kept for Groq', 'reasoning_effort' in sent, list(sent.keys()))

print('\n%d ok, %d failed'%(ok,bad))



# Put the environment back the way pytest found it.
os.environ.clear()
os.environ.update(_ENV_SNAPSHOT)
# The exec'd module swaps requests.post for its stub on the shared module;
# put the real one back so later files are not talking to a fake.
__import__('requests').post = _ORIGINAL_POST
# The script also swaps time.sleep for a no-op on the shared module, which
# would quietly stop every later test's waits.
__import__('time').sleep = _ORIGINAL_SLEEP


def test_router():
    """Collected by pytest: the checks above run at import, this reports them."""
    assert bad == 0, '%d of %d router checks failed' % (bad, ok + bad)


if __name__ == '__main__':
    raise SystemExit(1 if bad else 0)

