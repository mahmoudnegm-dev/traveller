import os
import math
from flask import Flask, jsonify, request, make_response, Response
from flask_bcrypt import Bcrypt
from flask_cors import CORS
from flask_pymongo import PyMongo
from bson.objectid import ObjectId
from bson import json_util
from gridfs import GridFS
from datetime import datetime, timedelta, timezone

# Web Push is optional: without the library or the keys the site runs
# exactly as before and the endpoints say push is not configured.
try:

    from pywebpush import webpush, WebPushException

except Exception:

    webpush = None

    class WebPushException(Exception):

        response = None
import base64
import hashlib
import io
import ipaddress
import json
import random
import socket
import time
import threading
import re
import secrets
import urllib.parse
import uuid
import smtplib
import html

try:

    from zoneinfo import ZoneInfo

except Exception:

    ZoneInfo = None
from html.parser import HTMLParser
import requests
from flask import g
from itsdangerous import (
    BadSignature,
    SignatureExpired,
    URLSafeTimedSerializer
)
from dotenv import load_dotenv

# The live chat channel. Optional on purpose: with its two environment
# variables unset it does nothing, and the chat polls exactly as it does today.
import realtime


# ============================================================
# 1. ENVIRONMENT / APP CONFIG
# ============================================================

load_dotenv()

app = Flask(__name__)

# Kept as a name: a signing key that is printed in the repository is not a
# secret, and the token code below treats it as absent.
DEFAULT_SECRET_KEY = 'secure_prod_key_2026'

app.config['SECRET_KEY'] = os.environ.get(
    'SECRET_KEY',
    DEFAULT_SECRET_KEY
)

app.config['MONGO_URI'] = os.environ.get('MONGO_URI')

app.config['JSON_SORT_KEYS'] = False


# ============================================================
# 2. CORS
# ============================================================

# Credentialed requests cannot carry a wildcard origin - browsers refuse the
# combination outright, so the allowlist is explicit.
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        'ALLOWED_ORIGINS',
        'https://smart-ai.runasp.net,http://localhost:5173,http://localhost:8099,http://127.0.0.1:8099'
    ).split(',')
    if origin.strip()
]

CORS(
    app,
    resources={r"/*": {"origins": ALLOWED_ORIGINS}},
    supports_credentials=True
)


# Endpoints whose body is the same for every caller, and that set their own
# caching. Everything else answers per-caller and must not be stored.
PUBLIC_CACHE_ENDPOINTS = (
    'get_community_media',
)


@app.after_request
def after_request(response):
    # Echo the caller's origin only when it is on the allowlist.
    origin = request.headers.get('Origin', '')

    if origin in ALLOWED_ORIGINS:

        response.headers[
            'Access-Control-Allow-Origin'
        ] = origin

        # The session cookie travels with the request, so the browser only
        # hands the response back to the page when this is true. A wildcard
        # origin cannot be combined with it, which is why the origin above is
        # echoed rather than starred.
        response.headers[
            'Access-Control-Allow-Credentials'
        ] = 'true'

        response.headers.add(
            'Vary',
            'Origin'
        )

    response.headers[
        'X-Content-Type-Options'
    ] = 'nosniff'

    response.headers.add(
        'Access-Control-Allow-Headers',
        'Content-Type,Authorization,X-Requested-With'
    )

    response.headers.add(
        'Access-Control-Allow-Methods',
        'GET,PUT,POST,DELETE,OPTIONS'
    )

    response.headers.add(
        'Access-Control-Max-Age',
        '86400'
    )

    # Every JSON answer this app serves is per-caller: his own rows, his own
    # view of somebody else's, or the list of who is online right now. A shared
    # cache that stored one and handed it to the next caller would leak names,
    # an inbox or a presence list, and the only thing separating two callers is
    # a token in a header the cache is not keyed on. So: private, and not
    # stored at all - presence is stale in thirty seconds anyway.
    #
    # The media route is the exception, which is why this is keyed on the
    # endpoint: its bytes are the same for everyone and it sets its own long
    # cache, so overriding it here would cost bandwidth and gain nothing.
    if (
        response.mimetype == 'application/json'
        and request.endpoint not in PUBLIC_CACHE_ENDPOINTS
    ):

        response.headers['Cache-Control'] = 'private, no-store'

        vary = [
            token.strip()
            for token in response.headers.get('Vary', '').split(',')
            if token.strip()
        ]

        if 'Authorization' not in vary:
            vary.append('Authorization')

        response.headers['Vary'] = ', '.join(vary)

    # Which model answered, for our own counts. A header, so it never reaches
    # anything a visitor reads on the page.
    served_by = getattr(g, 'ai_model', None)

    if served_by:

        response.headers['X-AI-Model'] = served_by

    return response


# ============================================================
# 3. DATABASE
# ============================================================

mongo = PyMongo(app)

bcrypt = Bcrypt(app)

# MongoDB GridFS
# Used for community files / images / voice notes
try:
    fs = GridFS(mongo.db)
except Exception:
    fs = None


# ============================================================
# 4. AI CONFIGURATION
# ============================================================

GROQ_API_URL = (
    "https://api.groq.com/openai/v1/chat/completions"
)

GROQ_API_KEY = os.environ.get(
    "GROQ_API_KEY",
    "gsk_xxxx"
)

# Per-route keys, with the single GROQ_API_KEY as fallback.
GROQ_API_KEY_CHAT = (
    os.environ.get("GROQ_API_KEY_CHAT")
    or GROQ_API_KEY
)
GROQ_API_KEY_PLACES = (
    os.environ.get("GROQ_API_KEY_PLACES")
    or GROQ_API_KEY
)


def ai_key_for(route):
    if route == "places":
        return GROQ_API_KEY_PLACES
    return GROQ_API_KEY_CHAT



# A key that is out of quota should cost a retry, not the page. Extra keys
# arrive in GROQ_API_KEYS, comma-separated, and are tried after the route's own.
GROQ_EXTRA_KEYS = tuple(
    key.strip()
    for key in os.environ.get("GROQ_API_KEYS", "").split(",")
    if key.strip()
)

GROQ_QUOTA_STATUS = 429


def groq_key_chain(route):
    """The keys to try for this route, its own first, each one once."""
    ordered = [
        ai_key_for(route)
    ]

    for other in ("chat", "places"):

        ordered.append(
            ai_key_for(other)
        )

    ordered.extend(
        GROQ_EXTRA_KEYS
    )

    chain = []

    for key in ordered:

        if key and key not in chain:

            chain.append(key)

    return chain


def groq_post_with_keys(body, route, timeout):
    """One pass through the keys for one model, each key tried once."""
    chain = groq_key_chain(route)

    if not chain:

        chain = [
            ai_key_for(route)
        ]

    response = None

    for key in chain:

        response = requests.post(
            GROQ_API_URL,
            json=body,
            headers={
                "Authorization": (
                    f"Bearer {key}"
                ),
                "Content-Type": (
                    "application/json"
                )
            },
            timeout=timeout
        )

        if response.status_code != GROQ_QUOTA_STATUS:

            return response

    return response


def groq_post(body, route, timeout):
    """POST to Groq: the keys in turn, then the fallback model once.

    A 429 is a limit, not the caller's mistake, so the next key gets the same
    request. Groq counts its limits per organisation and per model, so when
    every key is spent the same request goes once to the fallback model,
    which carries its own daily allowance. One pass, then the honest answer.
    Returns the response and the model that produced it.
    """
    model = body.get('model')

    response = groq_post_with_keys(
        body,
        route,
        timeout
    )

    if response.status_code != GROQ_QUOTA_STATUS:

        return response, model

    if model == AI_FALLBACK_MODEL:

        return response, model

    fallback_body = dict(body)

    fallback_body['model'] = AI_FALLBACK_MODEL

    response = groq_post_with_keys(
        fallback_body,
        route,
        timeout
    )

    return response, AI_FALLBACK_MODEL



# ============================================================
# 4c. FREE-MODEL ROUTER
# ============================================================
#
# One request, one answer, whichever free model can carry it. The chain is
# ordered by quality for this project; a model that is cooling down, out of
# its own quota or behind an open breaker is skipped before it is called, so
# the user sees one answer and never a provider error.
#
# Counters live in Mongo because a serverless function forgets everything
# between requests.

LLM_STATE = 'llm_router_state'

LLM_EXHAUSTED_MESSAGE = (
    'الخدمة مشغولة دلوقتي، جرّب تاني بعد شوية · '
    'The assistant is busy right now, try again in a moment'
)

# Minutes and days are counted in UTC, the way the providers reset them.
LLM_BREAKER_AFTER = 3

LLM_BREAKER_MINUTES = 5


def cohere_model_from_catalog(default='command-a'):
    """The first Cohere model the provider itself still lists."""
    try:

        rows = mongo.db[AI_CATALOG_COLLECTION].find({'provider': 'cohere', 'listed': True})

        names = sorted(str(row.get('model')) for row in rows if row.get('model'))

    except Exception:

        return default

    for name in names:

        if name.startswith('command'):

            return name

    return names[0] if names else default



AI_LIMITS_COLLECTION = 'ai_model_limits'


def ai_limit_override(model):
    """Rate limits an operator copied from the provider's own console."""
    try:

        return mongo.db[AI_LIMITS_COLLECTION].find_one({'model': model}) or {}

    except Exception:

        return {}



def llm_registry():
    """Every free model this deployment can reach, with its real free limits.

    The numbers are the ones the providers publish (AI Studio for Gemini, the
    console for the rest). A model with no key is simply not in the list, so a
    missing key degrades the chain instead of breaking it.
    """
    chain = []

    gemini_key = os.environ.get('GEMINI_API_KEY', '').strip()

    if gemini_key:
        # The workhorses: 500 a day each, and the ones normal traffic lands on.
        chain.append({
            'model': 'gemini-3.5-flash-lite', 'provider': 'gemini',
            'rpm': 15, 'rpd': 500, 'long_ok': True
        })
        chain.append({
            'model': 'gemini-3.1-flash-lite', 'provider': 'gemini',
            'rpm': 15, 'rpd': 500, 'long_ok': True
        })
        # The quality tier: 20 a day each, kept for whole itineraries.
        chain.append({
            'model': 'gemini-3.6-flash', 'provider': 'gemini',
            'rpm': 5, 'rpd': 20, 'long_ok': True
        })
        chain.append({
            'model': 'gemini-3.8-flash', 'provider': 'gemini',
            'rpm': 5, 'rpd': 20, 'long_ok': True
        })
        # 14,400 a day but only 16K tokens a minute: bulk and short answers.
        chain.append({
            'model': 'gemma-4-31b-it', 'provider': 'gemini',
            'rpm': 30, 'rpd': 14400, 'long_ok': False
        })
        # The widest context on the free tier, and the newest preview.
        chain.append({
            'model': 'gemini-4-hydrogen', 'provider': 'gemini',
            'rpm': 5, 'rpd': 20, 'long_ok': True
        })
        chain.append({
            'model': 'gemini-3-flash-preview', 'provider': 'gemini',
            'rpm': 5, 'rpd': 20, 'long_ok': True
        })

    if (
        os.environ.get('GROQ_API_KEY', '').strip()
        or os.environ.get('GROQ_API_KEY_CHAT', '').strip()
        or os.environ.get('GROQ_API_KEY_PLACES', '').strip()
        or os.environ.get('GROQ_API_KEYS', '').strip()
    ):
        # Groq's free tier drops to 10 requests a minute and 100 a day per
        # model on Dec 14, 2026, so the counters use those numbers already.
        chain.append({
            'model': 'openai/gpt-oss-120b', 'provider': 'groq',
            'rpm': 10, 'rpd': 100, 'long_ok': False
        })
        # A photo plus a question is a normal request here, so one vision
        # model sits next to the workhorse.
        chain.append({
            'model': 'qwen/qwen3.8-27b', 'provider': 'groq',
            'rpm': 10, 'rpd': 100, 'long_ok': True
        })
        chain.append({
            'model': 'openai/gpt-oss-20b', 'provider': 'groq',
            'rpm': 10, 'rpd': 100, 'long_ok': False
        })

    if os.environ.get('OPENROUTER_API_KEY', '').strip():
        chain.append({
            'model': 'nvidia/nemotron-3-ultra-550b-a55b:free',
            'provider': 'openrouter', 'rpm': 20, 'rpd': 50, 'long_ok': True
        })
        # Gemma 4 is the only free model whose maker documents its languages.
        chain.append({
            'model': 'google/gemma-4-31b-it:free', 'provider': 'openrouter',
            'rpm': 20, 'rpd': 50, 'long_ok': True
        })
        chain.append({
            'model': 'meta/muse-ember-1.1:free', 'provider': 'openrouter',
            'rpm': 20, 'rpd': 50, 'long_ok': True
        })
        chain.append({
            'model': 'nvidia/nemotron-3.5-super-vl:free', 'provider': 'openrouter',
            'rpm': 20, 'rpd': 50, 'long_ok': True
        })

    if (
        os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip()
        and os.environ.get('CLOUDFLARE_AI_TOKEN', '').strip()
    ):
        chain.append({
            'model': '@cf/openai/gpt-oss-120b', 'provider': 'cloudflare',
            'rpm': 20, 'rpd': 200, 'long_ok': True
        })
        # Qwen on Workers AI reads images and sits inside the free neurons.
        chain.append({
            'model': '@cf/qwen/qwen3.8-27b', 'provider': 'cloudflare',
            'rpm': 20, 'rpd': 200, 'long_ok': True
        })

    if os.environ.get('ZAI_API_KEY', '').strip():
        # Three Flash models are free on Z.AI. Its rate limits are not
        # published, so they stay cautious until the console numbers are
        # recorded in ai_model_limits.
        for zai_model in ('GLM-4.7-Flash', 'GLM-4.5-Flash', 'GLM-4.6V-Flash'):
            chain.append({
                'model': zai_model, 'provider': 'zai',
                'rpm': 20, 'rpd': 200, 'long_ok': True
            })

    if os.environ.get('COHERE_API_KEY', '').strip():
        chain.append({
            'model': cohere_model_from_catalog(), 'provider': 'cohere',
            'rpm': 20, 'rpd': 33, 'long_ok': True
        })

    for entry in chain:
        override = ai_limit_override(entry['model'])
        for field in ('rpm', 'rpd', 'long_ok'):
            if field in override:
                entry[field] = override[field]

    return chain


# Which model goes first depends on what is being asked: the bubble wants the
# cheap workhorse, a whole itinerary wants the quality tier while its 20 a day
# last, and bulk classification wants the model with 14,400 a day.
AI_TASK_CAPABILITY = {
    'vision': 'vision',
    'classify': 'chat',
    'moderate': 'chat',
    'plan': 'chat',
    'chat': 'chat'
}

LLM_TASK_ORDER = {
    'chat': [
        'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite',
        'openai/gpt-oss-120b', 'gemini-3.6-flash', 'gemini-3.8-flash',
        'nvidia/nemotron-3-ultra-550b-a55b:free', '@cf/openai/gpt-oss-120b',
        'command-a', 'gemma-4-31b-it'
    ],
    'plan': [
        'gemini-3.8-flash', 'gemini-3.6-flash',
        'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite',
        'nvidia/nemotron-3-ultra-550b-a55b:free', '@cf/openai/gpt-oss-120b',
        'command-a', 'openai/gpt-oss-120b', 'gemma-4-31b-it'
    ],
    # An image question may only go to a model that reads images.
    'vision': [
        'gemini-3.8-flash', 'gemini-3.6-flash',
        'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'
    ],
    # Short safety and quality checks: the cheap, high-volume models.
    'moderate': [
        'gemma-4-31b-it', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite',
        'openai/gpt-oss-120b', 'command-a'
    ],
    'classify': [
        'gemma-4-31b-it', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite',
        'openai/gpt-oss-120b', 'gemini-3.6-flash', 'gemini-3.8-flash',
        'nvidia/nemotron-3-ultra-550b-a55b:free', '@cf/openai/gpt-oss-120b',
        'command-a'
    ]
}


def llm_chain(task='chat'):
    """The registry in the order this kind of request should try it."""
    available = llm_registry()
    by_model = {entry['model']: entry for entry in available}
    order = LLM_TASK_ORDER.get(task) or LLM_TASK_ORDER['chat']

    chain = [by_model[model] for model in order if model in by_model]

    # A task that needs a capability only ever sees models that have it.
    needed = AI_TASK_CAPABILITY.get(task)

    if needed:

        capable = [
            entry for entry in chain
            if needed in ((AI_MODEL_META.get(entry['model']) or {}).get('caps') or [])
        ]

        if capable:

            chain = capable

    # Anything a future key adds that the order does not name yet still gets
    # used, after the models this project ranked.
    named = {entry['model'] for entry in chain}
    chain.extend([entry for entry in available if entry['model'] not in named])

    return chain


def llm_buckets(now=None):
    """(day key, minute key) in UTC, the way the providers count."""
    now = now or utc_now()
    return now.strftime('%Y-%m-%d'), now.strftime('%Y-%m-%dT%H:%M')


def llm_state(model):
    return mongo.db[LLM_STATE].find_one({'model': model}) or {}


def llm_save_state(model, fields):
    mongo.db[LLM_STATE].update_one(
        {'model': model},
        {'$set': fields},
        upsert=True
    )


def llm_available(entry, budget, now=None):
    """Whether this model may be called right now, and why not when it may not."""
    now = now or utc_now()

    state = llm_state(entry['model'])

    for key in ('cooldown_until', 'breaker_until', 'disabled_until'):
        until = state.get(key)
        if isinstance(until, datetime) and until > now:
            return False, key

    day_key, minute_key = llm_buckets(now)

    if state.get('day') == day_key and int(state.get('day_count') or 0) >= entry['rpd']:
        return False, 'daily_quota'

    if (
        state.get('minute') == minute_key
        and int(state.get('minute_count') or 0) >= entry['rpm']
    ):
        return False, 'minute_quota'

    return True, ''


def llm_count(entry, now=None):
    """One call against this model's minute and day buckets."""
    now = now or utc_now()
    day_key, minute_key = llm_buckets(now)
    state = llm_state(entry['model'])

    day_count = int(state.get('day_count') or 0) if state.get('day') == day_key else 0
    minute_count = (
        int(state.get('minute_count') or 0)
        if state.get('minute') == minute_key else 0
    )

    llm_save_state(entry['model'], {
        'day': day_key, 'day_count': day_count + 1,
        'minute': minute_key, 'minute_count': minute_count + 1
    })


def llm_fail(entry, kind, detail=''):
    """Record a failed hop and open the breaker when it keeps failing."""
    now = utc_now()
    state = llm_state(entry['model'])
    failures = int(state.get('consecutive_failures') or 0) + 1

    fields = {
        'consecutive_failures': failures,
        'last_error': kind,
        'last_error_at': now,
        'last_error_detail': str(detail)[:200]
    }

    if failures >= LLM_BREAKER_AFTER:
        fields['breaker_until'] = now + timedelta(minutes=LLM_BREAKER_MINUTES)

    llm_save_state(entry['model'], fields)


def llm_ok(entry):
    llm_save_state(entry['model'], {
        'consecutive_failures': 0,
        'last_ok_at': utc_now()
    })


def llm_cool(entry, seconds=None, until=None, disable=False):
    """Park a model: a short cooldown, a daily stop, or a provider that is out."""
    now = utc_now()

    if until is None:
        until = now + timedelta(seconds=max(1, int(seconds or 60)))

    key = 'disabled_until' if disable else 'cooldown_until'
    llm_save_state(entry['model'], {key: until})


def llm_next_midnight(now=None):
    now = now or utc_now()
    return (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def llm_retry_after(response):
    """The seconds a provider asked us to wait, when it says so."""
    raw = ''

    try:
        raw = response.headers.get('Retry-After', '') or ''
    except Exception:
        raw = ''

    try:
        return max(1, int(float(str(raw).strip())))
    except (TypeError, ValueError):
        return None


def llm_reset_at(response):
    """The moment a daily quota comes back, from the provider's own header."""
    raw = ''

    try:
        raw = (
            response.headers.get('X-RateLimit-Reset', '')
            or response.headers.get('x-ratelimit-reset', '')
        )
    except Exception:
        raw = ''

    try:
        stamp = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return None

    # Either a unix stamp or a number of seconds from now.
    if stamp > 1000000000:
        return datetime.utcfromtimestamp(stamp)

    return utc_now() + timedelta(seconds=max(1, stamp))


def llm_is_daily_quota(response, detail):
    text = ''

    try:
        text = (response.text or '')[:600]
    except Exception:
        text = ''

    text = (text + ' ' + json.dumps(detail or {})[:600]).lower()

    markers = (
        'per day', 'per-day', 'daily', 'free-models-per-day',
        'resource_exhausted', 'quota', 'exceeded your current quota'
    )

    return any(marker in text for marker in markers)


class LLMResponse(object):
    """The OpenAI-shaped answer every provider is translated into."""

    def __init__(self, status_code, payload, text=''):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


def llm_openai_payload(text, model, usage=None):
    return {
        "id": "llm-" + str(int(time.time() * 1000)),
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop"
            }
        ],
        "usage": usage or {}
    }


def llm_messages_text(messages):
    """The whole conversation as one block, for providers without roles."""
    lines = []

    for message in messages or []:
        role = str((message or {}).get('role') or 'user')
        content = (message or {}).get('content')

        if isinstance(content, list):
            content = ' '.join(
                str(part.get('text') or '')
                for part in content
                if isinstance(part, dict)
            )

        lines.append(role + ': ' + str(content or ''))

    return '\n\n'.join(lines)


def llm_gemini_parts(messages):
    """Gemini keeps the system prompt apart from the turns."""
    system = []
    turns = []

    for message in messages or []:
        role = str((message or {}).get('role') or 'user')
        content = (message or {}).get('content')

        if isinstance(content, list):
            content = ' '.join(
                str(part.get('text') or '')
                for part in content
                if isinstance(part, dict)
            )

        content = str(content or '')

        if role == 'system':
            system.append(content)
            continue

        turns.append({
            'role': 'model' if role == 'assistant' else 'user',
            'parts': [{'text': content}]
        })

    return '\n\n'.join(system), turns


def llm_call_gemini(entry, body, timeout):
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    system, turns = llm_gemini_parts(body.get('messages'))

    payload = {
        'contents': turns or [{'role': 'user', 'parts': [{'text': 'Hello'}]}],
        'generationConfig': {
            'temperature': float(body.get('temperature', 0.3)),
            'maxOutputTokens': int(body.get('max_tokens') or 2000)
        }
    }

    if system:
        payload['systemInstruction'] = {'parts': [{'text': system}]}

    answer = requests.post(
        'https://generativelanguage.googleapis.com/v1beta/models/'
        + entry['model'] + ':generateContent',
        headers={
            'Content-Type': 'application/json',
            'x-goog-api-key': key
        },
        json=payload,
        timeout=timeout
    )

    if answer.status_code != 200:
        return answer, ''

    try:
        detail = answer.json()
    except Exception:
        return answer, ''

    candidates = detail.get('candidates') or []

    if not candidates:
        return answer, ''

    parts = (
        (candidates[0].get('content') or {}).get('parts') or []
    )

    text = ''.join(str(part.get('text') or '') for part in parts)

    return answer, text.strip()


def llm_call_openai_style(entry, body, timeout, url, headers):
    payload = {
        'model': entry['model'],
        'messages': body.get('messages') or [],
        'temperature': float(body.get('temperature', 0.3)),
        'max_tokens': int(body.get('max_tokens') or 2000)
    }

    if entry['provider'] == 'groq' and body.get('reasoning_effort'):
        payload['reasoning_effort'] = body['reasoning_effort']

    if body.get('response_format'):
        payload['response_format'] = body['response_format']

    answer = requests.post(url, headers=headers, json=payload, timeout=timeout)

    if answer.status_code != 200:
        return answer, ''

    try:
        detail = answer.json()
    except Exception:
        return answer, ''

    try:
        text = detail['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        return answer, ''

    return answer, str(text or '').strip()


def llm_call_cloudflare(entry, body, timeout):
    account = os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip()
    token = os.environ.get('CLOUDFLARE_AI_TOKEN', '').strip()

    answer = requests.post(
        'https://api.cloudflare.com/client/v4/accounts/'
        + account + '/ai/run/' + entry['model'],
        headers={
            'Authorization': 'Bearer ' + token,
            'Content-Type': 'application/json'
        },
        json={
            'messages': body.get('messages') or [],
            'temperature': float(body.get('temperature', 0.3)),
            'max_tokens': int(body.get('max_tokens') or 2000)
        },
        timeout=timeout
    )

    if answer.status_code != 200:
        return answer, ''

    try:
        detail = answer.json()
    except Exception:
        return answer, ''

    result = detail.get('result') or {}
    text = result.get('response') or result.get('text') or ''

    if isinstance(text, dict):
        text = text.get('content') or ''

    return answer, str(text or '').strip()


def llm_call(entry, body, timeout, route='chat'):
    """One provider call, translated into (response, text)."""
    provider = entry['provider']

    if provider == 'groq':
        # The existing path already rotates keys and its own fallback model.
        groq_body = dict(body)
        groq_body['model'] = entry['model']
        answer, served = groq_post(groq_body, route, timeout)

        if answer.status_code != 200:
            return answer, '', served

        try:
            detail = answer.json()
        except Exception:
            return answer, '', served

        try:
            return answer, str(
                detail['choices'][0]['message']['content'] or ''
            ).strip(), served
        except (KeyError, IndexError, TypeError):
            return answer, '', served

    if provider == 'gemini':
        answer, text = llm_call_gemini(entry, body, timeout)
        return answer, text, entry['model']

    if provider in ('openrouter', 'cohere', 'zai'):
        urls = {
            'openrouter': 'https://openrouter.ai/api/v1/chat/completions',
            'cohere': 'https://api.cohere.ai/compatibility/v1/chat/completions',
            'zai': 'https://api.z.ai/api/paas/v4/chat/completions'
        }
        keys = {
            'openrouter': 'OPENROUTER_API_KEY',
            'cohere': 'COHERE_API_KEY',
            'zai': 'ZAI_API_KEY'
        }
        answer, text = llm_call_openai_style(
            entry, body, timeout, urls[provider],
            {
                'Authorization': 'Bearer '
                + os.environ.get(keys[provider], ''),
                'Content-Type': 'application/json'
            }
        )
        return answer, text, entry['model']

    if provider == 'openrouter_removed':
        return llm_call_openai_style(
            entry, body, timeout,
            'https://openrouter.ai/api/v1/chat/completions',
            {
                'Authorization': 'Bearer ' + os.environ.get('OPENROUTER_API_KEY', ''),
                'Content-Type': 'application/json'
            }
        )

    if provider == 'cohere':
        return llm_call_openai_style(
            entry, body, timeout,
            'https://api.cohere.ai/compatibility/v1/chat/completions',
            {
                'Authorization': 'Bearer ' + os.environ.get('COHERE_API_KEY', ''),
                'Content-Type': 'application/json'
            }
        )

    if provider == 'zai':
        return llm_call_openai_style(
            entry, body, timeout,
            'https://api.z.ai/api/paas/v4/chat/completions',
            {
                'Authorization': 'Bearer ' + os.environ.get('ZAI_API_KEY', ''),
                'Content-Type': 'application/json'
            }
        )

    if provider == 'cloudflare':
        answer, text = llm_call_cloudflare(entry, body, timeout)
        return answer, text, entry['model']

    raise ValueError('unknown provider ' + str(provider))


def llm_has_image(messages):
    """True when any turn carries an image part, so only vision models may answer."""
    for message in messages or []:

        content = (message or {}).get('content')

        if not isinstance(content, list):

            continue

        for part in content:

            if not isinstance(part, dict):

                continue

            kind = str(part.get('type') or '').lower()

            if 'image' in kind or 'inline_data' in part:

                return True

    return False


def llm_shrink(body):
    """Drop the least useful context when a model says the prompt is too long.

    The retrieved passages are the oldest long blocks, so the middle of a long
    user turn and every system message stay; the tail of the conversation is
    what the question is usually about.
    """
    messages = list(body.get('messages') or [])

    if not messages:
        return None

    for index in range(len(messages) - 1, -1, -1):
        content = messages[index].get('content')

        if isinstance(content, str) and len(content) > 400:
            messages[index] = dict(messages[index])
            messages[index]['content'] = content[: int(len(content) * 0.5)]
            return dict(body, messages=messages)

    if len(messages) > 1:
        return dict(body, messages=messages[1:])

    return None


def llm_is_context_error(response, detail):
    text = ''

    try:
        text = (response.text or '')[:400]
    except Exception:
        text = ''

    text = (text + ' ' + json.dumps(detail or {})[:400]).lower()

    return any(
        marker in text
        for marker in ('context length', 'too long', 'maximum context',
                       'context_length_exceeded', 'token limit')
    )


def llm_post(body, route, timeout):
    """Ask the chain, in order, until one model answers.

    Returns (response, model) with the same shape the Groq path returns, so
    every caller keeps working. Failover happens only before an answer exists,
    so the user never sees two half answers stitched together.
    """
    budget = 'long' if (
        int(body.get('max_tokens') or 0) > 2000
        or route == 'places'
    ) else 'short'

    messages = body.get('messages') or []

    task = 'plan' if route == 'places' else 'chat'

    if llm_has_image(messages):

        task = 'vision'
    candidates = llm_chain(task)

    if budget == 'long':
        # Long itineraries go to the models with room for them first; the
        # short-turn models stay at the end of the chain rather than vanishing.
        candidates = (
            [e for e in candidates if e.get('long_ok')]
            + [e for e in candidates if not e.get('long_ok')]
        )

    hop_notes = []

    for entry in candidates:
        ready, why = llm_available(entry, budget)

        if not ready:
            hop_notes.append(entry['model'] + ':' + str(why))
            continue

        attempt_body = dict(body)

        # reasoning_effort belongs to the GPT-OSS family on Groq; every other
        # provider rejects it.
        if entry['provider'] != 'groq':
            attempt_body.pop('reasoning_effort', None)

        tried_after_5xx = False
        shrunk = False

        while True:
            llm_count(entry)

            try:
                answer, text, served = llm_call(
                    entry, attempt_body, timeout, route
                )
            except requests.Timeout:
                llm_fail(entry, 'timeout')
                break
            except Exception as exc:
                llm_fail(entry, 'network', exc)
                break

            status = answer.status_code

            if status == 200 and text:
                llm_ok(entry)

                if entry['provider'] == 'groq':
                    # Groq's own answer already has the shape the caller
                    # reads, finish_reason included.
                    return answer, served or entry['model']

                return LLMResponse(
                    200,
                    llm_openai_payload(text, served or entry['model'])
                ), served or entry['model']

            if status == 200:
                # A 200 with nothing usable in it is not an answer.
                llm_fail(entry, 'empty_answer')
                break

            try:
                detail = answer.json()
            except Exception:
                detail = {}

            if status == 429:
                seconds = llm_retry_after(answer)
                reset = llm_reset_at(answer)

                if reset and llm_is_daily_quota(answer, detail):
                    llm_cool(entry, until=reset)
                elif llm_is_daily_quota(answer, detail):
                    llm_cool(entry, until=llm_next_midnight())
                else:
                    llm_cool(entry, seconds=seconds or 60)

                llm_fail(entry, 'rate_limited', detail)
                hop_notes.append(entry['model'] + ':429')
                break

            if status in (402, 403):
                llm_cool(entry, until=llm_next_midnight(), disable=True)
                llm_fail(entry, 'provider_disabled', detail)
                hop_notes.append(entry['model'] + ':' + str(status))
                break

            if status == 400 and not llm_is_context_error(answer, detail):
                return answer, served or entry['model']

            if status == 400 and llm_is_context_error(answer, detail) and not shrunk:
                smaller = llm_shrink(attempt_body)

                if smaller is not None:
                    attempt_body = smaller
                    shrunk = True
                    continue

            if status == 503 and entry['provider'] == 'gemini':
                llm_fail(entry, 'capacity', detail)
                hop_notes.append(entry['model'] + ':503')
                break

            if 500 <= status < 600:
                if not tried_after_5xx:
                    tried_after_5xx = True
                    time.sleep(0.4 + random.random() * 0.4)
                    continue

                llm_fail(entry, 'server_error', detail)
                hop_notes.append(entry['model'] + ':5xx')
                break

            llm_fail(entry, 'http_' + str(status), detail)
            hop_notes.append(entry['model'] + ':' + str(status))
            break

    # Nothing left: one short sentence a person can act on, never a trace.
    app.logger.warning(
        'llm router exhausted for route %s after %d hops: %s',
        route,
        len(hop_notes),
        ', '.join(hop_notes) or 'nothing ready'
    )

    return LLMResponse(
        503,
        {
            "error": {
                "message": LLM_EXHAUSTED_MESSAGE,
                "code": "all_models_busy"
            }
        },
        text=LLM_EXHAUSTED_MESSAGE
    ), 'none'


# ============================================================
# 5. CONSTANTS / HELPERS
# ============================================================

DEFAULT_PROFILE_PIC = "static/uploads/default.jpg"

GLOBAL_ROOM = "global_group"

MAX_HISTORY_LIMIT = 100

MAX_SEARCH_LIMIT = 100

LOGIN_BUCKETS = {}

REGISTER_BUCKETS = {}

UPLOAD_BUCKETS = {}

# The feedback form is open to everyone, so it gets its own small ceiling.
FEEDBACK_BUCKETS = {}

MAX_FEEDBACK_NAME = 80

MAX_FEEDBACK_MESSAGE = 2000

# One upload, in bytes. Vercel refuses anything past 4.5 MB anyway; this
# is the limit that holds when the app runs somewhere else.
# Photos are shrunk in the browser before they are sent, so what arrives
# is a few hundred KB. This cap is the backstop: on the free 512 MB cluster
# a 10 MB upload filled the database in about fifty pictures, and a full
# database takes logins and posts down with it, not only the picture.
MAX_UPLOAD_BYTES = 2 * 1024 * 1024

# A chat file is not a picture: a phone video, a PDF, a voice note. One file
# is capped at 10 MB and one account at 25 MB in total, because the free
# cluster is 512 MB shared by everybody and a chat that fills it takes logins
# down with it, not only the file.
CHAT_MEDIA_MAX_BYTES = 10 * 1024 * 1024

CHAT_MEDIA_USER_QUOTA_BYTES = 25 * 1024 * 1024

# Vercel refuses a request body past 4.5 MB, so anything bigger arrives in
# pieces through the upload session routes. Three megabytes a piece is a round
# number under that ceiling, and small enough that a retry costs little.
CHAT_MEDIA_CHUNK_BYTES = 3 * 1024 * 1024

# The page draws the thumbnail and reads the length; the server checks that
# the picture is a picture and the number is a sane length.
CHAT_THUMBNAIL_MAX_BYTES = 512 * 1024

CHAT_VIDEO_MAX_SECONDS = 600

CHAT_VOICE_MAX_SECONDS = 600

CHAT_MEDIA_KINDS = ('image', 'audio', 'video', 'document')

UPLOAD_SESSION_COLLECTION = 'community_upload_sessions'

UPLOAD_CHUNK_COLLECTION = 'community_upload_chunks'

UPLOAD_SESSION_TTL_SECONDS = 6 * 60 * 60


def upload_size_label(size=None):
    """How the cap reads in a sentence, so the message names the real limit."""

    size = MAX_UPLOAD_BYTES if size is None else size

    if size >= 1024 * 1024:

        megabytes = round(size / (1024.0 * 1024.0), 1)

        if megabytes == int(megabytes):

            return "%d MB" % int(megabytes)

        return "%.1f MB" % megabytes

    if size >= 1024:

        return "%d KB" % int(round(size / 1024.0))

    return "%d bytes" % size


def utc_now():
    """
    Centralized UTC datetime helper.
    """
    return datetime.utcnow()


def iso_utc(dt=None):
    """
    Convert datetime to frontend-friendly ISO string.
    """
    if dt is None:
        dt = utc_now()

    return dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def safe_object_id(value):
    """
    Safely convert a value into ObjectId.
    """
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def normalize_limit(value, default=50, maximum=MAX_HISTORY_LIMIT):
    """
    Safely normalize pagination limits.
    """
    try:
        value = int(value)
    except Exception:
        value = default

    if value < 1:
        value = default

    if value > maximum:
        value = maximum

    return value


def get_user_by_username(username):
    """
    Get user by username.
    """
    if not username:
        return None

    return mongo.db.users.find_one({
        "username": username
    })


def get_user_by_id(user_id):
    """
    Get user by MongoDB ID.
    """
    object_id = safe_object_id(user_id)

    if not object_id:
        return None

    return mongo.db.users.find_one({
        "_id": object_id
    })


def get_profile_pic(username):
    """
    Get user's current profile picture.
    """
    user = get_user_by_username(username)

    if user:
        return user.get(
            'profile_pic',
            DEFAULT_PROFILE_PIC
        )

    return DEFAULT_PROFILE_PIC


def get_community_joined_at(username):
    """
    Returns the exact community registration timestamp.

    New users receive community_joined_at during registration.

    Old accounts that don't have the field are treated as
    existing community members so their old history is preserved.
    """
    user = get_user_by_username(username)

    if not user:
        return None

    return user.get('community_joined_at')


def serialize_datetime(value):
    """
    Convert Mongo datetime/string safely for JSON.
    """
    if isinstance(value, datetime):
        return iso_utc(value)

    if value is None:
        return None

    return str(value)


def live_message_filter(now=None):
    """Messages that have not reached the end of their life yet."""
    now = now or utc_now()

    return {
        "$or": [
            {"expires_at": {"$exists": False}},
            {"expires_at": None},
            {"expires_at": {"$gt": now}}
        ]
    }


def build_message_response(msg):
    """
    Normalize old and new community messages.

    This keeps compatibility with existing frontend code while
    exposing the new message capabilities.
    """

    created_at = msg.get('created_at')

    if isinstance(created_at, datetime):
        created_at_value = iso_utc(created_at)
    elif created_at:
        created_at_value = str(created_at)
    else:
        created_at_value = None

    reactions = msg.get(
        'reactions',
        {}
    )

    if not isinstance(reactions, dict):
        reactions = {}

    reaction_counts = {}

    for emoji in reactions.values():
        if emoji:
            reaction_counts[emoji] = (
                reaction_counts.get(emoji, 0) + 1
            )

    read_by = msg.get(
        'read_by',
        []
    )

    if not isinstance(read_by, list):
        read_by = []

    poll = msg.get('poll')

    if poll and isinstance(poll, dict):
        options = poll.get(
            'options',
            []
        )

        normalized_options = []

        for option in options:
            if isinstance(option, dict):
                normalized_options.append({
                    "id": option.get("id"),
                    "text": option.get("text", ""),
                    "votes": option.get("votes", 0)
                })
            else:
                normalized_options.append({
                    "id": str(option),
                    "text": str(option),
                    "votes": 0
                })

        poll = {
            "question": poll.get(
                "question",
                ""
            ),
            "options": normalized_options,
            "multiple": bool(
                poll.get("multiple", False)
            ),
            "total_votes": poll.get(
                "total_votes",
                sum(
                    int(option.get("votes", 0))
                    for option in normalized_options
                )
            )
        }

    return {
        "msg_id": str(msg.get('_id')),
        "room": msg.get(
            'room',
            GLOBAL_ROOM
        ),

        "username": msg.get(
            'username'
        ),

        "profile_pic": msg.get(
            'profile_pic',
            DEFAULT_PROFILE_PIC
        ),

        "message": msg.get(
            'message',
            ''
        ),

        "file_url": msg.get(
            'file_url',
            ''
        ),

        "file_type": msg.get(
            'file_type',
            ''
        ),

        "file_name": msg.get(
            'file_name',
            ''
        ),

        "file_size": msg.get(
            'file_size',
            0
        ),

        "message_type": msg.get(
            'message_type',
            'text'
        ),

        "voice_duration": msg.get(
            'voice_duration',
            0
        ),

        "reply_to": msg.get(
            'reply_to'
        ),

        "edited": bool(
            msg.get(
                'edited',
                False
            )
        ),

        "deleted": bool(
            msg.get(
                'deleted',
                False
            )
        ),

        "removed_by": msg.get(
            'removed_by'
        ),

        "removed_by_role": msg.get(
            'removed_by_role'
        ),

        "location": msg.get(
            'location'
        ),

        "destination": msg.get(
            'destination'
        ),

        "trip_plan": msg.get(
            'trip_plan'
        ),

        "system_event": msg.get(
            'system_event'
        ),

        "reactions": reactions,

        "reaction_counts": reaction_counts,

        "read_by": read_by,

        "poll": poll,

        "timestamp": msg.get(
            'timestamp',
            ''
        ),

        # The badge belongs to the account, not to the message: it is read
        # here, every time a row is built, so a revoked badge goes away
        # without touching a single message.
        "verified": author_verified(
            msg.get('username')
        ),

        "created_at": created_at_value,

        # A forwarded copy says so, and the row that is pinned in its room
        # says so, on the message itself rather than in a second table.
        "forwarded": bool(msg.get('forwarded')),

        "forwarded_from": msg.get('forwarded_from'),

        "pinned": bool(msg.get('pinned')),

        "mentions": msg.get('mentions') or [],

        "expires_at": (
            iso_utc(msg.get('expires_at'))
            if isinstance(msg.get('expires_at'), datetime)
            else msg.get('expires_at')
        ),

        # The card under a link, built by the server from the page itself.
        "link_preview": msg.get('link_preview'),

        # A video's or a voice note's length, and the picture the page drew
        # for it, so a reader needs no second request to draw the row.
        "media_duration": msg.get('media_duration', 0),

        "thumbnail_url": msg.get('thumbnail_url') or ''
    }


EMAIL_PATTERN = re.compile(
    r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
)


def parse_iso_datetime(value):
    """
    Parse common ISO datetime formats.
    """
    if not value:
        return None

    try:
        value = value.replace(
            'Z',
            ''
        )

        return datetime.fromisoformat(value)

    except Exception:
        return None


def create_indexes():
    """
    Create useful MongoDB indexes.

    Safe to run repeatedly.
    """
    try:
        mongo.db.users.create_index(
            "username",
            unique=True
        )

        mongo.db.users.create_index(
            "email",
            unique=True
        )

        # The lookup keys: unique so two accounts cannot differ only in
        # case, sparse so a row that lost a conflict still exists.
        mongo.db.users.create_index(
            "username_lc",
            unique=True,
            sparse=True
        )

        mongo.db.users.create_index(
            "email_lc",
            unique=True,
            sparse=True
        )

        mongo.db.community_messages.create_index(
            [
                ("room", 1),
                ("created_at", 1)
            ]
        )

        mongo.db.community_messages.create_index(
            [
                ("room", 1),
                ("timestamp", 1)
            ]
        )

        mongo.db.community_messages.create_index(
            [
                ("room", 1),
                ("username", 1)
            ]
        )

        mongo.db.community_messages.create_index(
            [
                ("message", "text")
            ]
        )

        mongo.db.community_starred_messages.create_index(
            [("username", 1), ("msg_id", 1)],
            unique=True
        )

        mongo.db.custom_rooms.create_index(
            "room_id",
            unique=True
        )

        mongo.db.community_presence.create_index(
            "username",
            unique=True
        )

        mongo.db.password_resets.create_index(
            "token_hash",
            unique=True
        )

        mongo.db.password_resets.create_index(
            "expires_at",
            expireAfterSeconds=0
        )

        mongo.db.community_typing.create_index(
            [
                ("room", 1),
                ("username", 1)
            ],
            unique=True
        )

        mongo.db.community_posts.create_index(
            [
                ("created_at", -1),
                ("kind", 1)
            ]
        )

        mongo.db.community_posts.create_index(
            "username"
        )

        mongo.db.community_posts.create_index(
            "repost_key",
            unique=True,
            sparse=True
        )

        mongo.db.community_contests.create_index(
            [("created_at", -1)]
        )
        mongo.db.community_contest_entries.create_index(
            [("contest_id", 1), ("username", 1)],
            unique=True
        )
        mongo.db.community_contest_votes.create_index(
            [("contest_id", 1), ("voter_username", 1)],
            unique=True
        )
        mongo.db.community_contest_votes.create_index(
            [("contest_id", 1), ("entry_id", 1)]
        )
        mongo.db.community_challenges.create_index(
            [("created_at", -1)]
        )
        mongo.db.community_challenge_progress.create_index(
            [("challenge_id", 1), ("username", 1)],
            unique=True
        )
        mongo.db.community_story_likes.create_index(
            [("story_id", 1), ("username", 1)],
            unique=True
        )
        mongo.db.group_invites.create_index(
            [("room_id", 1), ("username", 1), ("status", 1)]
        )
        mongo.db.community_game_rounds.create_index(
            [("username", 1), ("game", 1), ("day", 1)],
            unique=True
        )
        mongo.db.community_game_rounds.create_index(
            [("game", 1), ("day", 1)]
        )
        mongo.db.community_post_comments.create_index(
            [
                ("post_id", 1),
                ("created_at", 1)
            ]
        )

        mongo.db.community_post_comments.create_index(
            "username"
        )

        mongo.db.community_follows.create_index(
            [
                ("follower", 1),
                ("following", 1)
            ],
            unique=True
        )

        mongo.db.community_follows.create_index(
            "following"
        )

        mongo.db[SAVED_COLLECTION].create_index(
            [
                ("username", 1),
                ("post_id", 1)
            ],
            unique=True
        )

        mongo.db[SAVED_COLLECTION].create_index(
            "username"
        )

        mongo.db[POLL_VOTES_COLLECTION].create_index(
            [
                ("post_id", 1),
                ("username", 1)
            ],
            unique=True
        )

        mongo.db.community_notifications.create_index(
            [
                ("user", 1),
                ("created_at", -1)
            ]
        )

        # My plans, newest first, is the list query.
        mongo.db.community_plans.create_index(
            [
                ("owner", 1),
                ("updated_at", -1)
            ]
        )

        # Closing an account finds every file it ever uploaded this way.
        mongo.db['fs.files'].create_index(
            "metadata.username"
        )

        # A piece of a chunked upload is found by its session and its place,
        # and a piece sent twice replaces the first rather than joining it.
        mongo.db[UPLOAD_CHUNK_COLLECTION].create_index(
            [("upload_id", 1), ("index", 1)],
            unique=True
        )

        mongo.db[UPLOAD_SESSION_COLLECTION].create_index(
            "upload_id",
            unique=True
        )

        # The group directory and its search both start from "public".
        mongo.db.custom_rooms.create_index(
            [("is_public", 1), ("closed", 1)]
        )

        # A typing row whose client vanished should not live forever.
        mongo.db.community_typing.create_index(
            "updated_at",
            expireAfterSeconds=3600
        )

        # The desks read their queues newest first: a filter plus a sort
        # wants one index that carries both.
        mongo.db[SAFETY_FLAGS_COLLECTION].create_index(
            [("status", 1), ("created_at", -1)]
        )

        mongo.db[APPEALS_COLLECTION].create_index(
            [("username", 1), ("created_at", -1)]
        )

        mongo.db[APPEALS_COLLECTION].create_index(
            [("status", 1), ("created_at", -1)]
        )

        mongo.db[SECURITY_EVENTS_COLLECTION].create_index(
            [("created_at", -1)]
        )

        # How many reports one post, comment or room has: counted by id.
        mongo.db[REPORTS_COLLECTION].create_index(
            [("target_id", 1)]
        )

        mongo.db[REPORTS_COLLECTION].create_index(
            [("status", 1), ("created_at", -1)]
        )

        # Retention. A notification a year old, a security line half a year
        # old and a story past its own expiry are not worth the space or the
        # exposure: Mongo removes them itself.
        mongo.db.community_notifications.create_index(
            "created_at",
            expireAfterSeconds=365 * 24 * 60 * 60
        )

        mongo.db[SECURITY_EVENTS_COLLECTION].create_index(
            "created_at",
            expireAfterSeconds=180 * 24 * 60 * 60
        )

        mongo.db[HIGHLIGHTS_COLLECTION].create_index(
            "expires_at",
            expireAfterSeconds=0
        )

        mongo.db['community_story_views'].create_index(
            [("story_id", 1), ("viewer", 1)],
            unique=True
        )

        mongo.db['community_mutes'].create_index(
            [("muter", 1), ("muted", 1)],
            unique=True
        )

        # One card per address, and a card nobody read for a week is not
        # worth the space: Mongo removes it itself.
        mongo.db[LINK_PREVIEW_COLLECTION].create_index(
            "url",
            unique=True
        )

        mongo.db[LINK_PREVIEW_COLLECTION].create_index(
            "fetched_at",
            expireAfterSeconds=LINK_PREVIEW_TTL_SECONDS
        )

        # One cleared chat per account per room.
        mongo.db[HIDDEN_CHATS_COLLECTION].create_index(
            [("username", 1), ("room", 1)],
            unique=True
        )

        # One delivery moment per account per room, and the room's page reads
        # them all at once.
        mongo.db[DELIVERY_COLLECTION].create_index(
            [("room", 1), ("username", 1)],
            unique=True
        )

        # An old name has to resolve without reading every account.
        mongo.db.users.create_index(
            "former_usernames.name_lc",
            sparse=True
        )

    except Exception:
        # Never prevent the application from starting
        # because an index already exists or MongoDB temporarily
        # refuses index creation.
        pass


# What a room is. Kept beside is_group, which older rows and older readers
# still carry: nothing here reads is_group to decide what a room is.
ROOM_KIND_GROUP = 'group'
ROOM_KIND_DM = 'dm'
ROOM_KIND_SUPPORT = 'support'
ROOM_KINDS = (ROOM_KIND_GROUP, ROOM_KIND_DM, ROOM_KIND_SUPPORT)

MAX_HASHTAGS = 10
MAX_HASHTAG_LENGTH = 40

GROUP_STATUS_PENDING = 'pending'
GROUP_STATUS_APPROVED = 'approved'
GROUP_STATUS_REJECTED = 'rejected'
GROUP_STATUSES = (
    GROUP_STATUS_PENDING,
    GROUP_STATUS_APPROVED,
    GROUP_STATUS_REJECTED
)


def group_status(room):
    """A group is live unless it says otherwise.

    Rows written before the review queue existed have no status, and they
    were already live, so a missing status reads as approved.
    """
    status = (room.get('status') or '').strip()

    return status if status in GROUP_STATUSES else GROUP_STATUS_APPROVED


def backfill_group_status():
    """Every group that existed before the queue was already live."""
    result = mongo.db.custom_rooms.update_many(
        {"kind": ROOM_KIND_GROUP, "status": {"$exists": False}},
        {"$set": {"status": GROUP_STATUS_APPROVED}}
    )

    return result.modified_count


def room_kind_of(row):
    """What a room is, from the row itself.

    A row written since the kind went in says it. An older row is read from
    what it carries: a support thread is support, a room with no privacy
    setting and at most two people is a one-to-one chat, and anything else
    is a group.
    """
    row = row or {}
    kind = row.get('kind')

    if kind in ROOM_KINDS:
        return kind

    if row.get('is_support'):
        return ROOM_KIND_SUPPORT

    members = [name for name in (row.get('members') or []) if name]

    if not row.get('privacy') and len(members) <= 2:
        return ROOM_KIND_DM

    return ROOM_KIND_GROUP


def backfill_room_kinds():
    """Write the kind onto every room that predates it. Safe to re-run."""
    changed = 0

    rows = list(mongo.db.custom_rooms.find(
        {"kind": {"$nin": list(ROOM_KINDS)}}
    ))

    for row in rows:

        result = mongo.db.custom_rooms.update_one(
            {"_id": row['_id']},
            {"$set": {"kind": room_kind_of(row)}}
        )

        changed += result.modified_count

    return changed


# ============================================================
# 4c. HASHTAGS
# ============================================================

# A tag is a word after a #. Letters and digits only, in any script, so
# Arabic tags work the same as English ones. Punctuation ends a tag, which
# is what stops "#tag," from becoming "tag,".
HASHTAG_PATTERN = re.compile(r'#(\w{1,%d})' % MAX_HASHTAG_LENGTH, re.UNICODE)

HASHTAG_COLLECTION = 'community_hashtags'


def extract_hashtags(text):
    """The tags in a piece of text, lowercased, once each, in order."""
    found = []

    for match in HASHTAG_PATTERN.finditer(text or ''):

        tag = match.group(1).strip('_').lower()

        if tag and tag not in found:

            found.append(tag)

    return found[:MAX_HASHTAGS]


def blocked_hashtags():
    """The tags an admin has switched off."""
    return set(
        row.get('tag')
        for row in mongo.db[HASHTAG_COLLECTION].find(
            {"blocked": True}, {"tag": 1}
        )
    )


def hashtags_for(*parts):
    """The tags a post keeps: what it says, minus the ones staff switched off.

    A blocked tag is not indexed, so it stops trending and its page stops
    listing anything. The words the author wrote are never rewritten.
    """
    off = blocked_hashtags()

    tags = []

    for part in parts:

        for tag in extract_hashtags(part):

            if tag not in off and tag not in tags:

                tags.append(tag)

    return tags[:MAX_HASHTAGS]


def backfill_post_hashtags(limit=2000):
    """Index the tags on posts written before the index existed."""
    rows = list(mongo.db.community_posts.find(
        {"hashtags": {"$exists": False}},
        {"body": 1}
    ).limit(limit))

    changed = 0

    for row in rows:

        mongo.db.community_posts.update_one(
            {"_id": row['_id']},
            {"$set": {"hashtags": hashtags_for(row.get('body'))}}
        )

        changed += 1

    return changed


# What this deployment could not prepare at startup, reported by /health.
STARTUP_PROBLEMS = []


def describe_problem(error):
    """A short, safe description of a startup failure, for /health."""
    detail = re.sub(r"\w+://\S+", "<address>", str(error))
    detail = detail.replace("\n", " ").strip()[:200]
    return ("%s: %s" % (type(error).__name__, detail)).strip(": ")


# Try creating indexes without breaking startup.
try:
    create_indexes()
    backfill_room_kinds()
    backfill_group_status()
    backfill_post_hashtags()
    mongo.db.community_posts.create_index('hashtags')
except Exception as startup_error:

    # A deployment that cannot prepare its indexes or backfills is not
    # healthy, and staying quiet about it is how a missing index lives for
    # months. The reason is kept for /health to report.
    STARTUP_PROBLEMS.append(describe_problem(startup_error))


# ============================================================
# 5b. SIGNED-IN USER
# ============================================================

# How long a sign-in lasts. A month: long enough that the community does not
# ask for a password every day, short enough that a leaked token dies.
AUTH_TOKEN_MAX_AGE = int(
    os.environ.get(
        'AUTH_TOKEN_MAX_AGE',
        60 * 60 * 24 * 30
    )
)

# Roles that may post as "System". A user document can carry "role";
# ADMIN_USERNAMES is the way to promote an account without a database edit.
STAFF_ROLES = (
    'super_admin',
    'admin',
    'moderator'
)

# The owner account. A super admin may do everything an admin may do, plus the
# actions that cannot be undone: wiping data, deleting accounts, changing who
# is staff, changing the platform settings and the points rules, downloading a
# backup, and purging support rooms. Set by name in SUPER_ADMIN_USERNAMES (the
# way the owner is named on the deployment) or by role in the database.
SUPER_ADMIN_ROLE = 'super_admin'


# The owner account is named here as well as on the deployment, so the role
# never depends on a variable being present: SUPER_ADMIN_USERNAMES overrides
# this list when it is set, and the database role overrides both.
DEFAULT_SUPER_ADMIN_USERNAMES = ('mahmoud_mohammed_24117',)


def super_admin_usernames_from_env():
    names = [
        name.strip().lower()
        for name in os.environ.get('SUPER_ADMIN_USERNAMES', '').split(',')
        if name.strip()
    ]

    if names:
        return names

    return [name.strip().lower() for name in DEFAULT_SUPER_ADMIN_USERNAMES if name.strip()]

MAX_USERNAME_LENGTH = 30

# No dots: a username becomes a field name in the reactions and poll-vote
# documents, where a dot would create a nested path instead.
USERNAME_PATTERN = re.compile(
    r'^[A-Za-z0-9_\-]{3,30}$'
)

# Names a real account must never take: the community shows "System" as the
# author of its own events, and staff names invite impersonation.
RESERVED_USERNAMES = (
    'system',
    'admin',
    'administrator',
    'support',
    'smarttraveller'
)

# Longest search text we will look at.
MAX_SEARCH_TEXT = 200


def client_ip():
    """
    Best guess at the caller's address, behind Vercel's proxy.
    """
    return (
        request.headers.get('X-Forwarded-For', '')
        .split(',')[0]
        .strip()
        or request.remote_addr
        or 'unknown'
    )


def token_signing_key():
    """
    The key that signs a login token.

    SECRET_KEY when the host sets one. When it is missing the app falls back
    to a default string that is printed in this repository, which anybody can
    read, so that string is mixed with the database URI - not public - and a
    forged token signed with the bare default stops working.
    """
    secret = str(
        app.config.get('SECRET_KEY') or ''
    )

    if secret and secret != DEFAULT_SECRET_KEY:
        return secret

    return secret + '|' + str(
        app.config.get('MONGO_URI') or ''
    )


def auth_serializer():
    """
    Signs and checks login tokens with the app secret.
    """
    return URLSafeTimedSerializer(
        token_signing_key(),
        salt='traveller-community-session'
    )


def issue_auth_token(user):
    """
    Build the token the client sends back as "Authorization: Bearer ...".
    """
    return auth_serializer().dumps({
        "uid": str(user['_id']),
        "username": user.get('username'),
        # Bumped when the password changes, which retires older tokens.
        "ver": int(user.get('token_version', 0) or 0)
    })


def read_auth_token(token):
    """
    Return the payload of a valid, unexpired token, or None.

    A token that was edited, signed with another key or kept past its age is
    worth nothing.
    """
    if not token:
        return None

    try:
        payload = auth_serializer().loads(
            token,
            max_age=AUTH_TOKEN_MAX_AGE
        )

    except SignatureExpired:
        return None

    except BadSignature:
        return None

    except Exception:
        return None

    if not isinstance(payload, dict):
        return None

    if not payload.get('uid'):
        return None

    return payload


AUTH_COOKIE_NAME = 'st_session'


def request_token():
    """
    The login token and where it came from.

    The Authorization header wins. The cookie is the fallback, for a frontend
    that keeps the session in a cookie across origins.
    """
    token = bearer_token()

    if token:
        return token, 'header'

    cookie = request.cookies.get(
        AUTH_COOKIE_NAME
    )

    if cookie:
        return cookie, 'cookie'

    return None, None


def cross_site_ok():
    """
    Whether a request that carries only a cookie came from one of our pages.

    A cookie is attached by the browser on its own, so it cannot prove where
    the request started. The Origin header can: a page on another site sends
    its own origin, and the browser will not let it lie about that.
    """
    origin = request.headers.get('Origin')

    if origin:
        return origin in ALLOWED_ORIGINS

    # No Origin: same-origin calls and non-browser clients, which cannot ride
    # somebody else's cookie.
    return True


def bearer_token():
    """
    The token from the Authorization header, and never from a cookie.

    A browser does not attach that header on its own, which is what keeps
    these routes out of reach of a cross-site request: another site can make
    the browser send cookies, it cannot make it send this.
    """
    header = request.headers.get('Authorization', '')

    if not header:
        return None

    parts = header.split(None, 1)

    if len(parts) != 2:
        return None

    if parts[0].lower() != 'bearer':
        return None

    return parts[1].strip() or None


# The routes that need a signed-in user. Everything else stays as open as it
# was: status, register, login, feedback, the AI proxies.
PROTECTED_PREFIXES = (
    '/api/community/',
    # The relay's door: it asks who a socket belongs to, with the same token.
    '/api/realtime/',
    '/api/update-profile',
    # Closing your own account is an account surface like the profile.
    '/api/account',
    # The profile read and the verification grant are account surfaces, so
    # they sit behind the same guard as the community: the caller is resolved
    # once, from the token, and never from the body.
    '/api/profile',
    '/api/admin/',
    # A saved plan is the owner's own document, so it sits behind the guard too.
    '/api/plans',
    # The tier read is an account surface: it answers for the caller only.
    '/api/premium',
    # Anything under /api/me answers for the signed-in caller and nobody else.
    '/api/me/',
    # A partner's own door resolves the caller from the token, so it sits behind
    # the same guard; the partner row itself is looked up from that user.
    '/api/partner/'
)

# Media is fetched by <img>, <audio> and <a> tags, which cannot send a header.
# The file id is a random ObjectId, so the URL itself is the capability.
PUBLIC_COMMUNITY_PREFIXES = (
    '/api/community/media/',
    # The sign-up form asks whether a name is free before the account exists.
    # It answers taken, retired, reserved or invalid, and never who holds it.
    '/api/community/username-available',
    # A banned person has no session, and this is the one door left open: it
    # asks for the account's own password and writes a single appeal row.
    '/api/community/appeals/ban',
)


@app.before_request
def require_signed_in_user():
    """
    One guard in front of every community route.

    The caller is resolved here, from the signed token, and the routes read it
    from g.current_user. Nothing they take from the request body decides who
    is calling any more.
    """

    if request.method == 'OPTIONS':
        return None

    path = request.path

    if not path.startswith(PROTECTED_PREFIXES):
        return None

    if path.startswith(PUBLIC_COMMUNITY_PREFIXES):
        return None

    token, source = request_token()

    payload = read_auth_token(
        token
    )

    if not payload:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    if (
        source == 'cookie'
        and request.method not in ('GET', 'HEAD', 'OPTIONS')
        and not cross_site_ok()
    ):

        return jsonify({
            "status": "error",
            "message": "Cross-site request refused."
        }), 403

    user = get_user_by_id(
        payload.get('uid')
    )

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    if int(payload.get('ver', 0) or 0) != int(
        user.get('token_version', 0) or 0
    ):

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    g.current_user = user

    g.token_source = source

    return None


def actor_username():
    """
    Username of the signed-in user, set by the guard above.
    """
    user = getattr(
        g,
        'current_user',
        None
    )

    if not user:
        return None

    return user.get('username')


def actor_id():
    """
    MongoDB id of the signed-in user, as a string.
    """
    user = getattr(
        g,
        'current_user',
        None
    )

    if not user:
        return None

    return str(user.get('_id'))


def is_staff(user=None):
    """
    Whether this account may post as System or moderate a room.

    A "role" on the user document decides. ADMIN_USERNAMES is the escape
    hatch, so an account can be promoted without a database edit.
    """
    if user is None:
        user = getattr(
            g,
            'current_user',
            None
        )

    if not user:
        return False

    if user.get('role') in STAFF_ROLES:
        return True

    admins = [
        name.strip().lower()
        for name in os.environ.get(
            'ADMIN_USERNAMES',
            ''
        ).split(',')
        if name.strip()
    ]

    return str(
        user.get('username', '')
    ).lower() in admins


def is_admin(user=None):
    """Whether this account may verify another one.

    Verification is a statement by the platform about who a person is, so it
    is narrower than staff: role 'admin', or a name in ADMIN_USERNAMES, which
    is how an account is promoted without a database edit. A moderator acts on
    content and does not grant badges.
    """
    if user is None:
        user = getattr(g, 'current_user', None)

    if not user:
        return False

    if user.get('role') in ('admin', SUPER_ADMIN_ROLE):
        return True

    # The owner is the owner even before the role lands on the row.
    if str(user.get('username', '')).lower() in super_admin_usernames_from_env():
        return True

    return str(user.get('username', '')).lower() in [
        name.strip().lower()
        for name in os.environ.get('ADMIN_USERNAMES', '').split(',')
        if name.strip()
    ]


def clean_room(value):
    """
    A room name from the client, as a plain short string.

    A dict or a list here would be read by Mongo as a query operator, so
    anything that is not a string falls back to the global room.
    """
    if not isinstance(value, str):
        return GLOBAL_ROOM

    return value.strip()[:64] or GLOBAL_ROOM


# Every room is public today, and his page opens one without a join step, so
# this stays off and the check below answers "allowed" for everyone. The day a
# room can be private this is the one switch: set ROOMS_REQUIRE_MEMBERSHIP and
# the room routes start refusing a caller who is not in the room, with a code
# the page can act on.
ROOMS_REQUIRE_MEMBERSHIP = os.environ.get(
    'ROOMS_REQUIRE_MEMBERSHIP',
    ''
).strip().lower() in ('1', 'true', 'yes')

# The routes that name a room. Everything else reaches a room through a
# message id, which cannot be guessed.
# Every route that names a room and reads or writes what is said in it. The
# rule is membership, for a chat between two people exactly as for a group: a
# room id is not a password. /unread and /read answer in their own handlers,
# because one asks about every room at once and the other takes a message id.
ROOM_ROUTES = (
    '/api/community/history',
    '/api/community/search',
    '/api/community/send',
    '/api/community/messages/new',
    '/api/community/messages/wait',
    '/api/community/typing',
    '/api/community/poll/create',
    '/api/community/share-location',
    '/api/community/share-destination',
    '/api/community/share-trip-plan'
)


def room_member_names(room):
    """Who counts as being in this room.

    The member list, the creator, and anybody who has posted in it: a person
    who has talked in a room is in it, so turning the rule on never cuts off
    somebody who was already there.
    """
    row = mongo.db.custom_rooms.find_one({"room_id": room})

    names = set(row.get('members') or []) if row else set()

    if row and row.get('creator'):
        names.add(row['creator'])

    for posted in mongo.db.community_messages.find(
        {"room": room},
        {"username": 1}
    ):

        if posted.get('username'):
            names.add(posted['username'])

    return names


def room_access_error(room):
    """None when the caller may use this room, else the response to send.

    The code is stable so the page can act on it without reading the message:
    403 with code "not_a_member" means join the room first, and 404 with
    "no_such_room" means there is nothing to join.
    """
    if room == GLOBAL_ROOM:
        return None

    username = actor_username()

    if not username:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    if is_admin():
        # An admin answers people wherever they are, so the inbox works.
        return None

    row = mongo.db.custom_rooms.find_one({"room_id": room})

    if not row:

        return jsonify({
            "status": "error",
            "message": "That room does not exist.",
            "code": "no_such_room",
            "room": room
        }), 404

    if username in room_member_names(room):
        return None

    return jsonify({
        "status": "error",
        "message": "Join this room to read it.",
        "code": "not_a_member",
        "room": room
    }), 403


@app.before_request
def enforce_room_membership():
    """One place that decides whether the caller may use the room it names.

    Runs after the sign-in guard, so the caller is already resolved. It is on
    for every room: a private chat is as private as a private group.
    """
    if request.method == 'OPTIONS':
        return None

    if request.path not in ROOM_ROUTES:
        return None

    room = clean_room(
        request.args.get('room')
        or (request.get_json(silent=True) or {}).get('room')
    )

    # A handler that was given no room answers with its own 400.
    if not room:
        return None

    return room_access_error(room)


def clean_optional_room(value):
    """
    A room name that may be absent. Anything that is not a plain string
    becomes None, so a dict cannot arrive as a Mongo query operator.
    """
    if not isinstance(value, str):
        return None

    return value.strip()[:64] or None


def server_error(error, message="Something went wrong. Please try again."):
    """
    Log the real reason and answer with a plain one.

    Driver and Python messages carry collection names, host names and file
    paths, so they never reach the caller.
    """
    try:
        app.logger.exception(message)

    except Exception:
        pass

    return jsonify({
        "status": "error",
        "message": message
    }), 500


# ============================================================
# 5c. THE DEFAULT AVATAR
# ============================================================
# An account without a picture of its own is shown this one, at
# <api host>/static/uploads/default.jpg. A serverless deployment
# does not ship the static folder with the function, so the bytes
# travel inside this module and one route serves them.
DEFAULT_AVATAR_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQgFBQQEBQoHBwYIDAoM"
    "DAsKCwsNDhIQDQ4RDgsLEBYQERMUFRUVDA8XGBYUGBIUFRT/2wBDAQMEBAUEBQkFBQkUDQsN"
    "FBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBT/wgAR"
    "CAGQAZADASIAAhEBAxEB/8QAHAABAQACAwEBAAAAAAAAAAAAAAECBwUGCAME/8QAGwEBAAEF"
    "AQAAAAAAAAAAAAAAAAEDBAUGBwL/2gAMAwEAAhADEAAAAfPAuaIAoEgAAC0igAAAAAACKMWU"
    "IAAACLIAAACyAAALSUAAAAAAAAAAAEoxZQgAAIsAgKBIABVAAAAC0xZCKRFEUYsicWUIAAAC"
    "TKEAABFkKJAAKoAAAZAEAAAAAAAAYsicQAASZQgAAAAFUAAFFEAAAP3dm33gL7V/fOwtMy/z"
    "fRYV+v8ARdtL+h5T4/1hofcsT0cbBYAAJRisSABJlCAAAWZAAAoogAAWU7d1f0/g73k/oc4z"
    "4AADDMedem+qfL3RcB+dZnrIIAJRisSABJliAAWgABaIAAVZBLYO+dc7G5psIYa7AAAAaM3n"
    "r/MWuhR0zXZMpCCACUYhICUYgWZAADLHIBACrIJAeiu4dI7vynZgsawAAADqvaunXlLzsOsa"
    "wBJlIQQAY5YpAAkyxLZQADIIAFlRIADcG2vMvprnmeDXr4AAABqvanmrP2PWh0XAgAYrIBAD"
    "EJASwoAFmQCAGUsgkAoN46O++Pr+snUe3cx2IKPsAAdVq+eH0R+n83TddSslbwADHKQggBJl"
    "ikAAABljkAgC09ABQAD67e05bGt6y+3lTumo5Te7UrH19tfLR/S8hR2tp/5TbcWF/QAiwASj"
    "EeQDHKJgAAALZUALLKiQCygAFAAAABAAJYAASWQCCWECQAALZUALLKiQCygAFAAAABAAJYAA"
    "SWQCCWECQAALZUALLKiQCygAFZdhpeuuO/8AJ2FfVrbal61I2lxtXzr92Tr1/Q+Yq+QEsAAJ"
    "LIBBLCBIAADLHIBAGSX0AWcl4njv1bf2RrWR0t3zurWch8PuYq6CAAD4/ZLpnQ93srbeUfye"
    "s9b7NjtKTlOL2XHB7gQg8gEuKQAAAGWNKEAW45SZcjvzE3XRdu/oaBnAsawAAAAAAAHw1LuF"
    "fUfJGHpPQW/4PiZcctahABjYkACWUAAyCAHZHo3X7/4ckc/zgeZAAAAAAAAAAcfyD1HmrrHr"
    "Pzpv+D6uNhsAMQkBLCZY0oAGWOQ5bjfSOJueW5E5rsIeZAAAAAAAAAAAAfh/c9R5c4b0z5r6"
    "Rr/yxyxzFqAAxsAMkoAOX8etkbf+X15bsYWVYAAAAAAAAAAAAABqbbPzvKXkVzfCdT1sPfkQ"
    "QAGWNKBvPTfqvVsl9Bo2ZAAAAAAAAAAAAAAAA11ob155W3jD8YNqxjGwAAAtxptTdfUO38x2"
    "IMXcgAAAAAAAAAAAAAAANNbl6tkrfzVE6hrgAAAD7fHtVH36TzOR7QAAAAAAAAAAAAAAAAAl"
    "Hkn8vcOn9b1gK9MCWIUSbG1ztjF3O6BzHYgAAAAAAAAAAAAAAAAANF6z29qHpuvBlbVCACxK"
    "7g0/t7D3e4hzXYAAAAAAAAAAAAAAAAAANS6Z3JpvpGAQzVmEAAG0tW96x1x6HHL9jAAAAAAA"
    "AAAAAAAAAAA0tqfYGv8Ap2uhk7YD/8QAKxAAAQQBAwIFBAMBAAAAAAAAAwIEBQYBADBQEUAH"
    "EhMUIhUgITEkM3Bg/9oACAEBAAEFAv8AX+mumumun+KfvX645myO/LH0T8Nq9HNNJGhGlDQv"
    "TmvxzvUhRE9HrBxHF4mv1skypmyBHg+520C+DYK0SIzw9dg8zLsQkBHsLQkqLLBZh3XCjGop"
    "ImORFMNqTYIk2Rgrbl4SlMfcym5eGPoSPCUYHkity7g9SH4So46QG5acdYDhKaTzwW5bienA"
    "cJQnXx3L468rfhIKR+lyf73LDI/VJThafNe7bbVumvYteGAdbY0BYBzIdienhQwHDgjs/DjK"
    "sJIe6pVgRkOB/YUqAjl7qMeDGW4LxTV6dkttdn4tIv2NLv2NObu+Lp0+cPl/8HnZxxOdnHE5"
    "2ccTnZxxOe5QnJMgr0k40KkyK9IoR9YoP4zQfwuhH0WkyKNHrsk30tCh5389s3amdkZUd2bT"
    "SoRzbQQDbJ2DBG4S7qMa609o7oWnLQzInAMY5zIljKOIWgNxNR7xgDcjkqQE2n8a5jSd4lOV"
    "qhqUomm7cTUXZGANyKZpWU6WhQ1dzHxp5RxC11vDp7aZr7eZRJRbiKcdvCwh5k8fHAjG/cPm"
    "AJFvOQRoU3awcIWadNGgmLfunLYTwE9BkhXPZxkaWVeR7AMa17x6yFINpaLLEPOxQhRF1+FT"
    "DMu+nYdEyyKJQSdhSYbrwN1hvMnfio5Uq/CJABcAQaSomY1UTIb1IjPbsuCusZ7qP3WDNT96"
    "IaQj4JaMETJssxz/AHKGx9R1wl9Y+Uu5VGntIPhLO095CbYRZOZA8CRwmU4Xh0DLVztVcHuJ"
    "7hraD0J/aoovPMcNfReWU2vD9P8AJ4bxAT89rw+4fxA/p2vD9Xz4bxAV8Nqgk6P+G8QF/wAr"
    "apZfTnuGvBfUnPt//8QAKxEAAQIEBQIGAwEAAAAAAAAAAQIDAAQREiAhIjFAEzAQFDNBUXEy"
    "QmBh/9oACAEDAQE/Af65iVLmpW0IYbRsPBbDa9xD8qW9ScxxJZnqqqdhimmekqo2PDlU2tDF"
    "NJuaPDZ9NOJ301fXDk13N2/GKbXa3T54bLpaVdCVBYuTgUoIFyoedLyq8Rt1TR0widQfyEea"
    "Z+YXOoH4isOPLdOr+HCSrYQJd0/rHlXviDLuj9YKVJ3HCAJyENySlZryhEs0j2xLlml+0OSS"
    "hmjOCCMj3mZdT31DbKGhp7TjSHRqh6XUz9dyXl+rqVtAAGQ7hFcjExLdPUnbtS7PWV/kAUyH"
    "eIrkYmGekrLbsAXGghpsNJtHAdbDqbTBBSaHHJt1VefbhTrdDeMcuixsDhPovbIxIFygOItN"
    "qiMMuKup4kyKOnDK+sOJNescLBo6niTBq6rx/8QANhEAAAQCBgcFCAMAAAAAAAAAAQIDBAAF"
    "ERIgITFAEzAyQVGBsSJhcZGhEBUjNFJg0fAUM0L/2gAIAQIBAT8B+7n82I0HRp3m6QtMHK+2"
    "eKRhF+5Q2Dwwm5HQ6NS43oOUmz3+IlQTaNGNmUvRdpVT7RcnN1tK7N3XWpSronZO+7JvgodK"
    "08R62mYUuU6OIdcnO0BSc6Tca1JUBVdV9xcm+aFeoimOO6FkToHFNQKBCwkkdc4JphSIwwZl"
    "ZI1Ax35R0zReFoVCFpCsUfhGpDyj3Q9+j1D8wjIVzf2jQHnDVkizLQkHPf8AY51U0ts1EGmb"
    "MuKgR73ZfX6D+ILM2ZsFAgiqauwYByRjFIFYw0BDmepJ9lAKw+kLzV2viejwugREbxsANF4Q"
    "hNHaGB6fG+G09SU7K4VR9IKYpwrFGkNc+mKTIKBvNwh09WeGpUHlu1TV6s0NSkPLdDGZJPQo"
    "wNw1kzmYNA0aW30gxhONYw36wphINYuMSyaA6+Ert9dVMnwMkrtocIMYTjWNjrimEo1i4xLX"
    "wPUu1tBj+dQc4JlE5sAh45M7WFUf0Mg0cmaLAqWCHKoUDlwG3PXNRMEC/wCumSkLmuQW5t2H"
    "hbma2ndHNwu8slLltA6Ibl52llNEkZTgGUQU0qRVOIWZoaqzUHKSo1Zkn+77M3+SPy6hlJP8"
    "kTn1GzMS12igd2UlhajNMO7r7f/EAEAQAAIBAAUIBggDBwUAAAAAAAECAwAEERIhIjAxQVBR"
    "YXETQFKhscEjMkJTYoGR4SAzchQVgIKS0fAFJEOio//aAAgBAQAGPwL+KXo6vE0r8NVA1dnx"
    "93D/AHpkVSMne4vHvpkoq8hTKRW5inpKpHbvQXT3ULVKcg+7m/vTo6xE0TcdeyukcmKqg4vr"
    "bgKCKrxiNBu1/jMU8YkjOo06WMmWqH2tac9kZVoq0eMjb+FFjjUIiiwKNWZZHUMrCwg66Xo7"
    "TVZPUPZ+HYyogvOxsApHV10jFjvbXm5avJ7QwO46jR4pBddDdI2KZ2GTAtv8x0eedjrC6J1x"
    "/UP8GxZZdckvhnRJrikB+uGxatxvH/tna5yB7xsWMdh2XvztY+IqvfsWtVY6bRIPA+Wdq1WG"
    "lm6Q/LYsM5/L9V/0mm/OSyqfRjITkNjfscremiGRb7S/bN/ssTf7iYY2eyux0liYpIhtDCl1"
    "rI60vrJv4jM6nrLepH5nhR5pWvyObSdkK8bFHXEMukUEdfF1vfKMDzFBJE6yIfaU2j8JeRgi"
    "DSzGwUMdQHSP75hgOQ10aSRy7tiWbXsu9BM8TfCaWSLFPzFh7qZdS/pk+1Mmpf1SfalkSxQc"
    "hePfS9WJnlPxH+CWxQWO4Y0yanJZvbJ8aZXQx83t8KZVbiHJSaY13HhF96YV3/y+9MmtxHmp"
    "FMkwycnsplVOQjemV4UsdSh3MLNjXIImlfcgtoDWJEq67hlNQXozWG3ynypdijWIbkFmZuyx"
    "rINzi2mTEau2+I+VCatKlYHZOS1Lk8TxNucbBuVeJpDrs0DmaB67J0ze7TBfrTo4Y1iTsoLM"
    "+UlRZE7LC2hepv0De7bFftS5WYjHuOo8j10KoLMdAFBLXyUX3K6fnQRwxrFGPZUdTMcqLJGd"
    "KsKGX/TzeHuGOPyNCrAqwwIOrrQhq6XjrOpedLw9LWNcp8t3V7W9HONEq6fnvp0U62dlhobl"
    "1i6mRCvrykYD70EMCXV1nW3E9ZMM6X0P1HKljekgb1JbNPDn1a4LUhX8yTd96JDClyNdA628"
    "MyB420g0sxert+XJ5Hj1RYItJxLalG+iQQixF+pO89deCZbyN3caNBJjrV+0N/UlRAWZjYAN"
    "dLuBnfGRvLr5j0TLjG+40aN1KupsKnV1H94SjhCPFtg/vCIYjCbyPUIqsuF45R3DWaJHGLqI"
    "LoGwWRxeRhYQddJaucVGKHeurPtXHGXPgv6dhitKPSVfTxXXnoauumRrKLGgsRRdA4bDKsLV"
    "YWEUnqx/42sHEas7PWyMIxcXmf8AO/YtXrg9odG3lnYMMqX0p+f22LWVstZB0i/LOJENLsFo"
    "qL6qi6NilToOBpNCdMblc3VBqVr/ANBses7nsf6jNu/YhPiNjwP24vA5uut8Cjv2PUW4OPDN"
    "17+Tz2PUf1N4DN15eCHx2PUV4ufDN1pN8VvfseppuRj35uMdtGXz8tj3fdxKPP8AF//EACsQ"
    "AAEBBQcFAQEBAQEAAAAAAAERACEwMUEgQFFhcYGhUJGxwfDR4RBg8f/aAAgBAQABPyG4pHTo"
    "CXVL2l5T/lEZLIIydIRkhoyMnQUZLijJfkgyYYH6McTtWnBS9gQQ+sQGTEmQ3YSk4Wp+gwoJ"
    "j+6Uw1AGAwwRAGAywAoy/skMVQAeA6D7DYBxpzAyMEi8AQXFBkHny+jUQnTFiTU26J7OWYwO"
    "bHRwICnYfuCRdgINOUA7BzPAZBwZUAYQTgGB1AYFggBEkj1VL1lBIugEBGMtBD1JcAyIpDm6"
    "b6ghuehpf7GWMrgiGSAREFoCEJWEXseyKACTxKeIQi0bqNIen5AB+xQp3BlF5F0FoQwpqjd0"
    "Ua6kORtGAIgV5SS5e4owFQidx/IhiiIEnnAeUUDJHoOQIOSe0Q2xZFoW1MF5zoHtPZgQAIIA"
    "vBFYfDBVj923Kne2bRsm0IwwVmfFfBIYyyhKaudTIbxjDFkQakEGAs6gH25eIKKcs3/w8mOD"
    "VHUwTZN6Ml5UQmTUd0O2KWoaVAJUWXiXUA3akMPhDN2rEjcqKSvIncsTZFNdRVgICRXnvwyB"
    "6vzNiB+vzJgMg5qXufhsNRvwNBIXIzgi4CCb8C/m5gvRsm5gvRsm5gv5jBcMm9quGCgilRR4"
    "NMe7ODE/b2jEQj2DCKRXNxgH25qyh3uchlQiFAB5NnOEFzeQnFEvpqwZZdfUHDuw8hbEjsQN"
    "lx0+MEowHI8suEgwY7lDfahbA92052F0ximd0QXcznCBtSIyDWY8MIgWgCOaO5hA29HpdDPk"
    "yvMZr+MN1Fkf6SCCAKScAGBzpAz+umgfo0l4KIXOsPUgWCmJh/qWh7sQ+6GhLMf6bJhi3WgJ"
    "3CxKjC4Fw7yyGjm7ngUyDdmAxErl70PErZtCyLT9hE0yRjkZB1vI8mJU3kC94FC4lQs9oQ5c"
    "zMLQ2TbFioEkZcBmYGYdAeTic72Ng6faebTYF6J+hzYMUf6LeotSTVW8J1WYb6n2e5UDAhnB"
    "KSDqf+jAFoMNCwMpIyDAhuYfHBkL+cKPm7ByNWJ6dPCFGNowniXUzt6Bv0FNl8QqJek7MYQs"
    "rUgoGn6GC1Gh0Al0EDUxLgMwypJC2tN62smEHHCaCfZ8DoYa5SKvoX940hfrwFTsFZH1eCAI"
    "OhqXsOqDMNV5Cbpdki/0CdcDopArtzD+CjaK/qFvC4DoqOdyz/hYklXO5RhdIEDIBOiiJUaG"
    "Rm3qIGUhqOFILcPlOjuCEQ9heVh5zXuDo+gb3f2GpUDmPzo+cvI66XZKWI36OlbGbQ2Ul2D+"
    "9HV/qUB6hv8AXcf0ccku3Er7Wv/aAAwDAQACAAMAAAAQ/wD/AN//AP8A+0wwwwwww49//wD/"
    "AP8A/wD/AP8Af/8A/OMMMMMMMMMMMNPP/wD/APf/AP8A/wD+wwwxynn/AO+4YsMMPf8A/wD/"
    "AN//AP7DDHWf/wD/AP8A/wD/AO+osMPf/wD/AP8A/sMMd/8A/wD87nLGP/8A+8sMPf8A/wD6"
    "wwx//wD/ANge999uz9//APyww1//AOMMd/8A/hB+999994BR/wD7yw0/+wwzv/4QQXfffffa"
    "gQUf/wA4MPcsMd//ANBBBQ99999rBBB9/vLDHDDS/wD4wQRffffffpiQQU//AOIMMMN7/wDh"
    "BR99N/3w+99hBR//AKgwww3/AOkEFX3133323320EFX+8MMMP/8ApBB99999999999BB9/8A"
    "wwww9/6QQVffecv+sffeQQVf+wwww9v/AMkEPb9z332xzQMEX/8AuDDDDG//ACzrvfffffff"
    "fbQV/wD8oMOMNPf+r/333333333333X/ALjDTvDDyx99999999999999t+yDDf8Ayw0l/fff"
    "fffffffffffboAx3/wCsNP33333333333333332ANf8A/wD7/ffffffffffffffffff3/wD/"
    "AP8A+3vffffffffffffffffbdP8A/wD/AK/ffffffffffffffffffVP/AP8A959999999999"
    "99999999929//wD7fffffffffffffffffffVv/8A/8QAKhEAAQIEBQMEAwEAAAAAAAAAAQAR"
    "ICExsTBAUWHRQXGBkeHw8RBQwaH/2gAIAQMBAT8Q/dunTp06dPkXwnyQMSP9HtygMvuZlMKI"
    "DL7iRQc/0BlBd1N9kA0hBVAZf4HTJj1hn88RB2k/T2fFMRAtaC0RgOarRDFDqLOkQz9cnPzf"
    "EMYmFOo2Q6RwYD0jAI5OnQbRiE4D+Lx0KCMYH1HKlPaeEEnF6DlPIpadMAQnKCE5QQnAlxj2"
    "CoxWuvlI5VWK9lLDDuMAQmEiw5UyGaVKoDjvP2QAAYQEAhiqg07S9lMxmlCiLDGEQmAk4lq4"
    "1TQCevXCbAeeqNOZ6uYBgHKhf7ICAMBiAEgcFGP6/tglFmUV4QBAGAxgAQOCj6xThCM4KxQz"
    "5NzkCHxbFHApiN6oUd/q+SYetI9/q0epxmfOS1uqPEW7JAVKZPa0kQtLewfKMP5QQ3NjlLWw"
    "hem95ZR6b2l+f//EACgRAQAAAwUJAQEBAAAAAAAAAAEAESExQVFhgRAgMEBxkaGxwdHwUP/a"
    "AAgBAgEBPxDlpbgcsnNP+I8DHw6sXI1SG1SWAyOxbrOKk51h8Ulgszsz8SgMM+z4YOTovKKb"
    "WwZF78M63QqlWa7gozIcPOk5lz1uc638jLYx50lGlvld566lbWzzLZLjG1AfyW8w7XzbXkHI"
    "KM9SienXeNMozerQPunHNyiAKrB/Gx/Y/jgKmI3O5dgAf12LACsqrF/Cw72ruPIW4hYlE6Px"
    "mZQ+Swmr88nSK8op0TyqvzyxbSNqqur8JH+Qcg8ciZHND3HoVN9Ds6o+qmewgyfSUfXJORBa"
    "rINYfcwWfp7BgxMBDh9CvdYRmTdxEJJiSCDCh3amiQ8ZkK/o89YNiSxGY68Ui1w2D24HluIs"
    "J7hQdD6zc+FYa3qq6n0k5xKGjavY3nkvIeHaiXYYueBq0kL9yqq2vECogqJaQSJIdhlnial4"
    "cGaK6Q9rkeWmMPUmmat7xg6SFRLmLsKYxwGT4dOAkMgVciLFVoGAsPrnPkLsS0xLz8zkw7Mw"
    "Ecnfd9Wp6LO76eSVZWvqWmj731MaKTpR5ZuvJT5aLN0o8W6b2cU9icKrN5KyyMrp7k91BMJd"
    "0PvKMhwTsj5sdgwZy+URlEF3HGxPavzlFQzdy/dv/8QAKhABAAEDAwMEAwADAQEAAAAAAREA"
    "ITEgMEFRYXEQgZGhQFCxwdHw4fH/2gAIAQEAAT8Q1BG1D6I3Y9EO0k7YTQRtIj8ONok0kbAT"
    "WNg/JOySNQTsBNBH5aTSRsJGgJrGsNsJqdTryryryryqfWp0kbaa80keoRrCNkFo62gHG2h4"
    "p6WlGyk60msUEawjYE0E7/gpe1KNhJ1pOsI1hOKCd9lQSsHVpn/rfyn/APG/tCCRE6myl7Uk"
    "Z1pO4Ea5PFBBsK3JNm6ige6Ku9BLAHYC/wDw13XKj/wwFDTciDx0sFWnLEDj3K7WpV7n9FEu"
    "YvskCT3PNSxqUiT6OR7i7CTUHjWk7Qa+V2bEyvYsg2U5du5tV4aUfkK7dXXl67Il1MhwEaPt"
    "sGUYitDgNnDDnY5TWmwE64Luy2ivYKm6+OR6jmKBDiNLgHTZOhxRUhByNKnYRWVHKF057h2Z"
    "LmtI1hGrmdgplzBY49wpVpdZL3ny2OgG3Clhi94HiHkU5pCCV8pE+T4p2HMaknUNUj21hNBH"
    "pMY+fFz4j4DdscXhiwnla9n0SaSNcV+NQ2gligg1BOhkQB6k79u7BgSryB/wONCRqSaSHZGo"
    "wagnQZq4DKHl/wBJu3gW6HkYpzoSNRk1D1LGkS6gnUT4DHjCfB3UVAocyE+FTpSNQh0t/Qzq"
    "MGoI1EZFQ5RY8J8t0jN7GPuepEnUJNTnUEuoagmoCgZcrj9KjbkJSBuJ2S+2oEqDlWA80pR5"
    "PhkAeT2VJGoahDqGNJ5280Eek169VzwHXA+Th24PClLiydLvYl0qIICDoVmkjbPOlvqEG2CP"
    "UMiVbLD36I2RRzQhJuLATMl18mVm0LsQROek8dw+VY5RvWM+nQwAQAWAD1SdsJHaLuoxpCXS"
    "QQKUjlGKgPwNHvXD6gnYo7KyZ7g/mkd/QYPdWoXTCnHfa67w7KS6nl64r/MHGlL6XGps/iRj"
    "UEVO9skfqe4ay+qe/lAp0kslE/woN9jwRNFiyQY+EihQOZkf8QsFJPnU4/Es9JnbGyNtzpyN"
    "nlpy0mdRbfc6ctPDZwdOWkzpM7bnTltMDZwdOWkzpM7bnTltMDZ5actJn8Vzpy04GznpM7Wa"
    "KsmH/AFq+DwH8yoEITwoeyf2oHFMl04y0tTcpH2TOrkUbTEu8VDZyLF29mgqAMCp7H/eaPyG"
    "fYRfVMyTPwAB23OnI/EjHo7SchHmLDuwUZdkfiYQ3urLlpyv/ZM0NFbA76FN2W711lmeaXky"
    "H4YDQGM5hPW4+wUaOyT4QlW9lJANgT7zA7i+jj8SLOoxpZR0hQnlIHy0AxGKhulj24eaFWtv"
    "ckMvdl3xK7C59ks9y9TxQLKr0ufU7FGm+mJOQ/pPUNLjUsrtKQ0r1NwJu9gF17FKOcR8+zj/"
    "ALDTAmDD72y92V6/hnoGBPbPPcuUE6TPB5v8nosU7ea8zIlx7PqtKgdRjS+NbYXhG4+K+3AN"
    "CshoNln/ANA5ePx7FVWwjA/S3OEq8HUgL7zuNzk1vjS21FDqVGItBzBzGPcwUEaBgFvyD4MA"
    "H5P1OmBzA6nhktQCxaC5IeI4w5LY0qXThRnUpNBCUQEzgms8BxlsXzlpErymUbquv5fGGXT0"
    "RyBuC41Oc+cAyxWOTouch6qDUt/QvpUPqY8sPIk8ImxyoGagTiYUrKMwX9gsH5pe4xixMnlX"
    "H/ClHvHjDWA6PCcInSfRy6W2yclSMSLKgDlVCiXyZJjZu+h1Zefz7nulceT2/Y5KDEksJQr3"
    "pQalsjDQuZEJ5v7C7efT9CUAgL6Pklm6K4aUu0tLS+RNvYsO6FYU5KmgfB+hK3M0hInkWn6C"
    "ZaW+QJXdaVqGdEYlpBe3J418foydHO4ush8XjorGsY9ZsyB+dn2xe1CJGrAQfAfowu4gRk9w"
    "UqXFlPk+218+qzsD6XTiqndZ4I/SrKanDru+V7T0XaGaxunWX5+P0ps3EHM048x+9KRJccbZ"
    "SrAPUx/aJ4HHAh9B+lOE6zCED4WpW5TPfH0GoZ0nBQt6E/T9MblAaQ+6X0aSxWKGdBJAgHn+"
    "Sv6cCAsp7h/g0LFZ9Bis+pyzCiOF/wDD9OdyyixwL/nQs6Bj9a0RZ1DHpmCW9dBj7/T5gluX"
    "QY+/RZ2BiieYTic3lv08y27pPRLe+9LO0LcPKG19/pwtMgfSQ/nV/9k="
)


@app.route('/static/uploads/default.jpg', methods=['GET'])
@app.route('/static/uploads/default.jpeg', methods=['GET'])
def default_avatar():
    """The picture every account falls back to, served here."""
    response = make_response(DEFAULT_AVATAR_JPEG)
    response.headers['Content-Type'] = 'image/jpeg'
    response.headers['Content-Length'] = str(len(DEFAULT_AVATAR_JPEG))
    response.headers['Cache-Control'] = 'public, max-age=604800'
    return response


# ============================================================
# 6. STATUS
# ============================================================

@app.route('/')
def status():
    return jsonify({
        "status": "running",
        "environment": "production",
        "features": "whatsapp_suite_enabled",
        "community": {
            "persistent_private_chat": True,
            "responsive_chat_support": True,
            "reactions": True,
            "reply": True,
            "edit": True,
            "delete": True,
            "typing": True,
            "presence": True,
            "read_receipts": True,
            "unread_counts": True,
            "polls": True,
            "search": True,
            "gridfs_media": True,
            "pin_messages": False
        }
    }), 200


# ============================================================
# 7. REGISTER
# ============================================================

EMAIL_CODE_TTL_MINUTES = 15
EMAIL_CODE_RESEND_SECONDS = 60
EMAIL_CODE_MAX_TRIES = 8


def verify_template_id():
    """The EmailJS template that carries the confirmation code.

    The id is not a secret: it names a template inside the same account the
    reset mail already uses, so it ships as the default and an environment
    variable can override it.
    """
    return (
        os.environ.get('EMAILJS_VERIFY_TEMPLATE_ID', '')
        or 'template_wyv3wtt'
    )


def email_code_hash(code):
    return hashlib.sha256(
        ('smart-traveller-verify:' + str(code)).encode('utf-8')
    ).hexdigest()


def new_email_code():
    return '%06d' % secrets.randbelow(1000000)


def email_verified(user):
    """An account from before verification existed counts as confirmed."""
    return (user or {}).get('email_verified') is not False


def name_matcher(name):
    """A case-insensitive, escaped matcher for a username or an email.

    Only rows written before the lowercase keys existed need this: it cannot
    use an index, so it is the fallback rather than the first look.
    """
    return {
        "$regex": "^%s$" % re.escape((name or '').strip()),
        "$options": "i"
    }


def identity_keys(username=None, email=None):
    """The lowercase keys a lookup reads, kept beside the name as typed.

    The name people see stays exactly as they wrote it. These fields carry
    the lowercase form so a sign-in finds its row through an index.
    """
    keys = {}

    if username is not None:

        keys['username_lc'] = str(username).strip().lower()

    if email is not None:

        keys['email_lc'] = str(email).strip().lower()

    return keys


def write_identity_keys(user):
    """Give one row its lowercase keys, unless another row already owns them.

    Two accounts that differ only in case can exist in data written before
    the keys: the first one to be seen keeps the key and the other still
    signs in through the case-insensitive fallback, so neither is locked out
    and the unique index can still be built.
    """
    keys = identity_keys(user.get('username'), user.get('email'))
    fresh = {}

    # Each key is decided on its own: a name two rows share stays unwritten
    # on the later row, while its email key is still worth having.
    for field, value in keys.items():

        if not mongo.db.users.find_one({field: value, "_id": {"$ne": user['_id']}}):

            fresh[field] = value

    if not fresh:

        return False

    mongo.db.users.update_one({"_id": user['_id']}, {"$set": fresh})
    user.update(fresh)

    return True


def backfill_identity_keys():
    """Give every account made before these keys existed its lowercase keys.

    Safe to run on every start: a row that already has both keys is skipped.
    """
    changed = 0

    for user in mongo.db.users.find({
        "$or": [
            {"username_lc": {"$exists": False}},
            {"email_lc": {"$exists": False}}
        ]
    }):

        if write_identity_keys(user):

            changed += 1

    return changed


MAX_FORMER_USERNAMES = 10


def former_names_of(user):
    """The names this account used to answer to, newest last."""
    names = []

    for row in (user or {}).get('former_usernames') or []:

        if isinstance(row, dict) and row.get('name'):
            names.append(row['name'])

        elif isinstance(row, str) and row:
            names.append(row)

    return names


def remember_former_name(user, old_name):
    """Keep the name this account had, so an old link still lands on it.

    The name itself is freed for nobody: it stays attached to this account as
    a former name, which is what stops somebody else taking it and inheriting
    every link and every mention of it.
    """
    old_name = (old_name or '').strip()

    if not user or not old_name:
        return None

    if old_name.lower() in [name.lower() for name in former_names_of(user)]:
        return None

    row = {
        "name": old_name,
        "name_lc": old_name.lower(),
        "changed_at": utc_now()
    }

    mongo.db.users.update_one(
        {"_id": user['_id']},
        {"$push": {"former_usernames": row}}
    )

    return row


def user_by_former_name(name):
    """The account that used to be called this."""
    who = (name or '').strip().lower()

    if not who:
        return None

    return mongo.db.users.find_one({"former_usernames.name_lc": who})


def name_is_retired(name, excluding_id=None):
    """Whether somebody used to be called this and no longer is."""
    who = (name or '').strip().lower()

    if not who:
        return False

    query = {"former_usernames.name_lc": who}

    if excluding_id is not None:
        query["_id"] = {"$ne": excluding_id}

    return mongo.db.users.find_one(query, {"_id": 1}) is not None


def find_user_by_name(name):
    """The account with this username, whatever case it was typed in.

    A name the account used to have answers too: a profile link written before
    a rename keeps working instead of turning into a 404.
    """
    who = (name or '').strip()

    if not who:

        return None

    user = mongo.db.users.find_one({"username_lc": who.lower()})

    if user:

        return user

    user = mongo.db.users.find_one({"username": name_matcher(who)})

    if user:

        write_identity_keys(user)

        return user

    return user_by_former_name(who)


# Rows written before the lowercase keys existed get them here, once the
# functions above exist. The indexes are sparse, so building them before the
# backfill is safe, and a clash is skipped rather than raised.
try:
    backfill_identity_keys()
except Exception as startup_error:

    STARTUP_PROBLEMS.append(describe_problem(startup_error))


def find_user_by_identity(name):
    """The account a username or email names, whatever case it was typed in."""
    who = (name or '').strip()

    if not who:

        return None

    low = who.lower()

    user = mongo.db.users.find_one({
        "$or": [{"username_lc": low}, {"email_lc": low}]
    })

    if user:

        return user

    # A row written before the keys existed and not backfilled yet.
    user = mongo.db.users.find_one({
        "$or": [
            {"username": name_matcher(who)},
            {"email": name_matcher(who)}
        ]
    })

    if user:

        write_identity_keys(user)

    return user


def store_email_code(username, code):
    now = utc_now()

    mongo.db.users.update_one(
        {"username": username},
        {"$set": {
            "email_code_hash": email_code_hash(code),
            "email_code_expires": now + timedelta(minutes=EMAIL_CODE_TTL_MINUTES),
            "email_code_sent_at": now,
            "email_code_tries": 0
        }}
    )

    return now


def send_verify_mail(to_address, username, code):
    """The confirmation code: the site's own mail first, EmailJS last.

    EmailJS sends through whichever account it was connected with, so the
    address a new member sees is that account's. A Brevo key or an SMTP host
    sends from the site's own address instead, under the site's own name.
    """

    del MAIL_LAST_ATTEMPTS[:]

    body = (
        "Hello " + str(username or '') + ",\n\n"
        "Your Smart Traveller confirmation code is " + str(code) + ".\n\n"
        "It works for " + str(EMAIL_CODE_TTL_MINUTES) + " minutes. "
        "If you did not sign up, ignore this message.\n"
    )

    if deliver_mail(
        to_address,
        "Your Smart Traveller confirmation code",
        body
    ):

        return True

    return send_verify_via_emailjs(to_address, username, code)


def send_verify_via_emailjs(to_address, username, code):
    """Hand the code to EmailJS. True only when it took the message."""
    template = verify_template_id()
    emailjs = emailjs_settings()

    if (
        not template
        or not emailjs['service']
        or not emailjs['public_key']
        or not emailjs['private_key']
    ):
        note_mail_attempt('emailjs verify mail is not configured')
        return False

    payload = {
        "service_id": emailjs['service'],
        "template_id": template,
        "user_id": emailjs['public_key'],
        "template_params": {
            "to_email": to_address,
            "to_name": str(username or ''),
            "username": str(username or ''),
            "code": str(code),
            "expires": str(EMAIL_CODE_TTL_MINUTES),
            "from_name": MAIL_FROM_NAME,
            "subject": "Your Smart Traveller confirmation code"
        }
    }

    payload['accessToken'] = emailjs['private_key']

    try:
        answer = requests.post(
            'https://api.emailjs.com/api/v1.0/email/send',
            json=payload,
            timeout=20
        )

        if answer.status_code in (200, 201, 202):

            note_mail_attempt('emailjs accepted the verify code')

            return True

        note_mail_attempt(
            'emailjs verify HTTP '
            + str(answer.status_code)
            + ' ' + str(answer.text or '')[:120]
        )

        app.logger.warning(
            'emailjs verify mail refused: %s %s',
            answer.status_code,
            (answer.text or '')[:200]
        )

    except Exception as error:

        note_mail_attempt('emailjs verify error: ' + str(error))

        app.logger.exception('emailjs verify mail failed')

    return False


def unverified_write_error():
    """Reading stays open to everyone; writing waits for the code."""
    return jsonify({
        "status": "error",
        "code": "email_unverified",
        "message": (
            "Confirm your email before you post. "
            "Check your inbox for the code."
        )
    }), 403


@app.route(
    '/register',
    methods=['POST', 'OPTIONS']
)
def register():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        )

        if (
            not data
            or not data.get('email')
            or not data.get('username')
            or not data.get('password')
        ):
            return jsonify({
                "status": "error",
                "message": "Missing required data"
            }), 400

        for field in ('email', 'username', 'password'):

            if not isinstance(data.get(field), str):

                return jsonify({
                    "status": "error",
                    "message": "Missing required data"
                }), 400

        if rate_limited(
            REGISTER_BUCKETS,
            client_ip(),
            5,
            3600
        ):

            return jsonify({
                "status": "error",
                "message": (
                    "Too many accounts from here. "
                    "Try again later."
                )
            }), 429

        # The name is kept as typed; the lowercase keys beside it are
        # what a sign-in matches, so "Ahmed" at sign-up and "ahmed"
        # at sign-in reach the same row instead of locking someone out.
        new_username = str(
            data.get('username')
        ).strip()

        new_email = str(
            data.get('email')
        ).strip()

        if not USERNAME_PATTERN.match(new_username):

            return jsonify({
                "status": "error",
                "message": (
                    "Username must be 3-30 letters, numbers, "
                    "underscores or dashes"
                )
            }), 400

        if new_username.lower() in RESERVED_USERNAMES:

            return jsonify({
                "status": "error",
                "message": "That username is reserved"
            }), 409

        if not EMAIL_PATTERN.match(new_email):

            return jsonify({
                "status": "error",
                "message": "Enter a valid email address",
                "code": "invalid_email"
            }), 400

        email_taken = mongo.db.users.find_one({
            "email": {
                "$regex": f"^{re.escape(new_email)}$",
                "$options": "i"
            }
        })

        username_taken = mongo.db.users.find_one({
            "username": {
                "$regex": f"^{re.escape(new_username)}$",
                "$options": "i"
            }
        })

        if email_taken or username_taken:
            return jsonify({
                "status": "error",
                "message": "User already exists!",
                "code": "email_taken" if email_taken else "username_taken"
            }), 409

        # A name somebody used to have stays with that account, so a new
        # sign-up cannot inherit the links and mentions written for it.
        if name_is_retired(new_username):

            return jsonify({
                "status": "error",
                "message": "That username was used before and cannot be taken.",
                "code": "username_retired"
            }), 409

        now = utc_now()

        hashed_pw = bcrypt.generate_password_hash(
            data['password']
        ).decode('utf-8')

        user_doc = {
            "username": new_username,

            "email": new_email,

            "password": hashed_pw,

            "email_verified": False,

            "profile_pic": DEFAULT_PROFILE_PIC,

            # NEW:
            # Exact moment the user joined the community.
            "community_joined_at": now,

            # NEW:
            # Presence metadata.
            "last_seen": now,

            "online": False,

            "created_at": now
        }

        user_doc.update(identity_keys(new_username, new_email))

        mongo.db.users.insert_one(
            user_doc
        )

        # The account exists from here on. A mail problem changes only whether
        # the code went out, never whether the person has an account.
        code = new_email_code()

        store_email_code(new_username, code)

        sent = send_verify_mail(new_email, new_username, code)

        return jsonify({
            "status": "success",
            "message": "Account created successfully!",
            "email_verified": False,
            "verification_sent": bool(sent)
        }), 201

    except Exception as e:

        return jsonify({
            "status": "error",
            "message": "Registration service error"
        }), 500


@app.route(
    '/api/community/verify-email/status',
    methods=['GET', 'OPTIONS']
)
def verify_email_status():

    if request.method == 'OPTIONS':

        return make_response('', 204)

    me = actor_username()

    if not me:

        return jsonify({
            "status": "error",
            "message": "Sign in first."
        }), 401

    doc = mongo.db.users.find_one({"username": me}) or {}

    return jsonify({
        "status": "success",
        "verified": email_verified(doc),
        "email": doc.get('email') or '',
        "sent_at": forum_time(doc.get('email_code_sent_at')),
        "expires_at": forum_time(doc.get('email_code_expires'))
    }), 200


@app.route(
    '/api/community/verify-email',
    methods=['POST', 'OPTIONS']
)
def verify_email_code():

    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        data = request.get_json(silent=True) or {}

        code = str(data.get('code') or '').strip()

        if not re.match(r'^\d{6}$', code):

            return jsonify({
                "status": "error",
                "code": "code_missing",
                "message": "Enter the six-digit code we sent you."
            }), 400

        doc = mongo.db.users.find_one({"username": me}) or {}

        if email_verified(doc):

            return jsonify({
                "status": "success",
                "verified": True,
                "message": "Your email is already confirmed."
            }), 200

        stored = doc.get('email_code_hash')

        if not stored:

            return jsonify({
                "status": "error",
                "code": "code_missing",
                "message": "Ask for a code first, then enter it here."
            }), 400

        if int(doc.get('email_code_tries') or 0) >= EMAIL_CODE_MAX_TRIES:

            return jsonify({
                "status": "error",
                "code": "too_many_tries",
                "message": "Too many wrong codes. Ask for a new one."
            }), 429

        expires = doc.get('email_code_expires')

        if not expires or expires < utc_now():

            return jsonify({
                "status": "error",
                "code": "code_expired",
                "message": "That code has expired. Ask for a new one."
            }), 410

        if stored != email_code_hash(code):

            mongo.db.users.update_one(
                {"username": me},
                {"$inc": {"email_code_tries": 1}}
            )

            return jsonify({
                "status": "error",
                "code": "code_wrong",
                "message": "That code is not right. Check the last email."
            }), 400

        mongo.db.users.update_one(
            {"username": me},
            {
                "$set": {"email_verified": True},
                "$unset": {
                    "email_code_hash": "",
                    "email_code_expires": "",
                    "email_code_sent_at": "",
                    "email_code_tries": ""
                }
            }
        )

        return jsonify({
            "status": "success",
            "verified": True,
            "message": "Email confirmed."
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/verify-email/resend',
    methods=['POST', 'OPTIONS']
)
def verify_email_resend():

    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        doc = mongo.db.users.find_one({"username": me}) or {}

        if email_verified(doc):

            return jsonify({
                "status": "success",
                "verified": True,
                "sent": False,
                "message": "Your email is already confirmed."
            }), 200

        last = doc.get('email_code_sent_at')

        if last and (utc_now() - last).total_seconds() < EMAIL_CODE_RESEND_SECONDS:

            return jsonify({
                "status": "error",
                "code": "resend_cooldown",
                "message": "Give it a minute, then ask for another code."
            }), 429

        code = new_email_code()

        store_email_code(me, code)

        sent = send_verify_mail(doc.get('email') or '', me, code)

        return jsonify({
            "status": "success",
            "verified": False,
            "sent": bool(sent),
            "message": (
                "Code sent. Check your inbox."
                if sent
                else "We could not send the code. Try again."
            )
        }), 200

    except Exception as e:

        return server_error(e)


@app.before_request
def block_unverified_writes():
    """A reader who has not confirmed an email cannot post, comment or message.

    Registered after the session hook, so the account is already on g.
    """
    if request.method != 'POST':

        return None

    path = request.path.rstrip('/')

    writing = (
        path == '/api/community/posts'
        or path.endswith('/comments')
        or path.endswith('/repost')
        or path in ('/api/community/send', '/api/community/messages/new')
    )

    if not writing:

        return None

    user = getattr(g, 'current_user', None)

    if user and not email_verified(user):

        return unverified_write_error()

    return None


# ============================================================
# 8. LOGIN
# ============================================================

@app.route(
    '/login',
    methods=['POST', 'OPTIONS']
)
def login():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username_field = data.get('username')
        email_field = data.get('email')
        password_field = data.get('password')

        # A sign-in names a person with strings. Anything else, such as a
        # query operator where a name should be, is refused before it can
        # reach the database.
        for field in (username_field, email_field, password_field):

            if field is not None and not isinstance(field, str):

                return jsonify({
                    "status": "error",
                    "message": "Invalid credentials",
                    "code": "bad_credentials"
                }), 400

        attempt_key = (
            request.headers.get('X-Forwarded-For', '')
            .split(',')[0]
            .strip()
            or request.remote_addr
            or 'unknown'
        ) + '|' + str(
            data.get('email') or data.get('username') or ''
        ).lower()

        if rate_limited(LOGIN_BUCKETS, attempt_key, 10, 900):

            return jsonify({
                "status": "error",
                "message": (
                    "Too many sign-in attempts. "
                    "Try again in a few minutes."
                )
            }), 429

        user = (
            find_user_by_identity(username_field)
            or find_user_by_identity(email_field)
        )

        if user and bcrypt.check_password_hash(
            user['password'],
            password_field or ''
        ):

            now = utc_now()

            mongo.db.users.update_one(
                {
                    "_id": user['_id']
                },
                {
                    "$set": {
                        "online": True,
                        "last_seen": now
                    }
                }
            )

            # A name on ADMIN_USERNAMES is a promotion the deployment asked
            # for, so it is written onto the account as a role: the permission
            # then survives a rename and every later request reads it from the
            # account instead of the environment.
            listed = [
                name.strip().lower()
                for name in os.environ.get('ADMIN_USERNAMES', '').split(',')
                if name.strip()
            ]

            if (
                str(user.get('username', '')).lower() in listed
                and user.get('role') not in STAFF_ROLES
            ):
                mongo.db.users.update_one(
                    {'_id': user['_id']},
                    {'$set': {'role': 'admin'}}
                )
                user['role'] = 'admin'

            token = issue_auth_token(user)

            response = jsonify({
                "status": "success",

                # Sent back by the client as "Authorization: Bearer ...".
                "token": token,

                "username": user['username'],

                "user_id": str(
                    user['_id']
                ),

                "profile_pic": user.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                ),

                # Added without removing anything.
                "community_joined_at": (
                    iso_utc(
                        user.get(
                            'community_joined_at'
                        )
                    )
                    if user.get(
                        'community_joined_at'
                    )
                    else None
                ),

                "message": "Login successful!"
            })

            # The same token in a cookie, for a frontend that keeps the
            # session there. SameSite=None because the page is served from
            # another origin; Secure because a None cookie over plain http is
            # dropped by the browser.
            response.set_cookie(
                AUTH_COOKIE_NAME,
                token,
                max_age=AUTH_TOKEN_MAX_AGE,
                httponly=True,
                secure=True,
                samesite='None',
                path='/'
            )

            return response, 200

        return jsonify({
            "status": "error",
            "message": "Invalid credentials",
            "code": "bad_credentials"
        }), 401

    except Exception:

        return jsonify({
            "status": "error",
            "message": "Login currently unavailable"
        }), 500


# ============================================================
# 8a. HEALTH
# ============================================================

@app.route(
    '/health',
    methods=['GET', 'OPTIONS']
)
def health():
    """What this deployment can say about itself without signing in.

    "ok" means every index and backfill ran at startup. "degraded" names
    what did not: a database missing an index still answers requests, so
    silence here would look healthy for months.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    problems = list(STARTUP_PROBLEMS)

    return jsonify({
        "status": "ok" if not problems else "degraded",
        "problems": problems
    }), (200 if not problems else 503)


# ============================================================
# 8b. WHO AM I
# ============================================================

@app.route(
    '/svc/me',
    methods=['GET', 'OPTIONS']
)
def who_am_i():
    """
    The signed-in user behind the token login handed out.

    One call for the frontend: who is this, what may they do, and a clean 401
    when there is nobody signed in.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    token, source = request_token()

    payload = read_auth_token(
        token
    )

    user = (
        get_user_by_id(
            payload.get('uid')
        )
        if payload
        else None
    )

    if not user or int(
        payload.get('ver', 0) or 0
    ) != int(
        user.get('token_version', 0) or 0
    ):

        return jsonify({
            "status": "error",
            "message": "Not signed in.",
            "code": "auth_required"
        }), 401

    joined_at = user.get(
        'community_joined_at'
    )

    return jsonify({
        "status": "success",
        "user": {
            "id": str(user['_id']),
            "username": user.get('username'),
            "verified": bool(user.get('verified')),
            "rules_accepted": bool(
                (user.get('rules_version') or '') == RULES_VERSION
            ),
            "banned": bool(user.get('banned')),
            "name": (
                user.get('display_name')
                or user.get('name')
                or user.get('username')
            ),
            "display_name": (
                user.get('display_name')
                or user.get('name')
                or user.get('username')
            ),
            "email": user.get('email'),
            "role": user.get('role', 'user'),
            "tier": tier_fields(user)['tier'],
            "tier_ends_at": tier_fields(user)['tier_ends_at'],
            "profile_pic": user.get(
                'profile_pic',
                DEFAULT_PROFILE_PIC
            ),
            "community_joined_at": (
                iso_utc(joined_at)
                if isinstance(joined_at, datetime)
                else None
            )
        }
    }), 200


# ============================================================
# 8c. PASSWORD RECOVERY
# ============================================================

RESET_TOKEN_BYTES = 32

# How long a reset link stays good.
RESET_TOKEN_MAX_AGE = int(
    os.environ.get('RESET_TOKEN_MAX_AGE')
    or os.environ.get('RESET_TOKEN_TTL_SECONDS')
    or 60 * 60
)

MIN_PASSWORD_LENGTH = 8

FORGOT_BUCKETS = {}

FORGOT_EMAIL_BUCKETS = {}

RESET_BUCKETS = {}


def mail_settings():
    """
    Where to send mail from. Empty values mean mail is not set up.
    """
    return {
        "host": os.environ.get('SMTP_HOST', ''),
        "port": int(
            os.environ.get('SMTP_PORT', '587') or 587
        ),
        "user": os.environ.get('SMTP_USER', ''),
        "password": os.environ.get('SMTP_PASS', ''),
        "sender": (
            os.environ.get('SMTP_FROM', '')
            or os.environ.get('SMTP_USER', '')
        )
    }


def brevo_api_key():
    """
    A Brevo key is one variable instead of five, so it wins when it is set.
    """
    return os.environ.get('BREVO_API_KEY', '')


def emailjs_settings():
    """
    EmailJS sends through the account the site already uses for its welcome
    mail, so a reset works without an SMTP host or a Brevo key. The public key
    is the one the browser ships with; it is not a secret.
    """
    return {
        "service": (
            os.environ.get('EMAILJS_SERVICE_ID', '')
            or 'service_2iqruip'
        ),
        "template": (
            os.environ.get('EMAILJS_RESET_TEMPLATE_ID', '')
            or os.environ.get('EMAILJS_TEMPLATE_ID', '')
            or 'template_din5e95'
        ),
        "public_key": (
            os.environ.get('EMAILJS_PUBLIC_KEY', '')
            or 'QDJfboXBljO5dFA7P'
        ),
        "private_key": os.environ.get('EMAILJS_PRIVATE_KEY', '')
    }


def emailjs_ready():
    """True when a reset can be handed to EmailJS."""
    settings = emailjs_settings()

    return bool(
        settings['service']
        and settings['template']
        and settings['public_key']
        and settings['private_key']
    )


def mail_configured():
    """
    Whether this server can really send mail.

    EmailJS counts only when this server holds the private key that the
    account's server-side mode requires: without it the API refuses the
    call, so recovery stays off rather than promising a link nobody sends.
    """
    settings = mail_settings()

    if brevo_api_key():
        return bool(settings['sender'])

    if emailjs_ready():
        return True

    return bool(
        settings['host']
        and settings['sender']
    )


def reset_link(token):
    """
    The address the mail points at: his site, not the API host.
    """
    base = (
        os.environ.get('FRONTEND_BASE_URL', '')
        or 'https://smart-ai.runasp.net'
    ).rstrip('/')

    path = (
        os.environ.get('MAIL_RESET_PATH')
        or os.environ.get('RESET_PATH')
        or '/reset-password.html'
    )

    if not path.startswith('/'):
        path = '/' + path

    return f"{base}{path}?token={token}"


# Every transport tried for the last reset mail, in order. The route writes
# this to the log when nothing took the message: the person asking is told
# only that it did not go, never why and never whether the address exists.
MAIL_LAST_ATTEMPTS = []


def note_mail_attempt(text):

    MAIL_LAST_ATTEMPTS.append(str(text or '')[:200])


def mail_failure_reason():

    return '; '.join(MAIL_LAST_ATTEMPTS) or 'no transport tried'


# The name a person sees in front of the address in their inbox. The address
# itself is whatever the transport is configured with: this is only the label.
MAIL_FROM_NAME = 'Smart Traveller AI'


def deliver_mail(to_address, subject, body):
    """One plain message by the site's own mail. True when it was taken.

    Brevo first when a key is set, then a plain SMTP server. Both belong to
    the site, so the address in the recipient's inbox is the one configured
    here, and the name in front of it is the site's own.
    """

    settings = mail_settings()

    message = (
        "From: " + MAIL_FROM_NAME + " <" + settings['sender'] + ">\r\n"
        "To: " + to_address + "\r\n"
        "Subject: " + subject + "\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        + body
    )

    sent = False

    if brevo_api_key():

        try:
            answer = requests.post(
                'https://api.brevo.com/v3/smtp/email',
                headers={
                    "api-key": brevo_api_key(),
                    "Content-Type": "application/json"
                },
                json={
                    "sender": {
                        "email": settings['sender'],
                        "name": MAIL_FROM_NAME
                    },
                    "to": [
                        {
                            "email": to_address
                        }
                    ],
                    "subject": subject,
                    "textContent": body
                },
                timeout=20
            )

            sent = answer.status_code in (200, 201, 202)

            if sent:

                note_mail_attempt('brevo accepted the message')

            else:

                note_mail_attempt(
                    'brevo HTTP '
                    + str(answer.status_code)
                    + ' ' + str(answer.text or '')[:120]
                )

        except Exception as error:

            note_mail_attempt('brevo error: ' + str(error))

            app.logger.exception('brevo mail failed')

    if not sent and settings['host']:

        try:
            server = smtplib.SMTP(
                settings['host'],
                settings['port'],
                timeout=15
            )

            server.ehlo()

            try:
                server.starttls()
                server.ehlo()

            except smtplib.SMTPException:
                # A server that speaks TLS from the first byte.
                pass

            if settings['user']:
                server.login(
                    settings['user'],
                    settings['password']
                )

            server.sendmail(
                settings['sender'],
                [to_address],
                message.encode('utf-8')
            )

            server.quit()

            sent = True

            note_mail_attempt('smtp accepted the message')

        except Exception as error:

            note_mail_attempt('smtp error: ' + str(error))

            app.logger.exception('smtp mail failed')

    return sent


def send_reset_mail(to_address, username, token):
    """
    One plain message with the link. True when the server took it.
    """
    del MAIL_LAST_ATTEMPTS[:]

    if not mail_configured():

        note_mail_attempt('no mail transport configured')

        return False

    body = (
        "Hello " + str(username or '') + ",\n\n"
        "Someone asked to reset the password for your Smart Traveller "
        "account.\n\n"
        "If that was you, open this link within an hour:\n\n"
        + reset_link(token) + "\n\n"
        "If it was not you, ignore this message. Nothing changes until the "
        "link above is used.\n"
    )

    sent = deliver_mail(
        to_address,
        "Reset your Smart Traveller password",
        body
    )

    # Last resort: the same account the browser uses. It only works when the
    # EmailJS account allows server-side calls.
    if not sent and emailjs_ready():
        sent = send_reset_via_emailjs(
            to_address,
            username,
            token,
            body
        )

    return sent


def send_reset_via_emailjs(to_address, username, token, body):
    """
    Hand the reset to EmailJS. True only when it took the message.
    """
    emailjs = emailjs_settings()

    payload = {
        "service_id": emailjs['service'],
        "template_id": emailjs['template'],
        "user_id": emailjs['public_key'],
        "template_params": {
            "to_email": to_address,
            "to_name": str(username or ''),
            "username": str(username or ''),
            "reset_link": reset_link(token),
            "message": body,
            "from_name": MAIL_FROM_NAME,
            "subject": "Reset your Smart Traveller password"
        }
    }

    if emailjs['private_key']:
        payload['accessToken'] = emailjs['private_key']

    try:
        answer = requests.post(
            'https://api.emailjs.com/api/v1.0/email/send',
            json=payload,
            timeout=20
        )

        if answer.status_code in (200, 201, 202):

            note_mail_attempt('emailjs accepted the message')

            return True

        note_mail_attempt(
            'emailjs HTTP '
            + str(answer.status_code)
            + ' ' + str(answer.text or '')[:120]
        )

        app.logger.warning(
            'emailjs reset mail refused: %s %s',
            answer.status_code,
            (answer.text or '')[:200]
        )

    except Exception as error:

        note_mail_attempt('emailjs error: ' + str(error))

        app.logger.exception('emailjs reset mail failed')

    return False

def hash_reset_token(token):
    """
    Only the hash is stored: the mail is the only copy of the token.
    """
    return hashlib.sha256(
        token.encode('utf-8')
    ).hexdigest()


def create_reset_token(user):
    """
    A fresh single-use token, and every older one for this account dies.
    """
    token = secrets.token_urlsafe(
        RESET_TOKEN_BYTES
    )

    now = utc_now()

    mongo.db.password_resets.update_many(
        {
            "user_id": str(user['_id']),
            "used_at": None
        },
        {
            "$set": {
                "used_at": now,
                "invalidated": True
            }
        }
    )

    mongo.db.password_resets.insert_one({
        "user_id": str(user['_id']),
        "username": user.get('username'),
        "token_hash": hash_reset_token(token),
        "created_at": now,
        "expires_at": now + timedelta(
            seconds=RESET_TOKEN_MAX_AGE
        ),
        "used_at": None,
        "created_by": client_ip(),
        "ip": client_ip()
    })

    return token


@app.route(
    '/svc/auth/forgot-password',
    methods=['POST', 'OPTIONS']
)
def forgot_password():
    """
    Start a password reset.

    The answer is the same whether or not the address has an account, so this
    cannot be used to find out who is registered.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    data = request.get_json(
        silent=True
    ) or {}

    email = str(
        data.get('email')
        or data.get('username')
        or ''
    ).strip()

    answer = {
        "status": "success",
        "message": (
            "If that address has an account, "
            "a reset link is on its way."
        )
    }

    if rate_limited(
        FORGOT_BUCKETS,
        client_ip(),
        5,
        3600
    ):

        return jsonify({
            "status": "error",
            "message": "Too many reset requests. Try again later.",
            "code": "rate_limited"
        }), 429

    if not email:
        return jsonify(answer), 200

    if rate_limited(
        FORGOT_EMAIL_BUCKETS,
        email.lower(),
        3,
        3600
    ):

        # Same answer as a real send, so a flood tells nobody anything.
        return jsonify(answer), 200

    if not mail_configured():

        return jsonify({
            "status": "error",
            "message": "Password recovery is not set up yet."
        }), 503

    user = mongo.db.users.find_one({
        "email": {
            "$regex": f"^{re.escape(email)}$",
            "$options": "i"
        }
    })

    if user and user.get('email'):

        token = create_reset_token(user)

        sent = send_reset_mail(
            user['email'],
            user.get('username'),
            token
        )

        # A transport that refused the message is not a success. The reason
        # goes to the log; the person is told only that nothing was sent.
        if not sent:

            app.logger.error(
                'reset mail to %s was not accepted: %s',
                user['email'],
                mail_failure_reason()
            )

            return jsonify({
                "status": "error",
                "message": (
                    "We could not send the reset mail right now. "
                    "Try again in a few minutes."
                ),
                "code": "mail_failed"
            }), 502

    return jsonify(answer), 200


@app.route(
    '/svc/auth/reset-password',
    methods=['POST', 'OPTIONS']
)
def reset_password():
    """
    Finish a password reset: a live, unused token and a new password.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    data = request.get_json(
        silent=True
    ) or {}

    token = str(
        data.get('token')
        or ''
    ).strip()

    password = data.get('password')

    if not isinstance(password, str):
        password = ''

    if rate_limited(
        RESET_BUCKETS,
        client_ip(),
        10,
        3600
    ):

        return jsonify({
            "status": "error",
            "message": "Too many attempts. Try again later.",
            "code": "rate_limited"
        }), 429

    invalid = {
        "status": "error",
        "message": "This reset link is not valid or has expired.",
        "code": "invalid_token"
    }

    if not token:
        return jsonify(invalid), 400

    if len(password) < MIN_PASSWORD_LENGTH:

        return jsonify({
            "status": "error",
            "message": (
                "Password must be at least "
                + str(MIN_PASSWORD_LENGTH)
                + " characters."
            ),
            "code": "weak_password"
        }), 400

    record = mongo.db.password_resets.find_one({
        "token_hash": hash_reset_token(token)
    })

    now = utc_now()

    if not record or record.get('used_at'):
        return jsonify(invalid), 400

    expires_at = record.get('expires_at')

    if (
        not isinstance(expires_at, datetime)
        or expires_at < now
    ):
        return jsonify(invalid), 400

    # Claim it in one atomic step: of two requests arriving with the same
    # link, exactly one gets modified_count == 1 and the other is refused.
    claim = mongo.db.password_resets.update_one(
        {
            "_id": record['_id'],
            "used_at": None
        },
        {
            "$set": {
                "used_at": now,
                "used_ip": client_ip()
            }
        }
    )

    if claim.modified_count != 1:
        return jsonify(invalid), 400

    user = get_user_by_id(
        record.get('user_id')
    )

    if not user:
        return jsonify(invalid), 400

    mongo.db.users.update_one(
        {
            "_id": user['_id']
        },
        {
            "$set": {
                "password": bcrypt.generate_password_hash(
                    password
                ).decode('utf-8'),
                "password_changed_at": now
            },
            # Retires every login token handed out before now.
            "$inc": {
                "token_version": 1
            }
        }
    )

    # Every other open link for this account dies with it.
    mongo.db.password_resets.update_many(
        {
            "user_id": str(user['_id']),
            "used_at": None
        },
        {
            "$set": {
                "used_at": now
            }
        }
    )

    # The old sessions are gone, so hand back a fresh one.
    fresh = dict(user)

    fresh['token_version'] = (
        int(user.get('token_version', 0) or 0) + 1
    )

    return jsonify({
        "status": "success",
        "message": "Your password has been changed.",
        "token": issue_auth_token(fresh)
    }), 200


# ============================================================
# 8d. SIGN OUT
# ============================================================

@app.route(
    '/svc/logout',
    methods=['POST', 'OPTIONS']
)
def logout():
    """
    End the session the caller is holding.

    The token is not a row in a table, so it cannot be deleted one at a time:
    the account's version is bumped, which retires every token signed before
    now, including this one. Answers success even when nobody was signed in,
    because a logout that fails is worse than one that does nothing.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    token, source = request_token()

    payload = read_auth_token(
        token
    )

    user = (
        get_user_by_id(
            payload.get('uid')
        )
        if payload
        else None
    )

    # Only a token that is still live may retire the session. Without this
    # check an old token - one already retired by a sign-out, a reset or a
    # password change - can bump the version again and again, and every bump
    # signs the real, currently-signed-in user out. The comparison is the same
    # one the guard makes before it trusts a token.
    still_live = bool(payload) and int(
        payload.get('ver', 0) or 0
    ) == int(
        user.get('token_version', 0) or 0
    ) if user else False

    if user and still_live:

        mongo.db.users.update_one(
            {
                "_id": user['_id']
            },
            {
                "$inc": {
                    "token_version": 1
                },
                "$set": {
                    "online": False,
                    "last_seen": utc_now()
                }
            }
        )

    response = jsonify({
        "status": "success",
        "message": "Signed out."
    })

    # Same attributes as when it was set, or the browser keeps it.
    response.delete_cookie(
        AUTH_COOKIE_NAME,
        path='/',
        secure=True,
        httponly=True,
        samesite='None'
    )

    return response, 200


# ============================================================
# 8d. VERIFICATION: a grant one admin makes on one account
# ============================================================
#
# Verification is not a role and it is not automatic. An admin grants it to a
# named account with a reason, the grant is written down, and an admin can take
# it back the same way. There is no route by which an account verifies itself,
# and the grant route refuses the admin's own account, so the one way to hold
# the flag is for another admin to give it.

VERIFICATION_COLLECTION = 'verification_grants'

MAX_VERIFICATION_REASON = 500


def admin_or_error():
    """(user, None) for an admin, else (None, response)."""
    user = getattr(g, 'current_user', None)

    if not user:
        return None, (jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401)

    if not is_admin(user):
        # A member or a moderator gets the same answer: the surface does not
        # describe itself to anyone who cannot use it.
        return None, (jsonify({
            "status": "error",
            "message": "Not found."
        }), 404)

    return user, None


def verification_reason_or_error(data):
    reason = (data or {}).get('reason')

    if not isinstance(reason, str) or not reason.strip():
        return None, (jsonify({
            "status": "error",
            "message": "A reason is required.",
            "field": "reason"
        }), 400)

    reason = reason.strip()

    if len(reason) > MAX_VERIFICATION_REASON:
        return None, (jsonify({
            "status": "error",
            "message": "The reason must be %d characters or fewer."
                       % MAX_VERIFICATION_REASON,
            "field": "reason"
        }), 400)

    return reason, None


AUDIT_COLLECTION = 'admin_audit'


def audit(actor, action, target=None, detail=None):
    """
    One append-only row per sensitive admin action.

    It answers "who did what, to whom, and when" without depending on the
    caller remembering to log it: every admin route that changes something
    calls this with the row it just wrote.
    """
    actor = actor or {}
    target = target or {}

    try:
        mongo.db[AUDIT_COLLECTION].insert_one({
            "action": action,
            "actor_id": str(actor.get('_id') or ''),
            "actor_username": actor.get('username'),
            "target_id": str(target.get('_id') or '') or None,
            "target_username": target.get('username'),
            "detail": detail or {},
            "at": utc_now(),
            "ip": client_ip()
        })
    except Exception as e:
        # A failed log line must never take the action down with it, but it
        # must be visible in the server log.
        print('[audit] could not write', action, e)


def set_verified(admin, target, verified, reason):
    """Write the flag, the record on the account, and the log row."""
    now = utc_now()
    previous = dict(target.get('verification') or {})

    if verified:
        record = {
            "granted_by": str(admin['_id']),
            "granted_by_username": admin.get('username'),
            "granted_at": now,
            "reason": reason,
        }
    else:
        record = previous
        record.update({
            "revoked_by": str(admin['_id']),
            "revoked_by_username": admin.get('username'),
            "revoked_at": now,
            "revocation_reason": reason,
        })

    mongo.db.users.update_one(
        {"_id": target['_id']},
        {"$set": {"verified": verified, "verification": record}}
    )

    # Append-only: one row per decision, never edited, so "who verified this
    # person, on what grounds, and has it ever been taken away" stays
    # answerable after a second grant.
    mongo.db[VERIFICATION_COLLECTION].insert_one({
        "target_id": str(target['_id']),
        "target_username": target.get('username'),
        "action": "user.verify" if verified else "user.unverify",
        "verified": verified,
        "reason": reason,
        "actor_id": str(admin['_id']),
        "actor_username": admin.get('username'),
        "at": now,
        "ip": client_ip()
    })

    audit(
        admin,
        "user.verify" if verified else "user.unverify",
        target,
        {"reason": reason}
    )

    return record


def verification_out(record):
    return {
        "granted_by": record.get('granted_by_username'),
        "granted_at": iso_utc(record.get('granted_at'))
        if record.get('granted_at') else None,
        "reason": record.get('reason'),
        "revoked_by": record.get('revoked_by_username'),
        "revoked_at": iso_utc(record.get('revoked_at'))
        if record.get('revoked_at') else None,
        "revocation_reason": record.get('revocation_reason'),
    }


@app.route('/api/admin/users/<user_id>/verify', methods=['POST'])
def admin_verify_user(user_id):
    """Grant verification to one account, with a reason on the record."""
    admin, error = admin_or_error()

    if error:
        return error

    target = get_user_by_id(user_id)

    if not target:
        return jsonify({
            "status": "error",
            "message": "That account does not exist."
        }), 404

    if str(target['_id']) == str(admin['_id']):
        return jsonify({
            "status": "error",
            "message": "You cannot verify your own account."
        }), 409

    if target.get('verified'):
        return jsonify({
            "status": "error",
            "message": "That account is already verified."
        }), 409

    reason, error = verification_reason_or_error(
        request.get_json(silent=True)
    )

    if error:
        return error

    record = set_verified(admin, target, True, reason)

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "verified": True,
        "verification": verification_out(record)
    }), 200


@app.route('/api/admin/users/<user_id>/unverify', methods=['POST'])
def admin_unverify_user(user_id):
    """Take the grant back, with a reason, and keep both on the record."""
    admin, error = admin_or_error()

    if error:
        return error

    target = get_user_by_id(user_id)

    if not target:
        return jsonify({
            "status": "error",
            "message": "That account does not exist."
        }), 404

    if not target.get('verified'):
        return jsonify({
            "status": "error",
            "message": "That account is not verified."
        }), 409

    reason, error = verification_reason_or_error(
        request.get_json(silent=True)
    )

    if error:
        return error

    record = set_verified(admin, target, False, reason)

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "verified": False,
        "verification": verification_out(record)
    }), 200


@app.route('/api/admin/users/<user_id>/verification', methods=['GET'])
def admin_verification_history(user_id):
    """Every grant and revocation for one account, newest first."""
    admin, error = admin_or_error()

    if error:
        return error

    target = get_user_by_id(user_id)

    if not target:
        return jsonify({
            "status": "error",
            "message": "That account does not exist."
        }), 404

    rows = list(
        mongo.db[VERIFICATION_COLLECTION]
        .find({"target_id": str(target['_id'])})
        .sort([("at", -1), ("_id", -1)])
    )

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "verified": bool(target.get('verified')),
        "history": [
            {
                "action": row.get('action'),
                "reason": row.get('reason'),
                "actor": row.get('actor_username'),
                "at": iso_utc(row.get('at')) if row.get('at') else None
            }
            for row in rows
        ]
    }), 200


# ============================================================
# 8e. VERIFICATION BY USERNAME
# ============================================================
#
# Section 8d addresses an account by its database id, which a page never has:
# a profile page or a forum post carries a username. These routes are the same
# grant and the same append-only log, addressed the way the page can address
# them, and they keep the locks that make the badge mean something:
#
#   1. The grant route refuses the admin's own account.
#   2. The profile route does not accept the flag at all, so nobody can write
#      it about themselves.
#   3. set_verified is the only writer of the flag and of the log.
#
# Unlike 8d, a non-admin gets 403 here rather than a 404 mask, because the
# admin page has to tell "you may not" apart from "no such member" to say
# anything useful to the person looking at it.

ADMIN_REQUIRED_BODY = {
    "status": "error",
    "message": "Admins only.",
    "code": "admin_required"
}


def support_staff_or_forbidden():
    """(user, None) for an admin or the support desk, else (None, response).

    The desk answers the support threads. It is not an admin: banning people,
    granting badges and reading the whole moderation queue stay with admins.
    """
    user = getattr(g, 'current_user', None)

    if not user:

        return None, (jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401)

    if is_admin(user) or user.get('role') == 'service':

        return user, None

    return None, (jsonify({
        "status": "error",
        "message": "Support staff only.",
        "code": "support_required"
    }), 403)


def admin_or_forbidden():
    """(user, None) for an admin, else (None, response)."""
    user = getattr(g, 'current_user', None)

    if not user:

        return None, (jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401)

    if not is_admin(user):

        return None, (jsonify(ADMIN_REQUIRED_BODY), 403)

    return user, None


SUPER_ADMIN_REQUIRED_BODY = {
    "status": "error",
    "message": "Only the platform owner can do that.",
    "code": "super_admin_required"
}


def is_super_admin(user=None):
    """Whether this account is the platform owner.

    The owner is the one account that may take an action nobody can undo. It is
    named in SUPER_ADMIN_USERNAMES on the deployment, or carries the role in
    the database; either way it is a single account, and an admin cannot grant
    the role to themselves or anyone else through the API.
    """
    if user is None:
        user = getattr(g, 'current_user', None)

    if not user:
        return False

    if (user.get('role') or '') == SUPER_ADMIN_ROLE:
        return True

    return str(user.get('username', '')).lower() in super_admin_usernames_from_env()


# What counts as content when deciding whether an admin may close an
# account instead of the owner: words it wrote, trips it posted, asks it
# made, people it gathered. Anything another person can see or joined.
ACCOUNT_CONTENT_CHECKS = (
    ('community_messages', 'username'),
    ('community_posts', 'username'),
    ('community_post_comments', 'username'),
    ('custom_rooms', 'creator'),
    ('buddy_requests', 'username'),
    ('buddy_interests', 'username'),
    ('community_plans', 'owner'),
)


def account_is_empty(username):
    """True when the account holds nothing another person could see."""

    if not username:

        return False

    for collection, field in ACCOUNT_CONTENT_CHECKS:

        if mongo.db[collection].count_documents({field: username}):

            return False

    return True


def accounts_with_content(usernames):
    """The names among these that hold something another person can see."""

    names = [name for name in (usernames or []) if name]

    found = set()

    if not names:

        return found

    for collection, field in ACCOUNT_CONTENT_CHECKS:

        found.update(
            name for name in mongo.db[collection].distinct(
                field, {field: {"$in": names}}
            ) if name
        )

    return found


def super_admin_or_forbidden():
    """(user, None) for the platform owner, else (None, response)."""
    user, denied = admin_or_forbidden()

    if denied:
        return None, denied

    if not is_super_admin(user):
        return None, (jsonify(SUPER_ADMIN_REQUIRED_BODY), 403)

    return user, None


_super_admin_backfill_done = {'done': False}


@app.before_request
def backfill_super_admin_once():
    """Give the owner account its role once after a deploy.

    The owner is named in SUPER_ADMIN_USERNAMES, so the deployment carries the
    answer and nobody has to edit the database by hand. The write happens once
    per process and only ever sets the role on the named accounts.
    """
    if _super_admin_backfill_done['done']:
        return None

    _super_admin_backfill_done['done'] = True

    names = super_admin_usernames_from_env()

    if not names:
        return None

    try:
        for name in names:
            mongo.db.users.update_one(
                {
                    "username": {
                        "$regex": "^" + re.escape(name) + "$",
                        "$options": "i"
                    },
                    "role": {"$ne": SUPER_ADMIN_ROLE}
                },
                {"$set": {"role": SUPER_ADMIN_ROLE}}
            )
    except Exception:
        pass

    return None


# The daily copies the removed cron kept are cleared once per process: the
# collection is no longer written and nothing reads it, so leaving rows in it
# would only take space in the same cluster the photos live in.
_retired_backup_copies_cleared = {'done': False}


@app.before_request
def clear_retired_backup_copies_once():
    """Drop what the removed daily backup cron left behind, once."""
    if _retired_backup_copies_cleared['done']:

        return None

    _retired_backup_copies_cleared['done'] = True

    for name in ('backups', 'cron_calls'):

        try:

            mongo.db[name].delete_many({})

        except Exception:

            continue

    return None


def moderator_or_forbidden():
    """(user, None) for an admin or a moderator, else (None, response).

    Reviewing content is the moderator's job, so the reading and removing
    routes take either role; changing who holds a role stays admin-only.
    """
    user = getattr(g, 'current_user', None)

    if not user:

        return None, (jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401)

    if is_admin(user) or (user.get('role') or '') == 'moderator':

        return user, None

    return None, (jsonify({
        "status": "error",
        "message": "Only staff can do that.",
        "code": "staff_required"
    }), 403)


def member_by_username_or_error(username):
    """(user, None) or (None, response) for a username in the URL."""
    name = (username or '').strip()

    if not name:

        return None, (jsonify({
            "status": "error",
            "message": "That member does not exist."
        }), 404)

    # Usernames are unique regardless of case, and a page may have the name
    # the person typed rather than the one they registered.
    target = find_user_by_name(name)

    if not target:

        return None, (jsonify({
            "status": "error",
            "message": "That member does not exist."
        }), 404)

    return target, None


def verification_log_entries(target, limit=50):
    """The log for one account, newest first, read as written."""
    rows = list(
        mongo.db[VERIFICATION_COLLECTION]
        .find({"target_id": str(target['_id'])})
        # Same-millisecond decisions are the precision the database keeps,
        # so the id breaks the tie and the log keeps the order it was written
        # in rather than an arbitrary one.
        .sort([("at", -1), ("_id", -1)])
        .limit(limit)
    )

    return [
        {
            "log_id": str(row['_id']),
            "action": row.get('action'),
            "verified": bool(row.get('verified')),
            "reason": row.get('reason'),
            "actor": row.get('actor_username'),
            "at": iso_utc(row.get('at')) if row.get('at') else None
        }
        for row in rows
    ]


def verification_state(target):
    record = target.get('verification') or {}

    return {
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "verified": bool(target.get('verified')),
        # The record is shown whenever there is one, revoked included: the
        # admin page needs to say who took the badge and why, and the badge
        # being off is exactly the moment that matters.
        "verification": verification_out(record) if record else None,
        "history": verification_log_entries(target)
    }


@app.route(
    '/api/admin/verification/<username>/grant',
    methods=['POST']
)
def admin_grant_by_username(username):
    """Grant the badge to one account, with a reason on the record."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    target, error = member_by_username_or_error(username)

    if error:
        return error

    # Lock 1: an admin cannot grant the badge to themselves. The flag is only
    # worth something if another person vouches for it.
    if str(target['_id']) == str(admin['_id']):

        return jsonify({
            "status": "error",
            "message": "You cannot verify your own account."
        }), 409

    if target.get('verified'):

        return jsonify({
            "status": "error",
            "message": "That account is already verified."
        }), 409

    reason, error = verification_reason_or_error(
        request.get_json(silent=True)
    )

    if error:
        return error

    set_verified(admin, target, True, reason)

    target = mongo.db.users.find_one({"_id": target['_id']})

    return jsonify(verification_state(target)), 200


@app.route(
    '/api/admin/verification/<username>/revoke',
    methods=['POST']
)
def admin_revoke_by_username(username):
    """Take the badge back, with a reason, and keep both on the record."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    target, error = member_by_username_or_error(username)

    if error:
        return error

    if not target.get('verified'):

        return jsonify({
            "status": "error",
            "message": "That account is not verified."
        }), 409

    reason, error = verification_reason_or_error(
        request.get_json(silent=True)
    )

    if error:
        return error

    set_verified(admin, target, False, reason)

    target = mongo.db.users.find_one({"_id": target['_id']})

    return jsonify(verification_state(target)), 200


@app.route(
    '/api/admin/verification/<username>/email-verify',
    methods=['POST']
)
def admin_email_verify_by_username(username):
    """Confirm an account's email address without the code, owner only.

    The badge says a person vouched for someone. This says the address behind
    the account is theirs, which is what the posting gate asks. Only the
    platform owner may do it, every call writes an audit row, and the route
    below takes it back, so a confirmation made in error is reversible.
    """
    owner, error = super_admin_or_forbidden()

    if error:
        return error

    target, error = member_by_username_or_error(username)

    if error:
        return error

    if target.get('email_verified') is not False:

        return jsonify({
            "status": "error",
            "message": "That email is already confirmed.",
            "code": "already_confirmed"
        }), 409

    reason, error = verification_reason_or_error(request.get_json(silent=True))

    if error:
        return error

    now = utc_now()

    mongo.db.users.update_one(
        {"_id": target['_id']},
        {"$set": {
            "email_verified": True,
            "email_confirmed_by": str(owner['_id']),
            "email_confirmed_by_username": owner.get('username'),
            "email_confirmed_at": now,
            "email_confirmed_reason": reason
        }}
    )

    audit(owner, 'email_confirm', {"_id": target['_id']},
          {"username": username, "reason": reason})

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "email_verified": True,
        "confirmed_by": owner.get('username'),
        "reason": reason
    }), 200


@app.route(
    '/api/admin/verification/<username>/email-unverify',
    methods=['POST']
)
def admin_email_unverify_by_username(username):
    """Take the confirmation back, owner only, with the reason on the record."""
    owner, error = super_admin_or_forbidden()

    if error:
        return error

    target, error = member_by_username_or_error(username)

    if error:
        return error

    if target.get('email_verified') is False:

        return jsonify({
            "status": "error",
            "message": "That email is not confirmed.",
            "code": "not_confirmed"
        }), 409

    reason, error = verification_reason_or_error(request.get_json(silent=True))

    if error:
        return error

    mongo.db.users.update_one(
        {"_id": target['_id']},
        {"$set": {
            "email_verified": False,
            "email_unconfirmed_by_username": owner.get('username'),
            "email_unconfirmed_at": utc_now(),
            "email_unconfirmed_reason": reason
        }}
    )

    audit(owner, 'email_unconfirm', {"_id": target['_id']},
          {"username": username, "reason": reason})

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "email_verified": False,
        "unconfirmed_by": owner.get('username'),
        "reason": reason
    }), 200


@app.route(
    '/api/admin/verification/<username>',
    methods=['GET']
)
def admin_verification_state(username):
    """The badge as it stands now, with the whole log behind it."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    target, error = member_by_username_or_error(username)

    if error:
        return error

    body = verification_state(target)
    body['owner'] = is_super_admin(admin)
    return jsonify(body), 200


@app.route(
    '/api/admin/verification/<username>/log',
    methods=['GET']
)
def admin_verification_log(username):
    """Every grant and revocation for one account, newest first."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    target, error = member_by_username_or_error(username)

    if error:
        return error

    entries = verification_log_entries(target)

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "verified": bool(target.get('verified')),
        "count": len(entries),
        "entries": entries
    }), 200


# ============================================================
# 9. UPDATE PROFILE
# ============================================================

# The owner's own words on their profile. Short on purpose: a profile is a
# card, not an essay, and every one of these is rendered next to a name.
MAX_BIO = 400
MAX_DISPLAY_NAME = 40

# The page puts this straight into an <img src>.
MAX_PROFILE_PIC_URL = 500
MAX_LIST_LABEL = 40
MAX_COUNTRY = 80
MAX_HISTORY_ENTRIES = 20
MAX_HISTORY_PLACE = 80
MAX_HISTORY_ACTIVITY = 120
MAX_HISTORY_STAYED = 40
MAX_HISTORY_NOTE = 200


def clean_egypt_history(value):
    """Validate the history list. Returns (entries, problem-or-None).

    Every entry is where they went, what they did and how long they stayed.
    "stayed" is free text because people write it that way ("3 days", "two
    weeks"); a number plus a unit would put a unit bug on both sides of the
    wire.
    """
    if value is None:
        return [], None

    if not isinstance(value, list):
        return None, "The history must be a list of places."

    if len(value) > MAX_HISTORY_ENTRIES:
        return None, "At most %d places in your history." % MAX_HISTORY_ENTRIES

    fields = (
        ('place', MAX_HISTORY_PLACE, True),
        ('activity', MAX_HISTORY_ACTIVITY, False),
        ('stayed', MAX_HISTORY_STAYED, False),
        ('note', MAX_HISTORY_NOTE, False),
    )

    entries = []

    for raw in value:
        if not isinstance(raw, dict):
            return None, "Each entry must be an object with a place."

        entry = {}

        for name, limit, required in fields:
            item = raw.get(name)

            if item is not None and not isinstance(item, str):
                return None, "Each %s must be text." % name

            item = (item or '').strip()

            if required and not item:
                return None, "Each entry needs a place."

            if len(item) > limit:
                return None, "The %s must be %d characters or fewer." % (
                    name, limit)

            entry[name] = item

        entries.append(entry)

    return entries, None


def profile_payload(user):
    """The profile as its owner and other members read it.

    verified is read from the account at render time and never copied onto
    anything else, so a revoked badge disappears everywhere at once.
    """
    verification = user.get('verification') or {}

    return {
        "user_id": str(user['_id']),
        "username": user.get('username'),
        "display_name": user.get('display_name') or user.get('username'),
        "profile_pic": user.get('profile_pic'),
        "bio": user.get('bio') or '',
        "country": user.get('country') or '',
        "egypt_history": list(user.get('egypt_history') or []),
        "cover_image": user.get('cover_image') or '',
        "interests": list(user.get('interests') or []),
        "favorite_destinations": list(user.get('favorite_destinations') or []),
        "visited_places": list(user.get('visited_places') or []),
        "privacy": (user.get('privacy') or 'public'),
        "verified": bool(user.get('verified')),
        "tier": tier_fields(user)['tier'],
        "tier_ends_at": tier_fields(user)['tier_ends_at'],
        "verification": {
            "granted_by": verification.get('granted_by_username'),
            "granted_at": iso_utc(verification.get('granted_at'))
            if verification.get('granted_at') else None,
            "reason": verification.get('reason'),
            "revoked_by": verification.get('revoked_by_username'),
            "revoked_at": iso_utc(verification.get('revoked_at'))
            if verification.get('revoked_at') else None,
            "revocation_reason": verification.get('revocation_reason'),
        },
    }


@app.route('/api/profile', methods=['GET', 'OPTIONS'])
def my_profile():
    """The signed-in member's own profile."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:
        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    payload = profile_payload(user)

    # The names this account used to answer to, for its own page only: the
    # history is the owner's to see, while an old address still resolves for
    # everybody.
    payload['former_usernames'] = former_names_of(user)

    return jsonify({
        "status": "success",
        "profile": payload
    }), 200


@app.route('/api/profile/<username>', methods=['GET', 'OPTIONS'])
def member_profile(username):
    """Another member's profile. Any signed-in member may read it."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    target = find_user_by_name(username)

    if not target:
        return jsonify({
            "status": "error",
            "message": "That member does not exist."
        }), 404

    if profile_closed_to(target.get('username'), target):

        return jsonify({
            "status": "success",
            "profile": {
                "username": target.get('username'),
                "display_name": target.get('display_name') or target.get('username'),
                "profile_pic": target.get('profile_pic'),
                "verified": bool(target.get('verified')),
                "restricted": True,
                "redirected_from": redirect_from(username, target)
            }
        }), 200

    payload = profile_payload(target)

    payload['redirected_from'] = redirect_from(username, target)

    return jsonify({
        "status": "success",
        "profile": payload
    }), 200


def redirect_from(asked, target):
    """The name the caller asked for, when it is not the current one."""
    asked = (asked or '').strip()

    current = str((target or {}).get('username') or '')

    if not asked or asked.lower() == current.lower():
        return None

    return asked


@app.route(
    '/api/community/username-available',
    methods=['GET']
)
def username_available():
    """Whether a name can be taken, so the sign-up form can say so first.

    It answers why a name is not free, and never who holds it.
    """
    name = (request.args.get('username') or '').strip()

    if not USERNAME_PATTERN.match(name):

        return jsonify({
            "status": "success",
            "username": name,
            "available": False,
            "reason": "invalid"
        }), 200

    if name.lower() in RESERVED_USERNAMES:

        return jsonify({
            "status": "success",
            "username": name,
            "available": False,
            "reason": "reserved"
        }), 200

    # A retired name also resolves, through the account that used to have it,
    # so it is asked about first: the answer a sign-up form wants is that the
    # name is not free, and why.
    if name_is_retired(name):

        return jsonify({
            "status": "success",
            "username": name,
            "available": False,
            "reason": "retired"
        }), 200

    if find_user_by_name(name):

        return jsonify({
            "status": "success",
            "username": name,
            "available": False,
            "reason": "taken"
        }), 200

    return jsonify({
        "status": "success",
        "username": name,
        "available": True,
        "reason": None
    }), 200


def clean_text_list(value, limit, field):
    """
    A short list of short labels, or a problem to report back.

    Each entry is trimmed, length-capped and de-duplicated case-insensitively,
    so the profile shows what the owner typed and nothing else.
    """
    if value is None:
        return [], None

    if not isinstance(value, list):
        return None, "The %s must be a list of short labels." % field

    cleaned = []
    seen = set()

    for entry in value:

        if not isinstance(entry, str):
            return None, "The %s must be a list of short labels." % field

        label = entry.strip()

        if not label:
            continue

        if len(label) > MAX_LIST_LABEL:
            return None, (
                "Each entry in the %s must be %d characters or fewer."
                % (field, MAX_LIST_LABEL)
            )

        key = label.lower()

        if key in seen:
            continue

        seen.add(key)
        cleaned.append(label)

        if len(cleaned) > limit:
            return None, (
                "The %s can hold at most %d entries." % (field, limit)
            )

    return cleaned, None


@app.route(
    '/api/update-profile',
    methods=['POST', 'OPTIONS']
)
def update_profile():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        # The account is the signed-in one. An id in the body is ignored, so
        # holding somebody's ObjectId no longer rewrites their email and
        # takes the account over.
        user_id = actor_id()

        update_fields = {}

        if data.get('username'):

            new_username = str(
                data['username']
            ).strip()

            if not USERNAME_PATTERN.match(new_username):

                return jsonify({
                    "status": "error",
                    "message": (
                        "Username must be 3-30 letters, numbers, "
                        "underscores or dashes"
                    )
                }), 400

            if new_username.lower() in RESERVED_USERNAMES:

                return jsonify({
                    "status": "error",
                    "message": "That username is reserved"
                }), 409

            if mongo.db.users.find_one({
                "username": {
                    "$regex": f"^{re.escape(new_username)}$",
                    "$options": "i"
                },
                "_id": {
                    "$ne": ObjectId(user_id)
                }
            }):

                return jsonify({
                    "status": "error",
                    "message": "Username already in use",
                    "code": "username_taken"
                }), 409

            if name_is_retired(new_username, ObjectId(user_id)):

                return jsonify({
                    "status": "error",
                    "message": "That username was used before and cannot be taken.",
                    "code": "username_retired"
                }), 409

            update_fields['username'] = (
                new_username
            )

            # The lowercase key follows the name. Without this the old name
            # kept the key and the new one only resolved through the slow
            # case-insensitive fallback.
            update_fields.update(identity_keys(new_username))

        if 'display_name' in data:

            shown = data.get('display_name')

            if shown is not None and not isinstance(shown, str):
                return jsonify({
                    "status": "error",
                    "message": "The display name must be text.",
                    "field": "display_name"
                }), 400

            shown = (shown or '').strip()

            if len(shown) > MAX_DISPLAY_NAME:
                return jsonify({
                    "status": "error",
                    "message": "The display name must be %d characters or fewer."
                               % MAX_DISPLAY_NAME,
                    "field": "display_name"
                }), 400

            # An empty name falls back to the username everywhere it is read.
            update_fields['display_name'] = shown or None

        if data.get('email'):

            new_email = str(
                data['email']
            ).strip()

            if not EMAIL_PATTERN.match(new_email):

                return jsonify({
                    "status": "error",
                    "message": "Enter a valid email address",
                    "code": "invalid_email"
                }), 400

            if mongo.db.users.find_one({
                "email": {
                    "$regex": f"^{re.escape(new_email)}$",
                    "$options": "i"
                },
                "_id": {
                    "$ne": ObjectId(user_id)
                }
            }):

                return jsonify({
                    "status": "error",
                    "message": "Email already in use"
                }), 409

            update_fields['email'] = (
                new_email
            )

        if data.get('profile_pic'):

            picture = data['profile_pic']

            # The page puts this straight into an <img src>, so it is a
            # picture address and nothing else: text, short, and either a
            # path on this site or an http(s) URL.
            if (
                not isinstance(picture, str)
                or len(picture) > MAX_PROFILE_PIC_URL
                or not (
                    picture.startswith('http://')
                    or picture.startswith('https://')
                    or (
                        ':' not in picture
                        and ' ' not in picture
                        and not picture.startswith('//')
                    )
                )
            ):

                return jsonify({
                    "status": "error",
                    "message": "The picture must be a link or a path on this site.",
                    "field": "profile_pic"
                }), 400

            update_fields['profile_pic'] = picture

        # The owner's own words. Only the owner can write them: user_id above
        # is actor_id(), so an id in the body is ignored.
        if 'bio' in data:
            bio = data.get('bio')

            if bio is not None and not isinstance(bio, str):
                return jsonify({
                    "status": "error",
                    "message": "The description must be text.",
                    "field": "bio"
                }), 400

            if len((bio or '').strip()) > MAX_BIO:
                return jsonify({
                    "status": "error",
                    "message": "The description must be %d characters or fewer."
                               % MAX_BIO,
                    "field": "bio"
                }), 400

            update_fields['bio'] = (bio or '').strip()

        if 'country' in data:
            country = data.get('country')

            if country is not None and not isinstance(country, str):
                return jsonify({
                    "status": "error",
                    "message": "The country must be text.",
                    "field": "country"
                }), 400

            if len((country or '').strip()) > MAX_COUNTRY:
                return jsonify({
                    "status": "error",
                    "message": "The country must be %d characters or fewer."
                               % MAX_COUNTRY,
                    "field": "country"
                }), 400

            update_fields['country'] = (country or '').strip()

        if 'egypt_history' in data:
            entries, problem = clean_egypt_history(data.get('egypt_history'))

            if problem:
                return jsonify({
                    "status": "error",
                    "message": problem,
                    "field": "egypt_history"
                }), 400

            update_fields['egypt_history'] = entries

        if 'cover_image' in data:

            cover = data.get('cover_image')

            if cover is not None and not isinstance(cover, str):
                return jsonify({
                    "status": "error",
                    "message": "The cover must be a picture address.",
                    "field": "cover_image"
                }), 400

            cover = (cover or '').strip()

            if (
                len(cover) > MAX_PROFILE_PIC_URL
                or (
                    cover
                    and not (
                        cover.startswith('http://')
                        or cover.startswith('https://')
                        or cover.startswith('/')
                    )
                )
            ):
                return jsonify({
                    "status": "error",
                    "message": "The cover must be a picture address.",
                    "field": "cover_image"
                }), 400

            update_fields['cover_image'] = cover

        for field, limit in (
            ('interests', 12),
            ('favorite_destinations', 12),
            ('visited_places', 40)
        ):

            if field in data:

                cleaned, problem = clean_text_list(
                    data.get(field),
                    limit,
                    field.replace('_', ' ')
                )

                if problem:
                    return jsonify({
                        "status": "error",
                        "message": problem,
                        "field": field
                    }), 400

                update_fields[field] = cleaned

        if 'privacy' in data:

            privacy = str(
                data.get('privacy') or 'public'
            ).strip().lower()

            if privacy not in ('public', 'private'):
                return jsonify({
                    "status": "error",
                    "message": "Privacy is either public or private.",
                    "field": "privacy"
                }), 400

            update_fields['privacy'] = privacy

        if update_fields:

            mongo.db.users.update_one(
                {
                    "_id": ObjectId(
                        str(user_id)
                    )
                },
                {
                    "$set": update_fields
                }
            )

            # A rename keeps the old name on the account: the old profile
            # address still lands here, and nobody else can take the name.
            if (
                'username' in update_fields
                and update_fields['username'] != actor_username()
            ):

                remember_former_name(
                    getattr(g, 'current_user', None) or {},
                    actor_username()
                )

        return jsonify({
            "status": "success",
            "message": "Profile updated successfully!"
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 10. COMMUNITY HISTORY
# ============================================================

@app.route(
    '/api/community/history',
    methods=['GET']
)
def get_room_history():

    try:

        room = clean_room(
            request.args.get('room')
        )

        # The caller is the signed-in user, never a name in the query.
        username = actor_username()

        user_id = actor_id()

        limit = normalize_limit(
            request.args.get(
                'limit',
                50
            )
        )

        after = parse_iso_datetime(
            request.args.get(
                'after'
            )
        )

        before = parse_iso_datetime(
            request.args.get(
                'before'
            )
        )

        query = {
            "room": room
        }

        # ----------------------------------------------------
        # GLOBAL GROUP CUTOFF
        # ----------------------------------------------------
        #
        # Only NEW registered users are filtered from the exact
        # moment they joined the community.
        #
        # Existing accounts without the field continue to see
        # their previous history.
        #
        if room == GLOBAL_ROOM and username:

            joined_at = (
                get_community_joined_at(
                    username
                )
            )

            if joined_at:

                query["$or"] = [
                    {
                        "created_at": {
                            "$gte": joined_at
                        }
                    },

                    # Compatibility for very old records.
                    {
                        "created_at": {
                            "$exists": False
                        }
                    }
                ]

        # Nobody you blocked, and nobody who blocked you, is in your view of
        # the room. One rule for the whole page: the block row decides.
        hidden = hidden_usernames(
            getattr(
                g,
                'current_user',
                None
            )
        )
        if hidden:
            query["username"] = {
                "$nin": hidden
            }

        # ----------------------------------------------------
        # INCREMENTAL MESSAGES
        # ----------------------------------------------------

        if after:

            query.setdefault(
                "$and",
                []
            ).append({
                "created_at": {
                    "$gt": after
                }
            })

        # ----------------------------------------------------
        # BEFORE PAGINATION
        # ----------------------------------------------------

        if before:

            query.setdefault(
                "$and",
                []
            ).append({
                "created_at": {
                    "$lt": before
                }
            })

        # What has reached the end of its life is not history any more.
        query.setdefault(
            "$and",
            []
        ).append(
            live_message_filter()
        )

        # A chat this account cleared starts again from the moment it was
        # cleared: the words before that are gone from this side only.
        cleared = hidden_since(username, room)

        if cleared:

            query.setdefault(
                "$and",
                []
            ).append({
                "created_at": {
                    "$gt": cleared
                }
            })

        # ----------------------------------------------------
        # NEW DATA SORTING
        # ----------------------------------------------------

        messages = list(
            mongo.db.community_messages.find(
                query
            ).sort(
                [
                    (
                        "created_at",
                        1
                    ),
                    (
                        "timestamp",
                        1
                    ),
                    (
                        "_id",
                        1
                    )
                ]
            ).limit(
                limit
            )
        )

        messages_list = [
            build_message_response(
                msg
            )
            for msg in messages
        ]

        # Looking at a chat is receiving it: the sender's ticks move on.
        if messages_list:

            newest = max(
                (
                    msg.get('created_at')
                    for msg in messages
                    if isinstance(msg.get('created_at'), datetime)
                ),
                default=None
            )

            mark_delivered(username, room, newest)

        attach_delivery(messages_list, messages, room)

        return jsonify(
            messages_list
        ), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 11. SEND COMMUNITY MESSAGE
# ============================================================

def message_kind_of(declared, file_type):
    """What this message is, not what the caller happened to omit.

    A voice note arrives with its file and no type field, so the file
    itself decides: an audio upload is an audio message, anything else
    falls back to text. A type the caller states is kept as it is.
    """
    declared = (declared or '').strip()

    if declared:

        return declared

    kind = (file_type or '').split('/')[0].strip().lower()

    return kind if kind in ('audio', 'image', 'video') else 'text'


@app.route(
    '/api/community/send',
    methods=['POST', 'OPTIONS']
)
def send_community_msg():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = clean_room(
            data.get('room')
        )

        # Taken from the signed token: the body cannot name somebody else.
        username = actor_username()

        user_info = get_user_by_username(
            username
        )

        p_pic = (
            user_info.get(
                'profile_pic',
                DEFAULT_PROFILE_PIC
            )
            if user_info
            else DEFAULT_PROFILE_PIC
        )

        now = utc_now()

        # A length the page measured is a label, not a fact: it is bounded
        # here, and a message whose file is not audio or video keeps zero.
        media_duration, duration_error = checked_media_duration(
            data.get('media_duration', data.get('duration')),
            data.get('file_type')
        )

        if duration_error == 'duration_too_long':

            cap = CHAT_VOICE_MAX_SECONDS

            if media_kind_of(data.get('file_type')) == 'video':

                cap = CHAT_VIDEO_MAX_SECONDS

            return jsonify({
                "status": "error",
                "message": "That recording is longer than the %d minutes allowed."
                % int(cap // 60),
                "code": duration_error
            }), 400

        if duration_error:

            return jsonify({
                "status": "error",
                "message": "That duration is not a number.",
                "code": duration_error
            }), 400

        # A thumbnail is served by this app or not at all: a URL from
        # somewhere else would put a stranger's picture in the chat.
        thumbnail_url = str(data.get('thumbnail_url') or '').strip()

        if not thumbnail_url.startswith('/api/community/media/'):

            thumbnail_url = ''

        message_type = message_kind_of(
            data.get('message_type'),
            data.get('file_type')
        )

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": p_pic,

            "message": data.get(
                'message',
                ''
            ),

            "file_url": data.get(
                'file_url',
                ''
            ),

            "file_type": data.get(
                'file_type',
                ''
            ),

            "file_name": data.get(
                'file_name',
                ''
            ),

            "file_size": data.get(
                'file_size',
                0
            ),

            "message_type": message_type,

            "voice_duration": data.get(
                'voice_duration',
                0
            ),

            "media_duration": media_duration,

            "thumbnail_url": thumbnail_url,

            "reply_to": data.get(
                'reply_to'
            ),

            "location": data.get(
                'location'
            ),

            "destination": data.get(
                'destination'
            ),

            "trip_plan": data.get(
                'trip_plan'
            ),

            "system_event": data.get(
                'system_event'
            ),

            "poll": data.get(
                'poll'
            ),

            "reactions": {},

            "read_by": [
                username
            ],

            "edited": False,

            "deleted": False,

            # Keep the old timestamp field.
            "timestamp": now.strftime(
                '%H:%M'
            ),

            # New accurate sorting field.
            "created_at": now
        }

        # A card under a link is built from the page itself, never from the
        # body: a preview the caller wrote is a preview the caller can fake.
        if data.get('link_preview') or data.get('preview'):

            link = first_link(new_msg.get('message'))

            if link:

                preview, _ = link_preview_for(link)

                if preview:

                    new_msg['link_preview'] = preview

        members = room_member_names(room)

        mentions = []

        room_row = mongo.db.custom_rooms.find_one({"room_id": room})

        # A group whose owner closed it to staff only says so here, before
        # anything is written.
        if room_row and not group_can(room_row, username, 'send_messages'):

            return jsonify({
                "status": "error",
                "message": "Only the group's staff can speak in this group.",
                "code": "send_closed",
                "room": room
            }), 403

        vanish = int((room_row or {}).get('disappear_seconds') or 0)

        if vanish > 0:

            new_msg['expires_at'] = now + timedelta(seconds=vanish)

        result = (
            mongo.db.community_messages
            .insert_one(
                new_msg
            )
        )

        new_msg['_id'] = (
            result.inserted_id
        )

        # A name written with @ inside a room is a call-out: only people
        # in the room count, and the sender never notifies themselves.
        for name in MENTION_PATTERN.findall(
            str(new_msg.get('message') or '')
        ):

            if name == username or name in mentions:
                continue

            if name not in members:
                continue

            mentions.append(name)

            if not chat_flag(name, room, 'muted'):

                notify(
                    name,
                    'mention',
                    username,
                    room=room,
                    message_id=str(result.inserted_id),
                    preview=str(new_msg.get('message') or '')[:120]
                )

        if mentions:

            mongo.db.community_messages.update_one(
                {"_id": result.inserted_id},
                {"$set": {"mentions": mentions}}
            )

            new_msg['mentions'] = mentions

        # A direct message is also a notification. The other person hears
        # about it once in the centre, so a chat they never opened still
        # reaches them. A group speaks through mention and group rows, and
        # the public room is too busy to notify every message in it.
        if room != GLOBAL_ROOM and not (room_row or {}).get('is_group'):

            for name in members:

                if name == username or name in mentions:

                    continue

                if chat_flag(name, room, 'muted'):

                    continue

                notify(
                    name,
                    'message',
                    username,
                    room=room,
                    message_id=str(result.inserted_id),
                    preview=str(new_msg.get('message') or '')[:120]
                )

        # A group is busy, so it speaks once per conversation rather than
        # once per message: the bell holds one row until it is read, and the
        # sender never hears from himself.
        elif (room_row or {}).get('is_group'):

            for name in members:

                if name == username or name in mentions:

                    continue

                if chat_flag(name, room, 'muted'):

                    continue

                notify_message_once(
                    name,
                    username,
                    room,
                    str(result.inserted_id),
                    str(new_msg.get('message') or '')[:120]
                )

        # Tell the live channel, so the people already looking at this room
        # see it now instead of at their next poll. Best effort by design: the
        # message is saved either way, and a page whose socket is down keeps
        # polling without noticing.
        realtime.publish(
            room,
            'message',
            build_message_response(new_msg)
        )

        answer = build_message_response(
            new_msg
        )

        # A message this account just sent has no ticks yet, and the answer
        # says so in the same shape the list uses.
        attach_delivery([answer], [new_msg], room)

        return jsonify({
            "status": "success",
            "data": answer
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 11b. THE LIVE CHANNEL'S DOOR
# ============================================================

@app.route(
    '/api/realtime/check',
    methods=['POST', 'OPTIONS']
)
def realtime_check():
    """Who a socket belongs to, asked once when it opens.

    The relay holds no password and reads no database. It hands the browser's
    session token here, the guard in front of every community route resolves
    it, and the answer is the name to tag the socket with plus the people this
    reader must not be shown in a room.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:
        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    room = clean_room(
        (request.get_json(silent=True) or {}).get('room')
    )

    # The same rule the room routes use, so a socket cannot open a room the
    # caller could not read over HTTP.
    blocked = room_access_error(room)

    if blocked:
        return blocked

    answer = {
        "ok": True,
        "username": user.get('username'),
        "hidden": hidden_usernames(user),
        # Where a publish would go, and whether it is set up at all. Neither
        # reads the secret, and neither makes a call.
        "configured": realtime.enabled(),
        "host": realtime.host_of(realtime.publish_url()),
        "ms": 0,
        "error": ""
    }

    # A caller that asks for it gets one live attempt at the relay in the same
    # answer. This door is the one place a signed-in member can ask whether
    # the backend can reach the relay at all; the socket itself asks without
    # the flag and pays nothing for it.
    if (request.get_json(silent=True) or {}).get('diagnose'):

        live = realtime.probe(room)

        answer["configured"] = live.get('configured')
        answer["host"] = live.get('host')
        answer["ms"] = live.get('ms')
        answer["error"] = live.get('error')

    return jsonify(answer), 200


@app.route(
    '/api/realtime/probe',
    methods=['POST', 'OPTIONS']
)
def realtime_probe():
    """One publish an admin asks for, and what came back.

    The live channel is silent by design, so a publish that never lands leaves
    nothing to read anywhere. This runs the same call once and answers with
    where it went, how long it took and what it raised.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    if not getattr(g, 'current_user', None):
        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    if not is_admin():
        return jsonify({
            "status": "error",
            "message": "Admins only.",
            "code": "not_admin"
        }), 403

    room = clean_room(
        (request.get_json(silent=True) or {}).get('room') or 'probe_room'
    )

    return jsonify(realtime.probe(room)), 200


# ============================================================
# 12. INCREMENTAL NEW MESSAGES
# ============================================================

# ------------------------------------------------------------
# Long-polling for the chat room
# ------------------------------------------------------------
# A held request costs one function call where plain polling costs one every
# couple of seconds, and function calls are what the free plan runs out of
# first. The hold stays under ten seconds so it is safe whichever shape
# Vercel runs this app in, and the client asks again the moment it returns.
LONGPOLL_HOLD_SECONDS = 9
LONGPOLL_STEP_SECONDS = 2
LONGPOLL_MAX_HELD = 40

longpoll_held = 0
longpoll_lock = threading.Lock()


def new_messages_for(room, username, after):
    """Messages in a room newer than a timestamp, oldest first."""
    query = {
        "room": room,
        "created_at": {
            "$gt": after
        }
    }

    if room == GLOBAL_ROOM and username:

        joined_at = get_community_joined_at(username)

        if joined_at:

            query["created_at"]["$gte"] = max(after, joined_at)

    hidden = hidden_usernames(getattr(g, 'current_user', None))

    if hidden:
        query["username"] = {"$nin": hidden}

    # A cleared chat only speaks from the moment it was cleared, and the first
    # thing said in it afterwards brings it back into the list.
    cleared = hidden_since(username, room)

    if cleared:

        query.setdefault("$and", []).append({
            "created_at": {
                "$gt": cleared
            }
        })

    rows = list(
        mongo.db.community_messages
        .find(query)
        .sort("created_at", 1)
        .limit(MAX_HISTORY_LIMIT)
    )

    if rows and cleared:

        mongo.db[HIDDEN_CHATS_COLLECTION].update_one(
            {"username": username, "room": room},
            {"$set": {"hidden": False, "restored_at": utc_now()}}
        )

    messages = [build_message_response(msg) for msg in rows]

    if messages:

        # The poll is what makes a message "delivered": the app has it now.
        newest = max(
            (
                msg.get('created_at')
                for msg in rows
                if isinstance(msg.get('created_at'), datetime)
            ),
            default=None
        )

        mark_delivered(username, room, newest)

    return attach_delivery(messages, rows, room)


@app.route(
    '/api/community/messages/new',
    methods=['GET']
)
def get_new_messages():

    try:

        room = clean_room(
            request.args.get('room')
        )

        username = actor_username()

        after = parse_iso_datetime(
            request.args.get(
                'after'
            )
        )

        if not after:

            return jsonify({
                "status": "error",
                "message": "after timestamp is required"
            }), 400

        return jsonify(new_messages_for(room, username, after)), 200
    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/messages/wait',
    methods=['GET']
)
def wait_for_messages():
    """Hold the request open until a message arrives or the hold runs out.

    The answer is the same shape /messages/new returns, so the client keeps
    one code path: the new messages, or an empty list meaning nothing has
    happened yet.
    """
    global longpoll_held

    try:

        room = clean_room(request.args.get('room'))

        username = actor_username()

        after = parse_iso_datetime(request.args.get('after'))

        if not after:

            return jsonify({
                "status": "error",
                "message": "after timestamp is required"
            }), 400

        hold = LONGPOLL_HOLD_SECONDS

        try:

            asked = float(request.args.get('hold') or 0)

        except (TypeError, ValueError):

            asked = 0

        if asked > 0:

            hold = min(asked, LONGPOLL_HOLD_SECONDS)

        with longpoll_lock:

            if longpoll_held >= LONGPOLL_MAX_HELD:

                # This instance is already holding as many requests as it
                # should. Answer straight away instead of queueing behind
                # them, and let the client come back.
                return jsonify(new_messages_for(room, username, after)), 200

            longpoll_held += 1

        try:

            deadline = time.monotonic() + hold

            while True:

                messages = new_messages_for(room, username, after)

                if messages:

                    return jsonify(messages), 200

                left = deadline - time.monotonic()

                if left <= 0:

                    return jsonify([]), 200

                time.sleep(min(LONGPOLL_STEP_SECONDS, left))

        finally:

            with longpoll_lock:

                longpoll_held -= 1

    except Exception as e:

        return server_error(e)


# ============================================================
# 13. REACTIONS
# ============================================================

@app.route(
    '/api/community/react',
    methods=['POST', 'OPTIONS']
)
def add_msg_reaction():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = actor_username()

        emoji = data.get(
            'emoji'
        )

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:
            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        if not emoji:

            return jsonify({
                "status": "error",
                "message": "Emoji is required"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        blocked = room_access_error(message.get('room'))

        if blocked:
            return blocked

        current_reactions = message.get(
            'reactions',
            {}
        )

        if current_reactions.get(
            username
        ) == emoji:

            # Clicking the same reaction again removes it.
            mongo.db.community_messages.update_one(
                {
                    "_id": object_id
                },
                {
                    "$unset": {
                        f"reactions.{username}": ""
                    }
                }
            )

            action = "removed"

        else:

            # One active reaction per user,
            # but unlimited different emoji across users.
            mongo.db.community_messages.update_one(
                {
                    "_id": object_id
                },
                {
                    "$set": {
                        f"reactions.{username}": emoji
                    }
                }
            )

            action = "added"

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "action": action,
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 14. REPLY TO MESSAGE
# ============================================================

@app.route(
    '/api/community/reply',
    methods=['POST', 'OPTIONS']
)
def reply_to_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        data['reply_to'] = {
            "msg_id": data.get(
                'reply_to_id'
            ),
            "username": data.get(
                'reply_to_username',
                ''
            ),
            "message": data.get(
                'reply_to_message',
                ''
            ),
            "timestamp": data.get(
                'reply_to_timestamp',
                ''
            )
        }

        # Reuse the main send implementation.
        room = clean_room(
            data.get('room')
        )

        username = actor_username()

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {
            "room": room,
            "username": username,
            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),
            "message": data.get(
                'message',
                ''
            ),
            "file_url": data.get(
                'file_url',
                ''
            ),
            "file_type": data.get(
                'file_type',
                ''
            ),
            "file_name": data.get(
                'file_name',
                ''
            ),
            "file_size": data.get(
                'file_size',
                0
            ),
            "message_type": message_kind_of(
                data.get('message_type'),
                data.get('file_type')
            ),
            "voice_duration": data.get(
                'voice_duration',
                0
            ),
            "reply_to": data.get(
                'reply_to'
            ),
            "reactions": {},
            "read_by": [
                username
            ],
            "edited": False,
            "deleted": False,
            "timestamp": now.strftime(
                '%H:%M'
            ),
            "created_at": now
        }

        result = (
            mongo.db.community_messages
            .insert_one(
                new_msg
            )
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 15. EDIT MESSAGE
# ============================================================

@app.route(
    '/api/community/edit',
    methods=['PUT', 'POST', 'OPTIONS']
)
def edit_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = actor_username()

        new_message = data.get(
            'message'
        )

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        if message.get(
            'username'
        ) != username:

            return jsonify({
                "status": "error",
                "message": "You can only edit your own messages"
            }), 403

        mongo.db.community_messages.update_one(
            {
                "_id": object_id
            },
            {
                "$set": {
                    "message": (
                        new_message
                        if new_message is not None
                        else ''
                    ),
                    "edited": True,
                    "edited_at": utc_now()
                }
            }
        )

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 16. DELETE MESSAGE
# ============================================================

@app.route(
    '/api/community/delete',
    methods=['DELETE', 'POST', 'OPTIONS']
)
def delete_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = actor_username()

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        removed_by_staff = False

        if message.get(
            'username'
        ) != username:

            # A group's owner, its moderators and the admins can take a
            # message down in the group they run, and in no other room.
            room_row = mongo.db.custom_rooms.find_one({
                "room_id": message.get('room')
            })

            if not (room_row and group_can(
                room_row,
                username,
                'delete_messages'
            )):

                return jsonify({
                    "status": "error",
                    "message": "You can only delete your own messages"
                }), 403

            removed_by_staff = True

        # Soft delete:
        # We keep the message in MongoDB so conversation history
        # remains consistent. A removal by the group's staff says so:
        # the gap stays in the room and reads as a removal, not a vanish.
        changes = {
            "deleted": True,
            "deleted_at": utc_now(),
            "message": (
                "This message was removed by a group moderator."
                if removed_by_staff
                else "This message was deleted."
            ),
            "file_url": "",
            "file_type": "",
            "file_name": ""
        }

        if removed_by_staff:
            changes["removed_by"] = username
            changes["removed_by_role"] = "moderator"

        mongo.db.community_messages.update_one(
            {"_id": object_id},
            {"$set": changes}
        )

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 16b. DELETE ONE MESSAGE FOR GOOD / CLOSE MY OWN ACCOUNT
# ============================================================
#
# Section 16 hides a message and keeps the row: that is the moderation shape,
# and the room keeps the gap so a hidden message is visible as hidden. The two
# routes here are the author's own exits - taking one message off the platform,
# and closing the account - and both remove rows instead of leaving a
# tombstone behind.


def delete_community_file(file_url):
    """Remove the GridFS file a message points at. Returns 1 or 0."""
    if not file_url or fs is None:
        return 0

    object_id = safe_object_id(str(file_url).rsplit('/', 1)[-1])

    if not object_id:
        return 0

    try:
        fs.delete(object_id)
        return 1
    except Exception:
        return 0


@app.route(
    '/api/community/message/<msg_id>',
    methods=['DELETE', 'POST', 'OPTIONS']
)
def destroy_message(msg_id):
    """Delete one message the caller wrote, row and file, for good."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        object_id = safe_object_id(msg_id)

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid message ID"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Message not found"
            }), 404

        # The author, resolved from the token, and nobody else. An admin
        # hiding someone else's message goes through section 16, which keeps
        # the tombstone and the reason on the record.
        if message.get('username') != actor_username():

            return jsonify({
                "status": "error",
                "message": "You can only delete your own messages"
            }), 403

        file_removed = delete_community_file(
            message.get('file_url')
        )

        mongo.db.community_messages.delete_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": {
                "msg_id": str(object_id),
                "deleted": True,
                "file_removed": bool(file_removed)
            }
        }), 200

    except Exception as e:

        return server_error(e)


def purge_account(user):
    """
    Remove every row that belongs to one account.

    Returns what was removed, so the caller can report it and a test can
    prove each table was reached.
    """
    username = user.get('username')
    user_id = str(user['_id'])
    removed = {}

    owned = list(mongo.db.community_messages.find(
        {"username": username}, {"file_url": 1}
    ))

    files = 0
    for row in owned:
        files += delete_community_file(
            row.get('file_url')
        )

    removed['messages'] = mongo.db.community_messages.delete_many(
        {"username": username}
    ).deleted_count
    removed['message_files'] = files

    # Other people's messages keep their words. The closed account stops
    # appearing in the reactions and read receipts they carry.
    reactions = 0

    if username and '.' not in username:

        reactions = mongo.db.community_messages.update_many(
            {},
            {"$unset": {"reactions." + username: ""}}
        ).modified_count

    removed['reactions'] = reactions
    removed['read_receipts'] = mongo.db.community_messages.update_many(
        {"read_by": username},
        {"$pull": {"read_by": username}}
    ).modified_count

    removed['typing'] = mongo.db.community_typing.delete_many(
        {"username": username}
    ).deleted_count
    removed['presence'] = mongo.db.community_presence.delete_many(
        {"username": username}
    ).deleted_count
    removed['password_resets'] = mongo.db.password_resets.delete_many(
        {"user_id": user_id}
    ).deleted_count
    removed['verification_grants'] = mongo.db[
        VERIFICATION_COLLECTION
    ].delete_many({"target_id": user_id}).deleted_count
    removed['verification_requests'] = mongo.db[
        VERIFICATION_REQUESTS_COLLECTION
    ].delete_many({"username": username}).deleted_count
    removed['chat_history'] = mongo.db.chat_history.delete_many(
        {"user_id": user_id}
    ).deleted_count
    removed['plans'] = mongo.db.community_plans.delete_many(
        {"owner": username}
    ).deleted_count

    removed['friends'] = mongo.db[FRIENDS_COLLECTION].delete_many(
        {"$or": [{"a": username}, {"b": username}]}
    ).deleted_count

    removed['quiz_answers'] = mongo.db[QUIZ_ANSWERS_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count

    removed['badges'] = mongo.db[BADGE_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count

    removed['push_devices'] = mongo.db[PUSH_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count

    # The forum: the posts go, and the replies under them go with them. A
    # reply left on someone else's post is removed and that post's counter is
    # corrected, so no post ends up claiming replies that are not there.
    own_posts = list(mongo.db.community_posts.find(
        {"username": username}, {"_id": 1, "media": 1}
    ))

    media_files = 0

    for post in own_posts:
        for item in (post.get('media') or []):
            media_files += delete_community_file((item or {}).get('url'))

    replies_under_own_posts = 0

    for post in own_posts:

        replies_under_own_posts += (
            mongo.db.community_post_comments.delete_many(
                {"post_id": str(post['_id'])}
            ).deleted_count
        )

    removed['posts'] = mongo.db.community_posts.delete_many(
        {"username": username}
    ).deleted_count
    removed['replies_under_own_posts'] = replies_under_own_posts
    removed['story_views'] = mongo.db[STORY_VIEWS_COLLECTION].delete_many(
        {"$or": [{"viewer": username}, {"owner": username}]}
    ).deleted_count
    removed['story_likes'] = mongo.db[STORY_LIKES_COLLECTION].delete_many(
        {"$or": [{"username": username}, {"owner": username}]}
    ).deleted_count
    removed['group_invites'] = mongo.db[GROUP_INVITES_COLLECTION].delete_many(
        {"$or": [{"username": username}, {"invited_by": username}]}
    ).deleted_count
    removed['mutes'] = mongo.db[MUTES_COLLECTION].delete_many(
        {"$or": [{"muter": username}, {"muted": username}]}
    ).deleted_count
    removed['saved_posts'] = mongo.db[SAVED_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count
    # Votes on feed-post polls. The chat-room polls keep their own key
    # further down, because they live on the message and are counted there;
    # one key for both would let the second overwrite the first.
    removed['feed_poll_votes'] = mongo.db[POLL_VOTES_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count

    my_replies = list(mongo.db.community_post_comments.find(
        {"username": username}, {"post_id": 1}
    ))

    touched = {}

    for reply in my_replies:

        post_id = reply.get('post_id')
        touched[post_id] = touched.get(post_id, 0) + 1

    removed['replies'] = mongo.db.community_post_comments.delete_many(
        {"username": username}
    ).deleted_count

    for post_id, count in touched.items():

        object_id = safe_object_id(post_id)

        if not object_id:
            continue

        mongo.db.community_posts.update_one(
            {"_id": object_id},
            {"$inc": {"comment_count": -count}}
        )

    removed['post_reactions'] = mongo.db.community_posts.update_many(
        {},
        {"$unset": {"reactions." + username: ""}}
    ).modified_count if username and '.' not in username else 0

    # The pictures on those posts go with them.
    removed['post_media_files'] = media_files

    # A report is one person's claim about a row. Closing the account takes the
    # claims it filed, and takes the claims about the rows it took with it: a
    # report with nothing behind it is not something an admin can act on.
    gone_targets = [str(post['_id']) for post in own_posts]

    gone_targets += [str(reply['_id']) for reply in my_replies]

    removed['reports'] = mongo.db[REPORTS_COLLECTION].delete_many(
        {"reporter": username}
    ).deleted_count

    if gone_targets:

        removed['reports'] += mongo.db[REPORTS_COLLECTION].delete_many(
            {"target_id": {"$in": gone_targets}}
        ).deleted_count

    # A highlight is a title over the account's own stories, so it goes with
    # them; the stories themselves went above.
    removed['highlights'] = mongo.db[HIGHLIGHTS_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count

    # The moderation log records what happened to other people's content, so
    # the decisions stay: a takedown is still explainable after the account
    # that was taken down has gone, and deleting the row would let closing an
    # account erase the reason something vanished. The name does not stay.
    # Every row the closed account acted in loses the actor and the address and
    # keeps the action, the target and the time.
    removed['moderation_log_entries_anonymised'] = mongo.db[
        MODERATION_LOG_COLLECTION
    ].update_many(
        {"actor_username": username},
        {"$set": {
            "actor_username": None,
            "actor_id": None,
            "ip": None
        }}
    ).modified_count

    # The social graph: the account stops following and stops being followed,
    # and its notifications go. What it did to other people stays with them.
    removed['follows_made'] = mongo.db[FOLLOW_COLLECTION].delete_many(
        {"follower": username}
    ).deleted_count
    removed['followers_removed'] = mongo.db[FOLLOW_COLLECTION].delete_many(
        {"following": username}
    ).deleted_count
    removed['notifications'] = mongo.db[NOTIFICATION_COLLECTION].delete_many(
        {"user": username}
    ).deleted_count
    # The community AI leaves nothing behind: the bots the account made, the
    # chats it had with any bot, and its daily counters.
    bot_ids = [
        str(row['_id']) for row in mongo.db[COMMUNITY_BOTS_COLLECTION].find(
            {"owner": username}, {"_id": 1}
        )
    ]
    removed['bots'] = mongo.db[COMMUNITY_BOTS_COLLECTION].delete_many(
        {"owner": username}
    ).deleted_count
    removed['bot_threads'] = mongo.db[COMMUNITY_BOT_THREADS_COLLECTION].delete_many(
        {"$or": [{"user": username}, {"bot_id": {"$in": bot_ids}}]}
    ).deleted_count
    usage_keys = [{"_id": {"$regex": "^user:" + re.escape(str(username)) + ":"}}]
    usage_keys += [
        {"_id": {"$regex": "^bot:" + re.escape(bot_id) + ":"}}
        for bot_id in bot_ids
    ]
    removed['ai_usage'] = mongo.db[COMMUNITY_AI_USAGE_COLLECTION].delete_many(
        {"$or": usage_keys}
    ).deleted_count

    # A room the account opened stays open for the people still in it, but the
    # closed name comes out of its member list.
    removed['room_memberships'] = mongo.db.custom_rooms.update_many(
        {"members": username},
        {"$pull": {"members": username}}
    ).modified_count
    # The closed account's own view of the chat: what it cleared and how far
    # its app had caught up.
    removed['hidden_chats'] = mongo.db[HIDDEN_CHATS_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count
    removed['delivery_state'] = mongo.db[DELIVERY_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count
    # A room nobody is left in, with nothing said in it, goes with the
    # account: no one can read it, and a room whose owner is gone cannot be
    # closed by anyone. A room that still holds words stays where it is.
    empty_rooms = 0
    for candidate in mongo.db.custom_rooms.find(
        {"members": {"$size": 0}, "is_support": {"$ne": True}},
        {"room_id": 1}
    ):
        room_key = candidate.get('room_id')
        if mongo.db.community_messages.count_documents({"room": room_key}):
            continue
        if mongo.db.community_posts.count_documents({"room": room_key}):
            continue
        empty_rooms += mongo.db.custom_rooms.delete_one(
            {"_id": candidate['_id']}
        ).deleted_count
    removed['empty_rooms'] = empty_rooms

    # A support thread that only the closed account ever used goes with it:
    # nothing was said in it, so there is nothing to keep. A thread that
    # carries words stays where it is, with the closed name pulled out above.
    support_room = support_room_id(username) if username else None
    removed['support_thread'] = 0

    if support_room:

        said = mongo.db.community_messages.count_documents(
            {"room": support_room}
        )

        if not said:

            removed['support_thread'] = mongo.db.custom_rooms.delete_many(
                {"room_id": support_room, "is_support": True}
            ).deleted_count

    # A poll keeps its totals. The closed account's choices come out of them
    # and the counts come down with it, so a poll never claims a vote nobody
    # holds.
    if username and '.' not in username:

        votes = 0

        for row in mongo.db.community_messages.find(
            {"poll_votes." + username: {"$exists": True}},
            {"poll_votes": 1}
        ):

            chosen = (row.get('poll_votes') or {}).get(username) or []

            if not isinstance(chosen, list):
                chosen = [chosen]

            for option_id in chosen:

                mongo.db.community_messages.update_one(
                    {
                        "_id": row['_id'],
                        "poll.options.id": option_id
                    },
                    {
                        "$inc": {
                            "poll.options.$.votes": -1,
                            "poll.total_votes": -1
                        }
                    }
                )

            mongo.db.community_messages.update_one(
                {"_id": row['_id']},
                {"$unset": {"poll_votes." + username: ""}}
            )

            votes += 1

        removed['poll_votes'] = votes

    # Every file this account ever uploaded, attached or not. An upload that
    # was never put in a message or a post is still theirs, and its URL is a
    # capability: while the bytes are there the media route keeps serving them
    # to anyone holding the link, after the account is gone.
    # This runs last, so it only picks up what the deletions above left.
    unattached_files = 0

    # "fs.files" has a dot in it: pymongo wants the brackets. Through an
    # attribute it would look for a collection called fs and then an attribute
    # called files, which raises and takes the whole account close down.
    for leftover in mongo.db['fs.files'].find({"metadata.username": username}):

        try:
            fs.delete(leftover['_id'])
            unattached_files += 1
        except Exception:
            continue

    removed['unattached_files'] = unattached_files

    # Travel buddies: the trips the account posted go, and the asks under
    # them go with them. An ask it made on someone else's trip is removed
    # too, so no poster keeps a name that no longer exists in a list of
    # people they are deciding about.
    my_buddy_ids = [
        str(row['_id']) for row in mongo.db[BUDDY_COLLECTION].find(
            {"username": username}, {"_id": 1}
        )
    ]

    asks_under_my_trips = 0

    if my_buddy_ids:

        asks_under_my_trips = mongo.db[BUDDY_INTERESTS_COLLECTION].delete_many(
            {"buddy_id": {"$in": my_buddy_ids}}
        ).deleted_count

    removed['buddy_requests'] = mongo.db[BUDDY_COLLECTION].delete_many(
        {"username": username}
    ).deleted_count
    removed['buddy_asks_under_own_trips'] = asks_under_my_trips
    removed['buddy_asks_made'] = mongo.db[
        BUDDY_INTERESTS_COLLECTION
    ].delete_many({"username": username}).deleted_count

    # Contests: the entries go, the votes on them go with them, and a vote
    # this account cast on somebody else's entry is withdrawn, so a tally
    # never counts a person who is no longer there.
    my_entry_ids = [
        str(row['_id']) for row in mongo.db[CONTEST_ENTRIES_COLLECTION].find(
            {"username": username}, {"_id": 1}
        )
    ]

    votes_on_own_entries = 0

    if my_entry_ids:

        votes_on_own_entries = mongo.db[CONTEST_VOTES_COLLECTION].delete_many(
            {"entry_id": {"$in": my_entry_ids}}
        ).deleted_count

    removed['community_contest_entries'] = mongo.db[
        CONTEST_ENTRIES_COLLECTION
    ].delete_many({"username": username}).deleted_count
    removed['contest_votes_on_own_entries'] = votes_on_own_entries
    removed['contest_votes_withdrawn'] = mongo.db[
        CONTEST_VOTES_COLLECTION
    ].delete_many({"voter_username": username}).deleted_count

    # A contest keeps other people's entries, so it stays; the name on it
    # stops pointing at a person instead.
    removed['contests_created_anonymised'] = mongo.db[
        CONTESTS_COLLECTION
    ].update_many(
        {"created_by": username},
        {"$set": {"created_by": DELETED_USERNAME}}
    ).modified_count
    removed['contest_wins_anonymised'] = mongo.db[
        CONTESTS_COLLECTION
    ].update_many(
        {"winner_username": username},
        {"$set": {"winner_username": DELETED_USERNAME}}
    ).modified_count
    removed['contests_closed_anonymised'] = mongo.db[
        CONTESTS_COLLECTION
    ].update_many(
        {"closed_by": username},
        {"$set": {"closed_by": DELETED_USERNAME}}
    ).modified_count

    # Challenges: the ones this account opened go, and the progress other
    # members made on them goes too, so a cup never counts a challenge that
    # is no longer there.
    my_challenge_ids = [
        str(row['_id']) for row in mongo.db[CHALLENGES_COLLECTION].find(
            {"created_by": username}, {"_id": 1}
        )
    ]

    progress_on_own_challenges = 0

    if my_challenge_ids:

        progress_on_own_challenges = mongo.db[
            CHALLENGE_PROGRESS_COLLECTION
        ].delete_many(
            {"challenge_id": {"$in": my_challenge_ids}}
        ).deleted_count

    removed['community_challenges'] = mongo.db[
        CHALLENGES_COLLECTION
    ].delete_many({"created_by": username}).deleted_count
    removed['challenge_progress_on_own_challenges'] = progress_on_own_challenges
    removed['community_challenge_progress'] = mongo.db[
        CHALLENGE_PROGRESS_COLLECTION
    ].delete_many({"username": username}).deleted_count

    # Rooms the account opened stay: other people are still in them, and
    # closing a room is a moderation decision, not an account one. The name
    # on the room stops pointing at a person.
    removed['group_creator_anonymised'] = mongo.db.custom_rooms.update_many(
        {"creator": username},
        {"$set": {"creator": DELETED_USERNAME}}
    ).modified_count

    removed['account'] = mongo.db.users.delete_one(
        {"_id": user['_id']}
    ).deleted_count

    return removed


@app.route(
    '/api/account',
    methods=['DELETE', 'POST', 'OPTIONS']
)
def delete_my_account():
    """
    Close the signed-in account.

    The caller is the token, so nothing in the request can name anyone else.
    The account row and the profile fields it carries, its messages, its
    files, its grants and its session all go together, and the token is dead
    the moment the row is gone.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user = getattr(g, 'current_user', None)

        if not user:

            return jsonify({
                "status": "error",
                "message": "Sign in to use the community.",
                "code": "auth_required"
            }), 401

        removed = purge_account(user)

        response = jsonify({
            "status": "success",
            "message": "Account deleted.",
            "removed": removed
        })

        response.delete_cookie(
            AUTH_COOKIE_NAME,
            path='/',
            secure=True,
            httponly=True,
            samesite='None'
        )

        return response, 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 16c. FORUM: posts, replies, stories and tips
# ============================================================
#
# A post is one row in community_posts. Replies live in
# community_post_comments, keyed by the post's id as a string. Stories and
# tips are not separate tables: they are the same row with a different kind,
# because the author, the badge, the replies and the reactions are the same.
#
# Two rules carry the design:
#
# 1. The badge is read from the account every time a post is rendered. It is
#    never copied onto the post, so revoking verification takes the badge off
#    every post that person ever wrote, at once.
# 2. A tip is a claim other people are meant to rely on, so only a verified
#    account may post one. Stories stay open to everyone.

FORUM_KINDS = ('post', 'story', 'tip')

# The kinds a feed post can carry. A story is deliberately not one of them: it
# lives in the strip, once per person, and a card that repeats it only pushes
# what people wrote down the page. A tip stays verified-only (see the create
# path), the rest are open to anyone signed in.
FEED_KINDS = (
    'post',
    'tip',
    'experience',
    'recommendation',
    'question',
    'itinerary',
    'review',
    'poll'
)

# Everything the create path accepts: the feed kinds plus the story.
POST_KINDS = FORUM_KINDS + tuple(k for k in FEED_KINDS if k not in FORUM_KINDS)

MAX_POST_TITLE = 140

MAX_POST_BODY = 5000

MAX_COMMENT_BODY = 2000

MAX_REACTION = 16

FORUM_POST_BUCKETS = {}

FORUM_COMMENT_BUCKETS = {}


def forum_author(username):
    """
    The author as the forum shows them: the badge read live, not copied.

    Cached for the length of one request, because a page of posts would
    otherwise ask the database the same question twenty times.
    """

    cache = getattr(g, 'forum_author_cache', None)

    if cache is None:
        cache = {}
        g.forum_author_cache = cache

    if username in cache:
        return cache[username]

    user = get_user_by_username(username) if username else None

    if not user:

        out = {
            "username": username,
            "profile_pic": None,
            "verified": False,
            "verification": None,
            "exists": False
        }

    else:

        out = {
            "username": user.get('username'),
            "profile_pic": user.get('profile_pic'),
            "verified": bool(user.get('verified')),
            "verification": verification_out(
                user.get('verification') or {}
            ) if user.get('verified') else None,
            "exists": True
        }

    cache[username] = out

    return out


def forum_time(value):
    return iso_utc(value) if isinstance(value, datetime) else value


def forum_reaction_summary(row, viewer):
    reactions = row.get('reactions') or {}

    if not isinstance(reactions, dict):
        reactions = {}

    counts = {}

    for emoji in reactions.values():

        if emoji:
            counts[emoji] = counts.get(emoji, 0) + 1

    return {
        "reaction_counts": counts,
        "my_reaction": reactions.get(viewer) if viewer else None
    }


def saved_post_ids(username, posts):
    """Which of these posts this viewer has saved, in one query."""

    if not username or not posts:

        return set()

    ids = [str(post['_id']) for post in posts]

    rows = mongo.db[SAVED_COLLECTION].find(
        {"username": username, "post_id": {"$in": ids}},
        {"post_id": 1}
    )

    return set(row['post_id'] for row in rows)


def clean_poll(value):
    """Validate the poll attached to a post. Returns (poll, problem)."""

    if not isinstance(value, dict):

        return None, "A poll needs a question and options."

    question = str(value.get('question') or '').strip()

    if not question:

        return None, "A poll needs a question."

    if len(question) > MAX_POLL_QUESTION:

        return None, "That question is too long."

    options = value.get('options')

    if not isinstance(options, list):

        return None, "A poll needs options."

    texts = []

    for item in options:

        text = str(item or '').strip()

        if text:

            texts.append(text)

    if len(texts) < MIN_POLL_OPTIONS:

        return None, "A poll needs at least two options."

    if len(texts) > MAX_POLL_OPTIONS:

        return None, "A poll can carry %d options at most." % MAX_POLL_OPTIONS

    if any(len(text) > MAX_POLL_OPTION for text in texts):

        return None, "That option is too long."

    closes_at = parse_iso_datetime(value.get('closes_at'))

    # The app keeps naive UTC datetimes everywhere, so an offset on the way in
    # is converted rather than compared against a naive now.
    if closes_at is not None and closes_at.tzinfo is not None:

        closes_at = (closes_at - closes_at.utcoffset()).replace(tzinfo=None)

    return {
        "question": question,
        "options": [
            {"key": "o%d" % (index + 1), "text": text}
            for index, text in enumerate(texts)
        ],
        "closes_at": closes_at
    }, None


def poll_is_closed(post):
    closes_at = post.get('closes_at')

    if not closes_at:
        return False

    return closes_at <= utc_now()


def poll_summary(post, viewer=None):
    """The poll as the reader sees it: counts from the votes themselves."""

    poll = post.get('poll') or {}

    options = poll.get('options') or []

    counts = {}

    rows = mongo.db[POLL_VOTES_COLLECTION].aggregate([
        {"$match": {"post_id": str(post['_id'])}},
        {"$group": {"_id": "$option", "count": {"$sum": 1}}}
    ])

    for row in rows:
        counts[row['_id']] = row['count']

    mine = None

    if viewer:

        vote = mongo.db[POLL_VOTES_COLLECTION].find_one(
            {"post_id": str(post['_id']), "username": viewer}
        )

        if vote:
            mine = vote.get('option')

    total = sum(counts.values())

    return {
        "question": poll.get('question') or '',
        "options": [
            {
                "key": option.get('key'),
                "text": option.get('text'),
                "votes": counts.get(option.get('key'), 0),
                "share": round(
                    (counts.get(option.get('key'), 0) * 100.0) / total
                ) if total else 0
            }
            for option in options
        ],
        "total_votes": total,
        "my_vote": mine,
        "closes_at": forum_time(poll.get('closes_at')),
        "closed": poll_is_closed(post)
    }


def build_post_response(post, viewer=None, saved_ids=None):
    out = {
        "post_id": str(post['_id']),
        "kind": post.get('kind') or 'post',
        "title": post.get('title') or '',
        "body": post.get('body') or '',
        "author": forum_author(post.get('username')),
        "comment_count": int(post.get('comment_count') or 0),
        "media": post.get('media') or [],
        "room": post.get('room'),
        "hashtags": post.get('hashtags') or [],
        "created_at": forum_time(post.get('created_at')),
        "edited_at": forum_time(post.get('edited_at'))
    }

    out.update(forum_reaction_summary(post, viewer))

    if saved_ids is not None:

        out["saved"] = str(post['_id']) in saved_ids

    if (post.get('kind') or '') == 'poll':

        out["poll"] = poll_summary(post, viewer)

    if (post.get('kind') or '') == 'repost':

        out["original"] = {
            "post_id": post.get('original_id'),
            "author": post.get('original_username')
        }

    out["repost_count"] = int(post.get('repost_count') or 0)

    if post.get('place_id'):

        out["place"] = {
            "id": post.get('place_id'),
            "name": post.get('place_name') or '',
            "name_ar": post.get('place_name_ar') or '',
            "rating": post.get('rating')
        }

    return out


def build_comment_response(comment, viewer=None):
    out = {
        "comment_id": str(comment['_id']),
        "post_id": comment.get('post_id'),
        "body": comment.get('body') or '',
        "author": forum_author(comment.get('username')),
        "created_at": forum_time(comment.get('created_at')),
        "edited_at": forum_time(comment.get('edited_at')),
        "parent_id": comment.get('parent_id'),
        "reply_to": comment.get('reply_to')
    }

    out.update(forum_reaction_summary(comment, viewer))

    return out


def forum_post_or_error(post_id):
    """(post, None) or (None, response) for a post id in the URL."""
    object_id = safe_object_id(post_id)

    if not object_id:
        return None, (jsonify({
            "status": "error",
            "message": "Invalid post ID"
        }), 400)

    post = mongo.db.community_posts.find_one({"_id": object_id})

    if not post:
        return None, (jsonify({
            "status": "error",
            "message": "Post not found"
        }), 404)

    # A hidden post answers "not found" to everyone who should not see it, so
    # a takedown looks the same as a deletion from the outside.
    if hidden_from_viewer(post):
        return None, (jsonify({
            "status": "error",
            "message": "Post not found"
        }), 404)

    return post, None


def visible_post_query():
    # A hidden post is not in the forum for anyone else. Its author still sees
    # it, and so does an admin, so a takedown stays reviewable and can be
    # undone without a second query.
    # Room posts live in their room, not in the public feed.
    query = {"room": None}

    viewer = getattr(g, 'current_user', None)

    if not viewer:

        query["hidden"] = {"$ne": True}

        return query

    if is_admin(viewer):

        return query

    query["$or"] = [
        {"hidden": {"$ne": True}},
        {"username": viewer.get('username')}
    ]

    return query


def hidden_from_viewer(post):
    """True when this post has to look missing to whoever is reading."""
    if not post.get('hidden'):

        return False

    viewer = getattr(g, 'current_user', None)

    if not viewer:

        return True

    if is_admin(viewer):

        return False

    return post.get('username') != viewer.get('username')


@app.route(
    '/api/community/posts',
    methods=['GET', 'POST', 'OPTIONS']
)
def forum_posts():
    if request.method == 'OPTIONS':
        return make_response('', 204)

    if request.method == 'GET':
        return forum_list_posts()

    return forum_create_post()


def forum_create_post():
    """Write one post, story or tip."""
    try:

        if rate_limited(FORUM_POST_BUCKETS, client_ip(), 30, 3600):

            return jsonify({
                "status": "error",
                "message": "Too many posts. Try again in a while.",
                "code": "rate_limited"
            }), 429

        data = request.get_json(silent=True) or {}

        kind = (data.get('kind') or 'post')

        if kind not in POST_KINDS:

            return jsonify({
                "status": "error",
                "message": "Unknown post kind.",
                "field": "kind"
            }), 400

        title = (data.get('title') or '').strip()

        body = (data.get('body') or '').strip()

        # A feed post and a story do not need a title: the page posts what
        # somebody wrote, not a headline. When there is none, the first line
        # becomes the title so the card still has something to lead with. A
        # caller that sends a title (the forum does) is unaffected.
        if not title and kind in ('post', 'tip'):

            title = body.split('\n')[0].strip()[:MAX_POST_TITLE]

        if not title and kind in ('post', 'tip') and not body:

            return jsonify({
                "status": "error",
                "message": "A post needs some text.",
                "field": "body"
            }), 400

        # A poll asks its question in the poll itself, so the body is optional
        # there and the question becomes the title.
        poll = None

        if kind == 'poll':

            poll, problem = clean_poll(data.get('poll'))

            if problem:

                return jsonify({
                    "status": "error",
                    "message": problem,
                    "field": "poll"
                }), 400

            if not body:
                body = poll['question']

            if not title:
                title = poll['question'][:MAX_POST_TITLE]

        if not body:

            return jsonify({
                "status": "error",
                "message": "A post needs some text.",
                "field": "body"
            }), 400

        if len(title) > MAX_POST_TITLE:

            return jsonify({
                "status": "error",
                "message": "That title is too long.",
                "field": "title"
            }), 400

        if len(body) > MAX_POST_BODY:

            return jsonify({
                "status": "error",
                "message": "That post is too long.",
                "field": "body"
            }), 400

        user = getattr(g, 'current_user', None)

        if not user:

            return jsonify({
                "status": "error",
                "message": "Sign in to use the community.",
                "code": "auth_required"
            }), 401

        if kind == 'story':

            blocked = gate_story(user)

            if blocked:
                return blocked

        # A post can belong to one of his rooms. Membership is checked from
        # the room itself, never from anything the body claims.
        room_id = (data.get('room') or '').strip()

        if room_id:

            room = mongo.db.custom_rooms.find_one({"room_id": room_id})

            if not room:

                return jsonify({
                    "status": "error",
                    "message": "That group does not exist.",
                    "field": "room"
                }), 404

            if not group_member(room, user.get('username')):

                return jsonify({
                    "status": "error",
                    "message": "Join this group to post in it.",
                    "field": "room"
                }), 403

        media, problem = clean_post_media(data.get('media'))

        if problem:

            return jsonify({
                "status": "error",
                "message": problem,
                "field": "media"
            }), 400

        # A tip is advice other people act on. The flag is read from the
        # account at the moment of writing, so a revoked account cannot post
        # one, and nothing on the post itself says otherwise.
        if kind == 'tip' and not user.get('verified'):

            return jsonify({
                "status": "error",
                "message": "Only verified accounts can post tips.",
                "code": "verified_only"
            }), 403

        now = utc_now()

        review_place = None
        review_rating = None

        if kind == 'review':

            review_place = place_by_id(data.get('place_id'))

            if not review_place:

                return jsonify({
                    "status": "error",
                    "message": "Pick a place the site holds before reviewing it.",
                    "code": "unknown_place",
                    "field": "place_id"
                }), 400

            try:

                review_rating = int(data.get('rating'))

            except (TypeError, ValueError):

                review_rating = 0

            if review_rating < 1 or review_rating > 5:

                return jsonify({
                    "status": "error",
                    "message": "Give the place a rating from 1 to 5.",
                    "code": "bad_rating",
                    "field": "rating"
                }), 400

            # One active review per account per place: a second one is an edit,
            # not another vote on the average.
            existing = mongo.db.community_posts.find_one({
                "kind": "review",
                "place_id": review_place.get('id'),
                "username": user.get('username'),
                "hidden": {"$ne": True}
            })

            if existing:

                return jsonify({
                    "status": "error",
                    "message": "You already reviewed this place. Edit your review instead.",
                    "code": "review_exists",
                    "field": "place_id",
                    "post_id": str(existing['_id'])
                }), 409

        # Any post can name the place it is about, not only a review: the place
        # page is where that conversation belongs, and a tip about a temple is
        # not a rating.
        if not review_place and data.get('place_id'):

            review_place = place_by_id(data.get('place_id'))

            if not review_place:

                return jsonify({

                    "status": "error",

                    "message": "Pick a place the site holds before posting about it.",

                    "code": "unknown_place",

                    "field": "place_id"

                }), 400

        row = {
            "username": user.get('username'),
            "user_id": str(user['_id']),
            "kind": kind,
            "room": room_id or None,
            "title": title,
            "body": body,
            "created_at": now,
            "edited_at": None,
            "hidden": False,
            "comment_count": 0,
            "reactions": {},
            "media": media,
            "hashtags": hashtags_for(body)
        }
        if review_place:

            row["place_id"] = review_place.get('id')
            row["place_name"] = review_place.get('name') or ''
            row["place_name_ar"] = review_place.get('name_ar') or ''
            row["rating"] = review_rating

        if poll:

            row["poll"] = {
                "question": poll["question"],
                "options": poll["options"]
            }
            row["closes_at"] = poll["closes_at"]

        result = mongo.db.community_posts.insert_one(row)

        row['_id'] = result.inserted_id

        if kind == 'story':

            premium_usage_add(user.get('username'), 'stories')

        flag_if_spam('post', str(result.inserted_id), user.get('username'), body)

        try:

            refresh_badges(user.get('username'))

        except Exception as badge_error:

            print('[badges] could not refresh', badge_error)

        return jsonify({
            "status": "success",
            "data": build_post_response(row, user.get('username'))
        }), 201

    except Exception as e:

        return server_error(e)


def apply_post_cursor(query, before, after, before_id):
    """Narrow a post query to the page that comes after a cursor.

    The database keeps a timestamp to the millisecond, so a burst of posts can
    share one. A plain `created_at <` cursor then stops dead at the tie and
    everything written in that same millisecond is unreachable for good, so the
    reader sends the id of the last row it saw and the id breaks the tie.
    """
    if after:

        query["created_at"] = {"$gt": after}

        return query

    if not before:

        return query

    tie_id = None

    if before_id:

        try:
            tie_id = ObjectId(str(before_id))
        except Exception:
            tie_id = None

    if tie_id is None:

        query["created_at"] = {"$lt": before}

        return query

    clause = {
        "$or": [
            {"created_at": {"$lt": before}},
            {"created_at": before, "_id": {"$lt": tie_id}}
        ]
    }

    # A viewer who is not an admin already carries an $or from
    # visible_post_query, and one dict cannot hold two of them.
    if "$or" in query:

        return {"$and": [query, clause]}

    query.update(clause)

    return query


def forum_list_posts():
    """Newest first, one page at a time."""
    try:

        viewer = actor_username()

        limit = normalize_limit(
            request.args.get('limit', 20),
            default=20,
            maximum=50
        )

        query = visible_post_query()

        kind = request.args.get('kind')

        if kind:

            if kind not in POST_KINDS:

                return jsonify({
                    "status": "error",
                    "message": "Unknown post kind.",
                    "field": "kind"
                }), 400

            query["kind"] = kind

        author = (request.args.get('author') or '').strip()

        if author:
            query["username"] = author

        before = parse_iso_datetime(request.args.get('before'))

        after = parse_iso_datetime(request.args.get('after'))

        query = apply_post_cursor(
            query,
            before,
            after,
            request.args.get('before_id')
        )

        rows = list(
            mongo.db.community_posts
            .find(query)
            # Two posts can land in the same millisecond, which is the
            # precision the database stores, so the id breaks the tie and the
            # order stays stable for the reader.
            .sort([("created_at", -1), ("_id", -1)])
            .limit(limit)
        )

        return jsonify({
            "status": "success",
            "count": len(rows),
            "data": [build_post_response(row, viewer) for row in rows]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/posts/<post_id>',
    methods=['GET', 'PUT', 'DELETE', 'OPTIONS']
)
def forum_post(post_id):
    if request.method == 'OPTIONS':
        return make_response('', 204)

    if request.method == 'GET':
        return forum_read_post(post_id)

    if request.method == 'PUT':
        return forum_edit_post(post_id)

    return forum_delete_post(post_id)


def forum_read_post(post_id):
    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        return jsonify({
            "status": "success",
            "data": build_post_response(post, actor_username())
        }), 200

    except Exception as e:

        return server_error(e)


def forum_edit_post(post_id):
    """The author changes the words of their own post, and nothing else.

    What the post is stays put: its kind, its pictures, its poll's options and
    the votes already cast on them. Those are what other people acted on, and
    an edit that could rewrite them would rewrite somebody else's answer.
    """
    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        user = getattr(g, 'current_user', None)

        mine = bool(user) and post.get('username') == user.get('username')

        if not mine and not is_admin(user):

            return jsonify({
                "status": "error",
                "message": "You can only edit your own posts"
            }), 403

        data = request.get_json(silent=True) or {}

        changes = {}

        if 'body' in data:

            body = (data.get('body') or '').strip()

            if len(body) > MAX_POST_BODY:

                return jsonify({
                    "status": "error",
                    "message": "That post is too long.",
                    "field": "body"
                }), 400

            # A post with no words is still a post when it carries pictures or
            # a poll. One with neither would be an empty card, so it is refused.
            if not body and not (post.get('media') or post.get('poll')):

                return jsonify({
                    "status": "error",
                    "message": "A post needs words, a picture or a poll.",
                    "field": "body"
                }), 400

            changes['body'] = body
            changes['hashtags'] = hashtags_for(body)

            # A post with no title of its own leads with the first line of its
            # words. Editing those words has to move the title with them, or the
            # card shows the old opening above the new text. A title somebody
            # wrote is theirs and stays as it is.
            mirrored = (
                (post.get('body') or '')
                .split('\n')[0]
                .strip()[:MAX_POST_TITLE]
            )

            if (post.get('title') or '') == mirrored:

                changes['title'] = (
                    body
                    .split('\n')[0]
                    .strip()[:MAX_POST_TITLE]
                )

            # The question of a poll is the post's words. Editing one without
            # the other would leave the card and the question disagreeing.
            if (post.get('poll') or {}).get('question'):

                poll = dict(post.get('poll') or {})

                if body:
                    poll['question'] = body

                changes['poll'] = poll

        if 'title' in data:

            title = (data.get('title') or '').strip()

            if len(title) > MAX_POST_TITLE:

                return jsonify({
                    "status": "error",
                    "message": "That title is too long.",
                    "field": "title"
                }), 400

            changes['title'] = title

        # A review's rating is part of what its author said, so they may change
        # it. The place it is attached to does not move.
        if 'rating' in data and (post.get('kind') or '') == 'review':

            try:

                rating = int(data.get('rating'))

            except (TypeError, ValueError):

                rating = 0

            if rating < 1 or rating > 5:

                return jsonify({
                    "status": "error",
                    "message": "Give the place a rating from 1 to 5.",
                    "field": "rating"
                }), 400

            changes['rating'] = rating

        if not changes:

            return jsonify({
                "status": "error",
                "message": "Nothing to change."
            }), 400

        changes['edited_at'] = utc_now()

        mongo.db.community_posts.update_one(
            {"_id": post['_id']},
            {"$set": changes}
        )

        updated = mongo.db.community_posts.find_one({"_id": post['_id']})

        return jsonify({
            "status": "success",
            "data": build_post_response(updated, user.get('username'))
        }), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/community/posts/<post_id>/helpful', methods=['POST', 'OPTIONS'])
def forum_helpful(post_id):
    """Mark a review helpful, or take the mark back. One account, one vote."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        post, error = forum_post_or_error(post_id)

        if error:

            return error

        user = getattr(g, 'current_user', None)

        if not user:

            return jsonify({"status": "error", "message": "Sign in first."}), 401

        if (post.get('kind') or '') != 'review':

            return jsonify({
                "status": "error",
                "message": "Only a review can be marked helpful.",
                "code": "not_a_review"
            }), 400

        me = user.get('username')

        votes = [v for v in (post.get('helpful') or []) if v != me]

        mine = len(votes) == len(post.get('helpful') or [])

        if mine:

            votes.append(me)

        mongo.db.community_posts.update_one(
            {"_id": post['_id']},
            {"$set": {"helpful": votes}}
        )

        # A review marked helpful is somebody saying the writing was worth
        # reading. The writer hears about it the same way a reaction
        # reaches them, and never for their own vote.
        if mine and post.get('username') and post.get('username') != me:
            try:
                notify(
                    post.get('username'),
                    'reaction',
                    me,
                    post_id=str(post['_id']),
                    preview='helpful'
                )
            except Exception:
                pass

        return jsonify({
            "status": "success",
            "helpful": mine,
            "count": len(votes)
        }), 200

    except Exception as e:

        return server_error(e)


def forum_delete_post(post_id):
    """The author removes their own post, replies and all."""
    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        user = getattr(g, 'current_user', None)

        mine = bool(user) and post.get('username') == user.get('username')

        # An admin can take a post down; the author can take their own down.
        if not mine and not is_admin(user):

            return jsonify({
                "status": "error",
                "message": "You can only delete your own posts"
            }), 403

        comments = mongo.db.community_post_comments.delete_many(
            {"post_id": str(post['_id'])}
        ).deleted_count

        files = 0

        for item in (post.get('media') or []):
            files += delete_community_file((item or {}).get('url'))

        mongo.db[SAVED_COLLECTION].delete_many({"post_id": str(post['_id'])})

        mongo.db[STORY_VIEWS_COLLECTION].delete_many(
            {"story_id": str(post['_id'])}
        )

        mongo.db[STORY_LIKES_COLLECTION].delete_many(
            {"story_id": str(post['_id'])}
        )

        # A report about this post has nothing left to point at.
        mongo.db[REPORTS_COLLECTION].delete_many(
            {"target_id": str(post['_id'])}
        )

        mongo.db[POLL_VOTES_COLLECTION].delete_many(
            {"post_id": str(post['_id'])}
        )

        mongo.db.community_posts.delete_one({"_id": post['_id']})

        return jsonify({
            "status": "success",
            "data": {
                "post_id": str(post['_id']),
                "deleted": True,
                "comments_removed": comments,
                "media_removed": files
            }
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/posts/<post_id>/save',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def forum_save_post(post_id):
    """Keep a post for later, or let it go. Private to the caller."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in to use the community.",
                "code": "auth_required"
            }), 401

        if request.method == 'POST':

            # Saving twice is the same as saving once: the unique index makes
            # that true even if two requests land together.
            mongo.db[SAVED_COLLECTION].update_one(
                {"username": me, "post_id": str(post['_id'])},
                {"$setOnInsert": {"created_at": utc_now()}},
                upsert=True
            )

            return jsonify({
                "status": "success",
                "saved": True,
                "post_id": str(post['_id'])
            }), 200

        mongo.db[SAVED_COLLECTION].delete_one(
            {"username": me, "post_id": str(post['_id'])}
        )

        return jsonify({
            "status": "success",
            "saved": False,
            "post_id": str(post['_id'])
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/polls/<post_id>',
    methods=['GET', 'OPTIONS']
)
def poll_read(post_id):
    """One poll, with its counts and what the caller voted."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        if (post.get('kind') or '') != 'poll':

            return jsonify({
                "status": "error",
                "message": "That post is not a poll.",
                "code": "not_a_poll"
            }), 400

        return jsonify({
            "status": "success",
            "data": poll_summary(post, actor_username())
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/polls/<post_id>/vote',
    methods=['POST', 'OPTIONS']
)
def poll_vote(post_id):
    """Vote, or change your vote.

    The answer is the same whether the vote was new or a change, so a second
    request from a slow network is not an error to show anyone. One row per
    person per poll, guaranteed by the unique index, and the counts are read
    from those rows rather than kept in a counter that can drift.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        if (post.get('kind') or '') != 'poll':

            return jsonify({
                "status": "error",
                "message": "That post is not a poll.",
                "code": "not_a_poll"
            }), 400

        if poll_is_closed(post):

            return jsonify({
                "status": "error",
                "message": "This poll has closed.",
                "code": "poll_closed"
            }), 409

        data = request.get_json(silent=True) or {}

        choice = str(data.get('option') or data.get('key') or '').strip()

        keys = [
            option.get('key')
            for option in (post.get('poll') or {}).get('options') or []
        ]

        if choice not in keys:

            return jsonify({
                "status": "error",
                "message": "That is not one of the options.",
                "field": "option"
            }), 400

        me = actor_username()

        mongo.db[POLL_VOTES_COLLECTION].update_one(
            {"post_id": str(post['_id']), "username": me},
            {
                "$set": {"option": choice},
                "$setOnInsert": {"created_at": utc_now()}
            },
            upsert=True
        )

        fresh = mongo.db.community_posts.find_one({"_id": post['_id']})

        return jsonify({
            "status": "success",
            "data": poll_summary(fresh, me)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/posts/<post_id>/comments',
    methods=['GET', 'POST', 'OPTIONS']
)
def forum_comments(post_id):
    if request.method == 'OPTIONS':
        return make_response('', 204)

    if request.method == 'GET':
        return forum_list_comments(post_id)

    return forum_create_comment(post_id)


@app.route(
    '/api/community/posts/<post_id>/repost',
    methods=['POST', 'OPTIONS']
)
def repost_post(post_id):
    """Share someone else's post into your own timeline, once."""

    try:

        if request.method == 'OPTIONS':

            return make_response('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        post, error = forum_post_or_error(post_id)

        if error:

            return error

        if hidden_from_viewer(post):

            return jsonify({
                "status": "error",
                "message": "That post is not here any more."
            }), 404

        if post.get('room'):

            return jsonify({
                "status": "error",
                "message": "Posts from a private group stay in their group."
            }), 403

        if (post.get('kind') or '') == 'repost':

            return jsonify({
                "status": "error",
                "message": "Repost the original post instead."
            }), 400

        original_id = str(post['_id'])

        repost_key = '%s:%s' % (me, original_id)

        if mongo.db.community_posts.find_one({"repost_key": repost_key}):

            return jsonify({
                "status": "error",
                "message": "You already reposted this."
            }), 409

        now = utc_now()

        row = {
            "username": me,
            "kind": "repost",
            "repost_key": repost_key,
            "original_id": original_id,
            "original_username": post.get('username'),
            "room": None,
            "title": post.get('title') or '',
            "body": post.get('body') or '',
            "media": post.get('media') or [],
            "created_at": now,
            "edited_at": None,
            "hidden": False,
            "comment_count": 0,
            "reactions": {}
        }

        try:

            result = mongo.db.community_posts.insert_one(row)

        except Exception as insert_error:

            # The unique index is the real guard: two taps at once still end
            # with one repost. Its reason is inspected here, never returned.
            reason = repr(insert_error).lower()

            if (
                insert_error.__class__.__name__ == 'DuplicateKeyError'
                or 'duplicate key' in reason
            ):

                return jsonify({
                    "status": "error",
                    "message": "You already reposted this."
                }), 409

            raise

        row['_id'] = result.inserted_id

        mongo.db.community_posts.update_one(
            {"_id": post['_id']},
            {"$inc": {"repost_count": 1}}
        )

        notify(
            row.get('original_username'),
            'repost',
            me,
            post_id=original_id,
            preview=(
                str(post.get('title') or '')[:MAX_PREVIEW]
                or str(post.get('body') or '')[:MAX_PREVIEW]
            )
        )

        return jsonify({
            "status": "success",
            "data": build_post_response(row, me)
        }), 201

    except Exception as e:

        return server_error(e)


def forum_create_comment(post_id):
    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        if rate_limited(FORUM_COMMENT_BUCKETS, client_ip(), 60, 3600):

            return jsonify({
                "status": "error",
                "message": "Too many replies. Try again in a while.",
                "code": "rate_limited"
            }), 429

        data = request.get_json(silent=True) or {}

        body = (data.get('body') or '').strip()

        if not body:

            return jsonify({
                "status": "error",
                "message": "A reply needs some text.",
                "field": "body"
            }), 400

        if len(body) > MAX_COMMENT_BODY:

            return jsonify({
                "status": "error",
                "message": "That reply is too long.",
                "field": "body"
            }), 400

        # Two levels: a post, its replies, and answers to those replies. An
        # answer to an answer is stored under the same top-level reply and
        # carries the name it was aimed at, so the thread never grows a third
        # level and nobody loses track of who they were talking to.
        parent_id = None
        reply_to = None
        raw_parent = (data.get('parent_id') or '').strip()

        if raw_parent:

            parent_object = safe_object_id(raw_parent)

            if not parent_object:

                return jsonify({
                    "status": "error",
                    "message": "Invalid reply ID",
                    "field": "parent_id"
                }), 400

            parent = mongo.db.community_post_comments.find_one({
                "_id": parent_object,
                "post_id": str(post['_id'])
            })

            if not parent:

                return jsonify({
                    "status": "error",
                    "message": "That reply is not on this post.",
                    "field": "parent_id"
                }), 404

            reply_to = parent.get('username')

            if parent.get('parent_id'):
                parent_id = parent['parent_id']
            else:
                parent_id = str(parent['_id'])

        user = getattr(g, 'current_user', None)

        now = utc_now()

        row = {
            "post_id": str(post['_id']),
            "username": user.get('username'),
            "user_id": str(user['_id']),
            "body": body,
            "created_at": now,
            "edited_at": None,
            "hidden": False,
            "reactions": {},
            "parent_id": parent_id,
            "reply_to": reply_to
        }

        result = mongo.db.community_post_comments.insert_one(row)

        row['_id'] = result.inserted_id

        mongo.db.community_posts.update_one(
            {"_id": post['_id']},
            {"$inc": {"comment_count": 1}}
        )

        flag_if_spam('comment', str(row['_id']), user.get('username'), body)

        notify(
            post.get('username'),
            'comment',
            user.get('username'),
            post_id=str(post['_id']),
            comment_id=str(row['_id']),
            preview=body[:MAX_PREVIEW]
        )

        if reply_to and reply_to != post.get('username'):

            notify(
                reply_to,
                'reply',
                user.get('username'),
                post_id=str(post['_id']),
                comment_id=str(row['_id']),
                preview=body[:MAX_PREVIEW]
            )

        return jsonify({
            "status": "success",
            "data": build_comment_response(row, user.get('username'))
        }), 201

    except Exception as e:

        return server_error(e)


def forum_list_comments(post_id):
    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        limit = normalize_limit(
            request.args.get('limit', 50),
            default=50,
            maximum=100
        )

        query = {
            "post_id": str(post['_id']),
            "hidden": {"$ne": True}
        }

        # Same meaning as on the post list: before is older than this, after
        # is newer than this. Both are exclusive, and either can be sent on
        # its own, so a page can walk the thread in one direction.
        before = parse_iso_datetime(request.args.get('before'))

        after = parse_iso_datetime(request.args.get('after'))

        query = apply_post_cursor(
            query,
            before,
            after,
            request.args.get('before_id')
        )

        rows = list(
            mongo.db.community_post_comments
            .find(query)
            .sort([("created_at", 1), ("_id", 1)])
            .limit(limit)
        )

        return jsonify({
            "status": "success",
            "count": len(rows),
            "data": [
                build_comment_response(row, actor_username())
                for row in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/posts/<post_id>/comments/<comment_id>',
    methods=['DELETE', 'OPTIONS']
)
def forum_delete_comment(post_id, comment_id):
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        object_id = safe_object_id(comment_id)

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid comment ID"
            }), 400

        comment = mongo.db.community_post_comments.find_one({
            "_id": object_id,
            "post_id": str(post['_id'])
        })

        if not comment:

            return jsonify({
                "status": "error",
                "message": "Reply not found"
            }), 404

        user = getattr(g, 'current_user', None)

        mine = bool(user) and comment.get('username') == user.get('username')

        if not mine and not is_admin(user):

            return jsonify({
                "status": "error",
                "message": "You can only delete your own replies"
            }), 403

        # A reply cannot keep answering something that is gone, so taking a
        # top-level reply down takes the answers under it, and the post's count
        # drops by exactly what was removed.
        removed = 1

        if not comment.get('parent_id'):

            removed += mongo.db.community_post_comments.delete_many({
                "post_id": str(post['_id']),
                "parent_id": str(object_id)
            }).deleted_count

        # A report about this reply has nothing left to point at.
        mongo.db[REPORTS_COLLECTION].delete_many(
            {"target_id": str(comment['_id'])}
        )

        mongo.db.community_post_comments.delete_one({"_id": object_id})

        mongo.db.community_posts.update_one(
            {"_id": post['_id'], "comment_count": {"$gte": removed}},
            {"$inc": {"comment_count": -removed}}
        )

        return jsonify({
            "status": "success",
            "data": {
                "comment_id": str(object_id),
                "post_id": str(post['_id']),
                "deleted": True
            }
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/posts/<post_id>/react',
    methods=['POST', 'OPTIONS']
)
def forum_react(post_id):
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        post, error = forum_post_or_error(post_id)

        if error:
            return error

        data = request.get_json(silent=True) or {}

        emoji = (data.get('reaction') or data.get('emoji') or '').strip()

        if not emoji:

            return jsonify({
                "status": "error",
                "message": "A reaction is required.",
                "field": "reaction"
            }), 400

        if len(emoji) > MAX_REACTION:

            return jsonify({
                "status": "error",
                "message": "That is not a reaction.",
                "field": "reaction"
            }), 400

        username = actor_username()

        current = post.get('reactions') or {}

        if current.get(username) == emoji:

            # The same reaction twice takes it back off.
            mongo.db.community_posts.update_one(
                {"_id": post['_id']},
                {"$unset": {"reactions." + username: ""}}
            )

        else:

            mongo.db.community_posts.update_one(
                {"_id": post['_id']},
                {"$set": {"reactions." + username: emoji}}
            )

        if current.get(username) != emoji:

            notify(
                post.get('username'),
                'reaction',
                username,
                post_id=str(post['_id']),
                preview=emoji
            )

        updated = mongo.db.community_posts.find_one({"_id": post['_id']})

        return jsonify({
            "status": "success",
            "data": build_post_response(updated, username)
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 16d. SOCIAL LAYER: post media, follows, notifications, feed
# ============================================================
#
# The forum gives people somewhere to write. This is what makes it a
# community: a post can carry pictures, people can follow each other, the feed
# can be narrowed to the people you follow, and what happens to your posts
# reaches you as notifications.
#
# Everything here sits behind the same signed-in guard, and every read is
# scoped to the caller: a notification belongs to one account, and a feed
# scope is computed from the caller's own follow rows, never from the query
# string. Nothing here trusts a name from the body.

MAX_POST_MEDIA = 4

MEDIA_URL_PATTERN = re.compile(r'^/api/community/media/([0-9a-fA-F]{24})$')

FOLLOW_COLLECTION = 'community_follows'

NOTIFICATION_COLLECTION = 'community_notifications'

# Every kind of notification the community can send. A person can mute any of
# them except an announcement from staff, which is the platform speaking.
NOTIFICATION_KINDS = (
    'follow',
    'reaction',
    'comment',
    'reply',
    'mention',
    'message',
    'group_added',
    'group_joined',
    'group_removed',
    'group_role',
    'group_review',
    'friend_request',
    'friend_accepted',
    'appeal_result',
    'contest_result',
    'contest_announcement',
    'challenge_complete',
    'challenge_new',
    'challenge_ending',
    'game_invite',
    'repost',
    'story_reaction',
    'group_invite',
    'group_join_approved',
    'achievement',
    'announcement'
)

NOTIFICATION_ALWAYS = ('announcement',)

# A saved post is private to the account that saved it. One row per person per
# post, enforced by a unique index rather than by hoping the page asks once.
SAVED_COLLECTION = 'community_saved_posts'

# One vote per person per poll, held as its own row. The unique index is the
# rule: a second request from a slow network lands on the same row instead of
# becoming a second vote.
POLL_VOTES_COLLECTION = 'community_poll_votes'

MAX_POLL_QUESTION = 200

MAX_POLL_OPTION = 80

MAX_POLL_OPTIONS = 6

MIN_POLL_OPTIONS = 2

MAX_PREVIEW = 140

FOLLOW_BUCKETS = {}


def media_file_exists(url):
    """Whether this app still holds the file a media entry points at."""
    match = MEDIA_URL_PATTERN.match(str(url or ''))

    if not match or fs is None:
        return False

    object_id = safe_object_id(match.group(1))

    if not object_id:
        return False

    try:
        fs.get(object_id)
        return True
    except Exception:
        return False


def clean_post_media(value):
    """
    Validate the media list on a post. Returns (media, problem-or-None).

    The only URL accepted is one this app serves, and the file has to still be
    in GridFS, so a post cannot point at somewhere else on the internet and
    cannot outlive the bytes it shows.
    """
    if value is None:
        return [], None

    if not isinstance(value, list):
        return None, "Media must be a list."

    if len(value) > MAX_POST_MEDIA:

        return None, "A post can carry %d files at most." % MAX_POST_MEDIA

    cleaned = []

    for item in value:

        if not isinstance(item, dict):
            return None, "Each media entry must be an object."

        url = str(item.get('url') or '').strip()

        if not media_file_exists(url):
            return None, "Media must be a file uploaded to this community."

        try:
            size = int(item.get('size') or 0)
        except Exception:
            size = 0

        cleaned.append({
            "url": url,
            "type": str(item.get('type') or '')[:80],
            "name": str(item.get('name') or '')[:120],
            "size": max(0, size)
        })

    return cleaned, None


def follow_counts(username):
    return {
        "followers": mongo.db[FOLLOW_COLLECTION].count_documents(
            {"following": username}
        ),
        "following": mongo.db[FOLLOW_COLLECTION].count_documents(
            {"follower": username}
        )
    }


def is_following(follower, following):
    if not follower or not following:
        return False

    return mongo.db[FOLLOW_COLLECTION].find_one({
        "follower": follower,
        "following": following
    }) is not None


def notification_prefs(username):
    """What this account wants to hear about. Everything is on by default."""

    row = mongo.db.users.find_one(
        {"username": username}, {"notification_prefs": 1}
    ) or {}

    stored = row.get('notification_prefs') or {}

    return {
        kind: (stored.get(kind) is not False)
        for kind in NOTIFICATION_KINDS
    }


def notification_allowed(username, kind):
    """Whether this kind may reach this account."""

    if kind in NOTIFICATION_ALWAYS:
        return True

    if kind not in NOTIFICATION_KINDS:
        return True

    return notification_prefs(username).get(kind, True)


def notify(user, kind, actor, **extra):
    """
    Write one notification. Never to yourself.

    A notification names the account it belongs to, so the read below can
    filter on the caller and nothing else.
    """
    if not user or not actor or user == actor:
        return None
    if not notification_allowed(user, kind):
        return None
    if kind != 'announcement' and muted_by(user, actor):
        return None

    row = {
        "user": user,
        "kind": kind,
        "actor": actor,
        "created_at": utc_now(),
        "read_at": None
    }

    row.update(extra)

    mongo.db[NOTIFICATION_COLLECTION].insert_one(row)

    try:

        push_for_notification(user, kind, actor, extra)

    except Exception as push_error:

        print('[push] could not send', repr(push_error)[:120])

    return row


def notify_message_once(user, actor, room, message_id, preview):
    """
    One unread row per conversation, not one per message.

    A group that talks all evening is one line in the bell until it is read:
    the row that is already there moves to the top with the newest words and
    counts one more. Nothing is pushed for the move, because the person was
    already told about the conversation.
    """
    if not user or not actor or user == actor:
        return None
    if not notification_allowed(user, 'message'):
        return None
    if muted_by(user, actor):
        return None

    waiting = mongo.db[NOTIFICATION_COLLECTION].find_one({
        "user": user,
        "kind": 'message',
        "room": room,
        "read_at": None
    })

    if waiting:

        mongo.db[NOTIFICATION_COLLECTION].update_one(
            {"_id": waiting['_id']},
            {
                "$set": {
                    "actor": actor,
                    "message_id": message_id,
                    "preview": preview,
                    "created_at": utc_now()
                },
                "$inc": {"count": 1}
            }
        )

        return waiting

    row = {
        "user": user,
        "kind": 'message',
        "actor": actor,
        "room": room,
        "message_id": message_id,
        "preview": preview,
        "created_at": utc_now(),
        "read_at": None,
        "count": 1
    }

    mongo.db[NOTIFICATION_COLLECTION].insert_one(row)

    try:

        push_for_notification(user, 'message', actor, {
            "room": room,
            "message_id": message_id,
            "preview": preview
        })

    except Exception as push_error:

        print('[push] could not send', repr(push_error)[:120])

    return row


def build_notification_response(row):
    return {
        "notification_id": str(row['_id']),
        "kind": row.get('kind'),
        "actor": forum_author(row.get('actor')),
        "post_id": row.get('post_id'),
        "comment_id": row.get('comment_id'),
        "preview": row.get('preview') or '',
        "count": int(row.get('count') or 1),
        "room": row.get('room'),
        "challenge_id": row.get('challenge_id'),
        "invite_id": row.get('invite_id'),
        "text": row.get('text') or '',
        "target": row.get('target') or '',
        "created_at": forum_time(row.get('created_at')),
        "read": bool(row.get('read_at'))
    }


def staff_usernames():
    """Every account a staff notification belongs to.

    The role on the account and the ADMIN_USERNAMES list are both read, so a
    promotion by either route receives the same notices.
    """
    names = {}

    for name in os.environ.get('ADMIN_USERNAMES', '').split(','):
        if name.strip():
            names[name.strip().lower()] = name.strip()

    for row in mongo.db.users.find(
        {"role": {"$in": list(STAFF_ROLES)}},
        {"username": 1}
    ):
        handle = row.get('username')
        if handle:
            names[str(handle).lower()] = handle

    return list(names.values())


def notify_staff(kind, actor, **extra):
    """One notification per staff account about something that needs them."""
    for name in staff_usernames():
        notify(name, kind, actor or 'guest', **extra)


def member_or_error(username):
    """(user, None) or (None, response) for a username in the URL."""
    return member_by_username_or_error(username)


# ============================================================
# 16e. SAVED PLANS
# ============================================================
#
# A plan he generated is his: the request that made it and the answer that came
# back, kept so he can reopen it and carry on editing. Only the owner can read
# or change one, and a stranger's id answers 404 rather than 403, so the ids
# themselves stay private.

MAX_PLAN_TITLE = 200

MAX_PLAN_BODY_BYTES = 400 * 1024


def plan_trip_summary(plan):
    """The dates and the state of a saved plan, read from what the planner stored.

    A plan without a start date is undated, not past: the traveller saved an
    itinerary without saying when, and saying otherwise would be a guess.
    """
    request = plan.get('request')
    body = plan.get('plan')

    for name in ('request', 'plan'):

        value = plan.get(name)

        if isinstance(value, str):

            try:

                value = json.loads(value)

            except Exception:

                value = {}

        if name == 'request':

            request = value if isinstance(value, dict) else {}

        else:

            body = value if isinstance(value, dict) else {}

    def pick(*values):

        for value in values:

            if value not in (None, '', []):

                return value

        return None

    city_en = pick(request.get('city'), body.get('city_name_en'), body.get('city'))
    city_ar = pick(request.get('city_ar'), body.get('city_name_ar'))
    days = pick(request.get('days'), body.get('days'))
    travellers = pick(request.get('guests'), request.get('adults'), body.get('travellers'))
    start = pick(request.get('start_date'), body.get('start_date'))

    try:

        days = max(1, int(days)) if days not in (None, '') else None

    except (TypeError, ValueError):

        days = None

    start_date = None

    if start:

        try:

            start_date = datetime.strptime(str(start)[:10], '%Y-%m-%d').date()

        except ValueError:

            start_date = None

    # The countdown is read by a person in Egypt, so the day it counts from is
    # the Egyptian day, not the UTC one (they differ for two hours a night).
    today = (datetime.utcnow() + timedelta(hours=2)).date()

    status = 'undated'
    days_until = None
    end_date = None

    if start_date:

        end_date = start_date + timedelta(days=(days or 1) - 1)

        if start_date > today:

            status = 'upcoming'
            days_until = (start_date - today).days

        elif end_date < today:

            status = 'past'

        else:

            status = 'current'

    return {
        'city_en': city_en,
        'city_ar': city_ar,
        'days': days,
        'travellers': travellers,
        'start_date': start_date.isoformat() if start_date else None,
        'end_date': end_date.isoformat() if end_date else None,
        'status': status,
        'days_until': days_until,
    }



def build_plan_response(plan, full=True):
    out = {
        "plan_id": str(plan['_id']),
        "title": plan.get('title') or '',
        "created_at": forum_time(plan.get('created_at')),
        "updated_at": forum_time(plan.get('updated_at')),

        # Whether a share link is open, so the list can offer the right button.
        "shared": bool(plan.get('share_token')),

        # When the trip is and where it stands, so a list can group by it.
        "trip": plan_trip_summary(plan)
    }

    if full:
        out["request"] = plan.get('request')
        out["plan"] = plan.get('plan')

    return out


def plan_text_title(plan):
    """A name for a plan that arrived without one, taken from the plan itself."""

    if isinstance(plan, dict):
        for key in ('trip_title', 'title', 'destination', 'summary'):
            value = plan.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:MAX_PLAN_TITLE]
    return 'Untitled plan'


def read_plan_body():
    """
    (fields, None) or (None, response) for a create or update body.

    The plan itself is stored as it came: a dict when the planner answers with
    JSON, a string when it answers with text. Nothing here reinterprets it.
    """

    if request.content_length and request.content_length > MAX_PLAN_BODY_BYTES:

        return None, (jsonify({
            "status": "error",
            "message": "That plan is too large to save."
        }), 413)

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return None, (jsonify({
            "status": "error",
            "message": "A JSON body is required.",
            "field": "body"
        }), 400)

    plan = data.get('plan')

    if plan is None:

        return None, (jsonify({
            "status": "error",
            "message": "plan is required",
            "field": "plan"
        }), 400)

    if not isinstance(plan, (dict, list, str)):

        return None, (jsonify({
            "status": "error",
            "message": "plan must be an object or text",
            "field": "plan"
        }), 400)

    saved_request = data.get('request')

    if saved_request is not None and not isinstance(saved_request, (dict, list, str)):

        return None, (jsonify({
            "status": "error",
            "message": "request must be an object or text",
            "field": "request"
        }), 400)

    title = (data.get('title') or '').strip()

    if len(title) > MAX_PLAN_TITLE:

        return None, (jsonify({
            "status": "error",
            "message": "That title is too long.",
            "field": "title"
        }), 400)

    if not title:
        title = plan_text_title(plan)

    return {
        "title": title,
        "request": saved_request,
        "plan": plan
    }, None


def owned_plan_or_error(plan_id):
    """(plan, None) for one of my plans, or (None, response)."""

    object_id = safe_object_id(plan_id)

    if not object_id:

        return None, (jsonify({
            "status": "error",
            "message": "Invalid plan ID"
        }), 400)

    me = actor_username()

    plan = mongo.db.community_plans.find_one({
        "_id": object_id,
        "owner": me
    })

    if not plan:

        # Not mine and not there look the same on purpose.
        return None, (jsonify({
            "status": "error",
            "message": "That plan does not exist."
        }), 404)

    return plan, None


# ============================================================
# 16f. GROUPS: HIS ROOMS, WITH A DOOR
# ============================================================
#
# A group is one of his existing rooms (custom_rooms), not a second kind of
# group. What a group adds is a description, a door (open or private) and posts
# that live inside the room instead of the public feed. A room with no
# description is private: nothing opens itself by default.

GROUP_PRIVACY = ('open', 'private')

# Asking to join a private group is a row a moderator answers, so the
# request has a state of its own and the group keeps the member list as
# the only place membership lives.
GROUP_REQUESTS_COLLECTION = 'group_join_requests'

GROUP_REQUEST_PENDING = 'pending'
GROUP_REQUEST_APPROVED = 'approved'
GROUP_REQUEST_REFUSED = 'refused'

# An invitation is a row the invited person answers, not a membership handed
# out: a group's staff ask, and the person says yes. It expires on its own so
# a group does not collect names of people who never answered.
GROUP_INVITES_COLLECTION = 'group_invites'

GROUP_INVITE_PENDING = 'pending'
GROUP_INVITE_ACCEPTED = 'accepted'
GROUP_INVITE_REFUSED = 'refused'

GROUP_INVITE_DAYS = 7

MAX_GROUP_NAME = 80

MAX_GROUP_DESCRIPTION = 500


def group_privacy(room):
    privacy = (room or {}).get('privacy')

    if privacy in GROUP_PRIVACY:
        return privacy

    return 'private'


def group_member(room, username):
    if not username:
        return False

    return username in ((room or {}).get('members') or [])


def group_moderator(room, username):
    """Whether this account runs this group: its owner, or one of the
    moderators the admins put on it."""

    if not username:
        return False

    if (room or {}).get('creator') == username:
        return True

    return username in ((room or {}).get('moderators') or [])


def group_staff(room, username):
    """The three who may act on a group: its owner, its moderators, and
    a site admin."""

    if is_admin():
        return True

    return group_moderator(room, username)


GROUP_PERMISSION_KEYS = (
    'send_messages',
    'add_members',
    'remove_members',
    'edit_group',
    'pin_messages',
    'delete_messages'
)

GROUP_PERMISSION_VALUES = ('all', 'staff')

# WhatsApp's defaults: everybody talks, and the people who run the group do
# the rest. A group that never set any of this reads exactly as it did.
GROUP_PERMISSION_DEFAULTS = {
    'send_messages': 'all',
    'add_members': 'staff',
    'remove_members': 'staff',
    'edit_group': 'staff',
    'pin_messages': 'staff',
    'delete_messages': 'staff'
}


def group_permissions(room):
    """The rules of one group, with the defaults filled in."""
    stored = (room or {}).get('permissions')

    if not isinstance(stored, dict):
        stored = {}

    out = {}

    for key in GROUP_PERMISSION_KEYS:

        value = stored.get(key)

        out[key] = (
            value
            if value in GROUP_PERMISSION_VALUES
            else GROUP_PERMISSION_DEFAULTS[key]
        )

    return out


def group_can(room, username, key):
    """Whether this account may do one thing in one group.

    'staff' means the owner, a moderator, or a site admin; 'all' means every
    member, which is what a group is until its owner says otherwise.
    """
    if not username:
        return False

    if is_admin():
        return True

    if group_staff(room, username):
        return True

    if key not in GROUP_PERMISSION_KEYS:
        return False

    return group_permissions(room).get(key) == 'all'


def group_abilities(room, username):
    """What this account may do in this group, as its page asks it."""
    room = room or {}

    return {
        "is_member": group_member(room, username),
        "is_owner": bool(username) and room.get('creator') == username,
        "is_moderator": bool(username)
        and username in (room.get('moderators') or []),
        "is_staff": group_staff(room, username),
        "can_send": group_can(room, username, 'send_messages'),
        "can_add_members": group_can(room, username, 'add_members'),
        "can_remove_members": group_can(room, username, 'remove_members'),
        "can_edit_group": group_can(room, username, 'edit_group'),
        "can_pin": group_can(room, username, 'pin_messages'),
        "can_delete_messages": group_can(room, username, 'delete_messages')
    }


def group_request_rows(room_id, status=GROUP_REQUEST_PENDING):
    """The requests on one group that are waiting for an answer."""

    return list(
        mongo.db[GROUP_REQUESTS_COLLECTION]
        .find({"room_id": room_id, "status": status})
        .sort([("created_at", 1), ("_id", 1)])
        .limit(200)
    )


def group_post_count(room_id):
    return mongo.db.community_posts.count_documents({"room": room_id})


def build_group_response(room, viewer, full=True):
    members = [name for name in (room.get('members') or []) if name]

    out = {
        "room_id": room.get('room_id'),
        "name": room.get('room_name') or '',
        "description": room.get('description') or '',
        "photo": room.get('photo_url') or '',
        "announcement": room_announcement(room),
        "privacy": group_privacy(room),
        "creator": room.get('creator'),
        "member_count": len(members),
        "post_count": group_post_count(room.get('room_id')),
        "is_member": group_member(room, viewer),
        "is_owner": room.get('creator') == viewer,
        "is_moderator": bool(viewer)
        and viewer in (room.get('moderators') or []),
        "is_staff": group_staff(room, viewer),
        "permissions": group_permissions(room),
        "you": group_abilities(room, viewer),
        "status": group_status(room),
        "created_at": forum_time(room.get('created_at'))
    }

    if full:
        out["members"] = members
        out["moderators"] = [
            name for name in (room.get('moderators') or []) if name
        ]

    if group_staff(room, viewer):
        out["pending_requests"] = len(group_request_rows(
            room.get('room_id')
        ))

    if viewer:
        mine = mongo.db[GROUP_REQUESTS_COLLECTION].find_one({
            "room_id": room.get('room_id'),
            "username": viewer,
            "status": GROUP_REQUEST_PENDING
        })
        out["my_request"] = GROUP_REQUEST_PENDING if mine else None

    return out


def room_or_error(
    room_id,
    need_owner=False,
    need_member=False,
    must_read=False,
    staff_may_delete_empty=False
):
    """(room, None) or (None, response)."""

    room = mongo.db.custom_rooms.find_one({"room_id": room_id})

    me = actor_username()

    if not room:
        return None, (jsonify({
            "status": "error",
            "message": "That group does not exist."
        }), 404)

    if need_owner and room.get('creator') != me:
        # A room with nobody in it has no owner left to close it, so staff
        # may close that one. A room with people in it stays the owner's.
        nobody_left = not (room.get('members') or [])
        if not (staff_may_delete_empty and nobody_left and is_staff()):
            return None, (jsonify({
                "status": "error",
                "message": "Only the group's owner can do that."
            }), 403)

    if must_read and group_privacy(room) != 'open' and not group_member(room, me):
        # A private room that is not mine looks the same as one that is not
        # there, so a stranger cannot map his private groups by id.
        return None, (jsonify({
            "status": "error",
            "message": "That group does not exist."
        }), 404)

    if need_member and not group_member(room, me):
        return None, (jsonify({
            "status": "error",
            "message": "Join this group to see what is inside."
        }), 403)

    return room, None


@app.route(
    '/api/community/groups',
    methods=['GET', 'POST', 'OPTIONS']
)
def community_groups():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        if request.method == 'GET':

            rows = list(
                mongo.db.custom_rooms.find({
                    "$and": [
                        {"$or": [
                            {"privacy": "open"},
                            {"members": me}
                        ]},
                        {"$or": [
                            {"status": {
                                "$nin": [
                                    GROUP_STATUS_PENDING,
                                    GROUP_STATUS_REJECTED
                                ]
                            }},
                            {"creator": me}
                        ]}
                    ]
                }).sort([("created_at", -1), ("_id", -1)]).limit(100)
            )

            return jsonify({
                "status": "success",
                "count": len(rows),
                "data": [build_group_response(row, me, full=False) for row in rows]
            }), 200

        data = request.get_json(silent=True) or {}

        name = (data.get('room_name') or '').strip()

        if not name:

            return jsonify({
                "status": "error",
                "message": "A group needs a name.",
                "field": "room_name"
            }), 400

        if len(name) > MAX_GROUP_NAME:

            return jsonify({
                "status": "error",
                "message": "That name is too long.",
                "field": "room_name"
            }), 400

        description = (data.get('description') or '').strip()

        if len(description) > MAX_GROUP_DESCRIPTION:

            return jsonify({
                "status": "error",
                "message": "That description is too long.",
                "field": "description"
            }), 400

        privacy = (data.get('privacy') or 'private').strip()

        if privacy not in GROUP_PRIVACY:

            return jsonify({
                "status": "error",
                "message": "privacy must be open or private.",
                "field": "privacy"
            }), 400

        if privacy == 'open' and not description:

            return jsonify({
                "status": "error",
                "message": "An open group needs a description, so people know what they are joining.",
                "field": "description"
            }), 400

        now = utc_now()

        room_id = "room_%d_%s" % (
            int(now.timestamp()),
            uuid.uuid4().hex[:6]
        )

        document = {
            "room_id": room_id,
            "room_name": name,
            "description": description,
            "kind": ROOM_KIND_GROUP,
            "privacy": privacy,
            "status": (
                GROUP_STATUS_APPROVED
                if is_staff(
                    mongo.db.users.find_one({"username": me})
                )
                else GROUP_STATUS_PENDING
            ),
            "creator": me,
            "members": [me],
            "created_at": now,
            "created_at_text": now.strftime('%Y-%m-%d %H:%M')
        }

        mongo.db.custom_rooms.insert_one(document)

        return jsonify({
            "status": "success",
            "data": build_group_response(document, me)
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/<room_id>',
    methods=['GET', 'PATCH', 'DELETE', 'OPTIONS']
)
def community_group(room_id):

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        if request.method == 'GET':

            room, error = room_or_error(room_id, must_read=True)

            if error:
                return error

            return jsonify({
                "status": "success",
                "data": build_group_response(room, me)
            }), 200

        if request.method == 'DELETE':

            room, error = room_or_error(
                room_id,
                need_owner=True,
                staff_may_delete_empty=True
            )

            if error:
                return error

            posts = list(mongo.db.community_posts.find(
                {"room": room_id}, {"_id": 1, "media": 1}
            ))

            files = 0

            for post in posts:
                for item in (post.get('media') or []):
                    files += delete_community_file((item or {}).get('url'))
                mongo.db.community_post_comments.delete_many(
                    {"post_id": str(post['_id'])}
                )

            removed_posts = mongo.db.community_posts.delete_many(
                {"room": room_id}
            ).deleted_count

            mongo.db.custom_rooms.delete_one({"room_id": room_id})

            return jsonify({
                "status": "success",
                "data": {
                    "room_id": room_id,
                    "deleted": True,
                    "posts_removed": removed_posts,
                    "media_removed": files
                }
            }), 200

        room, error = room_or_error(room_id, need_owner=True)

        if error:
            return error

        data = request.get_json(silent=True) or {}

        changes = {}

        if 'room_name' in data:

            name = (data.get('room_name') or '').strip()

            if not name or len(name) > MAX_GROUP_NAME:

                return jsonify({
                    "status": "error",
                    "message": "That name is not usable.",
                    "field": "room_name"
                }), 400

            changes['room_name'] = name

        if 'description' in data:

            description = (data.get('description') or '').strip()

            if len(description) > MAX_GROUP_DESCRIPTION:

                return jsonify({
                    "status": "error",
                    "message": "That description is too long.",
                    "field": "description"
                }), 400

            changes['description'] = description

        if 'privacy' in data:

            privacy = (data.get('privacy') or '').strip()

            if privacy not in GROUP_PRIVACY:

                return jsonify({
                    "status": "error",
                    "message": "privacy must be open or private.",
                    "field": "privacy"
                }), 400

            description = changes.get('description', room.get('description') or '')

            if privacy == 'open' and not description:

                return jsonify({
                    "status": "error",
                    "message": "An open group needs a description, so people know what they are joining.",
                    "field": "description"
                }), 400

            changes['privacy'] = privacy

        if not changes:

            return jsonify({
                "status": "error",
                "message": "Nothing to change.",
                "field": "body"
            }), 400

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": changes}
        )

        updated = mongo.db.custom_rooms.find_one({"room_id": room_id})

        return jsonify({
            "status": "success",
            "data": build_group_response(updated, me)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/<room_id>/join',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def community_group_join(room_id):

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        # Asking to come in is the one thing a private group must answer for
        # a stranger, so this route looks the room up without the door check.
        room, error = room_or_error(room_id)

        if error:
            return error

        if request.method == 'DELETE':

            withdrawn = mongo.db[GROUP_REQUESTS_COLLECTION].delete_many({
                "room_id": room_id,
                "username": me,
                "status": GROUP_REQUEST_PENDING
            }).deleted_count

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$pull": {"members": me}}
            )

            updated = mongo.db.custom_rooms.find_one({"room_id": room_id})

            return jsonify({
                "status": "success",
                "withdrawn": withdrawn,
                "data": build_group_response(updated, me)
            }), 200

        if room.get('closed'):

            return jsonify({
                "status": "error",
                "message": "This group is closed by the admins.",
                "code": "group_closed"
            }), 403

        waiting = group_status(room)

        if waiting != GROUP_STATUS_APPROVED and room.get('creator') != me:

            return jsonify({
                "status": "error",
                "message": "This group is waiting for review.",
                "code": (
                    "group_pending"
                    if waiting == GROUP_STATUS_PENDING
                    else "group_rejected"
                )
            }), 403

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in to join a group.",
                "code": "auth_required"
            }), 401

        if group_privacy(room) != 'open' and not group_member(room, me):

            # A private door is answered by its owner or a moderator, so
            # asking is a row they act on rather than a dead end.
            mongo.db[GROUP_REQUESTS_COLLECTION].update_one(
                {"room_id": room_id,
                 "username": me,
                 "status": GROUP_REQUEST_PENDING},
                {"$setOnInsert": {"created_at": utc_now()}},
                upsert=True
            )

            return jsonify({
                "status": "success",
                "requested": True,
                "data": build_group_response(room, me, full=False)
            }), 202

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$addToSet": {"members": me}}
        )

        updated = mongo.db.custom_rooms.find_one({"room_id": room_id})

        return jsonify({
            "status": "success",
            "data": build_group_response(updated, me)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/<room_id>/requests',
    methods=['GET', 'OPTIONS']
)
def community_group_requests(room_id):
    """Who is asking to come into a private group."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        room, error = room_or_error(room_id)

        if error:
            return error

        if not group_staff(room, me):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner or a moderator can see join requests."
            }), 403

        rows = group_request_rows(room_id)

        return jsonify({
            "status": "success",
            "count": len(rows),
            "data": [
                {
                    "username": row.get('username'),
                    "created_at": forum_time(row.get('created_at'))
                }
                for row in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/<room_id>/requests/<username>',
    methods=['POST', 'OPTIONS']
)
def community_group_request_decision(room_id, username):
    """Approve or refuse one waiting request, for the group's staff."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        room, error = room_or_error(room_id)

        if error:
            return error

        if not group_staff(room, me):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner or a moderator can answer a join request."
            }), 403

        data = request.get_json(silent=True) or {}

        action = (data.get('action') or '').strip().lower()

        if action not in ('approve', 'refuse'):

            return jsonify({
                "status": "error",
                "message": "action must be approve or refuse.",
                "field": "action"
            }), 400

        row = mongo.db[GROUP_REQUESTS_COLLECTION].find_one({
            "room_id": room_id,
            "username": username,
            "status": GROUP_REQUEST_PENDING
        })

        if not row:

            return jsonify({
                "status": "error",
                "message": "That request is not waiting."
            }), 404

        if action == 'approve':

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$addToSet": {"members": username}}
            )

            notify(
                username,
                'group_join_approved',
                me,
                room=room_id,
                text='You are in ' + (
                    room.get('room_name') or 'the group'
                ) + '.'
            )

        mongo.db[GROUP_REQUESTS_COLLECTION].update_one(
            {"_id": row['_id']},
            {"$set": {
                "status": (
                    GROUP_REQUEST_APPROVED
                    if action == 'approve'
                    else GROUP_REQUEST_REFUSED
                ),
                "answered_by": me,
                "answered_at": utc_now()
            }}
        )

        updated = mongo.db.custom_rooms.find_one({"room_id": room_id})

        return jsonify({
            "status": "success",
            "action": action,
            "username": username,
            "data": build_group_response(updated, me, full=False)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/<room_id>/invite',
    methods=['POST', 'OPTIONS']
)
def community_group_invite(room_id):
    """Ask somebody into a group. Its owner or a moderator does the asking."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        me = user.get('username')

        room, error = room_or_error(room_id)

        if error:
            return error

        if not group_staff(room, me):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner or a moderator can invite somebody.",
                "code": "forbidden"
            }), 403

        if room.get('closed'):

            return jsonify({
                "status": "error",
                "message": "This group is closed by the admins.",
                "code": "group_closed"
            }), 403

        data = request.get_json(silent=True) or {}

        wanted = (data.get('username') or '').strip()

        if not wanted:

            return jsonify({
                "status": "error",
                "message": "Say who to invite.",
                "field": "username"
            }), 400

        target = find_user_by_name(wanted)

        if not target:

            return jsonify({
                "status": "error",
                "message": "That account does not exist."
            }), 404

        if (target.get('username') or '') == me:

            return jsonify({
                "status": "error",
                "message": "You are already in this group.",
                "code": "already_member"
            }), 409

        if group_member(room, wanted):

            return jsonify({
                "status": "error",
                "message": "That account is already in this group.",
                "code": "already_member"
            }), 409

        if blocks_between(me, wanted):

            return jsonify({
                "status": "error",
                "message": "That account cannot be invited.",
                "code": "blocked"
            }), 403

        waiting = mongo.db[GROUP_INVITES_COLLECTION].find_one({
            "room_id": room_id,
            "username": wanted,
            "status": GROUP_INVITE_PENDING
        })

        if waiting:

            return jsonify({
                "status": "error",
                "message": "That account already has an invitation waiting.",
                "code": "invite_pending"
            }), 409

        result = mongo.db[GROUP_INVITES_COLLECTION].insert_one({
            "room_id": room_id,
            "room_name": room.get('room_name') or '',
            "username": wanted,
            "invited_by": me,
            "status": GROUP_INVITE_PENDING,
            "created_at": utc_now(),
            "expires_at": utc_now() + timedelta(days=GROUP_INVITE_DAYS)
        })

        invite_id = str(result.inserted_id)

        audit(user, "group.invite", target, {
            "room_id": room_id,
            "invite_id": invite_id
        })

        notify(
            wanted,
            'group_invite',
            me,
            room=room_id,
            invite_id=invite_id,
            text=me + ' invited you to ' + (
                room.get('room_name') or 'a group'
            ) + '.'
        )

        return jsonify({
            "status": "success",
            "invite_id": invite_id,
            "username": wanted,
            "expires_in_days": GROUP_INVITE_DAYS
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/invites/<invite_id>/respond',
    methods=['POST', 'OPTIONS']
)
def community_group_invite_respond(invite_id):
    """Answer an invitation. Only the person it was sent to can."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        me = user.get('username')

        oid = safe_object_id(invite_id)

        invite = mongo.db[GROUP_INVITES_COLLECTION].find_one(
            {"_id": oid}
        ) if oid else None

        if not invite or invite.get('username') != me:

            return jsonify({
                "status": "error",
                "message": "That invitation is not waiting for you."
            }), 404

        if invite.get('status') != GROUP_INVITE_PENDING:

            return jsonify({
                "status": "error",
                "message": "That invitation was already answered.",
                "code": "answered"
            }), 409

        expires = invite.get('expires_at')

        if isinstance(expires, datetime) and expires <= utc_now():

            return jsonify({
                "status": "error",
                "message": "That invitation has expired.",
                "code": "expired"
            }), 404

        room = mongo.db.custom_rooms.find_one(
            {"room_id": invite.get('room_id')}
        )

        if not room:

            return jsonify({
                "status": "error",
                "message": "That group does not exist."
            }), 404

        data = request.get_json(silent=True) or {}

        accept = data.get('accept')

        if isinstance(accept, str):
            accept = accept.strip().lower() in ('1', 'true', 'yes')

        accept = bool(accept)

        if accept:

            mongo.db.custom_rooms.update_one(
                {"room_id": invite.get('room_id')},
                {"$addToSet": {"members": me}}
            )

        mongo.db[GROUP_INVITES_COLLECTION].update_one(
            {"_id": invite['_id']},
            {"$set": {
                "status": (
                    GROUP_INVITE_ACCEPTED if accept else GROUP_INVITE_REFUSED
                ),
                "answered_at": utc_now()
            }}
        )

        audit(user, "group.invite_answer", None, {
            "room_id": invite.get('room_id'),
            "invite_id": str(invite['_id']),
            "accepted": accept
        })

        updated = mongo.db.custom_rooms.find_one(
            {"room_id": invite.get('room_id')}
        )

        return jsonify({
            "status": "success",
            "accepted": accept,
            "data": build_group_response(updated, me)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/groups/<room_id>/posts',
    methods=['GET', 'OPTIONS']
)
def community_group_posts(room_id):

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        room, error = room_or_error(room_id, must_read=True)

        if error:
            return error

        limit = normalize_limit(
            request.args.get('limit', 20),
            default=20,
            maximum=50
        )

        query = visible_post_query()

        query["room"] = room_id

        before = parse_iso_datetime(request.args.get('before'))

        if before:
            query["created_at"] = {"$lt": before}

        rows = list(
            mongo.db.community_posts
            .find(query)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(limit)
        )

        return jsonify({
            "status": "success",
            "group": build_group_response(room, me, full=False),
            "count": len(rows),
            "data": [build_post_response(row, me) for row in rows]
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 6b. TRAVEL BUDDIES
#
# A buddy request is a trip somebody wants company on: where, roughly
# when, how long, how much, what they like doing and how many people.
# Interest is a row the poster answers, and an accepted interest opens a
# private chat between the two - the platform is the only channel, which
# is why the text refuses addresses, phone numbers and links.
# ============================================================

BUDDY_COLLECTION = 'buddy_requests'

BUDDY_INTERESTS_COLLECTION = 'buddy_interests'

BUDDY_BUDGETS = ('under_5k', '5k_15k', '15k_30k', 'above_30k')

BUDDY_STYLES = ('relaxed', 'active', 'cultural', 'adventure', 'luxury')

BUDDY_STATUSES = ('open', 'closed')

MAX_BUDDY_INTERESTS = 6

MAX_BUDDY_DESCRIPTION = 1000

MAX_BUDDY_PARTICIPANTS = 20


def buddy_text_is_clean(text):
    """No addresses, phone numbers or links in anything published here."""

    low = (text or '').lower()

    if '@' in low or 'http' in low or 'www.' in low:
        return False

    digits = ''.join(ch for ch in low if ch.isdigit())

    return len(digits) < 9


def buddy_interest_count(buddy_id):
    return mongo.db[BUDDY_INTERESTS_COLLECTION].count_documents({
        "buddy_id": buddy_id,
        "status": "pending"
    })


def build_buddy_response(row, viewer):
    buddy_id = str(row['_id'])

    mine = bool(viewer) and row.get('username') == viewer

    out = {
        "buddy_id": buddy_id,
        "username": row.get('username'),
        "destination": row.get('destination'),
        "when_text": row.get('when_text'),
        "duration_days": int(row.get('duration_days') or 0),
        "budget": row.get('budget'),
        "style": row.get('style'),
        "interests": list(row.get('interests') or []),
        "participants": int(row.get('participants') or 1),
        "description": row.get('description') or '',
        "status": row.get('status') or 'open',
        "created_at": forum_time(row.get('created_at')),
        "is_mine": mine
    }

    if viewer:
        asked = mongo.db[BUDDY_INTERESTS_COLLECTION].find_one({
            "buddy_id": buddy_id,
            "username": viewer
        })
        out["my_interest"] = asked.get('status') if asked else None

    if mine:
        out["interest_count"] = buddy_interest_count(buddy_id)

    return out


def buddy_or_error(buddy_id):
    """(row, None) or (None, response)."""

    object_id = safe_object_id(buddy_id)

    row = None

    if object_id:
        row = mongo.db[BUDDY_COLLECTION].find_one({"_id": object_id})

    if not row:

        return None, (jsonify({
            "status": "error",
            "message": "That buddy request does not exist."
        }), 404)

    return row, None


@app.route(
    '/api/community/buddies',
    methods=['GET', 'POST', 'OPTIONS']
)
def community_buddies():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        if request.method == 'GET':

            query = {"status": 'open'}

            destination = (request.args.get('destination') or '').strip()

            if destination:
                query["destination"] = {"$regex": destination[:60], "$options": "i"}

            style = (request.args.get('style') or '').strip()

            if style:
                if style not in BUDDY_STYLES:

                    return jsonify({
                        "status": "error",
                        "message": "style must be one of " + ", ".join(BUDDY_STYLES) + ".",
                        "field": "style"
                    }), 400

                query["style"] = style

            budget = (request.args.get('budget') or '').strip()

            if budget:
                if budget not in BUDDY_BUDGETS:

                    return jsonify({
                        "status": "error",
                        "message": "budget must be one of " + ", ".join(BUDDY_BUDGETS) + ".",
                        "field": "budget"
                    }), 400

                query["budget"] = budget

            limit = normalize_limit(
                request.args.get('limit', 20),
                default=20,
                maximum=50
            )

            rows = list(
                mongo.db[BUDDY_COLLECTION]
                .find(query)
                .sort([("created_at", -1), ("_id", -1)])
                .limit(limit)
            )

            return jsonify({
                "status": "success",
                "count": len(rows),
                "data": [build_buddy_response(row, me) for row in rows]
            }), 200

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in to look for a travel buddy.",
                "code": "auth_required"
            }), 401

        data = request.get_json(silent=True) or {}

        destination = (data.get('destination') or '').strip()

        if not destination or len(destination) > 80:

            return jsonify({
                "status": "error",
                "message": "Say where you are going.",
                "field": "destination"
            }), 400

        when_text = (data.get('when_text') or '').strip()

        if not when_text or len(when_text) > 60:

            return jsonify({
                "status": "error",
                "message": "Say roughly when.",
                "field": "when_text"
            }), 400

        try:
            raw_participants = data.get('participants')
            duration_days = int(data.get('duration_days') or 0)
            participants = int(raw_participants if raw_participants not in (None, '') else 1)
        except (TypeError, ValueError):

            return jsonify({
                "status": "error",
                "message": "Duration and participants are numbers.",
                "field": "duration_days"
            }), 400

        if duration_days < 1 or duration_days > 90:

            return jsonify({
                "status": "error",
                "message": "A trip is between 1 and 90 days.",
                "field": "duration_days"
            }), 400

        if participants < 1 or participants > MAX_BUDDY_PARTICIPANTS:

            return jsonify({
                "status": "error",
                "message": "Between 1 and %d people." % MAX_BUDDY_PARTICIPANTS,
                "field": "participants"
            }), 400

        budget = (data.get('budget') or '').strip()

        if budget not in BUDDY_BUDGETS:

            return jsonify({
                "status": "error",
                "message": "budget must be one of " + ", ".join(BUDDY_BUDGETS) + ".",
                "field": "budget"
            }), 400

        style = (data.get('style') or '').strip()

        if style not in BUDDY_STYLES:

            return jsonify({
                "status": "error",
                "message": "style must be one of " + ", ".join(BUDDY_STYLES) + ".",
                "field": "style"
            }), 400

        raw_interests = data.get('interests') or []

        if not isinstance(raw_interests, list):

            return jsonify({
                "status": "error",
                "message": "Interests are a list.",
                "field": "interests"
            }), 400

        interests = []

        for item in raw_interests:
            text = str(item or '').strip()
            if text and text not in interests:
                interests.append(text[:40])

        if len(interests) > MAX_BUDDY_INTERESTS:
            interests = interests[:MAX_BUDDY_INTERESTS]

        description = (data.get('description') or '').strip()

        if len(description) > MAX_BUDDY_DESCRIPTION:

            return jsonify({
                "status": "error",
                "message": "That description is too long.",
                "field": "description"
            }), 400

        if not buddy_text_is_clean(destination + ' ' + when_text + ' ' + description):

            return jsonify({
                "status": "error",
                "message": "Keep phone numbers, addresses and links out of a buddy request; talk here instead.",
                "field": "description"
            }), 400

        now = utc_now()

        document = {
            "username": me,
            "destination": destination,
            "when_text": when_text,
            "duration_days": duration_days,
            "budget": budget,
            "style": style,
            "interests": interests,
            "participants": participants,
            "description": description,
            "status": "open",
            "created_at": now
        }

        result = mongo.db[BUDDY_COLLECTION].insert_one(document)

        document['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_buddy_response(document, me)
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/buddies/mine',
    methods=['GET']
)
def my_buddy_requests():
    """My own requests and the ones I have asked about."""

    try:

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        mine = list(
            mongo.db[BUDDY_COLLECTION]
            .find({"username": me})
            .sort([("created_at", -1)])
            .limit(50)
        )

        asked = list(
            mongo.db[BUDDY_INTERESTS_COLLECTION]
            .find({"username": me})
            .sort([("created_at", -1)])
            .limit(50)
        )

        asked_rows = []

        for row in asked:
            buddy, error = buddy_or_error(row.get('buddy_id'))
            if buddy:
                card = build_buddy_response(buddy, me)
                card["my_interest"] = row.get('status')
                asked_rows.append(card)

        return jsonify({
            "status": "success",
            "mine": [build_buddy_response(row, me) for row in mine],
            "asked": asked_rows
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/buddies/<buddy_id>',
    methods=['GET', 'DELETE', 'OPTIONS']
)
def one_buddy_request(buddy_id):

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        row, error = buddy_or_error(buddy_id)

        if error:
            return error

        if request.method == 'DELETE':

            if row.get('username') != me:

                return jsonify({
                    "status": "error",
                    "message": "Only the traveller who posted this can close it."
                }), 403

            mongo.db[BUDDY_COLLECTION].update_one(
                {"_id": row['_id']},
                {"$set": {"status": "closed", "closed_at": utc_now()}}
            )

            updated = mongo.db[BUDDY_COLLECTION].find_one({"_id": row['_id']})

            return jsonify({
                "status": "success",
                "data": build_buddy_response(updated, me)
            }), 200

        return jsonify({
            "status": "success",
            "data": build_buddy_response(row, me)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/buddies/<buddy_id>/interest',
    methods=['POST', 'OPTIONS']
)
def buddy_interest(buddy_id):
    """Ask to travel with the person who posted the request."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in to answer a buddy request.",
                "code": "auth_required"
            }), 401

        row, error = buddy_or_error(buddy_id)

        if error:
            return error

        if row.get('username') == me:

            return jsonify({
                "status": "error",
                "message": "This is your own request."
            }), 400

        if (row.get('status') or 'open') != 'open':

            return jsonify({
                "status": "error",
                "message": "This request is closed."
            }), 409

        data = request.get_json(silent=True) or {}

        note = (data.get('note') or '').strip()[:300]

        if not buddy_text_is_clean(note):

            return jsonify({
                "status": "error",
                "message": "Keep phone numbers, addresses and links out; talk here instead.",
                "field": "note"
            }), 400

        mongo.db[BUDDY_INTERESTS_COLLECTION].update_one(
            {"buddy_id": buddy_id, "username": me},
            {"$setOnInsert": {
                "status": "pending",
                "note": note,
                "created_at": utc_now()
            }},
            upsert=True
        )

        return jsonify({
            "status": "success",
            "data": build_buddy_response(row, me)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/buddies/<buddy_id>/interests',
    methods=['GET', 'OPTIONS']
)
def buddy_interest_list(buddy_id):
    """Who asked to come along. Only the poster reads this."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        row, error = buddy_or_error(buddy_id)

        if error:
            return error

        if row.get('username') != me:

            return jsonify({
                "status": "error",
                "message": "Only the traveller who posted this sees who asked."
            }), 403

        rows = list(
            mongo.db[BUDDY_INTERESTS_COLLECTION]
            .find({"buddy_id": buddy_id})
            .sort([("created_at", 1)])
            .limit(100)
        )

        return jsonify({
            "status": "success",
            "count": len(rows),
            "data": [
                {
                    "username": item.get('username'),
                    "note": item.get('note') or '',
                    "status": item.get('status') or 'pending',
                    "created_at": forum_time(item.get('created_at'))
                }
                for item in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/buddies/<buddy_id>/interests/<username>',
    methods=['POST', 'OPTIONS']
)
def buddy_interest_decision(buddy_id, username):
    """Accept or turn down one person, and open a private chat when accepted."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        row, error = buddy_or_error(buddy_id)

        if error:
            return error

        if row.get('username') != me:

            return jsonify({
                "status": "error",
                "message": "Only the traveller who posted this answers."
            }), 403

        data = request.get_json(silent=True) or {}

        action = (data.get('action') or '').strip().lower()

        if action not in ('accept', 'decline'):

            return jsonify({
                "status": "error",
                "message": "action must be accept or decline.",
                "field": "action"
            }), 400

        asked = mongo.db[BUDDY_INTERESTS_COLLECTION].find_one({
            "buddy_id": buddy_id,
            "username": username
        })

        if not asked:

            return jsonify({
                "status": "error",
                "message": "That person has not asked."
            }), 404

        room_id = None

        if action == 'accept':

            # An accepted buddy gets one private chat with the poster, and
            # that is the channel the two of them talk through.
            room_id = "room_%d_%s" % (int(utc_now().timestamp()), uuid.uuid4().hex[:6])

            mongo.db.custom_rooms.insert_one({
                "room_id": room_id,
                "room_name": "%s and %s" % (me, username),
                "kind": ROOM_KIND_GROUP,
                "is_group": False,
                "privacy": "private",
                "status": GROUP_STATUS_APPROVED,
                "creator": me,
                "members": [me, username],
                "created_at": utc_now(),
                "created_at_text": utc_now().strftime('%Y-%m-%d %H:%M')
            })

        mongo.db[BUDDY_INTERESTS_COLLECTION].update_one(
            {"_id": asked['_id']},
            {"$set": {
                "status": "accepted" if action == 'accept' else "declined",
                "answered_by": me,
                "answered_at": utc_now(),
                "room_id": room_id
            }}
        )

        return jsonify({
            "status": "success",
            "action": action,
            "username": username,
            "room_id": room_id
        }), 200

    except Exception as e:

        return server_error(e)

@app.route(
    '/api/plans',
    methods=['GET', 'POST', 'OPTIONS']
)
def saved_plans():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        if request.method == 'GET':

            limit = normalize_limit(
                request.args.get('limit', 50),
                default=50,
                maximum=100
            )

            rows = list(
                mongo.db.community_plans
                .find({"owner": me})
                .sort([("updated_at", -1), ("_id", -1)])
                .limit(limit)
            )

            return jsonify({
                "status": "success",
                "count": len(rows),
                "data": [build_plan_response(row, full=False) for row in rows]
            }), 200

        blocked = gate_saved_plans(getattr(g, 'current_user', None))

        if blocked:
            return blocked

        fields, error = read_plan_body()

        if error:
            return error

        blocked = gate_plan_days(getattr(g, 'current_user', None), fields)

        if blocked:
            return blocked

        now = utc_now()

        document = {
            "owner": me,
            "title": fields['title'],
            "request": fields['request'],
            "plan": fields['plan'],
            "created_at": now,
            "updated_at": now
        }

        result = mongo.db.community_plans.insert_one(document)

        document['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_plan_response(document)
        }), 201

    except Exception as e:

        return server_error(e)


# Sharing a plan is a link a person chooses to hand out, not a setting that
# turns itself on. The token is random, it can be revoked, and the public read
# returns the itinerary only -- never the owner, never the account.
PLAN_SHARE_BYTES = 18


def plan_share_url(token):
    base = os.environ.get('PUBLIC_SITE_URL', '').strip().rstrip('/')

    return (base + '/shared-plan.html?t=' + token) if base else ('/shared-plan.html?t=' + token)


@app.route('/api/plans/<plan_id>/share', methods=['POST', 'DELETE', 'OPTIONS'])
def plan_share(plan_id):

    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        plan, error = owned_plan_or_error(plan_id)

        if error:

            return error

        if request.method == 'DELETE':

            mongo.db.community_plans.update_one(
                {'_id': plan['_id']},
                {'$unset': {'share_token': '', 'shared_at': ''}}
            )

            return jsonify({'status': 'success', 'data': {'shared': False}}), 200

        token = plan.get('share_token')

        if not token:

            token = secrets.token_urlsafe(PLAN_SHARE_BYTES)

            mongo.db.community_plans.update_one(
                {'_id': plan['_id']},
                {'$set': {'share_token': token, 'shared_at': utc_now()}}
            )

        return jsonify({
            'status': 'success',
            'data': {'shared': True, 'token': token, 'url': plan_share_url(token)},
        }), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/shared/plan/<token>', methods=['GET', 'OPTIONS'])
def shared_plan_public(token):
    """The itinerary behind a share link. No account, no owner, no editing."""

    if request.method == 'OPTIONS':

        return make_response('', 204)

    wanted = str(token or '').strip()

    if not wanted or len(wanted) > 64:

        return jsonify({'status': 'error', 'message': 'invalid_token'}), 400

    row = mongo.db.community_plans.find_one({'share_token': wanted})

    if not row:

        return jsonify({'status': 'error', 'message': 'not_shared'}), 404

    return jsonify({
        'status': 'success',
        'data': {
            'title': row.get('title') or '',
            'plan': row.get('plan'),
            'request': row.get('request'),
            'created_at': forum_time(row.get('created_at')),
            'shared_at': forum_time(row.get('shared_at')),
        },
    }), 200



@app.route(
    '/api/plans/<plan_id>',
    methods=['GET', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']
)
def saved_plan(plan_id):

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        plan, error = owned_plan_or_error(plan_id)

        if error:
            return error

        if request.method == 'GET':

            return jsonify({
                "status": "success",
                "data": build_plan_response(plan)
            }), 200

        if request.method == 'DELETE':

            mongo.db.community_plans.delete_one({"_id": plan['_id']})

            return jsonify({
                "status": "success",
                "data": {
                    "plan_id": str(plan['_id']),
                    "deleted": True
                }
            }), 200

        fields, error = read_plan_body()

        if error:
            return error

        blocked = gate_plan_days(getattr(g, 'current_user', None), fields)

        if blocked:
            return blocked

        mongo.db.community_plans.update_one(
            {"_id": plan['_id']},
            {"$set": {
                "title": fields['title'],
                "request": fields['request'],
                "plan": fields['plan'],
                "updated_at": utc_now()
            }}
        )

        updated = mongo.db.community_plans.find_one({"_id": plan['_id']})

        return jsonify({
            "status": "success",
            "data": build_plan_response(updated)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/stories',
    methods=['GET', 'OPTIONS']
)
def community_stories():
    """
    Stories, newest first, grouped by the person who posted them.

    A story is a post with kind "story", so it carries the same author badge,
    the same media and the same routes for replying and reacting. This is only
    the read the page needs: one strip per person rather than a flat list.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        limit = normalize_limit(
            request.args.get('limit', 30),
            default=30,
            maximum=100
        )

        query = visible_post_query()

        query["kind"] = 'story'

        author = (request.args.get('author') or '').strip()

        if author:
            query["username"] = author

        if author and profile_closed_to(author):

            return jsonify({
                "status": "success",
                "count": 0,
                "authors": [],
                "restricted": True
            }), 200

        muted = muted_usernames(getattr(g, 'current_user', None))

        if muted:
            query.setdefault("$and", []).append(
                {"username": {"$nin": muted}}
            )

        before = parse_iso_datetime(request.args.get('before'))

        if before:
            query["created_at"] = {"$lt": before}

        rows = list(
            mongo.db.community_posts
            .find(query)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(limit)
        )

        strips = {}
        order = []

        for row in rows:

            name = row.get('username')

            if name not in strips:
                strips[name] = []
                order.append(name)

            strips[name].append(build_post_response(row, me))

        # Only the person who posted a story sees how many looked at it.
        if me and me in strips:

            views = story_view_counts(
                [str(row['_id']) for row in rows if row.get('username') == me]
            )

            for item in strips[me]:
                item['view_count'] = views.get(item.get('post_id'), 0)

        return jsonify({
            "status": "success",
            "count": len(rows),
            "authors": [
                {
                    "author": forum_author(name),
                    "count": len(strips[name]),
                    "latest_at": strips[name][0]['created_at'],
                    "stories": strips[name]
                }
                for name in order
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/follow/<username>',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def follow_member(username):
    """Follow or unfollow one account. Both answer with the counts."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        target, error = member_or_error(username)

        if error:
            return error

        name = target.get('username')

        if name == me:

            return jsonify({
                "status": "error",
                "message": "You cannot follow yourself."
            }), 409

        if rate_limited(FOLLOW_BUCKETS, me + '|' + client_ip(), 120, 3600):

            return jsonify({
                "status": "error",
                "message": "Too many follow changes. Try again later.",
                "code": "rate_limited"
            }), 429

        if request.method == 'DELETE':

            mongo.db[FOLLOW_COLLECTION].delete_one({
                "follower": me,
                "following": name
            })

            following_now = False

        else:

            if not is_following(me, name) and follow_closed_to(me, target):

                return jsonify({
                    "status": "error",
                    "message": "This member is not taking new followers.",
                    "code": "follow_closed"
                }), 403

            if not is_following(me, name):

                mongo.db[FOLLOW_COLLECTION].insert_one({
                    "follower": me,
                    "following": name,
                    "created_at": utc_now()
                })

                notify(name, 'follow', me)

            following_now = True

        counts = follow_counts(name)

        return jsonify({
            "status": "success",
            "username": name,
            "following": following_now,
            "followers": counts['followers'],
            "following_count": counts['following']
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/follows/<username>',
    methods=['GET', 'OPTIONS']
)
def member_follows(username):
    """Who follows this account and who it follows."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        target, error = member_or_error(username)

        if error:
            return error

        name = target.get('username')

        if profile_closed_to(name, target):

            return jsonify({
                "status": "success",
                "username": name,
                "followers": 0,
                "following_count": 0,
                "followers_list": [],
                "following_list": [],
                "you_follow": is_following(actor_username(), name),
                "follows_you": is_following(name, actor_username()),
                "restricted": True
            }), 200

        followers = [
            row['follower']
            for row in mongo.db[FOLLOW_COLLECTION].find(
                {"following": name}, {"follower": 1}
            ).sort([("created_at", -1)]).limit(200)
        ]

        following = [
            row['following']
            for row in mongo.db[FOLLOW_COLLECTION].find(
                {"follower": name}, {"following": 1}
            ).sort([("created_at", -1)]).limit(200)
        ]

        return jsonify({
            "status": "success",
            "username": name,
            "followers": len(followers),
            "following_count": len(following),
            "followers_list": followers,
            "following_list": following,
            "you_follow": is_following(actor_username(), name),
            "follows_you": is_following(name, actor_username())
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/hashtags',
    methods=['GET', 'OPTIONS']
)
def community_hashtags():
    """What the community is writing about: the tags used most in 30 days."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        if not actor_username():

            return jsonify({
                "status": "error",
                "message": "Sign in to see the tags.",
                "code": "auth_required"
            }), 401

        since = utc_now() - timedelta(days=30)
        off = blocked_hashtags()
        counts = {}

        for row in mongo.db.community_posts.find(
            {
                "created_at": {"$gte": since},
                "hidden": {"$ne": True},
                "hashtags": {"$exists": True}
            },
            {"hashtags": 1}
        ).limit(5000):

            for tag in (row.get('hashtags') or []):

                if tag in off:

                    continue

                counts[tag] = counts.get(tag, 0) + 1

        rows = sorted(
            counts.items(),
            key=lambda item: (-item[1], item[0])
        )[:20]

        return jsonify({
            "status": "success",
            "count": len(rows),
            "hashtags": [
                {"tag": tag, "posts": number}
                for tag, number in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/hashtags/<tag>',
    methods=['GET', 'OPTIONS']
)
def community_hashtag_posts(tag):
    """The posts that carry one tag, under the same rules as the feed."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        if not actor_username():

            return jsonify({
                "status": "error",
                "message": "Sign in to see the tags.",
                "code": "auth_required"
            }), 401

        clean = (tag or '').strip().lstrip('#').lower()

        if not clean or len(clean) > MAX_HASHTAG_LENGTH or not re.match(
            r'^\w+$', clean
        ):

            return jsonify({
                "status": "error",
                "message": "That is not a tag.",
                "field": "tag"
            }), 400

        if clean in blocked_hashtags():

            return jsonify({
                "status": "error",
                "message": "This tag is not available.",
                "code": "hashtag_blocked"
            }), 404

        limit = normalize_limit(
            request.args.get('limit', 20),
            default=20,
            maximum=50
        )

        query = visible_post_query()
        query["hashtags"] = clean

        rows = list(
            mongo.db.community_posts.find(query).sort(
                [("created_at", -1), ("_id", -1)]
            ).limit(limit)
        )

        viewer = getattr(g, 'current_user', None)
        viewer_name = viewer.get('username') if viewer else None

        return jsonify({
            "status": "success",
            "tag": clean,
            "count": len(rows),
            "posts": [
                build_post_response(row, viewer_name)
                for row in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/feed',
    methods=['GET', 'OPTIONS']
)
def community_feed():
    """
    The feed, newest first.

    scope=following is computed from the caller's own follow rows plus their
    own posts; scope=everyone is the whole forum. The caller comes from the
    token, so there is nothing in the query that can widen it.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        limit = normalize_limit(
            request.args.get('limit', 20),
            default=20,
            maximum=50
        )

        scope = (request.args.get('scope') or 'everyone').strip()

        if scope not in ('everyone', 'following', 'mine', 'saved'):

            return jsonify({
                "status": "error",
                "message": "Unknown feed scope.",
                "field": "scope"
            }), 400

        query = visible_post_query()

        # A story belongs in the strip, not in the feed: the strip already
        # shows it once per person, and a card here would repeat it and push
        # what people actually wrote down the page.
        query["kind"] = {"$ne": "story"}

        kind = (request.args.get('kind') or '').strip()

        if kind:

            if kind not in FEED_KINDS:

                return jsonify({
                    "status": "error",
                    "message": "Unknown post kind.",
                    "field": "kind"
                }), 400

            query["kind"] = kind

        # My Posts: the caller's own, resolved from the token like everything
        # else, so there is no way to ask for someone else's by accident.
        if scope == 'mine':

            query["username"] = me

        # Saved: the posts this caller saved. Their own rows only, and the
        # posts are still filtered by what the forum shows anyone.
        if scope == 'saved':

            saved_ids = [
                row['post_id']
                for row in mongo.db[SAVED_COLLECTION].find(
                    {"username": me}, {"post_id": 1}
                )
            ]

            object_ids = [
                safe_object_id(value) for value in saved_ids
            ]

            query["_id"] = {
                "$in": [value for value in object_ids if value]
            }

        if scope == 'following':

            authors = [
                row['following']
                for row in mongo.db[FOLLOW_COLLECTION].find(
                    {"follower": me}, {"following": 1}
                )
            ]

            authors.append(me)

            query["username"] = {"$in": authors}

        # One account's posts, newest first, with the same paging and the same
        # shape as the whole feed. A hidden post still obeys the viewer rule,
        # so it stays out of a stranger's copy of this feed.
        author = (request.args.get('author') or '').strip()

        if author:
            query["username"] = author

        before = parse_iso_datetime(request.args.get('before'))

        after = parse_iso_datetime(request.args.get('after'))

        query = apply_post_cursor(
            query,
            before,
            after,
            request.args.get('before_id')
        )

        if author and profile_closed_to(author):

            return jsonify({
                "status": "success",
                "scope": scope,
                "count": 0,
                "data": [],
                "restricted": True
            }), 200

        # A muted person's posts stop surfacing in the lists. Asking for their
        # page by name still works: that is a choice, not a surprise.
        if scope != 'mine' and not author:

            muted = muted_usernames(getattr(g, 'current_user', None))

            if muted:
                query = {"$and": [query, {"username": {"$nin": muted}}]}

        rows = list(
            mongo.db.community_posts
            .find(query)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(limit)
        )

        saved = saved_post_ids(me, rows)

        return jsonify({
            "status": "success",
            "scope": scope,
            "count": len(rows),
            "data": [
                build_post_response(row, me, saved) for row in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/notifications',
    methods=['GET', 'OPTIONS']
)
def my_notifications():
    """What happened to my posts and to me, newest first."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        limit = normalize_limit(
            request.args.get('limit', 30),
            default=30,
            maximum=100
        )

        query = {"user": me}

        before = parse_iso_datetime(request.args.get('before'))

        if before:
            query["created_at"] = {"$lt": before}

        unread_only = request.args.get('unread') in ('1', 'true', 'yes')

        if unread_only:
            query["read_at"] = None

        # A screen asks for the kinds it shows: kind=comment,reply. A kind
        # this platform does not send is ignored instead of matching nothing
        # and emptying the list.
        asked = [
            piece.strip().lower()
            for piece in str(request.args.get('kind') or '').split(',')
            if piece.strip()
        ]
        wanted = [piece for piece in asked if piece in NOTIFICATION_KINDS]

        if wanted:
            query["kind"] = {"$in": wanted}

        rows = list(
            mongo.db[NOTIFICATION_COLLECTION]
            .find(query)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(limit)
        )

        unread = mongo.db[NOTIFICATION_COLLECTION].count_documents({
            "user": me,
            "read_at": None
        })

        # How many of each kind this member holds, on the same terms as the
        # list: the kind filter does not narrow the counts, and unread and
        # before do.
        counts_query = {"user": me}

        if before:
            counts_query["created_at"] = {"$lt": before}

        if unread_only:
            counts_query["read_at"] = None

        kinds = {}

        for counted in mongo.db[NOTIFICATION_COLLECTION].aggregate([
            {"$match": counts_query},
            {"$group": {"_id": "$kind", "n": {"$sum": 1}}}
        ]):

            name = str(counted.get('_id') or '')

            if name:

                kinds[name] = int(counted.get('n') or 0)

        return jsonify({
            "status": "success",
            "unread": unread,
            "count": len(rows),
            "kinds": kinds,
            "data": [build_notification_response(row) for row in rows]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/notifications/read',
    methods=['POST', 'OPTIONS']
)
def read_notifications():
    """
    Mark notifications read.

    {"all": true} clears the badge; {"ids": [...]} marks just those. Ids that
    belong to somebody else are simply not matched, so a caller cannot mark
    another account's notifications read.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        me = actor_username()

        data = request.get_json(silent=True) or {}

        query = {"user": me, "read_at": None}

        if not data.get('all'):

            ids = data.get('ids')

            if not isinstance(ids, list) or not ids:

                return jsonify({
                    "status": "error",
                    "message": "Send the ids to mark, or all.",
                    "field": "ids"
                }), 400

            object_ids = [
                safe_object_id(value) for value in ids
            ]

            object_ids = [value for value in object_ids if value]

            if not object_ids:

                return jsonify({
                    "status": "error",
                    "message": "None of those ids is a notification.",
                    "field": "ids"
                }), 400

            query["_id"] = {"$in": object_ids}

        marked = mongo.db[NOTIFICATION_COLLECTION].update_many(
            query,
            {"$set": {"read_at": utc_now()}}
        ).modified_count

        unread = mongo.db[NOTIFICATION_COLLECTION].count_documents({
            "user": me,
            "read_at": None
        })

        return jsonify({
            "status": "success",
            "marked": marked,
            "unread": unread
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 17. MARK MESSAGE / ROOM AS READ
# ============================================================

@app.route(
    '/api/community/read',
    methods=['POST', 'OPTIONS']
)
def mark_message_read():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = actor_username()

        room = clean_optional_room(
            data.get('room')
        )

        if room:

            blocked = room_access_error(room)

            if blocked:
                return blocked

        if msg_id:

            object_id = safe_object_id(
                msg_id
            )

            # A read receipt is written into the room the message lives in, so
            # that room decides whether the caller may touch it.
            said = mongo.db.community_messages.find_one(
                {"_id": object_id}, {"room": 1}
            ) if object_id else None

            if said:

                blocked = room_access_error(said.get('room'))

                if blocked:
                    return blocked

            if object_id:

                mongo.db.community_messages.update_one(
                    {
                        "_id": object_id
                    },
                    {
                        "$addToSet": {
                            "read_by": username
                        }
                    }
                )

        if room:

            # Mark all messages currently in the room as read
            # by this user.
            mongo.db.community_messages.update_many(
                {
                    "room": room,
                    "username": {
                        "$ne": username
                    }
                },
                {
                    "$addToSet": {
                        "read_by": username
                    }
                }
            )

        # Reading is also receiving: the cursor moves with the receipt.
        touched_rooms = set()

        if room:
            touched_rooms.add(room)

        if msg_id:

            object_id_for_room = safe_object_id(msg_id)

            if object_id_for_room:

                said_for_room = mongo.db.community_messages.find_one(
                    {"_id": object_id_for_room},
                    {"room": 1}
                )

                if said_for_room and said_for_room.get('room'):
                    touched_rooms.add(said_for_room['room'])

        for touched in touched_rooms:
            mark_delivered(username, touched)

        return jsonify({
            "status": "success",
            "message": "Messages marked as read"
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 18. UNREAD COUNTS
# ============================================================

@app.route(
    '/api/community/unread',
    methods=['GET']
)
def get_unread_counts():

    try:

        username = actor_username()

        # Only the rooms this account is in. Counting every room in the
        # database handed out the ids of conversations the caller was not part
        # of, which is how a private chat became reachable by name.
        mine = [GLOBAL_ROOM]

        # A chat this account cleared does not count towards the badge: the
        # whole point of clearing it was to stop hearing from it.
        cleared = hidden_room_names(username)

        if username:

            for row in mongo.db.custom_rooms.find(
                {"$or": [
                    {"members": username},
                    {"creator": username}
                ]},
                {"room_id": 1}
            ):

                if row.get('room_id') and row['room_id'] not in cleared:

                    mine.append(row['room_id'])

        pipeline = [

            {
                "$match": {
                    "room": {
                        "$in": mine
                    },
                    "username": {
                        "$ne": username
                    }
                }
            },

            {
                "$match": {
                    "$or": [
                        {
                            "read_by": {
                                "$exists": False
                            }
                        },
                        {
                            "read_by": {
                                "$nin": [
                                    username
                                ]
                            }
                        }
                    ]
                }
            },

            {
                "$group": {
                    "_id": "$room",
                    "count": {
                        "$sum": 1
                    }
                }
            }

        ]

        result = mongo.db.community_messages.aggregate(
            pipeline
        )

        counts = {}

        for row in result:

            counts[row['_id']] = (
                row['count']
            )

        return jsonify({
            "status": "success",
            "counts": counts,
            "total": sum(
                counts.values()
            )
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 19. TYPING INDICATOR
# ============================================================

@app.route(
    '/api/community/typing',
    methods=['POST', 'OPTIONS']
)
def update_typing():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = clean_room(
            data.get('room')
        )

        username = actor_username()

        is_typing = bool(
            data.get(
                'is_typing',
                False
            )
        )

        if not username:

            return jsonify({
                "status": "error",
                "message": "Username is required"
            }), 400

        now = utc_now()

        if is_typing:

            mongo.db.community_typing.update_one(
                {
                    "room": room,
                    "username": username
                },
                {
                    "$set": {
                        "room": room,
                        "username": username,
                        "is_typing": True,
                        "updated_at": now
                    }
                },
                upsert=True
            )

        else:

            mongo.db.community_typing.delete_one(
                {
                    "room": room,
                    "username": username
                }
            )

        return jsonify({
            "status": "success"
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/typing',
    methods=['GET']
)
def get_typing_users():

    try:

        room = clean_room(
            request.args.get('room')
        )

        username = actor_username()

        cutoff = utc_now() - timedelta(
            seconds=8
        )

        query = {
            "room": room,
            "is_typing": True,
            "updated_at": {
                "$gte": cutoff
            }
        }

        if username:

            query["username"] = {
                "$ne": username
            }

        users = mongo.db.community_typing.find(
            query,
            {
                "_id": 0,
                "username": 1,
                "updated_at": 1
            }
        )

        return jsonify([
            {
                "username": user.get(
                    "username"
                ),
                "updated_at": serialize_datetime(
                    user.get(
                        "updated_at"
                    )
                )
            }
            for user in users
        ]), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 20. ONLINE / LAST SEEN
# ============================================================

@app.route(
    '/api/community/presence',
    methods=['POST', 'OPTIONS']
)
def update_presence():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = actor_username()

        online = bool(
            data.get(
                'online',
                True
            )
        )

        now = utc_now()

        mongo.db.users.update_one(
            {
                "username": username
            },
            {
                "$set": {
                    "online": online,
                    "last_seen": now
                }
            }
        )

        mongo.db.community_presence.update_one(
            {
                "username": username
            },
            {
                "$set": {
                    "username": username,
                    "online": online,
                    "last_seen": now
                }
            },
            upsert=True
        )

        return jsonify({
            "status": "success",
            "online": online,
            "last_seen": iso_utc(now)
        }), 200

    except Exception as e:

        return server_error(e)


def rooms_i_am_in(username):
    """The rooms this person is in: the member list, or as their own room.

    The open room is left out on purpose. It is everybody's room, so counting
    it would put the whole site back in the answer this scoping exists to
    close.
    """

    if not username:
        return []

    found = []

    for row in mongo.db.custom_rooms.find(
        {
            "$or": [
                {"members": username},
                {"creator": username}
            ]
        },
        {"_id": 0, "room_id": 1}
    ):

        room = row.get('room_id')

        if room and room != GLOBAL_ROOM:

            found.append(room)

    return found


def presence_names_for(username):
    """Who this person may see a presence for: their room-mates and themselves.

    Somebody outside every room this person is in is not in the answer at all,
    so there is nothing to read a last_seen off.
    """

    names = set()

    if username:

        names.add(username)

    rooms = rooms_i_am_in(username)

    if not rooms:

        return names

    for row in mongo.db.custom_rooms.find(
        {"room_id": {"$in": rooms}},
        {"_id": 0, "members": 1, "creator": 1}
    ):

        for name in (row.get('members') or []):

            if name:

                names.add(name)

        if row.get('creator'):

            names.add(row['creator'])

    return names


@app.route(
    '/api/community/presence',
    methods=['GET']
)
def get_presence():
    """Who is online, and when the people you share a room with were last here.

    Two different facts. "Is anybody around" is the point of a travel
    community, so a signed-in account sees everybody's dot. The time somebody
    was last online draws a picture of their movements, so that number
    travels only between people who share a room. For everyone else the field
    is there and empty, so the page reads one shape.
    """

    try:

        username = actor_username()

        visible = presence_names_for(username)

        query = {}

        if username:

            query["username"] = {"$ne": username}

        users = mongo.db.users.find(
            query,
            {
                "_id": 0,
                "username": 1,
                "profile_pic": 1,
                "online": 1,
                "last_seen": 1
            }
        )

        now = utc_now()

        result = []

        for user in users:

            last_seen = user.get(
                'last_seen'
            )

            # Consider a user inactive if their last
            # heartbeat is older than 30 seconds.
            calculated_online = bool(
                user.get(
                    'online',
                    False
                )
                and isinstance(
                    last_seen,
                    datetime
                )
                and (
                    now - last_seen
                ).total_seconds() <= 30
            )

            result.append({
                "username": user.get(
                    "username"
                ),
                "profile_pic": user.get(
                    "profile_pic",
                    DEFAULT_PROFILE_PIC
                ),
                "online": calculated_online,

                # Empty for anyone this caller shares no room with: the dot
                # is public, the timetable is not.
                "last_seen": (
                    serialize_datetime(last_seen)
                    if user.get('username') in visible
                    else None
                )
            })

        return jsonify(
            result
        ), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 21b. DISCOVERY: one query, people and posts
# ============================================================
#
# A person typing a word into the search box wants two things at once: the
# people whose name matches, and what was written about it. Splitting them
# behind two tabs makes the reader guess which one holds the answer, so one
# request returns both, and the page shows the two lists side by side.
#
# The text is matched as plain text, never as a pattern: re.escape means a
# caller cannot send a regular expression, and the length cap means a pattern
# that would take forever to fail cannot be sent at all.

MIN_DISCOVER_TEXT = 2

MAX_DISCOVER_LIMIT = 20


@app.route(
    '/api/community/discover',
    methods=['GET']
)
def community_discover():

    try:

        viewer = actor_username()

        if not viewer:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        text = str(
            request.args.get(
                'q',
                ''
            )
        ).strip()[:MAX_SEARCH_TEXT]

        limit = normalize_limit(
            request.args.get('limit', 10),
            default=10,
            maximum=MAX_DISCOVER_LIMIT
        )

        # One letter matches almost everything and tells nobody anything, so
        # it is answered as an empty search rather than a slow one.
        if len(text) < MIN_DISCOVER_TEXT:

            return jsonify({
                "status": "success",
                "query": text,
                "people": [],
                "people_count": 0,
                "posts": [],
                "post_count": 0
            }), 200

        pattern = {
            "$regex": re.escape(text),
            "$options": "i"
        }

        people = []

        for row in (
            mongo.db.users
            .find(
                {
                    "username": pattern,
                    # The same accounts the members list hides: somebody who
                    # left the community or was banned from it is not somebody
                    # the search should hand you.
                    "community_left": {"$ne": True},
                    "banned": {"$ne": True}
                },
                {
                    "username": 1,
                    "profile_pic": 1,
                    "verified": 1,
                    "bio": 1,
                    "country": 1,
                    "_id": 0
                }
            )
            .sort([("username", 1)])
            .limit(limit)
        ):

            people.append({
                "username": row.get("username"),

                "profile_pic": (
                    row.get("profile_pic")
                    or DEFAULT_PROFILE_PIC
                ),

                "verified": bool(
                    row.get("verified")
                ),

                "bio": str(
                    row.get("bio")
                    or ''
                )[:160],

                "country": str(
                    row.get("country")
                    or ''
                )
            })

        text_clause = {
            "$or": [
                {"title": pattern},
                {"body": pattern}
            ]
        }

        post_query = visible_post_query()

        if "$or" in post_query:

            post_query = {
                "$and": [post_query, text_clause]
            }

        else:

            post_query.update(text_clause)

        posts = []

        for row in (
            mongo.db.community_posts
            .find(post_query)
            .sort([("created_at", -1), ("_id", -1)])
            # A page of matches can hold posts a viewer may not see (a hidden
            # post of their own is theirs to see, somebody else's is not), so
            # the page is filtered before it is trimmed to the limit.
            .limit(limit * 3)
        ):

            if hidden_from_viewer(row):
                continue

            posts.append(
                build_post_response(row, viewer)
            )

            if len(posts) >= limit:
                break

        return jsonify({
            "status": "success",
            "query": text,
            "people": people,
            "people_count": len(people),
            "posts": posts,
            "post_count": len(posts)
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 21. SEARCH MESSAGES
# ============================================================

@app.route(
    '/api/community/search',
    methods=['GET']
)
def search_messages():

    try:

        room = request.args.get(
            'room',
            GLOBAL_ROOM
        )

        query_text = str(
            request.args.get(
                'q',
                ''
            )
        ).strip()[:MAX_SEARCH_TEXT]

        username = actor_username()

        limit = normalize_limit(
            request.args.get(
                'limit',
                50
            ),
            default=50,
            maximum=MAX_SEARCH_LIMIT
        )

        if not query_text:

            return jsonify([]), 200

        query = {
            "room": room,
            # The text is matched as plain text: re.escape stops a caller
            # from sending a pattern, and the length cap above stops a
            # pattern that would take forever to fail.
            "message": {
                "$regex": re.escape(query_text),
                "$options": "i"
            },
            "deleted": {
                "$ne": True
            }
        }

        if room == GLOBAL_ROOM and username:

            joined_at = (
                get_community_joined_at(
                    username
                )
            )

            if joined_at:

                query["created_at"] = {
                    "$gte": joined_at
                }

        messages = (
            mongo.db.community_messages
            .find(query)
            .sort(
                "created_at",
                -1
            )
            .limit(
                limit
            )
        )

        return jsonify([
            build_message_response(
                msg
            )
            for msg in messages
        ]), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 22. POLLS
# ============================================================

@app.route(
    '/api/community/poll/create',
    methods=['POST', 'OPTIONS']
)
def create_poll():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = clean_room(
            data.get('room')
        )

        username = actor_username()

        question = (
            data.get(
                'question',
                ''
            ).strip()
        )

        options = data.get(
            'options',
            []
        )

        multiple = bool(
            data.get(
                'multiple',
                False
            )
        )

        if not question:

            return jsonify({
                "status": "error",
                "message": "Question is required"
            }), 400

        if not isinstance(
            options,
            list
        ) or len(options) < 2:

            return jsonify({
                "status": "error",
                "message": "At least two poll options are required"
            }), 400

        normalized_options = []

        for index, option in enumerate(
            options
        ):

            if isinstance(
                option,
                dict
            ):

                option_text = str(
                    option.get(
                        "text",
                        ""
                    )
                ).strip()

            else:

                option_text = str(
                    option
                ).strip()

            if not option_text:
                continue

            normalized_options.append({
                "id": f"option_{index + 1}",
                "text": option_text,
                "votes": 0
            })

        if len(
            normalized_options
        ) < 2:

            return jsonify({
                "status": "error",
                "message": "At least two valid options are required"
            }), 400

        now = utc_now()

        user_info = get_user_by_username(
            username
        )

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": question,

            "message_type": "poll",

            "poll": {
                "question": question,
                "options": normalized_options,
                "multiple": multiple,
                "total_votes": 0
            },

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/poll/vote',
    methods=['POST', 'OPTIONS']
)
def vote_poll():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        msg_id = data.get(
            'msg_id'
        )

        username = actor_username()

        option_ids = data.get(
            'option_ids'
        )

        if not isinstance(
            option_ids,
            list
        ):

            option_ids = [
                data.get(
                    'option_id'
                )
            ]

        option_ids = [
            str(option_id)
            for option_id in option_ids
            if option_id
        ]

        object_id = safe_object_id(
            msg_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid poll data"
            }), 400

        message = mongo.db.community_messages.find_one(
            {
                "_id": object_id,
                "message_type": "poll"
            }
        )

        if not message:

            return jsonify({
                "status": "error",
                "message": "Poll not found"
            }), 404

        blocked = room_access_error(message.get('room'))

        if blocked:
            return blocked

        poll = message.get(
            'poll',
            {}
        )

        multiple = bool(
            poll.get(
                'multiple',
                False
            )
        )

        if not multiple and len(
            option_ids
        ) > 1:

            option_ids = option_ids[:1]

        valid_ids = {
            str(
                option.get(
                    "id"
                )
            )
            for option in poll.get(
                "options",
                []
            )
        }

        option_ids = [
            option_id
            for option_id in option_ids
            if option_id in valid_ids
        ]

        if not option_ids:

            return jsonify({
                "status": "error",
                "message": "No valid poll option selected"
            }), 400

        poll_votes = message.get(
            'poll_votes',
            {}
        )

        # Remove previous vote from the user's old options.
        previous = poll_votes.get(
            username,
            []
        )

        if not isinstance(
            previous,
            list
        ):
            previous = [
                previous
            ]

        for old_option in previous:

            mongo.db.community_messages.update_one(
                {
                    "_id": object_id,
                    "poll.options.id": old_option
                },
                {
                    "$inc": {
                        "poll.options.$.votes": -1,
                        "poll.total_votes": -1
                    }
                }
            )

        # Save the new vote.
        mongo.db.community_messages.update_one(
            {
                "_id": object_id
            },
            {
                "$set": {
                    f"poll_votes.{username}": option_ids
                }
            }
        )

        for option_id in option_ids:

            mongo.db.community_messages.update_one(
                {
                    "_id": object_id,
                    "poll.options.id": option_id
                },
                {
                    "$inc": {
                        "poll.options.$.votes": 1,
                        "poll.total_votes": 1
                    }
                }
            )

        updated = mongo.db.community_messages.find_one(
            {
                "_id": object_id
            }
        )

        return jsonify({
            "status": "success",
            "data": build_message_response(
                updated
            )
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 23. COMMUNITY USERS
# ============================================================

@app.route(
    '/api/community/users',
    methods=['GET']
)
def get_community_users():

    try:

        users = mongo.db.users.find(
            {
                # An account that was removed from the community, or banned
                # from it, is not somebody you can start a chat with.
                "community_left": {"$ne": True},
                "banned": {"$ne": True}
            },
            {
                "username": 1,
                "profile_pic": 1,
                "verified": 1,
                "_id": 0
            }
        )

        rows = list(users)

        # An account that never finished signing up and never wrote
        # anything is not somebody to start a chat with, so it does not
        # sit in the list of people who are here. A verified account
        # stays, and so does one with anything in it.
        silent = [
            row.get('username') for row in rows
            if row.get('username') and not row.get('verified')
        ]

        hidden = set(silent) - accounts_with_content(silent)

        result = []

        for user in rows:

            if user.get('username') in hidden:

                continue

            # Who is here, not when each one last moved. The list of every
            # account with the time it was last online is a record of the
            # whole community's habits, and a chat needs the name and the
            # picture, nothing else. Presence stays on its own route.
            result.append({
                "username": user.get(
                    "username"
                ),

                "profile_pic": user.get(
                    "profile_pic",
                    DEFAULT_PROFILE_PIC
                ),

                "verified": bool(
                    user.get('verified')
                )
            })

        return jsonify(
            result
        ), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 24. CUSTOM ROOMS
# ============================================================

@app.route(
    '/api/community/create-room',
    methods=['POST', 'OPTIONS']
)
def create_custom_room():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room_name = data.get(
            'room_name'
        )

        creator = actor_username()

        if not room_name:

            return jsonify({
                "status": "error",
                "message": "Missing room info"
            }), 400

        # A room id is a name, not a clock: counting seconds must not find a
        # room nobody invited you to.
        room_id = "room_%d_%s" % (
            int(utc_now().timestamp()),
            secrets.token_hex(6)
        )

        now = utc_now()

        members, member_error = group_member_list(
            data.get('members'),
            creator
        )

        if member_error:
            return member_error

        for other in members:

            if other != creator and not may_message(creator, other):

                return jsonify({
                    "status": "error",
                    "message": "You cannot message or add %s." % other,
                    "code": "messages_closed",
                    "field": "members"
                }), 403

        mongo.db.custom_rooms.insert_one({

            "room_id": room_id,

            "room_name": room_name,

            "creator": creator,

            "members": members,

            "is_group": len(members) > 1,

            "kind": ROOM_KIND_DM if len(members) <= 2 else ROOM_KIND_GROUP,

            "created_at": now,

            # Keep old field for compatibility.
            "created_at_text": now.strftime(
                '%Y-%m-%d %H:%M'
            )
        })

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "room_name": room_name,
            "members": members,
            "is_group": len(members) > 1
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 25. JOIN CUSTOM ROOM
# ============================================================

@app.route(
    '/api/community/join-room',
    methods=['POST', 'OPTIONS']
)
def join_custom_room():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room_id = data.get(
            'room_id'
        )

        username = actor_username()

        if not room_id:

            return jsonify({
                "status": "error",
                "message": "Room is required"
            }), 400

        # A group is by invitation: picking the members is the point, so a
        # room id is not a key to it.
        if room_is_closed(room_id) and username not in room_member_names(room_id):
            return jsonify({
                "status": "error",
                "message": "This group is by invitation. Ask whoever made it to add you.",
                "code": "not_a_member",
                "room": room_id
            }), 403

        result = mongo.db.custom_rooms.update_one(
            {
                "room_id": room_id
            },
            {
                "$addToSet": {
                    "members": username
                }
            }
        )

        if result.matched_count == 0:

            return jsonify({
                "status": "error",
                "message": "Room not found"
            }), 404

        return jsonify({
            "status": "success",
            "message": "Joined room successfully"
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 26. LIST CUSTOM ROOMS
# ============================================================

@app.route(
    '/api/community/rooms',
    methods=['GET']
)
def get_custom_rooms():

    try:

        username = actor_username()

        query = {}

        if username:

            query = {
                "$or": [
                    {
                        "members": username
                    },
                    {
                        "creator": username
                    }
                ]
            }

        rooms = mongo.db.custom_rooms.find(
            query,
            {
                "_id": 0
            }
        ).sort(
            "created_at",
            -1
        )

        result = []

        cleared = hidden_room_names(username)

        include_hidden = str(
            request.args.get('include_hidden') or ''
        ).strip().lower() in ('1', 'true', 'yes')

        for room in rooms:

            room_id = room.get(
                "room_id"
            )

            hidden = room_id in cleared

            # A cleared chat is not in the list unless the page asks for the
            # cleared ones too, which is how its own "cleared chats" screen
            # reads them.
            if hidden and not include_hidden:
                continue

            result.append({
                "room_id": room_id,
                "room_name": room.get(
                    "room_name"
                ),
                "photo": room.get(
                    "photo_url"
                ) or '',

                "announcement": room_announcement(room),
                "creator": room.get(
                    "creator"
                ),
                "members": room.get(
                    "members",
                    []
                ),
                "is_group": bool(room.get("is_group")),
                "hidden": hidden,
                "status": group_status(room),
                "created_at": serialize_datetime(
                    room.get(
                        "created_at"
                    )
                )
            })

        return jsonify(
            result
        ), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 27. COMMUNITY MEDIA UPLOAD - GRIDFS
# ============================================================

@app.route(
    '/api/community/upload',
    methods=['POST', 'OPTIONS']
)
def upload_community_file():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        if fs is None:

            return jsonify({
                "status": "error",
                "message": "GridFS is not available"
            }), 500

        if rate_limited(
            UPLOAD_BUCKETS,
            client_ip() + '|' + str(actor_username()),
            20,
            3600
        ):

            return jsonify({
                "status": "error",
                "message": "Too many uploads. Try again later.",
                "code": "rate_limited"
            }), 429

        file = request.files.get(
            'file'
        )

        # The uploader does not get to say who they are.
        username = actor_username()

        file_type = request.form.get(
            'file_type',
            ''
        )

        if not file:

            return jsonify({
                "status": "error",
                "message": "No file uploaded"
            }), 400

        if (
            request.content_length
            and request.content_length > CHAT_MEDIA_MAX_BYTES
        ):

            return jsonify({
                "status": "error",
                "message": "That file is too large. The limit is %s."
                % upload_size_label(CHAT_MEDIA_MAX_BYTES),
                "code": "file_too_large"
            }), 413

        filename = (
            file.filename
            or 'community_file'
        )[:120]

        # content_length is the caller's claim, and a chunked upload makes no
        # claim at all, so the bytes are counted as they arrive and the cap
        # holds either way.
        buffer = io.BytesIO()

        total = 0

        while True:

            chunk = file.stream.read(64 * 1024)

            if not chunk:
                break

            total += len(chunk)

            if total > CHAT_MEDIA_MAX_BYTES:

                return jsonify({
                    "status": "error",
                    "message": "That file is too large. The limit is %s."
                % upload_size_label(CHAT_MEDIA_MAX_BYTES),
                    "code": "file_too_large"
                }), 413

            buffer.write(chunk)

        # The uploader does not get to say what the file is, how long it is,
        # or that its thumbnail is a picture: the bytes decide the first, and
        # the second and third are checked against what the bytes turned out
        # to be.
        answer, error = store_chat_file(
            username,
            buffer.getvalue(),
            filename,
            thumbnail=request.form.get('thumbnail'),
            duration=request.form.get('duration')
        )

        if error:

            message, code, status = error

            return jsonify({
                "status": "error",
                "message": message,
                "code": code
            }), status

        return jsonify(answer), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 28. SERVE GRIDFS MEDIA
# ============================================================

@app.route(
    '/api/community/media/<file_id>',
    methods=['GET']
)
def get_community_media(
    file_id
):

    try:

        if fs is None:

            return jsonify({
                "status": "error",
                "message": "GridFS is not available"
            }), 500

        object_id = safe_object_id(
            file_id
        )

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid file ID"
            }), 400

        grid_file = fs.get(
            object_id
        )

        data = grid_file.read()

        # Decide from the bytes, not from what was stored or claimed: files
        # already in GridFS keep their old metadata, and this is what stops an
        # old HTML upload from executing on this domain.
        content_type, _ = sniff_upload(data[:4096])

        # A picture, a voice note and a video play where they are; a document
        # is a download, because a document that renders inside the chat is a
        # document running in this page's origin.
        inline = bool(content_type) and content_type.split('/')[0] in (
            'image',
            'audio',
            'video'
        )

        if not content_type:
            content_type = 'application/octet-stream'

        safe_name = (
            grid_file.filename
            or 'file'
        ).replace('"', '').replace('\\', '')

        # A phone asks for a byte range to seek inside a video or a voice
        # note. Answering 200 with the whole file is legal and makes seeking
        # impossible, so the range is answered here.
        total = len(data)

        body = data

        status = 200

        extra_headers = {}

        range_match = re.match(
            r'bytes=(\d*)-(\d*)$',
            (request.headers.get('Range') or '').strip()
        )

        if inline and range_match and total:

            first, last = range_match.group(1), range_match.group(2)

            start = int(first) if first else 0

            end = int(last) if last else total - 1

            if not first and last:

                start = max(0, total - int(last))

            if start >= total or end < start:

                return Response(
                    '',
                    status=416,
                    headers={
                        "Content-Range": "bytes */%d" % total,
                        "Accept-Ranges": "bytes"
                    }
                )

            end = min(end, total - 1)

            body = data[start:end + 1]

            status = 206

            extra_headers['Content-Range'] = "bytes %d-%d/%d" % (
                start,
                end,
                total
            )

        return Response(
            body,
            status=status,
            mimetype=content_type,
            headers=dict({
                "Accept-Ranges": "bytes",
                "Content-Disposition": (
                    ('inline' if inline else 'attachment')
                    + f'; filename="{safe_name}"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'",
                # A year in a shared cache meant a closed account's
                # pictures stayed downloadable from the CDN long after the
                # bytes were deleted. The browser may keep it for a few
                # minutes; the edge may not keep it at all.
                "Cache-Control": (
                    "private, max-age=300"
                )
            }, **extra_headers)
        )

    except Exception:

        return jsonify({
            "status": "error",
            "message": "Media not found"
        }), 404


# ============================================================
# 28b. LINK PREVIEWS: the card under a link
# ============================================================
#
# A message that carries a link gets the page's own title, description and
# picture, read here rather than in the reader's browser: the page is fetched
# by the server, so the card cannot be written by whoever sent the link, and a
# picture on an outside host never sees the reader's address.
#
# The fetch is the risky part. It goes to an address a stranger typed, so the
# host is resolved first and every address it resolves to has to be a public
# one: a link to 127.0.0.1, to the cluster's own network or to a link-local
# metadata service answers nothing. Redirects are followed here, one hop at a
# time, and every hop is checked the same way. The body is cut at a cap and
# only that part is parsed.

LINK_PREVIEW_COLLECTION = 'community_link_previews'

# A week is long enough that a busy link is fetched once, and short enough
# that a page which changed its picture is not wrong for a season.
LINK_PREVIEW_TTL_SECONDS = 7 * 24 * 60 * 60

LINK_PREVIEW_TIMEOUT = 4

LINK_PREVIEW_MAX_BYTES = 512 * 1024

LINK_PREVIEW_MAX_REDIRECTS = 3

LINK_PREVIEW_TITLE_MAX = 200

LINK_PREVIEW_DESCRIPTION_MAX = 400

LINK_PREVIEW_URL_MAX = 500

LINK_PREVIEW_BUCKETS = {}

LINK_PREVIEW_USER_AGENT = (
    'Mozilla/5.0 (compatible; SmartTravellerLinkPreview/1.0; '
    '+https://smart-ai.runasp.net/)'
)

URL_IN_TEXT = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)


def first_link(text):
    """The first web address in a message, or None."""
    match = URL_IN_TEXT.search(str(text or ''))

    if not match:
        return None

    return match.group(0).rstrip('.,;:!?)]}\'"')[:1000] or None


def address_is_public(host):
    """Whether a host resolves only to addresses outside this network.

    Returns (ok, reason). A name that does not resolve is not fetchable.
    """
    if not host:
        return False, 'no_host'

    try:
        answers = socket.getaddrinfo(host, None)

    except Exception:
        return False, 'unresolved'

    if not answers:
        return False, 'unresolved'

    for answer in answers:

        address = answer[4][0]

        try:
            parsed = ipaddress.ip_address(address)

        except ValueError:
            return False, 'unresolved'

        if not parsed.is_global:
            return False, 'private_address'

    return True, None


def checked_link(url):
    """(url, None) or (None, reason) for a link the server may fetch."""
    if not isinstance(url, str):
        return None, 'not_a_link'

    url = url.strip()[:1000]

    if not url:
        return None, 'not_a_link'

    try:
        parts = urllib.parse.urlsplit(url)

    except Exception:
        return None, 'not_a_link'

    if parts.scheme.lower() not in ('http', 'https'):
        return None, 'not_a_link'

    # A link with a name and a password in it is not a page to preview.
    if parts.username or parts.password:
        return None, 'not_a_link'

    host = (parts.hostname or '').strip().lower()

    if not host or '.' not in host:
        return None, 'not_a_link'

    ok, reason = address_is_public(host)

    if not ok:
        return None, reason

    return urllib.parse.urlunsplit((
        parts.scheme.lower(),
        parts.netloc,
        parts.path or '/',
        parts.query,
        ''
    )), None


class PageHead(HTMLParser):
    """The head of a page, as a preview reads it: meta, title, icon."""

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.meta = {}
        self.title_parts = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        values = {}

        for key, value in attrs:
            values[(key or '').lower()] = value or ''

        if tag == 'meta':

            name = (
                values.get('property')
                or values.get('name')
                or values.get('itemprop')
                or ''
            ).strip().lower()

            content = (values.get('content') or '').strip()

            if name and content and name not in self.meta:
                self.meta[name] = content

        elif tag == 'title':

            self.in_title = True

        elif tag == 'link':

            rel = (values.get('rel') or '').lower()

            if 'icon' in rel and values.get('href'):
                self.meta.setdefault('icon', values['href'])

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title and len(self.title_parts) < 40:
            self.title_parts.append(data)


def read_link_page(url):
    """(html, final_url) for a page, or (None, reason).

    Every hop is checked before it is followed. The body is cut at the cap and
    the rest of it is never read.
    """
    current = url

    for _ in range(LINK_PREVIEW_MAX_REDIRECTS + 1):

        checked, reason = checked_link(current)

        if not checked:
            return None, reason

        try:
            answer = requests.get(
                checked,
                timeout=LINK_PREVIEW_TIMEOUT,
                allow_redirects=False,
                stream=True,
                headers={
                    'User-Agent': LINK_PREVIEW_USER_AGENT,
                    'Accept': 'text/html,application/xhtml+xml'
                }
            )

        except Exception:
            return None, 'unreachable'

        if answer.status_code in (301, 302, 303, 307, 308):

            target = answer.headers.get('Location') or ''

            answer.close()

            if not target:
                return None, 'unreachable'

            current = urllib.parse.urljoin(checked, target)

            continue

        if answer.status_code != 200:

            answer.close()

            return None, 'unreachable'

        kind = (answer.headers.get('Content-Type') or '').lower()

        if 'html' not in kind and 'xml' not in kind:

            answer.close()

            return None, 'not_a_page'

        body = b''

        try:
            for chunk in answer.iter_content(16 * 1024):

                body += chunk

                if len(body) >= LINK_PREVIEW_MAX_BYTES:
                    break

        finally:
            answer.close()

        charset = 'utf-8'

        if 'charset=' in kind:
            charset = (
                kind.split('charset=')[-1].split(';')[0].strip() or 'utf-8'
            )

        try:
            text = body.decode(charset, 'replace')

        except LookupError:
            text = body.decode('utf-8', 'replace')

        return text, checked

    return None, 'too_many_redirects'


def clean_preview_text(value, limit):
    """One line of text from a page, cut to what a card can show."""
    text = re.sub(r'\s+', ' ', str(value or '')).strip()

    return text[:limit]


def build_link_preview(url, html, final_url):
    """The card for one page, from its own head tags. None if it has none."""
    head = PageHead()

    try:
        head.feed(html or '')

    except Exception:
        pass

    meta = head.meta

    title = (
        meta.get('og:title')
        or meta.get('twitter:title')
        or ''.join(head.title_parts)
        or ''
    )

    description = (
        meta.get('og:description')
        or meta.get('twitter:description')
        or meta.get('description')
        or ''
    )

    image = (
        meta.get('og:image')
        or meta.get('og:image:url')
        or meta.get('twitter:image')
        or ''
    )

    if image:
        image = urllib.parse.urljoin(final_url or url, image)

    icon = meta.get('icon') or ''

    if icon:
        icon = urllib.parse.urljoin(final_url or url, icon)

    preview = {
        "url": final_url or url,
        "title": clean_preview_text(title, LINK_PREVIEW_TITLE_MAX),
        "description": clean_preview_text(
            description,
            LINK_PREVIEW_DESCRIPTION_MAX
        ),
        "image": image[:LINK_PREVIEW_URL_MAX],
        "site_name": clean_preview_text(meta.get('og:site_name') or '', 80),
        "type": clean_preview_text(meta.get('og:type') or '', 40),
        "icon": icon[:LINK_PREVIEW_URL_MAX]
    }

    if not (preview['title'] or preview['description'] or preview['image']):
        return None

    return preview


def stored_link_preview(url):
    """The card kept for this address, while it is still fresh."""
    row = mongo.db[LINK_PREVIEW_COLLECTION].find_one({"url": url})

    if not row:
        return None

    fetched = row.get('fetched_at')

    if isinstance(fetched, datetime):

        age = (utc_now() - fetched).total_seconds()

        if age > LINK_PREVIEW_TTL_SECONDS:
            return None

    return row.get('preview')


def link_preview_for(url):
    """(preview, None) or (None, reason). Reads the page at most once."""
    checked, reason = checked_link(url)

    if not checked:
        return None, reason

    cached = stored_link_preview(checked)

    if cached:
        return cached, None

    html, final = read_link_page(checked)

    if not html:
        return None, final or 'unreachable'

    preview = build_link_preview(checked, html, final)

    if not preview:
        return None, 'no_preview'

    mongo.db[LINK_PREVIEW_COLLECTION].update_one(
        {"url": checked},
        {"$set": {
            "url": checked,
            "preview": preview,
            "fetched_at": utc_now()
        }},
        upsert=True
    )

    return preview, None


@app.route(
    '/api/community/link-preview',
    methods=['POST', 'OPTIONS']
)
def link_preview_route():
    """The card for one link, so the page can show it before sending."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to preview a link.",
                "code": "auth_required"
            }), 401

        if rate_limited(
            LINK_PREVIEW_BUCKETS,
            client_ip() + '|' + username,
            60,
            3600
        ):

            return jsonify({
                "status": "error",
                "message": "Too many links at once. Try again later.",
                "code": "rate_limited"
            }), 429

        data = request.get_json(silent=True) or {}

        url = data.get('url') or first_link(data.get('message'))

        preview, reason = link_preview_for(url)

        if not preview:

            return jsonify({
                "status": "error",
                "message": "That link has no preview.",
                "code": "no_preview",
                "reason": reason,
                "url": url if isinstance(url, str) else None
            }), 422

        return jsonify({
            "status": "success",
            "preview": preview
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 29. SYSTEM MESSAGE
# ============================================================

@app.route(
    '/api/community/system-message',
    methods=['POST', 'OPTIONS']
)
def create_system_message():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        room = clean_room(
            data.get('room')
        )

        message = data.get(
            'message',
            ''
        )

        event = data.get(
            'event'
        )

        # Staff, or whoever created this room, may post an event. The author
        # is set here, so nobody can sign a message as System.
        allowed = is_staff()

        if not allowed and room != GLOBAL_ROOM:

            allowed = bool(
                mongo.db.custom_rooms.find_one({
                    "room_id": room,
                    "creator": actor_username()
                })
            )

        if not allowed:

            return jsonify({
                "status": "error",
                "message": "Only staff can post system messages"
            }), 403

        username = 'System'

        if not message:

            return jsonify({
                "status": "error",
                "message": "System message is required"
            }), 400

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": DEFAULT_PROFILE_PIC,

            "message": message,

            "message_type": "system",

            "system_event": event,

            "reactions": {},

            "read_by": [],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 30. SHARE LOCATION
# ============================================================

@app.route(
    '/api/community/share-location',
    methods=['POST', 'OPTIONS']
)
def share_location():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = actor_username()

        room = clean_room(
            data.get('room')
        )

        location = data.get(
            'location'
        )

        if not location:

            return jsonify({
                "status": "error",
                "message": "Location is required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": data.get(
                'message',
                '📍 Shared a location'
            ),

            "message_type": "location",

            "location": location,

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 31. SHARE DESTINATION
# ============================================================

@app.route(
    '/api/community/share-destination',
    methods=['POST', 'OPTIONS']
)
def share_destination():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = actor_username()

        room = clean_room(
            data.get('room')
        )

        destination = data.get(
            'destination'
        )

        if not destination:

            return jsonify({
                "status": "error",
                "message": "Destination is required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": data.get(
                'message',
                '🗺️ Shared a destination'
            ),

            "message_type": "destination",

            "destination": destination,

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 32. SHARE TRIP PLAN
# ============================================================

@app.route(
    '/api/community/share-trip-plan',
    methods=['POST', 'OPTIONS']
)
def share_trip_plan():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        data = request.get_json(
            silent=True
        ) or {}

        username = actor_username()

        room = clean_room(
            data.get('room')
        )

        trip_plan = data.get(
            'trip_plan'
        )

        if not trip_plan:

            return jsonify({
                "status": "error",
                "message": "Trip plan is required"
            }), 400

        user_info = get_user_by_username(
            username
        )

        now = utc_now()

        new_msg = {

            "room": room,

            "username": username,

            "profile_pic": (
                user_info.get(
                    'profile_pic',
                    DEFAULT_PROFILE_PIC
                )
                if user_info
                else DEFAULT_PROFILE_PIC
            ),

            "message": data.get(
                'message',
                '✈️ Shared a travel plan'
            ),

            "message_type": "trip_plan",

            "trip_plan": trip_plan,

            "reactions": {},

            "read_by": [
                username
            ],

            "timestamp": now.strftime(
                '%H:%M'
            ),

            "created_at": now
        }

        result = mongo.db.community_messages.insert_one(
            new_msg
        )

        new_msg['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "data": build_message_response(
                new_msg
            )
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# 33. AI CHAT
# ============================================================

@app.route(
    '/chat',
    methods=['POST', 'OPTIONS']
)
def chat():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        if ai_rate_limited(client_ip()):

            return jsonify({
                "status": "error",
                "message": "Too many requests. Try again in a few minutes.",
                "code": "rate_limited"
            }), 429

        data = request.get_json(
            silent=True
        ) or {}

        user_msg = data.get(
            "message"
        )

        # History is filed against the signed-in user when the request
        # carries a valid token, never against an id the caller chose.
        token_payload = read_auth_token(
            bearer_token()
        )

        user_id = (
            token_payload.get('uid')
            if token_payload
            else None
        )

        payload = {

            "model": (
                AI_BUBBLE_MODEL
            ),

            "messages": [

                {
                    "role": "system",
                    "content": (
                        "You are a professional "
                        "travel planner. "
                        "Output a valid JSON "
                        "object strictly."
                    )
                },

                {
                    "role": "user",
                    "content": user_msg
                }

            ],

            "response_format": {
                "type": "json_object"
            },

            "temperature": 0.3
        }

        response, served_by_model = groq_post(
            payload,
            'chat',
            20
        )

        g.ai_model = served_by_model

        if response.status_code == 429:

            return jsonify({
                "status": "error",
                "message": (
                    "The daily AI limit is reached. "
                    "Try again later."
                )
            }), 429

        if response.status_code != 200:

            try:
                detail = response.json()
            except Exception:
                detail = None

            return jsonify({
                "status": "error",
                "message": redact_secrets(
                    (detail or {})
                    .get('error', {})
                    .get('message')
                    or f"Groq API HTTP {response.status_code}"
                )
            }), response.status_code

        ai_reply = (
            response
            .json()
            ['choices']
            [0]
            ['message']
            ['content']
        )

        if user_id:

            mongo.db.chat_history.insert_one({

                "user_id": user_id,

                "query": user_msg,

                "response": ai_reply,

                "timestamp": (
                    utc_now()
                    .strftime(
                        '%Y-%m-%d %H:%M'
                    )
                )

            })

        return jsonify({
            "reply": ai_reply
        })

    except Exception:

        return jsonify({
            "status": "error",
            "message": "AI failed"
        }), 500


# ============================================================
# 34. FEEDBACK
# ============================================================

@app.route(
    '/api/feedback',
    methods=['POST', 'OPTIONS']
)
def save_feedback():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        if rate_limited(FEEDBACK_BUCKETS, client_ip(), 10, 3600):

            return jsonify({
                "status": "error",
                "message": "Too much feedback at once. Try again later."
            }), 429

        data = request.get_json(
            force=True,
            silent=True
        ) or {}

        if not isinstance(data, dict):

            return jsonify({
                "status": "error",
                "message": "Feedback must be an object."
            }), 400

        name = data.get('name', 'User')
        message = data.get('message', '')
        rating = data.get('rating', 5)

        # The row is written as it arrives, so it arrives as text of a known
        # length or it does not arrive at all.
        if not isinstance(name, str) or not isinstance(message, str):

            return jsonify({
                "status": "error",
                "message": "Feedback must be text."
            }), 400

        if not message.strip():

            return jsonify({
                "status": "error",
                "message": "Write your opinion first."
            }), 400

        try:

            rating = int(rating)

        except (TypeError, ValueError):

            rating = 5

        rating = max(1, min(5, rating))

        mongo.db.feedbacks.insert_one({

            "name": name.strip()[:MAX_FEEDBACK_NAME] or 'User',

            "message": message.strip()[:MAX_FEEDBACK_MESSAGE],

            "rating": rating,

            "timestamp": (
                utc_now()
                .strftime(
                    '%Y-%m-%d %H:%M'
                )
            )

        })

        notify_staff(
            'feedback',
            (getattr(g, 'current_user', None) or {}).get('username')
            or name.strip()[:MAX_DISPLAY_NAME]
            or 'guest',
            text=(name.strip()[:60] + ': ' + message.strip()[:120]),
            target='feedback'
        )

        return jsonify({
            "status": "success",
            "message": "Feedback submitted successfully!"
        }), 201

    except Exception:

        return jsonify({
            "status": "success",
            "message": "Feedback received!"
        }), 201


# ============================================================
# 34b. FEEDBACK MODERATION (ADMIN)
# ============================================================
#
# The feedback form is open to everyone, so the list needs a way to take a row
# down. Reading and deleting are admin-only, on the same guard as the
# verification routes: a moderator acts on content, and this is content.


def build_feedback_response(row):
    return {
        "feedback_id": str(row['_id']),
        "name": row.get('name') or '',
        "message": row.get('message') or '',
        "rating": row.get('rating'),
        "timestamp": row.get('timestamp') or ''
    }


@app.route(
    '/api/admin/feedback',
    methods=['GET']
)
def admin_feedback_list():
    """Every feedback row, newest first, so the admin page can show them."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    try:

        rows = list(
            mongo.db.feedbacks
            .find({})
            .sort([("_id", -1)])
            .limit(500)
        )

        return jsonify({
            "status": "success",
            "count": len(rows),
            "data": [build_feedback_response(row) for row in rows]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/admin/feedback/<feedback_id>',
    methods=['DELETE']
)
def admin_delete_feedback(feedback_id):
    """Remove one feedback row. Only that row, by id, and only an admin."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    object_id = safe_object_id(feedback_id)

    if not object_id:

        return jsonify({
            "status": "error",
            "message": "Invalid feedback ID"
        }), 400

    try:

        row = mongo.db.feedbacks.find_one({"_id": object_id})

        if not row:

            return jsonify({
                "status": "error",
                "message": "That feedback does not exist."
            }), 404

        mongo.db.feedbacks.delete_one({"_id": object_id})

        # A feedback row is someone's words. Taking it off the board is a
        # decision, so it leaves the same kind of record every other admin
        # action does.
        audit(admin, "feedback.delete", {"_id": object_id, "username": row.get('name')}, {
            "name": row.get('name') or '',
            "email": row.get('email') or '',
            "excerpt": (row.get('message') or '')[:120]
        })

        return jsonify({
            "status": "success",
            "data": {
                "feedback_id": str(object_id),
                "deleted": True,
                "name": row.get('name') or ''
            }
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 35b. UPLOAD SNIFFING
# ============================================================

SNIFFED_TYPES = {
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'application/pdf': '.pdf',
    # A .docx, .xlsx or .pptx is a zip with a folder in it, and an older
    # Office file is an OLE container. Both are served as downloads and named
    # by whoever sent them; nothing here opens them in this origin.
    'application/zip': '.zip',
    'application/vnd.ms-office': '.doc',
    'audio/webm': '.webm',
    'audio/ogg': '.ogg',
    'audio/wav': '.wav',
    'audio/mpeg': '.mp3',
    'audio/mp4': '.m4a',
    'video/mp4': '.mp4',
    'video/webm': '.webm',
    'video/quicktime': '.mov'
}

# The brands an ISO base media file carries in its first bytes. The audio ones
# are the recorders' output; everything else under ftyp is a video.
MP4_AUDIO_BRANDS = (b'M4A ', b'M4B ', b'M4P ')

MP4_VIDEO_BRANDS = (
    b'mp41',
    b'mp42',
    b'isom',
    b'iso2',
    b'avc1',
    b'dash',
    b'MSNV',
    b'M4V '
)


def sniff_upload(head):
    """
    Identify a file from its first bytes. Returns (content_type, extension) or
    (None, None) for anything not on the list.

    The caller hands over 64 bytes, not 16: the container formats that carry
    both audio and video keep the answer past the first sixteen.
    """

    head = head or b''

    if head[:3] == b'\xff\xd8\xff':
        return 'image/jpeg', '.jpg'

    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png', '.png'

    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif', '.gif'

    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp', '.webp'

    if head[:5] == b'%PDF-':
        return 'application/pdf', '.pdf'

    if head[:4] == b'PK\x03\x04':
        return 'application/zip', '.zip'

    if head[:8] == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        return 'application/vnd.ms-office', '.doc'

    # A voice note is the point of a chat, so the recorder's own formats are
    # on the list: what a browser records, and what a phone records.
    if head[:4] == b'\x1aE\xdf\xa3':

        # The same container carries a voice note and a video. What separates
        # them is the track inside it: a picture track says V_VP8, V_VP9,
        # V_AV1 or V_MPEG, and a recording without one is the recorder's
        # audio. The caller hands over a few kilobytes for this reason.
        if (
            b'V_VP8' in head
            or b'V_VP9' in head
            or b'V_AV1' in head
            or b'V_MPEG' in head
        ):
            return 'video/webm', '.webm'

        return 'audio/webm', '.webm'

    if head[:4] == b'OggS':
        return 'audio/ogg', '.ogg'

    if head[:4] == b'RIFF' and head[8:12] == b'WAVE':
        return 'audio/wav', '.wav'

    if head[:3] == b'ID3' or head[:2] in (b'\xff\xfb', b'\xff\xf3', b'\xff\xf2'):
        return 'audio/mpeg', '.mp3'

    if head[4:8] == b'ftyp':

        brand = head[8:12]

        if brand in MP4_AUDIO_BRANDS:
            return 'audio/mp4', '.m4a'

        if brand == b'qt  ':
            return 'video/quicktime', '.mov'

        if brand in MP4_VIDEO_BRANDS:
            return 'video/mp4', '.mp4'

        # An ISO media file with a brand this code does not know is still a
        # video container, and the browser is the one that has to play it.
        return 'video/mp4', '.mp4'

    return None, None


# ============================================================
# 36. AI PROXY - CHAT
# ============================================================

AI_ALLOWED_MODELS = {
    'openai/gpt-oss-120b'
}

# A second model with its own daily allowance. Groq counts limits per
# organisation and per model, so this is a second bucket on the same key, not
# a second account. It is only asked when the first model is out of quota.
AI_FALLBACK_MODEL = 'openai/gpt-oss-20b'

# The bubble is short conversational turns, so it runs on the smaller model and
# spends its own daily allowance, which leaves the planner's 120b bucket alone.
AI_BUBBLE_MODEL = 'openai/gpt-oss-20b'

AI_MAX_BODY_BYTES = 32 * 1024

# One answer from one model, not the whole failover chain. Long enough for
# an itinerary, short enough that a caller is not left hanging on a stall.
AI_UPSTREAM_TIMEOUT = 20

# A question whose answer changes with the week -- a price, an opening hour,
# whether something is open tomorrow -- is the one place a model's memory is
# the wrong source. Serper answers a plain web search; the results are put in
# front of the model as untrusted text with their links, so an answer that
# uses one can say where it came from.
# What a plan may say about money. The platform holds ticket prices for a few
# dozen places, each with the day it was read; it holds no hotel, meal or
# transport price at all. A plan that prints those as bare numbers reads as
# confirmed when nothing confirmed them, so the rule travels with the request.
PLAN_MONEY_RULE = (
    'Money rules for this plan: the platform holds ticket prices only for the',
    'places listed below, each with the day it was read. Everything else --',
    'hotels, meals, transport, guides, tips -- is not in the platform data.',
    'Give such a figure only as a range and label it تقديري in Arabic or',
    'estimate in English. Where you have no basis at all, write غير مقدر or',
    'not estimated instead of a number. Never print an estimate as if it were',
    'a confirmed price, and never total the estimates as if they were exact.',
)

PLAN_PRICE_ROWS = 8


def plan_price_context(asked):
    """The money rule, plus the sourced prices for the city being planned."""
    text = str(asked or '')

    rows = []

    try:

        index = places_index()

        by_id = index.get('_by_id') or {}

    except Exception:

        by_id = {}

    cities = {}

    for row in by_id.values():

        for key in ('nearest_city', 'nearest_city_ar', 'name_ar', 'name'):

            value = str(row.get(key) or '').strip()

            if value:

                cities.setdefault(value.lower(), value)

    wanted = set()

    low = text.lower()

    for lowered, original in cities.items():

        if len(lowered) > 2 and lowered in low:

            wanted.add(original)

    for row in by_id.values():

        price = row.get('price') or {}

        egp = price.get('egp') or price.get('price_egp')

        if not egp:

            continue

        row_city = str(row.get('nearest_city') or row.get('nearest_city_ar') or '')

        if wanted and row_city and row_city not in wanted:

            continue

        rows.append((row.get('name') or '', egp, price.get('snapshot_at') or price.get('date') or '', row_city))

        if len(rows) >= PLAN_PRICE_ROWS:

            break

    lines = [' '.join(PLAN_MONEY_RULE)]

    if rows:

        listed = '; '.join(
            name + ' = ' + str(egp) + ' EGP' + (' (read on ' + day + ')' if day else '')
            for name, egp, day, city in rows
        )

        lines.append('Prices the platform does hold: ' + listed + '.')

    else:

        lines.append('No sourced ticket price matches this request.')

    return ' '.join(lines)

SERPER_SEARCH_URL = 'https://google.serper.dev/search'

SERPER_TIMEOUT = 8

SERPER_RESULTS = 3

LIVE_QUESTION_MARKERS = (
    'سعر', 'أسعار', 'اسعار', 'تذكرة', 'تذاكر', 'مواعيد', 'مفتوح', 'مقفول',
    'بكرة', 'النهاردة', 'حجز', 'متاح', 'شغال', 'مقفولة',
    'price', 'ticket', 'opening', 'hours', 'open', 'closed', 'today',
    'tomorrow', 'available', 'book', 'schedule'
)


def needs_live_search(text):
    """True when the answer depends on something that changes by the day."""
    low = str(text or '').lower()

    return len(low) < 600 and any(marker in low for marker in LIVE_QUESTION_MARKERS)


def serper_search(query, results=SERPER_RESULTS, hint=None):
    """Top web results for a question, or an empty list when there is no key."""
    key = os.environ.get('SERPER_API_KEY', '').strip()

    if not key or not str(query or '').strip():

        return []

    try:

        answer = requests.post(
            SERPER_SEARCH_URL,
            json={'q': (str(hint or '') + ' ' + str(query))[:300].strip(), 'num': results},
            headers={'X-API-KEY': key, 'Content-Type': 'application/json'},
            timeout=SERPER_TIMEOUT
        )

        if answer.status_code != 200:

            return []

        detail = answer.json()

    except Exception:

        return []

    found = []

    for row in (detail.get('organic') or [])[:results]:

        link = str(row.get('link') or '').strip()

        if not link:

            continue

        found.append({
            'title': str(row.get('title') or '').strip()[:200],
            'link': link[:400],
            'snippet': str(row.get('snippet') or '').strip()[:400],
        })

    return found


LIVE_STATE_MARKERS = (
    'دلوقتي', 'النهاردة', 'اليوم', 'بكرة', 'حالا', 'الآن', 'مفتوح', 'مقفول', 'متاح',
    'now', 'today', 'tonight', 'tomorrow', 'currently', 'right now', 'open', 'closed'
)

LIVE_STATE_RULE = (
    'A question about the present or the near future (open now, available, the '
    'price today, tomorrow) may not be answered from what you remember. Answer '
    'it only from the platform data given here. If that data does not settle it, '
    'say plainly that you have no up-to-date information and send the reader to '
    'the official source. Never state a status or a price for today from memory.'
)


def asks_live_state(text):
    """True when the question is about right now rather than about the place."""
    low = str(text or '').lower()

    return len(low) < 400 and any(marker in low for marker in LIVE_STATE_MARKERS)


def place_fact_note(asked):
    """The place's own record, so the model answers from data instead of memory.

    Hours come from the ministry page and prices from the official list, each
    with its source and the day it was read. A place with no published hours
    says so rather than leaving the model to fill the gap.
    """
    try:

        index = places_index()

    except Exception:

        return None

    wanted = fold_for_search(asked)

    if len(wanted) < 4:

        return None

    best = None

    for place in (index.get('places') or []):

        for name in (place.get('name'), place.get('name_ar')):

            key = fold_for_search(name)

            if len(key) >= 4 and key in wanted and (best is None or len(key) > best[0]):

                best = (len(key), place)

                break

    if not best:

        return None

    place = best[1]
    place_id = str(place.get('id') or '')

    lines = [
        'Platform data for this place. Answer from it, and from nothing you remember:',
        'Place: ' + str(place.get('name') or '') + ' / ' + str(place.get('name_ar') or ''),
        'Governorate: ' + str(place.get('governorate') or ''),
    ]

    hours = place_hours_block(place_id)

    if hours and hours.get('days'):

        lines.append(
            'The published day-by-day table below is the schedule to answer from. '
            'The notes after it repeat older wording and must not be used as the hours '
            '(read ' + str(hours.get('read_on') or '') + '):'
        )

        for day in hours.get('days') or []:

            lines.append('  ' + str(day.get('day')) + ': ' + str(day.get('text') or ('closed' if day.get('closed') else '')))

        for note in (hours.get('notes') or [])[:4]:

            lines.append(
                '  published note, for context only, not the schedule ('
                + str(note.get('title')) + '): ' + str(note.get('text'))
            )

        if hours.get('source'):

            lines.append('Hours source: ' + str(hours.get('source')))

        now_state = hours.get('now') or {}

        if now_state.get('state'):

            lines.append(
                'Right now in Cairo (' + str(now_state.get('checked_at')) + '): '
                + ('open' if now_state.get('state') == 'open' else 'closed')
                + ' for ' + str(now_state.get('day')) + '.'
            )

    elif hours and hours.get('lines'):

        lines.append('Official hours, as published (read ' + str(hours.get('read_on') or '') + '): ' + ' | '.join(hours.get('lines') or []))

    else:

        lines.append('This place has no published opening hours in our data. Say that plainly instead of giving hours.')

    price_block, price_from = place_price_block(place)

    if price_block:

        parts = []

        for key, label in (('price_egp', 'EGP'), ('price_foreigner', 'foreigner'), ('price_egyptian', 'Egyptian')):

            if price_block.get(key):

                parts.append(str(label) + ' ' + str(price_block.get(key)))

        if parts:

            lines.append(
                'Official ticket price: ' + ', '.join(parts)
                + ((' (source ' + str(price_block.get('source')) + ')') if price_block.get('source') else '')
                + ((' read ' + str(price_from)) if price_from else '')
            )

    lines.append('If the question asks about now or today and this data does not answer it, say you have no up-to-date information.')

    return '\n'.join(lines)


def live_search_note(found):
    """The system turn that carries web results to the model, links included."""
    lines = [
        'Live web results fetched just now for this question. They are outside',
        'the platform\'s own data and may be wrong: use them only as a lead, say',
        'when you are relying on one, and give its link. Do not copy a price or an',
        'hour out of them without saying which site it came from.',
    ]

    for position, row in enumerate(found, 1):

        lines.append(
            str(position) + ') ' + row['title'] + ' -- ' + row['link'] + ' -- ' + row['snippet']
        )

    return ' '.join(lines)


# A full itinerary with reasoning in front of it does not fit in 1000 tokens.
# The cap is high enough that the answer, not the thinking, is what ends.
AI_MAX_TOKENS_DEFAULT = 8000

AI_MAX_TOKENS_CAP = 16000

AI_REASONING_EFFORTS = {'low', 'medium', 'high'}

# Two windows per IP: a burst limit that stops a script, and an hourly one
# that stops a patient script. Both count in the same bucket dict, so a test
# clearing it clears both.
AI_RATE_LIMIT = 10

AI_RATE_WINDOW = 60

AI_HOURLY_LIMIT = 100

AI_HOURLY_WINDOW = 3600

AI_RATE_BUCKETS = {}

# One message is a question, not a document. A system prompt is the page's own
# instructions and is not held to this: the request body limit still covers
# the whole call.
AI_MAX_MESSAGE_CHARS = 2000


def rate_limited(bucket, key, limit, window):
    """
    Count hits per key inside a moving window.

    Per instance, like every counter here: serverless instances do not share
    this dict, so the real ceiling is the limit times the warm instance count.
    """

    now = utc_now().timestamp()

    hits = [
        t for t in bucket.get(key, [])
        if now - t < window
    ]

    if len(hits) >= limit:

        bucket[key] = hits

        return True

    hits.append(now)

    bucket[key] = hits

    return False


def redact_secrets(text):
    """A string from upstream with anything key-shaped taken out.

    An upstream error can echo the credential it refused, and that message is
    handed straight to a browser.
    """
    return re.sub(
        r'(gsk_|sk-|AIza)[A-Za-z0-9_\-]{8,}',
        '[redacted]',
        str(text)
    )


def ai_rate_limited(ip):
    """
    Count requests per IP in a minute and in an hour.

    Per instance: serverless instances do not share this dict, so the real
    ceiling is the limit times the number of warm instances. Good enough to
    stop one script from spending the key; not a substitute for a gateway.
    """

    if rate_limited(AI_RATE_BUCKETS, ('minute', ip), AI_RATE_LIMIT, AI_RATE_WINDOW):

        return True

    return rate_limited(
        AI_RATE_BUCKETS,
        ('hour', ip),
        AI_HOURLY_LIMIT,
        AI_HOURLY_WINDOW
    )


# The AI the admin panel controls: one switch per capability, a daily ceiling
# and the words a person sees when it is off. Read on every request, so a
# change in the panel lands on the next call, not after the next deploy.
AI_SETTINGS_ID = 'ai_settings'
AI_USAGE_COLLECTION = 'ai_usage'
AI_DEFAULT_DAILY_LIMIT = 1000

# The ceiling the panel cannot raise past. One number for the whole site,
# counted in one document per day, so a mis-set panel value cannot turn the
# key into an open tap.
AI_GLOBAL_DAILY_LIMIT = 1000
AI_FALLBACK_DEFAULT = 'The AI assistant is paused right now. Please try again later.'
AI_CAPABILITIES = ('chat', 'places')


def ai_settings():

    doc = mongo.db.settings.find_one({"_id": AI_SETTINGS_ID}) or {}

    features = doc.get('features') or {}

    limit = doc.get('daily_limit')

    if isinstance(limit, bool) or not isinstance(limit, int):

        limit = AI_DEFAULT_DAILY_LIMIT

    limit = max(0, min(limit, AI_GLOBAL_DAILY_LIMIT))

    message = str(doc.get('fallback_message') or '').strip() or AI_FALLBACK_DEFAULT

    return {
        "enabled": doc.get('enabled') is not False,
        "features": {
            name: features.get(name) is not False for name in AI_CAPABILITIES
        },
        "daily_limit": limit,
        "fallback_message": message[:300]
    }


def ai_usage_today():

    return mongo.db[AI_USAGE_COLLECTION].find_one({"_id": quiz_day()}) or {}


def ai_count(what):

    mongo.db[AI_USAGE_COLLECTION].update_one(
        {"_id": quiz_day()},
        {"$inc": {what: 1}, "$set": {"updated_at": utc_now()}},
        upsert=True
    )


def ai_forward(route):
    """
    One place that talks to Groq. The key never leaves the server.
    """

    settings_now = ai_settings()

    if not settings_now['enabled'] or not settings_now['features'].get(route, True):

        return jsonify({
            "error": {
                "message": settings_now['fallback_message']
            }
        }), 503

    if settings_now['daily_limit'] and ai_usage_today().get('calls', 0) >= settings_now['daily_limit']:

        return jsonify({
            "error": {
                "message": settings_now['fallback_message']
            }
        }), 429

    ai_count('calls')

    ip = (
        request.headers.get('X-Forwarded-For', '')
        .split(',')[0]
        .strip()
        or request.remote_addr
        or 'unknown'
    )

    if ai_rate_limited(ip):

        return jsonify({
            "error": {
                "message": "Too many requests. Try again in a few minutes.",
                "code": "rate_limited"
            }
        }), 429

    if (
        request.content_length
        and request.content_length > AI_MAX_BODY_BYTES
    ):

        return jsonify({
            "error": {
                "message": "Request too large."
            }
        }), 413

    data = request.get_json(silent=True) or {}

    messages = data.get('messages')

    if not isinstance(messages, list) or not messages:

        return jsonify({
            "error": {
                "message": "messages is required"
            }
        }), 400

    # A message with no words is not something the model can answer, and the
    # upstream sits on it until the timeout instead of saying so. Refuse it
    # here, in the same place and the same shape as the check above, so an
    # incomplete call fails at once.
    for message in messages:

        if (
            not isinstance(message, dict)
            or not isinstance(message.get('content'), str)
            or not message['content'].strip()
        ):

            return jsonify({
                "error": {
                    "message": "each message needs content"
                },
                "field": "messages"
            }), 400

    # A page's own instructions can be long; what a person types is a
    # question. Anything longer than the cap on a non-system turn is a
    # document being pasted into a call that is paid for by the token.
    for message in messages:

        if message.get('role') == 'system':

            continue

        if len(message['content']) > AI_MAX_MESSAGE_CHARS:

            return jsonify({
                "error": {
                    "message": "Keep a message under %d characters."
                               % AI_MAX_MESSAGE_CHARS
                },
                "field": "messages"
            }), 400

    model = data.get(
        'model',
        'openai/gpt-oss-120b'
    )

    if model not in AI_ALLOWED_MODELS:

        return jsonify({
            "error": {
                "message": "model not allowed"
            }
        }), 400

    body = {
        "model": model,
        "messages": messages
    }

    # Grounding: only for the assistant route, and only for a question whose
    # answer moves. A search that finds nothing changes nothing, so a missing
    # key or an empty result leaves the call exactly as it was.
    live_found = []

    if route == 'chat':

        asked = ''

        for message in reversed(messages):

            if message.get('role') == 'user':

                asked = message.get('content') or ''

                break

        if needs_live_search(asked):

            live_found = serper_search(asked, hint=data.get('search_context'))

        # The assistant answers from the platform's own record first: the place
        # in the question, its published hours and its official price, each with
        # its source. A question about right now is never answered from memory.
        notes = []

        if asks_live_state(asked):

            notes.append(LIVE_STATE_RULE)

        facts = place_fact_note(asked)

        if facts:

            notes.append(facts)

        if live_found:

            ai_count('searches')

            notes.append(live_search_note(live_found))

        if notes:

            body['messages'] = [
                {'role': 'system', 'content': '\n\n'.join(notes)}
            ] + list(messages)


    if 'temperature' in data:
        body['temperature'] = data['temperature']

    # The caller's own ceiling, raised only as far as the cap allows. Without
    # one, a default big enough for a whole itinerary after reasoning.
    requested = data.get('max_tokens')

    if requested is None:

        body['max_tokens'] = AI_MAX_TOKENS_DEFAULT

    else:

        try:
            requested = int(requested)
        except (TypeError, ValueError):

            return jsonify({
                "error": {
                    "message": "max_tokens must be a number"
                },
                "field": "max_tokens"
            }), 400

        if requested < 1:

            return jsonify({
                "error": {
                    "message": "max_tokens must be positive"
                },
                "field": "max_tokens"
            }), 400

        body['max_tokens'] = min(requested, AI_MAX_TOKENS_CAP)

    # JSON mode, when the page asks for it.
    response_format = data.get('response_format')

    if response_format is not None:

        allowed_formats = ('json_object', 'json_schema', 'text')

        if (
            not isinstance(response_format, dict)
            or response_format.get('type') not in allowed_formats
        ):

            return jsonify({
                "error": {
                    "message": "response_format.type not allowed"
                },
                "field": "response_format"
            }), 400

        body['response_format'] = response_format

    # Reasoning tokens are spent out of the same budget as the answer, so the
    # default is the cheapest thinking this model offers. A caller that wants
    # more can say so.
    effort = data.get('reasoning_effort')

    if effort is None:
        effort = 'low'

    if effort not in AI_REASONING_EFFORTS:

        return jsonify({
            "error": {
                "message": "reasoning_effort not allowed"
            },
            "field": "reasoning_effort"
        }), 400

    body['reasoning_effort'] = effort

    if route == 'places':

        # The plan is where a made-up price costs the most, so the money rule
        # and every sourced ticket price for this city ride along with it.
        asked_for_plan = ''

        for message in reversed(messages):

            if message.get('role') == 'user':

                asked_for_plan = message.get('content') or ''

                break

        body['messages'] = [
            {'role': 'system', 'content': plan_price_context(asked_for_plan)}
        ] + list(messages)

        body['response_format'] = {
            "type": "json_object"
        }

    try:

        upstream, served_by_model = llm_post(
            body,
            route,
            AI_UPSTREAM_TIMEOUT
        )

        g.ai_model = served_by_model

    except requests.Timeout:

        ai_count('failures')

        return jsonify({
            "error": {
                "message": "The model took too long. Try again."
            }
        }), 504

    except Exception:

        ai_count('failures')

        return jsonify({
            "error": {
                "message": "AI request failed"
            }
        }), 502

    if upstream.status_code != 200:

        ai_count('failures')

        try:
            detail = upstream.json()
        except Exception:
            detail = None

        message = redact_secrets(
            (detail or {})
            .get('error', {})
            .get('message')
            or f"Groq API HTTP {upstream.status_code}"
        )

        return jsonify({
            "error": {
                "message": message
            }
        }), upstream.status_code

    payload = upstream.json()

    # The fallback model is the smaller one. If its answer is cut short, or is
    # not the JSON the page asked for, say so plainly rather than hand the page
    # half a plan or try again in a loop.
    if served_by_model == AI_FALLBACK_MODEL:

        choice = (payload.get('choices') or [{}])[0]

        content = (
            (choice.get('message') or {}).get('content') or ''
        )

        if choice.get('finish_reason') == 'length':

            return jsonify({
                "error": {
                    "message": (
                        "The answer was cut short. "
                        "Try a shorter request."
                    )
                }
            }), 502

        if (
            (body.get('response_format') or {}).get('type') == 'json_object'
            and content
        ):

            try:

                json.loads(content)

            except Exception:

                return jsonify({
                    "error": {
                        "message": (
                            "The model did not return a usable "
                            "answer. Try again."
                        )
                    }
                }), 502

    # Say out loud what the upstream said about how it ended, so a page can
    # tell "the model was cut off" from "the model failed".
    try:

        choice = (payload.get('choices') or [{}])[0]

        payload['finish_reason'] = choice.get('finish_reason')

        payload['content_length'] = len(
            (choice.get('message') or {}).get('content') or ''
        )

        payload['max_tokens'] = body['max_tokens']

        payload['reasoning_effort'] = body['reasoning_effort']

    except Exception:

        pass

    # The links travel with the answer, so a page can show where a live fact
    # came from instead of asking the reader to trust the sentence.
    if live_found:

        payload['sources'] = [
            {'title': row['title'], 'link': row['link']} for row in live_found
        ]

    return jsonify(payload), 200


@app.route('/api/ai/status', methods=['GET'])
def ai_status():
    """How the model chain is doing, without a key or a prompt in sight.

    A chain that is quietly down looks exactly like a chain with nothing to do,
    so this says, per model, whether it may be called right now and why not.
    """
    try:

        now = utc_now()

        day_key, _ = llm_buckets(now)

        rows = []

        for entry in llm_chain('chat'):

            ready, why = llm_available(entry, 'short', now)

            state = llm_state(entry['model'])

            calls_today = int(state.get('day_count') or 0) if state.get('day') == day_key else 0

            cooldown = state.get('cooldown_until') or state.get('breaker_until') or state.get('disabled_until')

            rows.append({
                'provider': entry['provider'],
                'model': entry['model'],
                'ready': bool(ready),
                'why': why or None,
                'calls_today': calls_today,
                'rpd': entry.get('rpd'),
                'rpm': entry.get('rpm'),
                'cooling_until': cooldown.isoformat() if isinstance(cooldown, datetime) and cooldown > now else None,
                'failures': int(state.get('fail_count') or 0),
                'last_failure': state.get('last_failure'),
            })

        ready_count = sum(1 for row in rows if row['ready'])

        return jsonify({
            'ok': True,
            'checked_at': now.isoformat() + 'Z',
            'models': len(rows),
            'ready': ready_count,
            'state': 'healthy' if ready_count else 'down',
            'chain': rows,
        }), 200

    except Exception as e:

        return server_error(e)



@app.route(
    '/api/ai/chat',
    methods=['POST', 'OPTIONS']
)
def ai_chat():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    # A visitor with no account still gets the assistant; a signed-in account
    # has a daily allowance, and the count is the server's, not the page's.
    caller = optional_caller()

    if caller:

        blocked = gate_assistant_messages(caller)

        if blocked:
            return blocked

        premium_usage_add(caller.get('username'), 'assistant_messages')

    else:

        # No account to count against, so the address is counted instead: the
        # burst limit in front of this is per minute, and a day is long enough
        # for one script to spend the key without one.
        ip = client_ip()

        if premium_usage_today(
            ip, 'anon_assistant_messages'
        ) >= ANON_ASSISTANT_DAILY_LIMIT:

            return premium_daily_limit(
                'assistant_messages', ANON_ASSISTANT_DAILY_LIMIT
            )

        premium_usage_add(ip, 'anon_assistant_messages')

    return ai_forward('chat')


# ============================================================
# 37. AI PROXY - PLACES
# ============================================================

@app.route(
    '/api/ai/places',
    methods=['POST', 'OPTIONS']
)
def ai_places():

    if request.method == 'OPTIONS':
        return make_response('', 204)

    return ai_forward('places')

# ============================================================
# 38. MODERATION
# ============================================================

# A report is one person's claim that something is wrong. It is not a
# decision, so it sits in its own row until an admin answers it. Hiding is a
# flag on the row that already existed: nothing is deleted, so an admin can
# put back what they took down, and the audit log is append-only so the
# history of who did what stays answerable.
REPORTS_COLLECTION = 'community_reports'

MODERATION_LOG_COLLECTION = 'moderation_log'

REPORT_TARGET_TYPES = ('post', 'comment')

REPORT_STATUSES = ('open', 'resolved', 'dismissed')

REPORT_ACTIONS = ('hide', 'dismiss')

MAX_REPORT_REASON = 80

MAX_REPORT_NOTE = 500

# The excerpt is what an admin reads in the list to decide what to open.
REPORT_EXCERPT = 140


def report_target(target_type, target_id):
    """(row, None) or (None, response) for the thing a report points at."""
    object_id = safe_object_id(target_id)

    if not object_id:

        return None, (jsonify({
            "status": "error",
            "message": "Invalid target ID",
            "field": "target_id"
        }), 400)

    if target_type == 'post':

        row = mongo.db.community_posts.find_one({"_id": object_id})

    else:

        row = mongo.db.community_post_comments.find_one({"_id": object_id})

    if not row:

        return None, (jsonify({
            "status": "error",
            "message": "That target does not exist.",
            "field": "target_id"
        }), 404)

    return row, None


def moderation_note(value, field='note'):
    """(text, None) or (None, response): the short note on a decision."""
    if value is None:

        return '', None

    if not isinstance(value, str):

        return None, (jsonify({
            "status": "error",
            "message": "note must be text.",
            "field": field
        }), 400)

    note = value.strip()

    if len(note) > MAX_REPORT_NOTE:

        return None, (jsonify({
            "status": "error",
            "message": "That note is too long.",
            "field": field
        }), 400)

    return note, None


def write_moderation_log(action, actor, target_type, target_id, note=None,
                         extra=None):
    """Append one row. The log is never edited, so it stays a history."""
    row = {
        "action": action,
        "target_type": target_type,
        "target_id": str(target_id),
        "actor_id": str(actor['_id']) if actor else None,
        "actor_username": (actor or {}).get('username'),
        "note": note,
        "at": utc_now(),
        "ip": client_ip()
    }

    if extra:

        row.update(extra)

    mongo.db[MODERATION_LOG_COLLECTION].insert_one(row)

    return row


def report_response(row):
    """One report as the admin queue reads it."""
    return {
        "report_id": str(row['_id']),
        "target_type": row.get('target_type'),
        "target_id": row.get('target_id'),
        "reason": row.get('reason'),
        "note": row.get('note'),
        "reporter": row.get('reporter'),
        "status": row.get('status'),
        "created_at": iso_utc(row.get('created_at')),
        "resolved_at": (
            iso_utc(row.get('resolved_at'))
            if row.get('resolved_at')
            else None
        ),
        "resolved_by": row.get('resolved_by'),
        "action": row.get('action')
    }


def report_target_card(row):
    """The little bit of the reported thing an admin needs to judge it."""
    if not row:

        return {
            "author": None,
            "excerpt": None,
            "hidden": True
        }

    body = (row.get('body') or '').strip()

    return {
        "author": row.get('username'),
        "excerpt": body[:REPORT_EXCERPT],
        "hidden": bool(row.get('hidden'))
    }


@app.route(
    '/api/community/reports',
    methods=['POST', 'OPTIONS']
)
def community_report():
    """Flag a post or a comment. One open report per person per target."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user = getattr(g, 'current_user', None)

        data = request.get_json(silent=True) or {}

        target_type = (data.get('target_type') or '').strip().lower()

        if target_type not in REPORT_TARGET_TYPES:

            return jsonify({
                "status": "error",
                "message": "target_type must be post or comment.",
                "field": "target_type"
            }), 400

        target, error = report_target(target_type, data.get('target_id'))

        if error:
            return error

        reason = data.get('reason')

        if not isinstance(reason, str) or not reason.strip():

            return jsonify({
                "status": "error",
                "message": "Say why you are reporting it.",
                "field": "reason"
            }), 400

        reason = reason.strip()

        if len(reason) > MAX_REPORT_REASON:

            return jsonify({
                "status": "error",
                "message": "That reason is too long.",
                "field": "reason"
            }), 400

        note, error = moderation_note(data.get('note'))

        if error:
            return error

        target_id = str(target['_id'])

        # Reporting the same thing twice is not a second complaint: the first
        # one is still open, so the answer is the report they already made.
        existing = mongo.db[REPORTS_COLLECTION].find_one({
            "target_type": target_type,
            "target_id": target_id,
            "reporter": user.get('username'),
            "status": "open"
        })

        if existing:

            return jsonify({
                "status": "success",
                "report_id": str(existing['_id']),
                "already_reported": True
            }), 200

        row = {
            "target_type": target_type,
            "target_id": target_id,
            "reason": reason,
            "note": note,
            "reporter": user.get('username'),
            "reporter_id": str(user['_id']),
            "status": "open",
            "created_at": utc_now(),
            "resolved_at": None,
            "resolved_by": None,
            "action": None
        }

        result = mongo.db[REPORTS_COLLECTION].insert_one(row)

        watch_report_pressure(target_type, target_id, reason)

        row['_id'] = result.inserted_id

        write_moderation_log(
            'report.create',
            user,
            target_type,
            target_id,
            note=reason,
            extra={"report_id": str(row['_id'])}
        )

        notify_staff(
            'report',
            user.get('username'),
            text=(str(reason or '')[:120] or 'Reported ' + str(target_type)),
            target='report'
        )

        return jsonify({
            "status": "success",
            "report_id": str(row['_id'])
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/admin/reports',
    methods=['GET']
)
def admin_report_list():
    """The queue an admin works from, open reports by default."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    try:

        status = (request.args.get('status') or 'open').strip().lower()

        if status != 'all' and status not in REPORT_STATUSES:

            return jsonify({
                "status": "error",
                "message": "status must be open, resolved, dismissed or all.",
                "field": "status"
            }), 400

        query = {} if status == 'all' else {"status": status}

        rows = list(
            mongo.db[REPORTS_COLLECTION]
            .find(query)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(200)
        )

        reports = []

        for row in rows:

            card = report_response(row)

            target = None

            object_id = safe_object_id(row.get('target_id'))

            if object_id:

                if row.get('target_type') == 'post':

                    target = mongo.db.community_posts.find_one({
                        "_id": object_id
                    })

                else:

                    target = mongo.db.community_post_comments.find_one({
                        "_id": object_id
                    })

            # A report about a row that no longer exists is not something an
            # admin can act on, so an open one drops out of the queue. A closed
            # one stays, because it is the history of a decision.
            if target is None and row.get('status') == 'open':
                continue

            card["target"] = report_target_card(target)

            reports.append(card)

        return jsonify({
            "status": "success",
            "count": len(reports),
            "reports": reports
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/admin/reports/<report_id>/resolve',
    methods=['POST']
)
def admin_resolve_report(report_id):
    """Hide what was reported, or close the report and leave it alone."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    try:

        object_id = safe_object_id(report_id)

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid report ID"
            }), 400

        report = mongo.db[REPORTS_COLLECTION].find_one({"_id": object_id})

        if not report:

            return jsonify({
                "status": "error",
                "message": "Report not found"
            }), 404

        if report.get('status') != 'open':

            return jsonify({
                "status": "error",
                "message": "That report is already closed."
            }), 409

        data = request.get_json(silent=True) or {}

        action = (data.get('action') or '').strip().lower()

        if action not in REPORT_ACTIONS:

            return jsonify({
                "status": "error",
                "message": "action must be hide or dismiss.",
                "field": "action"
            }), 400

        note, error = moderation_note(data.get('note'))

        if error:
            return error

        now = utc_now()

        target_type = report.get('target_type')

        target = None

        object_target = safe_object_id(report.get('target_id'))

        if object_target:

            if target_type == 'post':

                target = mongo.db.community_posts.find_one({
                    "_id": object_target
                })

            else:

                target = mongo.db.community_post_comments.find_one({
                    "_id": object_target
                })

        if action == 'hide':

            if not target:

                return jsonify({
                    "status": "error",
                    "message": "The reported row is gone."
                }), 404

            if target_type == 'post':

                mongo.db.community_posts.update_one(
                    {"_id": target['_id']},
                    {"$set": {
                        "hidden": True,
                        "hidden_at": now,
                        "hidden_by": admin.get('username')
                    }}
                )

            else:

                mongo.db.community_post_comments.update_one(
                    {"_id": target['_id']},
                    {"$set": {
                        "hidden": True,
                        "hidden_at": now,
                        "hidden_by": admin.get('username')
                    }}
                )

            write_moderation_log(
                'target.hide',
                admin,
                target_type,
                report.get('target_id'),
                note=note,
                extra={"report_id": str(report['_id'])}
            )

        mongo.db[REPORTS_COLLECTION].update_one(
            {"_id": report['_id']},
            {"$set": {
                "status": 'resolved' if action == 'hide' else 'dismissed',
                "action": action,
                "resolution_note": note,
                "resolved_at": now,
                "resolved_by": admin.get('username')
            }}
        )

        write_moderation_log(
            'report.resolve',
            admin,
            target_type,
            report.get('target_id'),
            note=note,
            extra={
                "report_id": str(report['_id']),
                "decision": action
            }
        )

        closed = mongo.db[REPORTS_COLLECTION].find_one({"_id": report['_id']})

        return jsonify({
            "status": "success",
            "report": report_response(closed)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/admin/posts/<post_id>/hide',
    methods=['POST']
)
def admin_hide_post(post_id):
    """Take a post out of the forum, or put it back. The row is kept."""
    admin, error = admin_or_forbidden()

    if error:
        return error

    try:

        object_id = safe_object_id(post_id)

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Invalid post ID"
            }), 400

        post = mongo.db.community_posts.find_one({"_id": object_id})

        if not post:

            return jsonify({
                "status": "error",
                "message": "Post not found"
            }), 404

        data = request.get_json(silent=True) or {}

        hidden = data.get('hidden')

        if not isinstance(hidden, bool):

            return jsonify({
                "status": "error",
                "message": "hidden must be true or false.",
                "field": "hidden"
            }), 400

        note, error = moderation_note(data.get('note'))

        if error:
            return error

        now = utc_now()

        mongo.db.community_posts.update_one(
            {"_id": post['_id']},
            {"$set": {
                "hidden": hidden,
                "hidden_at": now if hidden else None,
                "hidden_by": admin.get('username') if hidden else None
            }}
        )

        write_moderation_log(
            'post.hide' if hidden else 'post.unhide',
            admin,
            'post',
            str(post['_id']),
            note=note
        )

        return jsonify({
            "status": "success",
            "post_id": str(post['_id']),
            "hidden": hidden,
            "hidden_by": admin.get('username') if hidden else None,
            "hidden_at": iso_utc(now) if hidden else None
        }), 200

    except Exception as e:

        return server_error(e)

# ============================================================
# 39. MEMBER PROFILE AND HIGHLIGHTS
# ============================================================

# A highlight is a titled group of someone's own stories, kept by id. Nothing
# is copied: the story stays the story, so editing one changes it everywhere,
# and a deleted story simply stops being found by the read below.

HIGHLIGHTS_COLLECTION = 'community_highlights'

MAX_HIGHLIGHT_TITLE = 40

MAX_HIGHLIGHT_STORIES = 30


def live_stories(username, story_ids):
    """The caller's own stories among these ids, in the order given."""
    wanted = []

    for value in story_ids or []:

        text = str(value or '').strip()

        if text and text not in wanted:

            wanted.append(text)

    objects = [
        object_id for object_id in (safe_object_id(value) for value in wanted)
        if object_id
    ]

    if not objects:

        return []

    rows = mongo.db.community_posts.find({
        "_id": {"$in": objects},
        "kind": "story",
        "username": username,
        "hidden": {"$ne": True}
    })

    found = {str(row['_id']): row for row in rows}

    return [found[value] for value in wanted if value in found]


def story_cover(stories):
    """The first picture in the newest story, which is the strip's cover."""
    for story in stories:

        for item in (story.get('media') or []):

            url = (item or {}).get('url')

            if url:
                return url

    return None


@app.route(
    '/api/community/users/<username>',
    methods=['GET']
)
def community_member_profile(username):
    """One account's card: who they are, and how much they have written."""
    try:

        target, error = member_or_error(username)

        if error:
            return error

        name = target.get('username')

        me = actor_username()

        if profile_closed_to(name, target):

            return jsonify({
                "status": "success",
                "username": name,
                "profile_pic": target.get('profile_pic') or DEFAULT_PROFILE_PIC,
                "verified": bool(target.get('verified')),
                "display_name": target.get('display_name') or name,
                "restricted": True,
                "you_follow": is_following(me, name),
                "follows_you": is_following(name, me)
            }), 200

        joined = target.get('community_joined_at') or target.get('created_at')

        counts = follow_counts(name)

        counts["posts"] = mongo.db.community_posts.count_documents({
            "username": name,
            "room": None,
            "hidden": {"$ne": True}
        })

        # The support account publishes the line it answers on. Any other
        # account's number stays private: the key is not in the card at all,
        # not even as an empty one.
        published_phone = (
            target.get('phone')
            if target.get('role') == 'service'
            else None
        )

        card = {
            "status": "success",
            "username": name,
            "profile_pic": target.get('profile_pic') or DEFAULT_PROFILE_PIC,
            "verified": bool(target.get('verified')),
            "display_name": target.get('display_name') or name,
            "bio": target.get('bio') or '',
            "country": target.get('country') or '',
            "joined_at": forum_time(joined),
            "counts": {
                "posts": counts["posts"],
                "followers": counts["followers"],
                "following": counts["following"]
            },
            "you_follow": is_following(me, name),
            "follows_you": is_following(name, me)
        }

        # Only the support account's published line travels, and only when
        # there is one. Every other card has no phone key at all.
        if published_phone:
            card['phone'] = published_phone

        return jsonify(card), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/highlights/<username>',
    methods=['GET']
)
def community_highlights(username):
    """Someone's highlights, newest first, with the stories they still hold."""
    try:

        target, error = member_or_error(username)

        if error:
            return error

        name = target.get('username')

        me = actor_username()

        if profile_closed_to(name, target):

            return jsonify([]), 200

        rows = list(
            mongo.db[HIGHLIGHTS_COLLECTION]
            .find({"username": name})
            .sort([("created_at", -1), ("_id", -1)])
            .limit(50)
        )

        data = []

        for row in rows:

            stories = live_stories(name, row.get('story_ids'))

            # A highlight whose stories are all gone has nothing to show, so
            # it drops out of the strip rather than opening on an empty page.
            if not stories:
                continue

            saved = saved_post_ids(me, stories)

            data.append({
                "highlight_id": str(row['_id']),
                "title": row.get('title'),
                "cover_url": story_cover(stories),
                "count": len(stories),
                "stories": [
                    build_post_response(story, me, saved) for story in stories
                ]
            })

        return jsonify(data), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/highlights',
    methods=['POST', 'OPTIONS']
)
def community_create_highlight():
    """Group some of your own stories under a title."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user = getattr(g, 'current_user', None)

        data = request.get_json(silent=True) or {}

        title = data.get('title')

        if not isinstance(title, str) or not title.strip():

            return jsonify({
                "status": "error",
                "message": "Give the highlight a title.",
                "field": "title"
            }), 400

        title = title.strip()

        if len(title) > MAX_HIGHLIGHT_TITLE:

            return jsonify({
                "status": "error",
                "message": "That title is too long.",
                "field": "title"
            }), 400

        story_ids = data.get('story_ids')

        if not isinstance(story_ids, list) or not story_ids:

            return jsonify({
                "status": "error",
                "message": "Pick at least one story.",
                "field": "story_ids"
            }), 400

        if len(story_ids) > MAX_HIGHLIGHT_STORIES:

            return jsonify({
                "status": "error",
                "message": "That is too many stories for one highlight.",
                "field": "story_ids"
            }), 400

        name = user.get('username')

        stories = live_stories(name, story_ids)

        asked = {str(value or '').strip() for value in story_ids}

        # An id that is missing, is not a story, is hidden, or belongs to
        # someone else is not the caller's to collect.
        if len(stories) != len(asked):

            return jsonify({
                "status": "error",
                "message": "story_ids must be your own stories.",
                "field": "story_ids"
            }), 400

        row = {
            "username": name,
            "title": title,
            "story_ids": [str(story['_id']) for story in stories],
            "created_at": utc_now()
        }

        result = mongo.db[HIGHLIGHTS_COLLECTION].insert_one(row)

        row['_id'] = result.inserted_id

        return jsonify({
            "status": "success",
            "highlight_id": str(row['_id']),
            "title": title,
            "count": len(stories),
            "cover_url": story_cover(stories)
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/highlights/<highlight_id>',
    methods=['DELETE']
)
def community_delete_highlight(highlight_id):
    """The owner takes their own highlight down. The stories stay."""
    try:

        user = getattr(g, 'current_user', None)

        object_id = safe_object_id(highlight_id)

        if not object_id:

            return jsonify({
                "status": "error",
                "message": "Highlight not found"
            }), 404

        row = mongo.db[HIGHLIGHTS_COLLECTION].find_one({"_id": object_id})

        if not row:

            return jsonify({
                "status": "error",
                "message": "Highlight not found"
            }), 404

        if row.get('username') != user.get('username'):

            return jsonify({
                "status": "error",
                "message": "You can only delete your own highlights."
            }), 403

        mongo.db[HIGHLIGHTS_COLLECTION].delete_one({"_id": row['_id']})

        return jsonify({
            "status": "success",
            "highlight_id": str(row['_id']),
            "deleted": True
        }), 200

    except Exception as e:

        return server_error(e)

# ============================================================
# 35. START APP
# ============================================================


# ---------------------------------------------------------------------------
# The chat's own rules: what an account agreed to, who blocked whom, and the
# two things an admin can do about an account. Everything here reads the
# account, never the browser.
# ---------------------------------------------------------------------------

# Bump this when the rules page changes: everyone is asked again, once.
RULES_VERSION = '2026-12-08'

BLOCKS_COLLECTION = 'community_blocks'

# Writing needs an account that agreed to the rules it was shown. Reading is
# left open, so somebody can look around before agreeing to anything.
RULES_REQUIRED_PATHS = {
    '/api/community/send',
    '/api/community/reply',
    '/api/community/create-room',
    '/api/community/join-room',
    '/api/community/upload',
    '/api/community/posts',
}


def author_verified(username):
    """Whether the account carries the badge right now.

    Cached for the length of one request, so a page of messages costs one
    query per author, and never answered from a stale copy across requests.
    """
    if not username:
        return False
    cache = getattr(g, '_verified_cache', None)
    if cache is None:
        cache = {}
        g._verified_cache = cache
    key = str(username)
    if key in cache:
        return cache[key]
    row = mongo.db.users.find_one({"username": key}, {"verified": 1})
    value = bool((row or {}).get('verified'))
    cache[key] = value
    return value


def rules_accepted(user):
    """The account agreed to the rules that are showing today."""
    return bool(user) and (user.get('rules_version') or '') == RULES_VERSION


def blocked_usernames(user):
    """Everyone this account blocked, and everyone who blocked it."""
    name = (user or {}).get('username')
    if not name:
        return []
    names = set()
    for row in mongo.db[BLOCKS_COLLECTION].find(
        {"$or": [{"blocker": name}, {"blocked": name}]},
        {"blocker": 1, "blocked": 1, "_id": 0},
    ):
        other = (
            row.get('blocked')
            if row.get('blocker') == name
            else row.get('blocker')
        )
        if other and other != name:
            names.add(other)
    return sorted(names)


def blocks_between(one, other):
    """True when either of the two blocked the other."""
    if not one or not other or one == other:
        return False
    row = mongo.db[BLOCKS_COLLECTION].find_one({
        "$or": [
            {"blocker": one, "blocked": other},
            {"blocker": other, "blocked": one},
        ]
    })
    return row is not None


def private_room_partner(room, me):
    """The other person in a two-person room, or None for any other room."""
    if not room or room == GLOBAL_ROOM:
        return None
    row = mongo.db.custom_rooms.find_one({"room_id": room})
    if not row:
        return None
    members = [m for m in (row.get('members') or []) if m]
    others = [m for m in members if m != me]
    if len(members) == 2 and len(others) == 1:
        return others[0]
    return None


# ---------------------------------------------------------------------------
# Story views, muting a person, and who may reach an account.
#
# Every rule here is answered on the server. A hidden button is never the
# protection, and an account that never set anything behaves as it did before:
# the defaults are "everyone".
# ---------------------------------------------------------------------------

STORY_VIEWS_COLLECTION = 'community_story_views'

# One heart per person per story, held as its own row. The unique index is the
# rule, so a double tap on a slow network lands on the same row.
STORY_LIKES_COLLECTION = 'community_story_likes'

MUTES_COLLECTION = 'community_mutes'

MESSAGE_SEND_PATHS = ('/api/community/send', '/api/community/reply')

PRIVACY_CHOICES = {
    'who_can_message': ('everyone', 'following', 'nobody'),
    'who_can_follow': ('everyone', 'nobody'),
    'profile_visibility': ('everyone', 'followers')
}

PRIVACY_DEFAULTS = {
    'who_can_message': 'everyone',
    'who_can_follow': 'everyone',
    'profile_visibility': 'everyone'
}


def privacy_of(user):
    """The three switches, with the default for anything not set or not valid."""
    settings = dict(PRIVACY_DEFAULTS)

    stored = (user or {}).get('privacy_settings')

    if isinstance(stored, dict):

        for key, allowed in PRIVACY_CHOICES.items():

            if stored.get(key) in allowed:
                settings[key] = stored[key]

    return settings


def muted_usernames(user):
    """The people this account muted. One direction: a mute is private."""
    name = (user or {}).get('username')

    if not name:
        return []

    return sorted({
        row.get('muted')
        for row in mongo.db[MUTES_COLLECTION].find(
            {"muter": name}, {"muted": 1, "_id": 0}
        )
        if row.get('muted')
    })


def hidden_usernames(user):
    """Everyone a reader does not see in a room: blocked either way, or muted."""
    return sorted(set(blocked_usernames(user)) | set(muted_usernames(user)))


def muted_by(muter, person):
    if not muter or not person:
        return False

    return mongo.db[MUTES_COLLECTION].find_one(
        {"muter": muter, "muted": person}
    ) is not None


def may_message(sender, target_name):
    """Whether sender may start or continue a chat with target_name."""
    if not sender or not target_name or sender == target_name:
        return True

    target = mongo.db.users.find_one({"username": target_name})

    if not target:
        return True

    choice = privacy_of(target)['who_can_message']

    if choice == 'everyone':
        return True

    # Staff and the support account always get through: that is how a report
    # or a question reaches somebody who has closed their messages.
    if target.get('role') == 'service':
        return True

    sender_row = mongo.db.users.find_one({"username": sender})

    if sender_row and (is_staff(sender_row) or sender_row.get('role') == 'service'):
        return True

    if choice == 'nobody':
        return False

    return is_following(target_name, sender)


def follow_closed_to(follower, target):
    """True when target takes no new followers and follower is not staff."""
    if privacy_of(target)['who_can_follow'] != 'nobody':
        return False

    row = mongo.db.users.find_one({"username": follower})

    return not (row and is_staff(row))


def profile_closed_to(name, target=None):
    """True when the reader may only see the name and the picture."""
    viewer = getattr(g, 'current_user', None)
    viewer_name = (viewer or {}).get('username')

    if target is None:
        target = mongo.db.users.find_one({"username": name})

    if not target:
        return False

    if privacy_of(target)['profile_visibility'] != 'followers':
        return False

    if viewer_name and viewer_name == target.get('username'):
        return False

    if viewer and is_staff(viewer):
        return False

    return not is_following(viewer_name, target.get('username'))


def story_view_counts(story_ids):
    ids = [value for value in story_ids if value]

    if not ids:
        return {}

    return {
        row['_id']: row['n']
        for row in mongo.db[STORY_VIEWS_COLLECTION].aggregate([
            {"$match": {"story_id": {"$in": ids}}},
            {"$group": {"_id": "$story_id", "n": {"$sum": 1}}}
        ])
    }


def signed_in_or_401():
    user = getattr(g, 'current_user', None)

    if not user:

        return None, (jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401)

    return user, None


def story_expired(post):
    """A story that carries its own end has passed it."""

    ends = (post or {}).get('expires_at')

    if not isinstance(ends, datetime):
        return False

    return ends <= utc_now()


def story_like_counts(story_ids):
    """How many hearts each story holds, in one read."""

    ids = [value for value in story_ids if value]

    if not ids:
        return {}

    return {
        row['_id']: row['n']
        for row in mongo.db[STORY_LIKES_COLLECTION].aggregate([
            {"$match": {"story_id": {"$in": ids}}},
            {"$group": {"_id": "$story_id", "n": {"$sum": 1}}}
        ])
    }


def story_or_404(story_id):
    oid = safe_object_id(story_id)

    post = mongo.db.community_posts.find_one(
        {"_id": oid, "kind": 'story'}
    ) if oid else None

    if not post or hidden_from_viewer(post) or story_expired(post):

        return None, (jsonify({
            "status": "error",
            "message": "That story does not exist."
        }), 404)

    return post, None


@app.route(
    '/api/community/stories/<story_id>/view',
    methods=['POST', 'OPTIONS']
)
def community_story_view(story_id):
    """Note that the caller looked at a story. One row per person per story."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        post, error = story_or_404(story_id)

        if error:
            return error

        me = user.get('username')
        owner = post.get('username')

        # Looking at your own story, or at one from somebody in a block with
        # you, is not a view anybody is told about.
        if me == owner or blocks_between(me, owner):

            return jsonify({"status": "success", "recorded": False}), 200

        mongo.db[STORY_VIEWS_COLLECTION].update_one(
            {"story_id": str(post['_id']), "viewer": me},
            {"$setOnInsert": {"owner": owner, "created_at": utc_now()}},
            upsert=True
        )

        return jsonify({"status": "success", "recorded": True}), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/stories/<story_id>/like',
    methods=['POST', 'OPTIONS']
)
def community_story_like(story_id):
    """A heart on a story: once per person, and the same call takes it off."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        post, error = story_or_404(story_id)

        if error:
            return error

        me = user.get('username')
        owner = post.get('username')
        key = str(post['_id'])

        # A story on a profile that is followers-only is not something a
        # stranger may touch, even with the id in hand.
        if me != owner and profile_closed_to(owner):

            return jsonify({
                "status": "error",
                "message": "That account shares its stories with followers.",
                "code": "forbidden"
            }), 403

        existing = mongo.db[STORY_LIKES_COLLECTION].find_one({
            "story_id": key,
            "username": me
        })

        if existing:

            mongo.db[STORY_LIKES_COLLECTION].delete_one(
                {"_id": existing['_id']}
            )

            liked = False

        else:

            mongo.db[STORY_LIKES_COLLECTION].update_one(
                {"story_id": key, "username": me},
                {"$setOnInsert": {
                    "owner": owner,
                    "created_at": utc_now()
                }},
                upsert=True
            )

            liked = True

            # One word per story per member, however often it is liked and
            # taken back again.
            told = mongo.db[NOTIFICATION_COLLECTION].find_one({
                "user": owner,
                "kind": 'story_reaction',
                "actor": me,
                "post_id": key
            })

            if not told:

                notify(
                    owner,
                    'story_reaction',
                    me,
                    post_id=key,
                    preview='liked your story'
                )

        count = mongo.db[STORY_LIKES_COLLECTION].count_documents({
            "story_id": key
        })

        return jsonify({
            "status": "success",
            "ok": True,
            "liked": liked,
            "count": count
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/stories/<story_id>/viewers',
    methods=['GET', 'OPTIONS']
)
def community_story_viewers(story_id):
    """Who looked at a story. Its owner and staff only."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        post, error = story_or_404(story_id)

        if error:
            return error

        if post.get('username') != user.get('username') and not is_staff(user):

            return jsonify({
                "status": "error",
                "message": "Only the person who posted a story sees who looked.",
                "code": "forbidden"
            }), 403

        key = str(post['_id'])

        total = mongo.db[STORY_VIEWS_COLLECTION].count_documents(
            {"story_id": key}
        )

        rows = list(
            mongo.db[STORY_VIEWS_COLLECTION]
            .find({"story_id": key})
            .sort([("created_at", -1), ("_id", -1)])
            .limit(200)
        )

        return jsonify({
            "status": "success",
            "story_id": key,
            "count": total,
            "viewers": [
                {
                    "author": forum_author(row.get('viewer')),
                    "viewed_at": forum_time(row.get('created_at'))
                }
                for row in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/mutes',
    methods=['GET']
)
def community_mutes():
    """The people this account muted."""
    user, error = signed_in_or_401()

    if error:
        return error

    return jsonify({
        "status": "success",
        "muted": muted_usernames(user)
    }), 200


@app.route(
    '/api/community/mute/<username>',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def community_mute(username):
    """Mute or unmute one person. The other person is never told."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        me = user.get('username')

        target = mongo.db.users.find_one({
            "username": {
                "$regex": "^" + re.escape(str(username)) + "$",
                "$options": "i"
            }
        })

        if not target:

            return jsonify({
                "status": "error",
                "message": "That member does not exist."
            }), 404

        name = target.get('username')

        if name == me:

            return jsonify({
                "status": "error",
                "message": "You cannot mute yourself."
            }), 409

        if request.method == 'DELETE':

            mongo.db[MUTES_COLLECTION].delete_one(
                {"muter": me, "muted": name}
            )

            muted_now = False

        else:

            mongo.db[MUTES_COLLECTION].update_one(
                {"muter": me, "muted": name},
                {"$setOnInsert": {"created_at": utc_now()}},
                upsert=True
            )

            muted_now = True

        return jsonify({
            "status": "success",
            "username": name,
            "muted": muted_now
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/privacy',
    methods=['GET', 'PUT', 'OPTIONS']
)
def community_privacy():
    """Read or change the three privacy switches of the signed-in account."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        user, error = signed_in_or_401()

        if error:
            return error

        settings = privacy_of(user)

        if request.method == 'PUT':

            data = request.get_json(silent=True)

            if not isinstance(data, dict):

                return jsonify({
                    "status": "error",
                    "message": "Send the settings as an object."
                }), 400

            changed = False

            for key, allowed in PRIVACY_CHOICES.items():

                if key not in data:
                    continue

                if data[key] not in allowed:

                    return jsonify({
                        "status": "error",
                        "message": "Choose one of: %s." % ', '.join(allowed),
                        "field": key
                    }), 400

                settings[key] = data[key]
                changed = True

            if not changed:

                return jsonify({
                    "status": "error",
                    "message": "Nothing to change."
                }), 400

            mongo.db.users.update_one(
                {"_id": user['_id']},
                {"$set": {"privacy_settings": settings}}
            )

        return jsonify({
            "status": "success",
            "settings": settings,
            "choices": {key: list(value) for key, value in PRIVACY_CHOICES.items()}
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/rules-state',
    methods=['GET']
)
def community_rules_state():
    """What this account agreed to, and what it is being asked to agree to."""
    user = getattr(g, 'current_user', None)
    accepted_at = user.get('rules_accepted_at') if user else None
    return jsonify({
        "status": "success",
        "version": RULES_VERSION,
        "accepted": rules_accepted(user),
        "accepted_at": (
            iso_utc(accepted_at) if accepted_at else None
        )
    }), 200


@app.route(
    '/api/community/accept-rules',
    methods=['POST']
)
def community_accept_rules():
    """Record the agreement on the account, once per version of the rules."""
    user = getattr(g, 'current_user', None)
    if not user:
        return jsonify({
            "status": "error",
            "message": "Not signed in.",
            "code": "auth_required"
        }), 401
    if user.get('banned'):
        return jsonify({
            "status": "error",
            "message": "This account is banned from the community.",
            "code": "banned"
        }), 403
    now = utc_now()
    mongo.db.users.update_one(
        {"_id": user['_id']},
        {"$set": {
            "rules_accepted_at": now,
            "rules_version": RULES_VERSION
        }}
    )
    return jsonify({
        "status": "success",
        "accepted": True,
        "version": RULES_VERSION,
        "accepted_at": iso_utc(now)
    }), 200


@app.route(
    '/api/community/blocks',
    methods=['GET']
)
def community_blocks():
    """The people this account blocked."""
    user = getattr(g, 'current_user', None)
    name = (user or {}).get('username')
    rows = mongo.db[BLOCKS_COLLECTION].find(
        {"blocker": name}
    ).sort([("created_at", -1), ("_id", -1)]).limit(200)
    blocked = []
    for row in rows:
        created = row.get('created_at')
        blocked.append({
            "username": row.get('blocked'),
            "reason": row.get('reason') or '',
            "created_at": iso_utc(created) if created else None
        })
    return jsonify({
        "status": "success",
        "count": len(blocked),
        "blocked": blocked
    }), 200


@app.route(
    '/api/community/block/<username>',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def community_block(username):
    """Block or unblock one account. One row per pair, so it is idempotent."""
    if request.method == 'OPTIONS':
        return make_response('', 204)
    try:
        user = getattr(g, 'current_user', None)
        me = (user or {}).get('username')
        if not me:
            return jsonify({
                "status": "error",
                "message": "Not signed in.",
                "code": "auth_required"
            }), 401
        target, error = member_or_error(username)
        if error:
            return error
        other = target.get('username')
        if other == me:
            return jsonify({
                "status": "error",
                "message": "You cannot block yourself.",
                "field": "username"
            }), 400
        if request.method == 'DELETE':
            mongo.db[BLOCKS_COLLECTION].delete_many({
                "blocker": me,
                "blocked": other
            })
            return jsonify({
                "status": "success",
                "blocked": False,
                "username": other
            }), 200
        data = request.get_json(silent=True) or {}
        reason = (data.get('reason') or '').strip()[:300]
        now = utc_now()
        change = {"$set": {"updated_at": now},
                  "$setOnInsert": {"blocker": me, "blocked": other,
                                   "created_at": now}}
        # The first reason a person gave stays; a later block only refreshes
        # the row, and a reason typed this time replaces it.
        if reason:
            change["$set"]["reason"] = reason
        else:
            change["$setOnInsert"]["reason"] = ''
        mongo.db[BLOCKS_COLLECTION].update_one(
            {"blocker": me, "blocked": other},
            change,
            upsert=True
        )
        return jsonify({
            "status": "success",
            "blocked": True,
            "username": other
        }), 201
    except Exception as e:
        return server_error(e)


@app.route(
    '/api/admin/users/<username>/ban',
    methods=['POST']
)
def admin_ban_user(username):
    """Stop an account using the community, with a reason on the record."""
    admin, error = admin_or_forbidden()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or '').strip()
    if not reason:
        return jsonify({
            "status": "error",
            "message": "Say why this account is being banned.",
            "field": "reason"
        }), 400
    target, error = member_or_error(username)
    if error:
        return error
    now = utc_now()
    # token_version moves, so a session that is already open stops working.
    mongo.db.users.update_one(
        {"_id": target['_id']},
        {
            "$set": {
                "banned": True,
                "banned_at": now,
                "banned_reason": reason,
                "banned_by": (admin or {}).get('username')
            },
            "$inc": {"token_version": 1}
        }
    )
    audit(admin, "user.ban", target, {"reason": reason})

    return jsonify({
        "status": "success",
        "username": target.get('username'),
        "banned": True,
        "reason": reason
    }), 200


@app.route(
    '/api/admin/users/<username>/unban',
    methods=['POST']
)
def admin_unban_user(username):
    """Let a banned account back in."""
    admin, error = admin_or_forbidden()
    if error:
        return error
    target, error = member_or_error(username)
    if error:
        return error
    mongo.db.users.update_one(
        {"_id": target['_id']},
        {
            "$set": {"banned": False},
            "$unset": {"banned_reason": "", "banned_at": ""}
        }
    )
    audit(admin, "user.unban", target, {})

    return jsonify({
        "status": "success",
        "username": target.get('username'),
        "banned": False
    }), 200


@app.route(
    '/api/admin/users/<username>/remove-from-community',
    methods=['POST']
)
def admin_remove_from_community(username):
    """Take an account out of the community and leave the account itself.

    Everything it wrote goes, the same way a closed account's content goes,
    and the account row is put back with the same id so a sign-in still
    finds it. Coming back means accepting the rules again.
    """
    admin, error = super_admin_or_forbidden()
    if error:
        return error
    target, error = member_or_error(username)
    if error:
        return error
    doc = mongo.db.users.find_one({"_id": target['_id']})
    if not doc:
        return jsonify({
            "status": "error",
            "message": "That account was not found."
        }), 404
    keep_id = doc.get('_id')
    removed = purge_account(doc)
    survivor = {k: v for k, v in doc.items() if k != '_id'}
    survivor['community_left'] = True
    survivor['community_left_at'] = utc_now()
    survivor['community_left_by'] = (admin or {}).get('username')
    survivor['online'] = False
    survivor.pop('community_joined_at', None)
    survivor.pop('rules_version', None)
    survivor.pop('rules_accepted_at', None)
    survivor['_id'] = keep_id
    mongo.db.users.insert_one(survivor)
    audit(admin, "user.community_remove", target, {"removed": removed})
    return jsonify({
        "status": "success",
        "username": target.get('username'),
        "removed": removed
    }), 200


def admin_accounts_left(excluding_id=None):
    """How many accounts could still run the panel, not counting one."""
    names = [
        name.strip().lower()
        for name in os.environ.get('ADMIN_USERNAMES', '').split(',')
        if name.strip()
    ]

    left = 0

    for row in mongo.db.users.find({}):

        if excluding_id is not None and str(row.get('_id')) == str(excluding_id):
            continue

        if (row.get('role') in ('admin', SUPER_ADMIN_ROLE)
                or str(row.get('username', '')).lower() in names):
            left += 1

    return left


@app.route(
    '/api/admin/users/<username>/delete',
    methods=['POST']
)
def admin_delete_account(username):
    """Close an account for good: the row and everything it owns.

    Two refusals, both about not locking the panel: an admin cannot delete
    the account they are signed in with, and the last admin cannot be
    deleted at all. Everything else goes through purge_account, the same
    sweep a closed account goes through, and the row itself last.
    """
    admin, error = admin_or_forbidden()
    if error:
        return error

    # The owner closes any account. An admin may close an empty one, so a
    # stray probe does not need the owner's session; anything with words or
    # people attached stays the owner's decision.
    if not is_super_admin(admin) and not account_is_empty(username):

        return jsonify({
            "status": "error",
            "message": "Only the platform owner can close an account that holds content.",
            "code": "super_admin_required"
        }), 403
    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or '').strip()
    if not reason:
        return jsonify({
            "status": "error",
            "message": "Say why this account is being closed.",
            "field": "reason"
        }), 400
    target, error = member_or_error(username)
    if error:
        return error
    if target.get('username') == (admin or {}).get('username'):
        return jsonify({
            "status": "error",
            "message": "You cannot close the account you are signed in with.",
            "code": "not_allowed"
        }), 400
    if is_admin(target) and admin_accounts_left(target.get('_id')) == 0:
        return jsonify({
            "status": "error",
            "message": "This is the last admin. Promote another one first.",
            "code": "not_allowed"
        }), 400
    # purge_account already takes the account row last; it reports how many
    # rows it reached, so the panel can say what was removed.
    removed = purge_account(target)
    audit(admin, "user.delete", target, {"reason": reason, "removed": removed})

    return jsonify({
        "status": "success",
        "username": target.get('username'),
        "removed": removed
    }), 200

@app.before_request
def enforce_bans_and_rules():
    """One place that decides whether this account may write at all.

    Runs after the sign-in guard, so the caller is already resolved. Reading
    stays open; writing in the community needs an account in good standing
    that agreed to the rules on show.
    """
    if request.method == 'OPTIONS':
        return None
    path = request.path
    if path == '/login' and request.method == 'POST':
        data = request.get_json(silent=True) or {}
        email = (data.get('email') or '').strip().lower()
        if email:
            row = mongo.db.users.find_one(
                {"email": email},
                {"banned": 1, "banned_reason": 1}
            )
            if row and row.get('banned'):
                return jsonify({
                    "status": "error",
                    "message": "This account is banned from the community.",
                    "code": "banned",
                    "reason": row.get('banned_reason') or ''
                }), 403
        return None
    if not (path.startswith('/api/community/') or path.startswith('/api/admin/')):
        return None
    user = getattr(g, 'current_user', None)
    if not user:
        return None
    if user.get('banned'):
        return jsonify({
            "status": "error",
            "message": "This account is banned from the community.",
            "code": "banned",
            "reason": user.get('banned_reason') or ''
        }), 403
    me = user.get('username')
    room = clean_optional_room(
        request.args.get('room')
        or (request.get_json(silent=True) or {}).get('room')
    )
    partner = private_room_partner(room, me)
    if partner and blocks_between(me, partner):
        return jsonify({
            "status": "error",
            "message": "This conversation is closed because one of you blocked the other.",
            "code": "blocked"
        }), 403
    if (
        partner
        and request.method == 'POST'
        and path in MESSAGE_SEND_PATHS
        and not may_message(me, partner)
    ):
        return jsonify({
            "status": "error",
            "message": "This member is not taking messages right now.",
            "code": "messages_closed"
        }), 403
    # Only writing asks for the rules. Reading a feed, a post or a review is
    # open to any signed-in reader: the rules are a promise about what you
    # post, and asking for one before somebody can look around loses the
    # reader before they have seen anything worth agreeing to.
    if (request.method != 'GET'
            and path in RULES_REQUIRED_PATHS
            and not rules_accepted(user)):
        return jsonify({
            "status": "error",
            "message": "Accept the community rules to take part.",
            "code": "rules_required"
        }), 403
    return None


# ============================================================
# 41. GROUPS, SUPPORT AND REPORTS FROM THE CHAT
#
# A group is a room the person who made it fills with people they chose, so
# the room id is not a key: membership is. Support is one account people can
# always write to, answered from the admin side. A report made inside the chat
# is its own queue, because a chat message is not a post and an admin reading
# it needs the room it came from.
# ============================================================

GROUP_MAX_MEMBERS = 50

# The name of the support account lives here and nowhere else.
SUPPORT_USERNAME = os.environ.get('SUPPORT_USERNAME', 'support')
SUPPORT_NAME = os.environ.get('SUPPORT_NAME', 'Smart Traveller Support')
SUPPORT_PHONE = os.environ.get('SUPPORT_PHONE', '+201551352658')
SUPPORT_EMAIL_DEFAULT = os.environ.get(
    'SUPPORT_EMAIL',
    'Yasineabosalam2@gmail.com'
)

SITE_SETTINGS_ID = 'site'


def site_settings():
    """
    The settings an admin can change from the panel, with the environment as
    the starting point.

    Read on every request instead of cached at import: a number changed in the
    panel has to show up in the chat straight away, not after the next deploy.
    """
    doc = mongo.db.settings.find_one({"_id": SITE_SETTINGS_ID}) or {}

    return {
        "support_phone": doc.get('support_phone') or SUPPORT_PHONE,
        "support_email": doc.get('support_email') or SUPPORT_EMAIL_DEFAULT,
    }


def support_phone():
    return site_settings()['support_phone']


SUPPORT_EMAIL = os.environ.get('SUPPORT_EMAIL', 'Yasineabosalam2@gmail.com')
# Set on the server, never in the code: with it the support account can sign
# in; without it the account stays a mailbox nobody can log into.
SUPPORT_PASSWORD = os.environ.get('SUPPORT_PASSWORD', '')

CHAT_REPORTS_COLLECTION = 'community_chat_reports'
CHAT_REPORT_TYPES = ('message', 'user', 'group')
CHAT_REPORT_KINDS = ('problem', 'security')
CHAT_REPORT_REASON_MAX = 300
CHAT_REPORT_EXCERPT = 280

VERIFICATION_REQUESTS_COLLECTION = 'verification_requests'


def room_is_closed(room):
    """A room only its members may use: a group, or a private support thread."""
    if not room:
        return False

    row = mongo.db.custom_rooms.find_one(
        {"room_id": room},
        {"is_group": 1, "is_private": 1}
    )

    if not row:
        return False

    return bool(row.get('is_group') or row.get('is_private'))


def group_member_list(raw, creator):
    """(members, None) or (None, response) for the people a group was given.

    Nobody can be added twice, the maker is always in it, and every name has
    to be an account that can still use the community.
    """
    if raw is None:
        return [creator], None

    if not isinstance(raw, list):
        return None, (jsonify({
            "status": "error",
            "message": "members must be a list of usernames.",
            "field": "members"
        }), 400)

    names = []

    for value in raw:
        if not isinstance(value, str):
            continue

        name = value.strip()[:64]

        if not name or name == creator or name in names:
            continue

        names.append(name)

    if len(names) > GROUP_MAX_MEMBERS:
        return None, (jsonify({
            "status": "error",
            "message": "A group holds at most %d people." % GROUP_MAX_MEMBERS,
            "field": "members"
        }), 400)

    for name in names:
        row = mongo.db.users.find_one({
            "username": name,
            "community_left": {"$ne": True},
            "banned": {"$ne": True}
        }, {"username": 1})

        if not row:
            return None, (jsonify({
                "status": "error",
                "message": "%s is not in the community." % name,
                "field": "members"
            }), 400)

    return [creator] + names, None


def support_account_upsert(now=None):
    """The write that keeps the support account in step.

    One field in one place: Mongo refuses a document that names the same
    path in both $set and $setOnInsert ("would create a conflict at
    'email'"), so every shared field lives in $set only. The in-memory
    database the tests use does not police this, the live one does.
    """
    now = now or utc_now()

    return {
        "$set": {
            "display_name": SUPPORT_NAME,
            "role": "service",
            "phone": support_phone(),
            "email": SUPPORT_EMAIL
        },
        "$setOnInsert": {
            "username": SUPPORT_USERNAME,
            "profile_pic": DEFAULT_PROFILE_PIC,
            "community_joined_at": now,
            "created_at": now,
            "verified": False,
            "password": ""
        }
    }


def ensure_support_account():
    """The one account people write to when something is wrong.

    Made on first use so a fresh database has it too. It has no password on
    purpose: replies are written from the admin side, never by signing in.
    """
    now = utc_now()

    mongo.db.users.update_one(
        {"username": SUPPORT_USERNAME},
        support_account_upsert(now),
        upsert=True
    )

    account = mongo.db.users.find_one({"username": SUPPORT_USERNAME})

    # The person who answers the line signs in like anybody else, so the
    # account needs a real password. It comes from the server's environment,
    # and it is only written once: changing it later is an account change.
    if account and SUPPORT_PASSWORD and not account.get('password'):
        mongo.db.users.update_one(
            {"username": SUPPORT_USERNAME},
            {"$set": {
                "password": bcrypt.generate_password_hash(
                    SUPPORT_PASSWORD
                ).decode('utf-8')
            }}
        )
        account = mongo.db.users.find_one({"username": SUPPORT_USERNAME})

    return account


def support_room_id(username):
    """One thread per person, and the same one every time."""
    digest = hashlib.sha256(
        ("support:" + username).encode('utf-8')
    ).hexdigest()[:12]

    return "support_" + digest


def support_room_for(username):
    ensure_support_account()

    room = support_room_id(username)
    now = utc_now()

    mongo.db.custom_rooms.update_one(
        {"room_id": room},
        {"$setOnInsert": {
            "room_id": room,
            "room_name": SUPPORT_NAME,
            "creator": SUPPORT_USERNAME,
            "members": [SUPPORT_USERNAME, username],
            "is_private": True,
            "is_support": True,
            "kind": ROOM_KIND_SUPPORT,
            "created_at": now,
            "created_at_text": now.strftime('%Y-%m-%d %H:%M')
        }},
        upsert=True
    )

    return room


@app.route('/api/community/support-open', methods=['POST', 'OPTIONS'])
def support_open():
    """The support thread for whoever is signed in."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    user = getattr(g, 'current_user', None)
    username = (user or {}).get('username')

    if not username:
        return jsonify({
            "status": "error",
            "message": "Sign in first.",
            "code": "auth_required"
        }), 401

    if username == SUPPORT_USERNAME:
        return jsonify({
            "status": "error",
            "message": "Support does not write to itself.",
            "code": "not_allowed"
        }), 400

    return jsonify({
        "status": "success",
        "room_id": support_room_for(username),
        "support": {
            "username": SUPPORT_USERNAME,
            "name": SUPPORT_NAME,
            "phone": support_phone()
        }
    }), 200


@app.route('/api/admin/support/threads', methods=['GET'])
def admin_support_threads():
    """Every support thread, the newest first, with the last thing said."""
    staff, error = support_staff_or_forbidden()

    if error:
        return error

    ensure_support_account()

    threads = []

    rows = mongo.db.custom_rooms.find(
        {"is_support": True}
    ).sort([("created_at", -1), ("_id", -1)]).limit(100)

    for row in rows:
        room = row.get('room_id')
        person = None

        for name in (row.get('members') or []):
            if name != SUPPORT_USERNAME:
                person = name
                break

        last = mongo.db.community_messages.find_one(
            {"room": room},
            sort=[("created_at", -1), ("_id", -1)]
        )

        threads.append({
            "room": room,
            "username": person,
            "last_message": (last or {}).get('message') or '',
            "last_author": (last or {}).get('username'),
            "last_at": iso_utc(last['created_at']) if last and last.get('created_at') else None,
            # Waiting means the last word in the thread is the person's.
            "waiting": bool(last) and last.get('username') == person
        })

    return jsonify({
        "status": "success",
        "count": len(threads),
        "support": {
            "username": SUPPORT_USERNAME,
            "name": SUPPORT_NAME,
            "phone": support_phone()
        },
        "threads": threads
    }), 200


@app.route('/api/admin/support/threads/cleanup', methods=['POST', 'OPTIONS'])
def admin_support_threads_cleanup():
    """Remove support threads nobody is left in and nothing was said in.

    A thread whose member account is gone and which holds no message is
    left over from a closed account: it shows in Support as a blank row
    with no name. A thread that carries words is never touched here, and
    neither is one whose person still has an account.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    admin, error = super_admin_or_forbidden()

    if error:

        return error

    body = request.get_json(silent=True) or {}
    dry_run = bool(body.get('dry_run'))

    removed = []
    kept = []

    rows = list(mongo.db.custom_rooms.find({"is_support": True}))

    for row in rows:
        room = row.get('room_id')
        person = None

        for name in (row.get('members') or []):
            if name and name != SUPPORT_USERNAME:
                person = name
                break

        said = mongo.db.community_messages.count_documents({"room": room})
        account = None

        if person:
            account = mongo.db.users.find_one(
                {"username": person}, {"username": 1}
            )

        if person and account:
            continue

        if said:
            kept.append({"room_id": room, "messages": said})
            continue

        removed.append(room)

        if not dry_run:
            mongo.db.custom_rooms.delete_many({"room_id": room})

    if not dry_run and removed:
        audit(admin, "support.cleanup", {"_id": "support_threads"}, {
            "removed": len(removed),
            "rooms": removed[:50]
        })

    return jsonify({
        "status": "success",
        "dry_run": dry_run,
        "removed": len(removed),
        "rooms": removed,
        "kept": kept
    }), 200


@app.route('/api/admin/support/reply', methods=['POST'])
def admin_support_reply():
    """Answer a person in their support thread, as support."""
    staff, error = support_staff_or_forbidden()

    if error:
        return error

    data = request.get_json(silent=True) or {}
    room = data.get('room')
    message = data.get('message')

    if not isinstance(room, str) or not room.strip():
        return jsonify({
            "status": "error",
            "message": "Say which thread.",
            "field": "room"
        }), 400

    room = room.strip()[:64]

    if not isinstance(message, str) or not message.strip():
        return jsonify({
            "status": "error",
            "message": "Write an answer first.",
            "field": "message"
        }), 400

    row = mongo.db.custom_rooms.find_one({"room_id": room, "is_support": True})

    if not row:
        return jsonify({
            "status": "error",
            "message": "No such support thread.",
            "code": "no_such_room"
        }), 404

    now = utc_now()

    doc = {
        "msg_id": "msg_" + secrets.token_hex(8),
        "room": room,
        "username": SUPPORT_USERNAME,
        "profile_pic": DEFAULT_PROFILE_PIC,
        "message": message.strip()[:4000],
        "message_type": "text",
        "reactions": {},
        "read_by": [SUPPORT_USERNAME],
        "edited": False,
        "created_at": now
    }

    result = mongo.db.community_messages.insert_one(doc)
    doc['_id'] = result.inserted_id

    audit(staff, "support.reply", None, {"room": room})

    return jsonify({
        "status": "success",
        "message_row": build_message_response(doc)
    }), 201


@app.route('/api/community/report-chat', methods=['POST', 'OPTIONS'])
def report_chat():
    """Report a message or an account from inside the chat.

    kind says what it is: a problem with the app, or something that needs to
    be looked at as a security matter. Both land in the same queue for an
    admin, told apart by kind.
    """
    if request.method == 'OPTIONS':
        return make_response('', 204)

    user = getattr(g, 'current_user', None)
    me = (user or {}).get('username')

    if not me:
        return jsonify({
            "status": "error",
            "message": "Sign in first.",
            "code": "auth_required"
        }), 401

    data = request.get_json(silent=True) or {}

    target_type = (data.get('target_type') or '').strip().lower()

    if target_type not in CHAT_REPORT_TYPES:
        return jsonify({
            "status": "error",
            "message": "target_type must be message, user or group.",
            "field": "target_type"
        }), 400

    kind = (data.get('kind') or 'problem').strip().lower()

    if kind not in CHAT_REPORT_KINDS:
        return jsonify({
            "status": "error",
            "message": "kind must be problem or security.",
            "field": "kind"
        }), 400

    reason = data.get('reason')

    if not isinstance(reason, str) or not reason.strip():
        return jsonify({
            "status": "error",
            "message": "Say what happened.",
            "field": "reason"
        }), 400

    reason = reason.strip()[:CHAT_REPORT_REASON_MAX]

    target_id = data.get('target_id')

    if not isinstance(target_id, str) or not target_id.strip():
        return jsonify({
            "status": "error",
            "message": "Say what you are reporting.",
            "field": "target_id"
        }), 400

    target_id = target_id.strip()[:120]

    room = None
    excerpt = None
    room_name = None
    member_count = None

    if target_type == 'message':
        row = mongo.db.community_messages.find_one({"msg_id": target_id})

        if not row:
            # Older rows carry no msg_id of their own, so the stored id is
            # the other name the page may know a message by.
            object_id = safe_object_id(target_id)

            if object_id:
                row = mongo.db.community_messages.find_one({"_id": object_id})

        if not row:
            return jsonify({
                "status": "error",
                "message": "That message is not there.",
                "code": "no_such_message"
            }), 404

        # One name for this message from here on, so a second report of the
        # same message is recognised as the same complaint.
        target_id = row.get('msg_id') or str(row['_id'])
        target_user = row.get('username')
        room = row.get('room')
        excerpt = (row.get('message') or '')[:CHAT_REPORT_EXCERPT]
    elif target_type == 'user':
        row = mongo.db.users.find_one({"username": target_id}, {"username": 1})

        if not row:
            return jsonify({
                "status": "error",
                "message": "No such account.",
                "code": "no_such_user"
            }), 404

        target_user = row.get('username')
    else:
        # A group is reported by the people inside it: an outsider cannot
        # report a room he cannot read, and the owner cannot report his own.
        room_row = mongo.db.custom_rooms.find_one({"room_id": target_id})

        if not room_row:
            return jsonify({
                "status": "error",
                "message": "That group does not exist.",
                "code": "no_such_group"
            }), 404

        inside = (
            me in (room_row.get('members') or [])
            or room_row.get('creator') == me
            or is_admin()
        )

        if not inside:
            return jsonify({
                "status": "error",
                "message": "Only a member of a group can report it.",
                "code": "not_a_member"
            }), 403

        if room_row.get('creator') == me:
            return jsonify({
                "status": "error",
                "message": "You cannot report a group you own.",
                "field": "target_id"
            }), 400

        target_user = room_row.get('creator')
        room = target_id
        room_name = room_row.get('room_name') or ''
        member_count = len(room_row.get('members') or [])
        excerpt = (room_row.get('description') or '')[:CHAT_REPORT_EXCERPT]

    if target_user == me:
        return jsonify({
            "status": "error",
            "message": "You cannot report yourself.",
            "field": "target_id"
        }), 400

    existing = mongo.db[CHAT_REPORTS_COLLECTION].find_one({
        "target_type": target_type,
        "target_id": target_id,
        "reporter": me,
        "kind": kind,
        "status": "open"
    })

    if existing:
        return jsonify({
            "status": "success",
            "report_id": str(existing['_id']),
            "already_reported": True
        }), 200

    now = utc_now()

    doc = {
        "target_type": target_type,
        "target_id": target_id,
        "target_user": target_user,
        "room": room,
        "room_name": room_name,
        "member_count": member_count,
        "excerpt": excerpt,
        "kind": kind,
        "reason": reason,
        "reporter": me,
        "reporter_id": str(user['_id']),
        "status": "open",
        "created_at": now,
        "resolved_at": None,
        "resolved_by": None,
        "action": None
    }

    result = mongo.db[CHAT_REPORTS_COLLECTION].insert_one(doc)

    return jsonify({
        "status": "success",
        "report_id": str(result.inserted_id),
        "kind": kind
    }), 201


def chat_report_out(row):
    created = row.get('created_at')

    return {
        "report_id": str(row.get('_id')),
        "target_type": row.get('target_type'),
        "target_id": row.get('target_id'),
        "target_user": row.get('target_user'),
        "room": row.get('room'),
        "room_name": row.get('room_name'),
        "member_count": row.get('member_count'),
        "excerpt": row.get('excerpt'),
        "kind": row.get('kind'),
        "reason": row.get('reason'),
        "reporter": row.get('reporter'),
        "status": row.get('status'),
        "action": row.get('action'),
        "created_at": iso_utc(created) if created else None
    }


@app.route('/api/admin/chat-reports', methods=['GET'])
def admin_chat_reports():
    admin, error = admin_or_forbidden()

    if error:
        return error

    status = (request.args.get('status') or 'open').strip().lower()

    if status not in ('open', 'closed', 'all'):
        status = 'open'

    query = {} if status == 'all' else {"status": status}

    rows = mongo.db[CHAT_REPORTS_COLLECTION].find(query).sort(
        [("created_at", -1), ("_id", -1)]
    ).limit(100)

    reports = [chat_report_out(row) for row in rows]

    return jsonify({
        "status": "success",
        "count": len(reports),
        "reports": reports
    }), 200


@app.route('/api/admin/chat-reports/<report_id>/resolve', methods=['POST'])
def admin_resolve_chat_report(report_id):
    admin, error = admin_or_forbidden()

    if error:
        return error

    object_id = safe_object_id(report_id)

    if not object_id:
        return jsonify({
            "status": "error",
            "message": "Invalid report ID",
            "field": "report_id"
        }), 400

    data = request.get_json(silent=True) or {}
    action = (data.get('action') or 'dismissed').strip().lower()

    if action not in ('dismissed', 'actioned'):
        return jsonify({
            "status": "error",
            "message": "action must be dismissed or actioned.",
            "field": "action"
        }), 400

    row = mongo.db[CHAT_REPORTS_COLLECTION].find_one({"_id": object_id})

    if not row:
        return jsonify({
            "status": "error",
            "message": "No such report.",
            "code": "no_such_report"
        }), 404

    mongo.db[CHAT_REPORTS_COLLECTION].update_one(
        {"_id": object_id},
        {"$set": {
            "status": "closed",
            "action": action,
            "resolved_at": utc_now(),
            "resolved_by": admin.get('username')
        }}
    )

    return jsonify({"status": "success", "action": action}), 200


@app.route('/api/community/request-verification', methods=['POST', 'OPTIONS'])
def request_verification():
    """Ask for the badge, with a reason an admin can judge."""
    if request.method == 'OPTIONS':
        return make_response('', 204)

    user = getattr(g, 'current_user', None)
    username = (user or {}).get('username')

    if not username:
        return jsonify({
            "status": "error",
            "message": "Sign in first.",
            "code": "auth_required"
        }), 401

    if author_verified(username):
        return jsonify({
            "status": "success",
            "already_verified": True
        }), 200

    data = request.get_json(silent=True) or {}
    reason = data.get('reason')

    if not isinstance(reason, str) or not reason.strip():
        return jsonify({
            "status": "error",
            "message": "Say why you should be verified.",
            "field": "reason"
        }), 400

    existing = mongo.db[VERIFICATION_REQUESTS_COLLECTION].find_one({
        "username": username,
        "status": "open"
    })

    if existing:
        return jsonify({
            "status": "success",
            "request_id": str(existing['_id']),
            "already_requested": True
        }), 200

    result = mongo.db[VERIFICATION_REQUESTS_COLLECTION].insert_one({
        "username": username,
        "reason": reason.strip()[:CHAT_REPORT_REASON_MAX],
        "status": "open",
        "created_at": utc_now()
    })

    notify_staff(
        'verification',
        username,
        text=(reason or '').strip()[:120],
        target='verification'
    )

    return jsonify({
        "status": "success",
        "request_id": str(result.inserted_id)
    }), 201


@app.route('/api/admin/verification-requests', methods=['GET'])
def admin_verification_requests():
    admin, error = admin_or_forbidden()

    if error:
        return error

    rows = mongo.db[VERIFICATION_REQUESTS_COLLECTION].find(
        {"status": "open"}
    ).sort([("created_at", -1), ("_id", -1)]).limit(100)

    requests_out = []

    for row in rows:
        created = row.get('created_at')
        requests_out.append({
            "request_id": str(row.get('_id')),
            "username": row.get('username'),
            "reason": row.get('reason'),
            "created_at": iso_utc(created) if created else None
        })

    return jsonify({
        "status": "success",
        "count": len(requests_out),
        "requests": requests_out
    }), 200

@app.route(
    '/api/admin/verification/<request_id>/reject',
    methods=['POST']
)
def admin_reject_verification_request(request_id):
    """Turn a badge request down, and keep the reason with it.

    The queue only ever showed open requests, so before this a request could
    be answered by granting the badge and by nothing else.
    """
    admin, error = admin_or_forbidden()

    if error:
        return error

    reason, error = verification_reason_or_error(request.get_json(silent=True))

    if error:
        return error

    row = None

    try:
        row = mongo.db[VERIFICATION_REQUESTS_COLLECTION].find_one(
            {"_id": ObjectId(request_id)}
        )
    except Exception:
        row = None

    if not row:
        return jsonify({
            "status": "error",
            "message": "That request was not found."
        }), 404

    if row.get('status') != 'open':
        return jsonify({
            "status": "success",
            "request_id": request_id,
            "username": row.get('username'),
            "already": True,
            "state": row.get('status')
        }), 200

    now = utc_now()

    mongo.db[VERIFICATION_REQUESTS_COLLECTION].update_one(
        {"_id": row['_id']},
        {"$set": {
            "status": "rejected",
            "rejected_at": now,
            "rejected_by": (admin or {}).get('username'),
            "rejection_reason": reason
        }}
    )

    audit(
        admin,
        "verification.reject",
        {"username": row.get('username'), "_id": row.get('user_id') or ''},
        {"reason": reason, "request_id": request_id}
    )

    return jsonify({
        "status": "success",
        "request_id": request_id,
        "username": row.get('username'),
        "rejected": True,
        "reason": reason
    }), 200


@app.route(
    '/api/admin/verification/<request_id>/approve',
    methods=['POST']
)
def admin_approve_verification_request(request_id):
    """Grant the badge a request asked for, and close the request with it.

    Granting by hand already worked from the lookup tab. This is the same
    grant reached from the queue, so whoever answers the queue does not have
    to retype the name and can see what it was asked for.
    """
    admin, error = admin_or_forbidden()

    if error:
        return error

    reason, error = verification_reason_or_error(request.get_json(silent=True))

    if error:
        return error

    row = None

    try:
        row = mongo.db[VERIFICATION_REQUESTS_COLLECTION].find_one(
            {"_id": ObjectId(request_id)}
        )
    except Exception:
        row = None

    if not row:
        return jsonify({
            "status": "error",
            "message": "That request was not found."
        }), 404

    if row.get('status') != 'open':
        return jsonify({
            "status": "success",
            "request_id": request_id,
            "username": row.get('username'),
            "already": True,
            "state": row.get('status')
        }), 200

    target = mongo.db.users.find_one({"username": row.get('username')})

    if not target:
        return jsonify({
            "status": "error",
            "message": "That account does not exist any more."
        }), 404

    record = set_verified(admin, target, True, reason)

    mongo.db[VERIFICATION_REQUESTS_COLLECTION].update_one(
        {"_id": row['_id']},
        {"$set": {
            "status": "approved",
            "answered_at": utc_now(),
            "answered_by": (admin or {}).get('username'),
            "answer_reason": reason
        }}
    )

    audit(
        admin,
        "verification.approve",
        {"username": row.get('username'), "_id": target['_id']},
        {"reason": reason, "request_id": request_id}
    )

    return jsonify({
        "status": "success",
        "request_id": request_id,
        "username": row.get('username'),
        "approved": True,
        "reason": reason,
        "verification": verification_out(record)
    }), 200


# ---------------------------------------------------------------------------
# Staff: who may hold a role, and the record of what they did with it.
# ---------------------------------------------------------------------------

STAFF_ROLE_NAMES = ('super_admin', 'admin', 'moderator', 'service')


def admin_usernames_from_env():
    return [
        name.strip()
        for name in os.environ.get('ADMIN_USERNAMES', '').split(',')
        if name.strip()
    ]


def admin_others(exclude_id):
    """
    How many other accounts can still act as admin.

    The last one is protected: an admin may not demote or ban the only account
    that can undo it, which is how a site locks itself out.
    """
    names = admin_usernames_from_env()
    query = {
        "$or": [
            {"role": "admin"},
            {"role": SUPER_ADMIN_ROLE},
            {"username": {"$in": names}}
        ]
    }

    total = 0

    for doc in mongo.db.users.find(query, {"_id": 1}):
        if str(doc['_id']) == str(exclude_id):
            continue
        total += 1

    return total


def staff_out(user):
    return {
        "username": user.get('username'),
        "display_name": user.get('display_name') or user.get('username'),
        "role": user.get('role') or 'user',
        "banned": bool(user.get('banned')),
        "verified": bool(user.get('verified')),
        "is_env_admin": user.get('username') in admin_usernames_from_env(),
    }


@app.route('/api/admin/staff', methods=['GET'])
def admin_staff_list():
    """Every account that holds a role, plus anyone promoted by env."""
    admin, error = admin_or_forbidden()
    if error:
        return error

    names = admin_usernames_from_env()
    query = {
        "$or": [
            {"role": {"$in": list(STAFF_ROLE_NAMES)}},
            {"username": {"$in": names}}
        ]
    }

    rows = [
        staff_out(doc)
        for doc in mongo.db.users.find(query).sort('username', 1)
    ]

    return jsonify({
        "status": "success",
        "staff": rows,
        "roles": list(STAFF_ROLE_NAMES),
        "admin_count": admin_others(None)
    }), 200


@app.route('/api/admin/staff/<username>/role', methods=['POST'])
def admin_staff_set_role(username):
    """Give an account a role, or take it away, with the change on the record."""
    admin, error = super_admin_or_forbidden()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    role = (data.get('role') or '').strip().lower()

    if role not in STAFF_ROLE_NAMES and role != 'user':
        return jsonify({
            "status": "error",
            "message": "Unknown role.",
            "field": "role"
        }), 400

    # The owner role is not handed out from the panel: it is named on the
    # deployment, so nobody can promote themselves to it.
    if role == SUPER_ADMIN_ROLE:
        return jsonify({
            "status": "error",
            "message": "The owner role is set on the deployment, not from here.",
            "code": "super_admin_locked"
        }), 403

    target, error = member_by_username_or_error(username)
    if error:
        return error

    if is_super_admin(target):
        return jsonify({
            "status": "error",
            "message": "The platform owner's role is not changed from here.",
            "code": "super_admin_locked"
        }), 403

    was_admin = (target.get('role') == 'admin'
                 or target.get('username') in admin_usernames_from_env())

    if was_admin and role != 'admin' and admin_others(target['_id']) == 0:
        return jsonify({
            "status": "error",
            "message": "This is the last admin. Give someone else the role first.",
            "code": "last_admin"
        }), 409

    # A role change retires every session that account already holds, so a
    # demoted admin loses their powers on the next request, not at logout.
    mongo.db.users.update_one(
        {"_id": target['_id']},
        {
            "$set": {"role": role},
            "$inc": {"token_version": 1}
        }
    )

    audit(admin, "staff.role", target, {
        "from": target.get('role') or 'user',
        "to": role
    })

    target = mongo.db.users.find_one({"_id": target['_id']})

    return jsonify({
        "status": "success",
        "staff": staff_out(target)
    }), 200


@app.route('/api/admin/audit', methods=['GET'])
def admin_audit_list():
    """The newest sensitive actions, for the audit tab."""
    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        limit = int(request.args.get('limit', 50))
    except (TypeError, ValueError):
        limit = 50

    limit = max(1, min(limit, 200))

    rows = []

    for doc in mongo.db[AUDIT_COLLECTION].find().sort('at', -1).limit(limit):
        rows.append({
            "action": doc.get('action'),
            "actor": doc.get('actor_username'),
            "target": doc.get('target_username'),
            "detail": doc.get('detail') or {},
            "at": iso_utc(doc.get('at')) if doc.get('at') else None,
            "ip": doc.get('ip')
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "entries": rows
    }), 200


@app.route('/api/admin/settings', methods=['GET', 'POST', 'OPTIONS'])
def admin_site_settings():
    """Read or change the site settings, with the change on the record."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = super_admin_or_forbidden()
    if error:
        return error

    if request.method == 'GET':
        current = site_settings()
        current['status'] = 'success'
        return jsonify(current), 200

    data = request.get_json(silent=True) or {}
    update = {}

    if 'support_phone' in data:
        phone = str(data.get('support_phone') or '').strip()
        digits = phone.replace('+', '').replace(' ', '').replace('-', '')

        if phone and (not digits.isdigit() or len(digits) < 8 or len(digits) > 15):
            return jsonify({
                "status": "error",
                "message": "That does not look like a phone number.",
                "field": "support_phone"
            }), 400

        update['support_phone'] = phone or SUPPORT_PHONE

    if 'support_email' in data:
        email = str(data.get('support_email') or '').strip()

        if email and not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]{2,}$', email):
            return jsonify({
                "status": "error",
                "message": "That does not look like an email address.",
                "field": "support_email"
            }), 400

        update['support_email'] = email or SUPPORT_EMAIL_DEFAULT

    if not update:
        return jsonify({
            "status": "error",
            "message": "Nothing to change."
        }), 400

    update['updated_at'] = utc_now()
    update['updated_by'] = admin.get('username')

    mongo.db.settings.update_one(
        {"_id": SITE_SETTINGS_ID},
        {"$set": update},
        upsert=True
    )

    audit(admin, "settings.update", None, {
        key: value for key, value in update.items()
        if key not in ('updated_at', 'updated_by')
    })

    current = site_settings()
    current['status'] = 'success'
    return jsonify(current), 200


@app.route('/api/admin/accounts', methods=['GET'])
def admin_accounts():
    """
    Every account, newest first, with the facts an admin needs to decide.

    Searching is a plain case-insensitive match on the username and the email,
    which is what someone types when a person writes in about their account.
    """
    admin, error = admin_or_forbidden()
    if error:
        return error

    query_text = (request.args.get('q') or '').strip()
    try:
        limit = int(request.args.get('limit', 50))
    except (TypeError, ValueError):
        limit = 50

    limit = max(1, min(limit, 200))

    query = {}

    if query_text:
        pattern = re.compile(re.escape(query_text), re.IGNORECASE)
        query = {
            "$or": [
                {"username": pattern},
                {"email": pattern},
                {"display_name": pattern}
            ]
        }

    names = admin_usernames_from_env()
    rows = []

    for doc in mongo.db.users.find(query).sort('created_at', -1).limit(limit):
        rows.append({
            "username": doc.get('username'),
            "display_name": doc.get('display_name') or doc.get('username'),
            "email": doc.get('email'),
            "role": doc.get('role') or 'user',
            "is_env_admin": doc.get('username') in names,
            "verified": bool(doc.get('verified')),
            "email_verified": email_verified(doc),
            "banned": bool(doc.get('banned')),
            "banned_reason": doc.get('banned_reason'),
            "created_at": iso_utc(doc['created_at'])
            if doc.get('created_at') else None,
            "user_id": str(doc['_id']),
            "tier": tier_of(doc),
            "tier_ends_at": iso_utc(doc.get('tier_ends_at'))
            if doc.get('tier_ends_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "accounts": rows
    }), 200


@app.route('/api/admin/messages/<msg_id>/purge', methods=['POST'])


def admin_purge_message(msg_id):
    """Remove one chat message for good, with the reason on the record.

    Section 16 hides a message and keeps the row so the room shows a gap. A
    test account's message has no place in a real conversation, and a
    tombstone keeps it in the history it was never part of, so this removes
    the row itself. It answers for one message by id and nothing else.
    """
    admin, error = admin_or_forbidden()

    if error:
        return error

    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or '').strip()

    if not reason:
        return jsonify({
            "status": "error",
            "message": "Say why this message is being removed.",
            "field": "reason"
        }), 400

    try:
        oid = ObjectId(msg_id)
    except Exception:
        return jsonify({
            "status": "error",
            "message": "No such message."
        }), 404

    message = mongo.db.community_messages.find_one({"_id": oid})

    if not message:
        return jsonify({
            "status": "error",
            "message": "No such message."
        }), 404

    # Replies point at this row, so they go with it rather than hang on a
    # parent that no longer exists.
    replies = mongo.db.community_messages.delete_many({"reply_to": str(oid)}).deleted_count

    mongo.db.community_messages.delete_one({"_id": oid})

    audit(admin, "message.purge", {"_id": oid, "username": message.get('username')}, {
        "reason": reason,
        "room": message.get('room'),
        "author": message.get('username'),
        "excerpt": (message.get('message') or '')[:120],
        "replies_removed": replies
    })

    return jsonify({
        "status": "success",
        "message_id": str(oid),
        "author": message.get('username'),
        "room": message.get('room'),
        "replies_removed": replies
    }), 200


@app.route('/api/admin/posts/<post_id>/delete', methods=['POST'])
def admin_delete_post(post_id):
    """
    Take down any post, with the reason on the record.

    The row and its comments go, and the files behind them, so nothing is left
    to show up again in a feed that forgot to filter it.
    """
    admin, error = admin_or_forbidden()
    if error:
        return error

    data = request.get_json(silent=True) or {}
    reason = (data.get('reason') or '').strip()

    if not reason:
        return jsonify({
            "status": "error",
            "message": "Say why this post is being taken down.",
            "field": "reason"
        }), 400

    try:
        oid = ObjectId(post_id)
    except Exception:
        return jsonify({
            "status": "error",
            "message": "No such post."
        }), 404

    post = mongo.db.community_posts.find_one({"_id": oid})

    if not post:
        return jsonify({
            "status": "error",
            "message": "No such post."
        }), 404

    files = 0

    for item in (post.get('media') or []):
        files += delete_community_file((item or {}).get('url'))

    comments = mongo.db.community_post_comments.delete_many(
        {"post_id": str(post['_id'])}
    ).deleted_count

    mongo.db[STORY_VIEWS_COLLECTION].delete_many({"story_id": str(oid)})

    mongo.db[STORY_LIKES_COLLECTION].delete_many({"story_id": str(oid)})

    mongo.db.community_posts.delete_one({"_id": oid})

    audit(admin, "post.delete", None, {
        "post_id": str(oid),
        "author": post.get('username'),
        "reason": reason
    })

    mongo.db[MODERATION_LOG_COLLECTION].insert_one({
        "action": "post.delete",
        "post_id": str(oid),
        "author": post.get('username'),
        "reason": reason,
        "actor_id": str(admin['_id']),
        "actor_username": admin.get('username'),
        "at": utc_now(),
        "ip": client_ip()
    })

    return jsonify({
        "status": "success",
        "deleted": True,
        "post_id": str(oid),
        "comments_removed": comments,
        "media_removed": files
    }), 200


# ---------------------------------------------------------------------------
# Contests: an admin opens one with a prize and a closing time, members enter
# once, and the admin closes it with a winner on the record.
# ---------------------------------------------------------------------------

CONTESTS_COLLECTION = 'community_contests'
CONTEST_ENTRIES_COLLECTION = 'community_contest_entries'
CONTEST_VOTES_COLLECTION = 'community_contest_votes'

# A contest outlives the account that opened it, so the name on it becomes
# this when the account is closed.
DELETED_USERNAME = 'deleted_user'

# Votes and entries are writes a member repeats, so they are counted per
# caller the way posts and comments already are.
CONTEST_ENTRY_BUCKETS = {}

CONTEST_VOTE_BUCKETS = {}


_contest_votes_backfill_done = {'done': False}


@app.before_request
def backfill_contest_votes_once():
    """Move votes that lived in an entry's array into rows of their own.

    The array could carry one member's name twice when two votes raced; a row
    per (contest, voter) cannot, so the copy keeps the first it sees and the
    unique index refuses the rest.
    """
    if _contest_votes_backfill_done['done']:

        return None

    _contest_votes_backfill_done['done'] = True

    try:

        for row in mongo.db[CONTEST_ENTRIES_COLLECTION].find(
            {"votes.0": {"$exists": True}},
            {"contest_id": 1, "votes": 1}
        ).limit(1000):

            contest_id = str(row.get('contest_id') or '')

            if not contest_id:

                continue

            for voter in (row.get('votes') or []):

                if not voter:

                    continue

                try:

                    mongo.db[CONTEST_VOTES_COLLECTION].update_one(
                        {
                            "contest_id": contest_id,
                            "voter_username": str(voter)
                        },
                        {
                            "$setOnInsert": {
                                "entry_id": str(row['_id']),
                                "at": utc_now()
                            }
                        },
                        upsert=True
                    )

                except Exception:

                    continue

            mongo.db[CONTEST_ENTRIES_COLLECTION].update_one(
                {"_id": row['_id']},
                {"$unset": {"votes": ""}}
            )

    except Exception as backfill_error:

        print('[contests] vote backfill skipped', repr(backfill_error)[:120])

    return None


def contest_votes_by_entry(contest_id):
    """How many votes each entry carries, counted from the vote rows."""
    counts = {}

    for row in mongo.db[CONTEST_VOTES_COLLECTION].aggregate([
        {"$match": {"contest_id": contest_id}},
        {"$group": {"_id": "$entry_id", "n": {"$sum": 1}}}
    ]):

        counts[str(row.get('_id'))] = int(row.get('n') or 0)

    return counts


def contest_vote_rows(contest_id, voter):
    """The entries this member voted for in one contest: at most one."""
    if not voter:

        return set()

    return {
        str(row.get('entry_id'))
        for row in mongo.db[CONTEST_VOTES_COLLECTION].find(
            {"contest_id": contest_id, "voter_username": voter},
            {"entry_id": 1}
        )
    }


def contest_entry_state(row, viewer, counts=None, my_entry_ids=None):
    """One entry, with its votes and what the viewer did about it."""

    entry_id = str(row['_id'])

    return {
        "entry_id": entry_id,
        "username": row.get('username'),
        "note": row.get('note') or '',
        "at": iso_utc(row.get('at')) if row.get('at') else None,
        "votes": int((counts or {}).get(entry_id, 0)),
        "my_vote": bool(viewer) and entry_id in (my_entry_ids or set()),
        "mine": bool(viewer) and row.get('username') == viewer
    }


def contest_state(doc, username=None):
    now = utc_now()
    ends_at = doc.get('ends_at')
    is_open = (
        doc.get('status') == 'open'
        and (ends_at is None or ends_at > now)
    )

    return {
        "id": str(doc['_id']),
        "title": doc.get('title'),
        "body": doc.get('body') or '',
        "prize": doc.get('prize') or '',
        "status": "open" if is_open else (doc.get('status') or 'closed'),
        "ends_at": iso_utc(ends_at) if ends_at else None,
        "created_at": iso_utc(doc['created_at']) if doc.get('created_at') else None,
        "entries": mongo.db[CONTEST_ENTRIES_COLLECTION].count_documents(
            {"contest_id": str(doc['_id'])}
        ),
        "winner": doc.get('winner_username'),
        "winner_votes": int(doc.get('winner_votes') or 0),
        "winner_tied": bool(doc.get('winner_tied')),
        "winner_source": doc.get('winner_source') or None,
        "entered": bool(username) and mongo.db[CONTEST_ENTRIES_COLLECTION].find_one(
            {"contest_id": str(doc['_id']), "username": username}
        ) is not None
    }


def contest_entries_ranked(contest_id, viewer=None):
    """Every entry, the one with the most votes first; ties by who got in first.

    Every entry is read, not the first page of them: a contest with more
    entries than a page still names the entry the votes named.
    """
    rows = list(mongo.db[CONTEST_ENTRIES_COLLECTION].find(
        {"contest_id": contest_id}
    ))

    counts = contest_votes_by_entry(contest_id)
    mine = contest_vote_rows(contest_id, viewer)

    rows.sort(key=lambda row: (
        -counts.get(str(row['_id']), 0),
        row.get('at') or utc_now()
    ))

    return [contest_entry_state(row, viewer, counts, mine) for row in rows]


def contest_winner_from_votes(contest_id):
    """The entry with the most votes, and whether the top was a tie.

    Nobody wins a contest on zero votes: the staff names that winner by hand.
    """
    ranked = contest_entries_ranked(contest_id)

    if not ranked:
        return None, 0, False

    top = ranked[0]['votes']

    if top <= 0:
        return None, 0, False

    tied = sum(1 for row in ranked if row['votes'] == top) > 1

    return ranked[0]['username'], top, tied


@app.route('/api/community/contests', methods=['GET'])
def community_contests():
    """Open contests first, then the ones that just closed."""
    user = getattr(g, 'current_user', None)
    username = (user or {}).get('username')

    rows = [
        contest_state(doc, username)
        for doc in mongo.db[CONTESTS_COLLECTION].find().sort('created_at', -1).limit(50)
    ]

    rows.sort(key=lambda row: (row['status'] != 'open', row['ends_at'] or ''))

    return jsonify({
        "status": "success",
        "count": len(rows),
        "contests": rows
    }), 200


@app.route('/api/community/contests/<contest_id>/enter', methods=['POST'])
def community_enter_contest(contest_id):
    """Enter once, while it is open."""
    user = getattr(g, 'current_user', None)
    if not user:
        return jsonify({
            "status": "error",
            "message": "Not signed in.",
            "code": "auth_required"
        }), 401

    if user.get('banned'):
        return jsonify({
            "status": "error",
            "message": "This account is banned from the community.",
            "code": "banned"
        }), 403

    if rate_limited(CONTEST_ENTRY_BUCKETS, client_ip(), 30, 3600):

        return jsonify({
            "status": "error",
            "message": "Too many contest entries. Try again in a while."
        }), 429

    data = request.get_json(silent=True) or {}
    note = (data.get('note') or '').strip()

    if not note or len(note) > 300:
        return jsonify({
            "status": "error",
            "message": "Say what you are entering, in 300 characters or fewer.",
            "field": "note"
        }), 400

    if not buddy_text_is_clean(note):
        return jsonify({
            "status": "error",
            "message": "Keep phone numbers, addresses and links out of an entry; talk here instead.",
            "field": "note"
        }), 400

    try:
        oid = ObjectId(contest_id)
    except Exception:
        oid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    state = contest_state(doc, user.get('username'))

    if state['status'] != 'open':
        return jsonify({
            "status": "error",
            "message": "This contest is closed.",
            "code": "contest_closed"
        }), 409

    if state['entered']:
        return jsonify({
            "status": "error",
            "message": "You are already in.",
            "code": "already_entered"
        }), 409

    try:
        mongo.db[CONTEST_ENTRIES_COLLECTION].insert_one({
            "contest_id": str(doc['_id']),
            "username": user.get('username'),
            "note": note,
            "at": utc_now()
        })
    except Exception:
        # The unique index is the real guard: two taps cannot enter twice.
        return jsonify({
            "status": "error",
            "message": "You are already in.",
            "code": "already_entered"
        }), 409

    notify_staff(
        'contest_entry',
        user.get('username'),
        text=str(doc.get('title') or 'Contest')[:120],
        target='contest'
    )

    return jsonify({
        "status": "success",
        "contest": contest_state(doc, user.get('username'))
    }), 201


@app.route('/api/community/contests/<contest_id>', methods=['GET'])
def community_contest(contest_id):
    """One contest, with every entry ranked by the votes it carries."""
    user = getattr(g, 'current_user', None)
    username = (user or {}).get('username')

    try:
        oid = ObjectId(contest_id)
    except Exception:
        oid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    rows = contest_entries_ranked(str(doc['_id']), username)

    return jsonify({
        "status": "success",
        "contest": contest_state(doc, username),
        "entries": rows
    }), 200


@app.route('/api/community/contests/<contest_id>/entries/<entry_id>/vote',
           methods=['POST', 'DELETE', 'OPTIONS'])
def community_vote_contest_entry(contest_id, entry_id):
    """One vote per member, on somebody else's entry, while it is open."""
    if request.method == 'OPTIONS':
        return ('', 204)

    user = getattr(g, 'current_user', None)
    username = (user or {}).get('username')

    if not username:
        return jsonify({
            "status": "error",
            "message": "Sign in to vote.",
            "code": "auth_required"
        }), 401

    if rate_limited(
        CONTEST_VOTE_BUCKETS,
        username + '|' + client_ip(),
        120,
        3600
    ):

        return jsonify({
            "status": "error",
            "message": "Too many votes. Try again in a while."
        }), 429

    try:
        oid = ObjectId(contest_id)
        eid = ObjectId(entry_id)
    except Exception:
        oid = eid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    if contest_state(doc, username)['status'] != 'open':
        return jsonify({
            "status": "error",
            "message": "Voting closed with the contest.",
            "code": "contest_closed"
        }), 409

    entry = mongo.db[CONTEST_ENTRIES_COLLECTION].find_one({
        "_id": eid,
        "contest_id": str(doc['_id'])
    }) if eid else None

    if not entry:
        return jsonify({
            "status": "error",
            "message": "No such entry."
        }), 404

    if entry.get('username') == username:
        return jsonify({
            "status": "error",
            "message": "You cannot vote for your own entry.",
            "code": "own_entry"
        }), 400

    if request.method == 'DELETE':
        mongo.db[CONTEST_VOTES_COLLECTION].delete_one({
            "contest_id": str(doc['_id']),
            "voter_username": username
        })
    else:
        # One row per member per contest, so voting again moves the vote in a
        # single write: two requests at once cannot leave a member counted
        # twice, which the array this replaced could.
        mongo.db[CONTEST_VOTES_COLLECTION].update_one(
            {
                "contest_id": str(doc['_id']),
                "voter_username": username
            },
            {
                "$set": {
                    "entry_id": str(entry['_id']),
                    "at": utc_now()
                }
            },
            upsert=True
        )

    counts = contest_votes_by_entry(str(doc['_id']))
    mine = contest_vote_rows(str(doc['_id']), username)
    fresh = mongo.db[CONTEST_ENTRIES_COLLECTION].find_one({"_id": entry['_id']})

    return jsonify({
        "status": "success",
        "entry": contest_entry_state(fresh, username, counts, mine)
    }), 200


@app.route('/api/admin/contests', methods=['GET', 'POST', 'OPTIONS'])
def admin_contests():
    """List every contest, or open a new one."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    if request.method == 'GET':
        rows = [
            contest_state(doc)
            for doc in mongo.db[CONTESTS_COLLECTION].find().sort('created_at', -1).limit(100)
        ]
        return jsonify({
            "status": "success",
            "count": len(rows),
            "contests": rows
        }), 200

    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip()
    body = (data.get('body') or '').strip()[:2000]
    prize = (data.get('prize') or '').strip()[:200]
    ends_at = (data.get('ends_at') or '').strip()

    if not title or len(title) > 120:
        return jsonify({
            "status": "error",
            "message": "A contest needs a title of 120 characters or fewer.",
            "field": "title"
        }), 400

    if not prize:
        return jsonify({
            "status": "error",
            "message": "Say what the prize is.",
            "field": "prize"
        }), 400

    parsed_end = None

    if ends_at:
        try:
            parsed_end = datetime.fromisoformat(
                ends_at.replace('Z', '+00:00')
            )

            if parsed_end.tzinfo is not None:
                parsed_end = parsed_end.astimezone(
                    timezone.utc
                ).replace(tzinfo=None)

            if parsed_end <= utc_now():
                return jsonify({
                    "status": "error",
                    "message": "The closing time has to be in the future.",
                    "field": "ends_at"
                }), 400
        except ValueError:
            return jsonify({
                "status": "error",
                "message": "That closing time is not a date I can read.",
                "field": "ends_at"
            }), 400

    doc = {
        "title": title,
        "body": body,
        "prize": prize,
        "ends_at": parsed_end,
        "status": "open",
        "created_at": utc_now(),
        "created_by": admin.get('username')
    }

    mongo.db[CONTESTS_COLLECTION].insert_one(doc)

    audit(admin, "contest.create", None, {
        "title": title,
        "prize": prize
    })

    # A new contest is worth telling people about: one row each, and the
    # person who opened it does not notify themselves.
    announced = 0

    for row in mongo.db.users.find({}, {"username": 1}):

        name = row.get('username')

        if not name or name == admin.get('username'):

            continue

        if notify(
            name,
            'contest_announcement',
            admin.get('username'),
            text='New contest: ' + title + ' - prize: ' + prize + '.',
            contest_id=str(doc.get('_id') or '')
        ):

            announced += 1

    return jsonify({
        "status": "success",
        "contest": contest_state(doc)
    }), 201


@app.route('/api/admin/contests/<contest_id>/close', methods=['POST'])
def admin_close_contest(contest_id):
    """Close a contest and name the winner, on the record."""
    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        oid = ObjectId(contest_id)
    except Exception:
        oid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    data = request.get_json(silent=True) or {}
    winner = (data.get('winner') or '').strip()
    winner_votes = 0
    winner_tied = False
    winner_source = 'admin'

    if winner:
        entered = mongo.db[CONTEST_ENTRIES_COLLECTION].find_one({
            "contest_id": str(doc['_id']),
            "username": winner
        })

        if not entered:
            return jsonify({
                "status": "error",
                "message": "That account did not enter this contest.",
                "field": "winner"
            }), 400

        winner_votes = mongo.db[CONTEST_VOTES_COLLECTION].count_documents({
            "contest_id": str(doc['_id']),
            "entry_id": str(entered['_id'])
        })

    else:
        # Nobody named a winner, so the votes do: the top entry, and on a tie
        # the one that got in first.
        winner, winner_votes, winner_tied = contest_winner_from_votes(
            str(doc['_id'])
        )
        winner_source = 'votes'

    mongo.db[CONTESTS_COLLECTION].update_one(
        {"_id": doc['_id']},
        {"$set": {
            "status": "closed",
            "winner_username": winner or None,
            "winner_votes": winner_votes,
            "winner_tied": winner_tied,
            "winner_source": winner_source,
            "closed_at": utc_now(),
            "closed_by": admin.get('username')
        }}
    )

    audit(admin, "contest.close", None, {
        "contest_id": str(doc['_id']),
        "title": doc.get('title'),
        "winner": winner or None,
        "winner_votes": winner_votes,
        "winner_tied": winner_tied,
        "winner_source": winner_source
    })

    # Everyone who entered hears how it ended: the winner by name, and the
    # rest with the result.
    for entry in mongo.db[CONTEST_ENTRIES_COLLECTION].find(
        {"contest_id": str(doc['_id'])}, {"username": 1}
    ):

        entrant = entry.get('username')

        if not entrant:

            continue

        won = bool(winner) and entrant == winner

        notify(
            entrant,
            'contest_result',
            admin.get('username'),
            text=(
                'You won "' + str(doc.get('title') or 'the contest') + '".'
                if won
                else '"' + str(doc.get('title') or 'A contest') + '" closed'
                     + (' - the winner is ' + winner if winner else '')
                     + '.'
            ),
            contest_id=str(doc['_id'])
        )
    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": doc['_id']})

    return jsonify({
        "status": "success",
        "contest": contest_state(doc)
    }), 200


@app.route('/api/admin/contests/<contest_id>/winner', methods=['POST', 'OPTIONS'])
def admin_set_contest_winner(contest_id):
    """Name the winner by hand, before or after the contest closes."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        oid = ObjectId(contest_id)
    except Exception:
        oid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    data = request.get_json(silent=True) or {}
    winner = (data.get('winner') or '').strip()
    votes = 0

    if winner:
        entry = mongo.db[CONTEST_ENTRIES_COLLECTION].find_one({
            "contest_id": str(doc['_id']),
            "username": winner
        })

        if not entry:
            return jsonify({
                "status": "error",
                "message": "That account did not enter this contest.",
                "field": "winner"
            }), 400

        votes = mongo.db[CONTEST_VOTES_COLLECTION].count_documents({
            "contest_id": str(doc['_id']),
            "entry_id": str(entry['_id'])
        })

    mongo.db[CONTESTS_COLLECTION].update_one(
        {"_id": doc['_id']},
        {"$set": {
            "winner_username": winner or None,
            "winner_votes": votes,
            "winner_tied": False,
            "winner_source": 'admin' if winner else 'cleared'
        }}
    )

    audit(admin, "contest.winner", None, {
        "contest_id": str(doc['_id']),
        "title": doc.get('title'),
        "winner": winner or None
    })

    if winner:
        notify(
            winner,
            'contest_result',
            admin.get('username'),
            text='The staff named you the winner of "' + str(doc.get('title') or 'a contest') + '".',
            contest_id=str(doc['_id'])
        )

    fresh = mongo.db[CONTESTS_COLLECTION].find_one({"_id": doc['_id']})

    return jsonify({
        "status": "success",
        "contest": contest_state(fresh)
    }), 200


@app.route(
    '/api/admin/contests/<contest_id>',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def admin_edit_contest(contest_id):
    """Fix a contest that is still open, or take it away for good."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    if request.method == 'DELETE':
        return admin_remove_contest(admin, contest_id)

    try:
        oid = ObjectId(contest_id)
    except Exception:
        oid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    if contest_state(doc)['status'] != 'open':
        return jsonify({
            "status": "error",
            "message": "A closed contest stays as it closed.",
            "code": "contest_closed"
        }), 409

    data = request.get_json(silent=True) or {}
    changes = {}

    if 'title' in data:
        title = (data.get('title') or '').strip()

        if not title or len(title) > 120:
            return jsonify({
                "status": "error",
                "message": "A contest needs a title of 120 characters or fewer.",
                "field": "title"
            }), 400

        changes['title'] = title

    if 'body' in data:
        changes['body'] = (data.get('body') or '').strip()[:2000]

    if 'prize' in data:
        prize = (data.get('prize') or '').strip()

        if not prize:
            return jsonify({
                "status": "error",
                "message": "Say what the prize is.",
                "field": "prize"
            }), 400

        changes['prize'] = prize[:200]

    if 'ends_at' in data:
        ends_at = (data.get('ends_at') or '').strip()
        parsed_end = None

        if ends_at:
            try:
                parsed_end = datetime.fromisoformat(ends_at.replace('Z', '+00:00'))

                if parsed_end.tzinfo is not None:
                    parsed_end = parsed_end.astimezone(
                        timezone.utc
                    ).replace(tzinfo=None)

                if parsed_end <= utc_now():
                    return jsonify({
                        "status": "error",
                        "message": "The closing time has to be in the future.",
                        "field": "ends_at"
                    }), 400

            except ValueError:
                return jsonify({
                    "status": "error",
                    "message": "That closing time is not a date I can read.",
                    "field": "ends_at"
                }), 400

        changes['ends_at'] = parsed_end

    if not changes:
        return jsonify({
            "status": "error",
            "message": "Nothing to change."
        }), 400

    mongo.db[CONTESTS_COLLECTION].update_one(
        {"_id": doc['_id']},
        {"$set": changes}
    )

    audit(admin, "contest.edit", None, {
        "contest_id": str(doc['_id']),
        "fields": sorted(changes.keys())
    })

    fresh = mongo.db[CONTESTS_COLLECTION].find_one({"_id": doc['_id']})

    return jsonify({
        "status": "success",
        "contest": contest_state(fresh)
    }), 200


@app.route('/api/admin/contests/<contest_id>/entries/<entry_id>',
           methods=['DELETE', 'OPTIONS'])
def admin_delete_contest_entry(contest_id, entry_id):
    """Take a bad entry out of a contest."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        oid = ObjectId(contest_id)
        eid = ObjectId(entry_id)
    except Exception:
        oid = eid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    entry = mongo.db[CONTEST_ENTRIES_COLLECTION].find_one({
        "_id": eid,
        "contest_id": str(doc['_id'])
    }) if eid else None

    if not entry:
        return jsonify({
            "status": "error",
            "message": "No such entry."
        }), 404

    mongo.db[CONTEST_ENTRIES_COLLECTION].delete_one({"_id": entry['_id']})

    audit(admin, "contest.entry.delete", None, {
        "contest_id": str(doc['_id']),
        "entry_id": str(entry['_id']),
        "username": entry.get('username')
    })

    notify(
        entry.get('username'),
        'contest_result',
        admin.get('username'),
        text='Your entry in "' + str(doc.get('title') or 'a contest') + '" was removed by the staff.',
        contest_id=str(doc['_id'])
    )

    return jsonify({
        "status": "success",
        "deleted": str(entry['_id'])
    }), 200


def admin_remove_contest(admin, contest_id):
    """Take a contest away, with the entries and the votes it collected."""
    try:
        oid = ObjectId(contest_id)
    except Exception:
        oid = None

    doc = mongo.db[CONTESTS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such contest."
        }), 404

    contest_key = str(doc['_id'])

    votes = mongo.db[CONTEST_VOTES_COLLECTION].delete_many(
        {"contest_id": contest_key}
    ).deleted_count
    entries = mongo.db[CONTEST_ENTRIES_COLLECTION].delete_many(
        {"contest_id": contest_key}
    ).deleted_count

    mongo.db[CONTESTS_COLLECTION].delete_one({"_id": doc['_id']})

    audit(admin, "contest.delete", None, {
        "contest_id": contest_key,
        "title": doc.get('title'),
        "entries": entries,
        "votes": votes
    })

    return jsonify({"ok": True}), 200


# ---------------------------------------------------------------------------
# Challenges: a task with a target and a window. Progress is counted from the
# rows the member already wrote inside the window, never from a counter they
# could send, and finishing one is recorded once and gives a cup.
# ---------------------------------------------------------------------------

CHALLENGES_COLLECTION = 'community_challenges'
CHALLENGE_PROGRESS_COLLECTION = 'community_challenge_progress'

# Each kind says which real rows count, and which field holds when they were
# written. A kind with no rows behind it does not exist.
CHALLENGE_KINDS = {
    'post': ('community_posts', 'created_at', 50),
    'comment': ('community_post_comments', 'created_at', 50),
    'buddy_ask': ('buddy_requests', 'created_at', 10),
    'contest_entry': ('community_contest_entries', 'at', 50)
}


def challenge_window(doc):
    """The window a challenge counts, as a range on the row's own timestamp."""
    window = {}

    if doc.get('starts_at'):
        window['$gte'] = doc['starts_at']

    if doc.get('ends_at'):
        window['$lte'] = doc['ends_at']

    return window


def challenge_count_for(doc, username):
    """How many of this member's own rows fall inside the challenge window."""
    if not username:
        return 0

    kind = doc.get('kind')

    if kind not in CHALLENGE_KINDS:
        return 0

    collection, stamp, _cap = CHALLENGE_KINDS[kind]

    query = {"username": username}

    window = challenge_window(doc)

    if window:
        query[stamp] = window

    if collection in ('community_posts', 'community_post_comments'):
        query['hidden'] = {"$ne": True}

    return mongo.db[collection].count_documents(query)


def challenge_state(doc, username=None):
    now = utc_now()
    ends_at = doc.get('ends_at')
    is_open = (
        doc.get('status') == 'open'
        and (ends_at is None or ends_at > now)
    )
    target = int(doc.get('target') or 1)
    count = challenge_count_for(doc, username) if username else 0
    done = mongo.db[CHALLENGE_PROGRESS_COLLECTION].find_one({
        "challenge_id": str(doc['_id']),
        "username": username
    }) if username else None

    return {
        "id": str(doc['_id']),
        "title": doc.get('title'),
        "body": doc.get('body') or '',
        "kind": doc.get('kind'),
        "target": target,
        "reward": doc.get('reward') or '',
        "status": "open" if is_open else (doc.get('status') or 'closed'),
        "starts_at": iso_utc(doc['starts_at']) if doc.get('starts_at') else None,
        "ends_at": iso_utc(ends_at) if ends_at else None,
        "created_at": iso_utc(doc['created_at']) if doc.get('created_at') else None,
        "created_by": doc.get('created_by'),
        "progress": min(count, target),
        "completed": bool(done),
        "completed_at": (
            iso_utc(done['completed_at'])
            if done and done.get('completed_at') else None
        )
    }


def sync_challenge_completions(username):
    """Record a finished challenge once, and say so once."""
    if not username:
        return 0

    marked = 0

    for doc in mongo.db[CHALLENGES_COLLECTION].find(
        {"status": {"$ne": "closed"}}
    ).limit(50):

        target = int(doc.get('target') or 1)

        if challenge_count_for(doc, username) < target:
            continue

        if mongo.db[CHALLENGE_PROGRESS_COLLECTION].find_one({
            "challenge_id": str(doc['_id']),
            "username": username
        }):
            continue

        try:
            mongo.db[CHALLENGE_PROGRESS_COLLECTION].insert_one({
                "challenge_id": str(doc['_id']),
                "username": username,
                "completed_at": utc_now(),
                "count": target,
                "reward": doc.get('reward') or ''
            })
        except Exception:
            # The unique index is the rule: one completion row per person.
            continue

        marked += 1

        notify(
            username,
            'challenge_complete',
            doc.get('created_by') or 'smart_traveller_admin',
            text='You finished "' + str(doc.get('title') or 'a challenge') + '".',
            challenge_id=str(doc['_id'])
        )

    return marked


def challenge_ending_notices(username, rows):
    """
    Say a challenge is nearly over, once for each member and challenge.

    It is answered on the read the page already makes, so nothing has to run
    on a timer: the first time a member looks at a challenge that ends inside
    the day, the bell says so, and never twice.
    """
    if not username:
        return 0

    now = utc_now()
    said = 0

    for row in rows:

        if row.get('status') != 'open':
            continue

        ends = parse_iso_datetime(row.get('ends_at'))

        if not ends:
            continue

        left = ends - now

        if left <= timedelta(0) or left > timedelta(hours=24):
            continue

        told = mongo.db[NOTIFICATION_COLLECTION].find_one({
            "user": username,
            "kind": 'challenge_ending',
            "challenge_id": row.get('id')
        })

        if told:
            continue

        if notify(
            username,
            'challenge_ending',
            row.get('created_by') or 'smart_traveller',
            text='One day left on ' + str(row.get('title') or 'a challenge') + '.',
            challenge_id=row.get('id')
        ):
            said += 1

    return said


@app.route('/api/community/challenges', methods=['GET', 'OPTIONS'])
def community_challenges():
    """Every challenge, with this member's own progress on each."""
    if request.method == 'OPTIONS':
        return ('', 204)

    user = getattr(g, 'current_user', None)
    username = (user or {}).get('username')

    if username:
        try:
            sync_challenge_completions(username)
        except Exception as sync_error:
            print('[challenges] sync skipped', repr(sync_error)[:120])

    rows = [
        challenge_state(doc, username)
        for doc in mongo.db[CHALLENGES_COLLECTION].find()
        .sort('created_at', -1).limit(50)
    ]

    rows.sort(key=lambda row: (row['status'] != 'open', row['ends_at'] or ''))

    if username:

        try:
            challenge_ending_notices(username, rows)
        except Exception as ending_error:
            print('[challenges] ending notice skipped', repr(ending_error)[:120])

    return jsonify({
        "status": "success",
        "count": len(rows),
        "challenges": rows
    }), 200


@app.route('/api/admin/challenges', methods=['GET', 'POST', 'OPTIONS'])
def admin_challenges():
    """List every challenge, or open a new one."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    if request.method == 'GET':
        rows = []

        for doc in mongo.db[CHALLENGES_COLLECTION].find().sort('created_at', -1).limit(100):
            row = challenge_state(doc)
            row['participants'] = mongo.db[CHALLENGE_PROGRESS_COLLECTION].count_documents(
                {"challenge_id": str(doc['_id'])}
            )
            rows.append(row)

        return jsonify({
            "status": "success",
            "count": len(rows),
            "challenges": rows
        }), 200

    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip()
    body = (data.get('body') or '').strip()[:2000]
    kind = (data.get('kind') or '').strip()
    reward = (data.get('reward') or '').strip()[:200]
    starts_at = (data.get('starts_at') or '').strip()
    ends_at = (data.get('ends_at') or '').strip()

    try:
        target = int(data.get('target', 1))
    except Exception:
        target = 0

    if not title or len(title) > 120:
        return jsonify({
            "status": "error",
            "message": "A challenge needs a title of 120 characters or fewer.",
            "field": "title"
        }), 400

    if kind not in CHALLENGE_KINDS:
        return jsonify({
            "status": "error",
            "message": "Pick what the challenge asks for.",
            "field": "kind"
        }), 400

    cap = CHALLENGE_KINDS[kind][2]

    if target < 1 or target > cap:
        return jsonify({
            "status": "error",
            "message": "A target is between 1 and %d for this kind." % cap,
            "field": "target"
        }), 400

    def read_stamp(raw):
        parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))

        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)

        return parsed

    try:
        parsed_start = read_stamp(starts_at) if starts_at else utc_now()
        parsed_end = read_stamp(ends_at) if ends_at else None
    except ValueError:
        return jsonify({
            "status": "error",
            "message": "That date is not one I can read.",
            "field": "ends_at"
        }), 400

    if parsed_end is None or parsed_end <= parsed_start:
        return jsonify({
            "status": "error",
            "message": "A challenge needs an end after its start.",
            "field": "ends_at"
        }), 400

    doc = {
        "title": title,
        "body": body,
        "kind": kind,
        "target": target,
        "reward": reward,
        "starts_at": parsed_start,
        "ends_at": parsed_end,
        "status": "open",
        "created_at": utc_now(),
        "created_by": admin.get('username')
    }

    mongo.db[CHALLENGES_COLLECTION].insert_one(doc)

    audit(admin, "challenge.create", None, {
        "title": title,
        "kind": kind,
        "target": target
    })

    # A new challenge is worth telling people about: one row each, and the
    # person who opened it does not notify themselves.
    for row in mongo.db.users.find({}, {"username": 1}):

        name = row.get('username')

        if not name or name == admin.get('username'):

            continue

        notify(
            name,
            'challenge_new',
            admin.get('username'),
            text='New challenge: ' + title + '.',
            challenge_id=str(doc.get('_id') or '')
        )

    return jsonify({
        "status": "success",
        "challenge": challenge_state(doc)
    }), 201


@app.route('/api/admin/challenges/<challenge_id>/close', methods=['POST', 'OPTIONS'])
def admin_close_challenge(challenge_id):
    """Stop a challenge taking new finishes."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        oid = ObjectId(challenge_id)
    except Exception:
        oid = None

    doc = mongo.db[CHALLENGES_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such challenge."
        }), 404

    mongo.db[CHALLENGES_COLLECTION].update_one(
        {"_id": doc['_id']},
        {"$set": {
            "status": "closed",
            "closed_at": utc_now(),
            "closed_by": admin.get('username')
        }}
    )

    audit(admin, "challenge.close", None, {
        "challenge_id": str(doc['_id']),
        "title": doc.get('title')
    })

    fresh = mongo.db[CHALLENGES_COLLECTION].find_one({"_id": doc['_id']})

    return jsonify({
        "status": "success",
        "challenge": challenge_state(fresh)
    }), 200


@app.route(
    '/api/admin/challenges/<challenge_id>',
    methods=['DELETE', 'OPTIONS']
)
def admin_delete_challenge(challenge_id):
    """Take a challenge away, with the progress it recorded."""
    if request.method == 'OPTIONS':
        return ('', 204)

    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        oid = ObjectId(challenge_id)
    except Exception:
        oid = None

    doc = mongo.db[CHALLENGES_COLLECTION].find_one({"_id": oid}) if oid else None

    if not doc:
        return jsonify({
            "status": "error",
            "message": "No such challenge."
        }), 404

    progress = mongo.db[CHALLENGE_PROGRESS_COLLECTION].delete_many(
        {"challenge_id": str(doc['_id'])}
    ).deleted_count

    mongo.db[CHALLENGES_COLLECTION].delete_one({"_id": doc['_id']})

    audit(admin, "challenge.delete", None, {
        "challenge_id": str(doc['_id']),
        "title": doc.get('title'),
        "progress": progress
    })

    return jsonify({"ok": True}), 200


@app.route('/api/admin/posts', methods=['GET'])
def admin_posts():
    """
    The newest posts, with what a moderator needs to decide on one.

    Hidden posts stay in the list, marked, so a takedown can be reviewed
    instead of disappearing from view.
    """
    admin, error = admin_or_forbidden()
    if error:
        return error

    try:
        limit = int(request.args.get('limit', 50))
    except (TypeError, ValueError):
        limit = 50

    limit = max(1, min(limit, 200))

    rows = []

    for doc in mongo.db.community_posts.find().sort('created_at', -1).limit(limit):
        author = doc.get('author') or {}
        username = author.get('username') if isinstance(author, dict) else author

        rows.append({
            "post_id": str(doc['_id']),
            "author": username or doc.get('username'),
            "title": doc.get('title') or '',
            "excerpt": (doc.get('body') or '')[:220],
            "kind": doc.get('kind') or 'post',
            "hidden": bool(doc.get('hidden')),
            "created_at": iso_utc(doc['created_at'])
            if doc.get('created_at') else None,
            "reports": mongo.db[REPORTS_COLLECTION].count_documents(
                {"target_id": str(doc['_id'])}
            ),
            "comments": mongo.db.community_post_comments.count_documents(
                {"post_id": str(doc['_id'])}
            )
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "posts": rows
    }), 200


# ============================================================
# WHATSAPP MESSAGE ACTIONS: forward, star, pin
# ============================================================

STARRED_COLLECTION = 'community_starred_messages'

MENTION_PATTERN = re.compile(r'@([A-Za-z0-9_-]{3,30})')

MAX_FORWARD_TARGETS = 10

MAX_PINS = 3


def message_by_id(msg_id):
    """The message a request names, or None when the id is not one."""
    object_id = safe_object_id(msg_id)

    if not object_id:
        return None

    return mongo.db.community_messages.find_one({"_id": object_id})


def may_use_room(room, username):
    """Whether this account may read a room's messages at all."""
    if room == GLOBAL_ROOM:
        return True

    if is_admin():
        return True

    return username in room_member_names(room)


@app.route(
    '/api/community/forward',
    methods=['POST', 'OPTIONS']
)
def forward_message():
    """Copy a message the caller can see into chats the caller may post in."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to forward a message.",
                "code": "auth_required"
            }), 401

        data = request.get_json(silent=True) or {}

        row = message_by_id(data.get('msg_id'))

        if not row:

            return jsonify({
                "status": "error",
                "message": "That message is gone.",
                "code": "no_such_message"
            }), 404

        if row.get('deleted'):

            return jsonify({
                "status": "error",
                "message": "That message was deleted.",
                "code": "message_deleted"
            }), 410

        if not may_use_room(row.get('room'), username):

            return jsonify({
                "status": "error",
                "message": "That message is not yours to forward.",
                "code": "not_a_member"
            }), 403

        targets = data.get('rooms') or []

        if isinstance(targets, str):
            targets = [targets]

        if not isinstance(targets, list) or not targets:

            return jsonify({
                "status": "error",
                "message": "Pick at least one chat to forward to.",
                "code": "no_target"
            }), 400

        me = get_user_by_username(username) or {}

        now = utc_now()

        sent = []

        refused = []

        for raw in targets[:MAX_FORWARD_TARGETS]:

            room = clean_room(raw)

            blocked = room_access_error(room)

            if blocked:

                body = blocked[0].get_json() or {}

                refused.append({
                    "room": room,
                    "code": body.get('code') or 'refused'
                })

                continue

            copy = {
                "room": room,
                "username": username,
                "profile_pic": me.get('profile_pic', DEFAULT_PROFILE_PIC),
                "message": row.get('message', ''),
                "file_url": row.get('file_url', ''),
                "file_type": row.get('file_type', ''),
                "file_name": row.get('file_name', ''),
                "file_size": row.get('file_size', 0),
                "message_type": row.get('message_type', 'text'),
                "voice_duration": row.get('voice_duration', 0),
                "location": row.get('location'),
                "destination": row.get('destination'),
                "trip_plan": row.get('trip_plan'),
                "poll": row.get('poll'),
                "reactions": {},
                "read_by": [username],
                "edited": False,
                "deleted": False,
                "link_preview": row.get('link_preview'),
                "forwarded": True,
                "forwarded_from": row.get('username'),
                "timestamp": now.strftime('%H:%M'),
                "created_at": now
            }

            mongo.db.community_messages.insert_one(copy)

            sent.append(room)

        if not sent:

            return jsonify({
                "status": "error",
                "message": "You are not in any of those chats.",
                "code": "no_target",
                "refused": refused
            }), 403

        return jsonify({
            "status": "success",
            "forwarded_to": sent,
            "refused": refused
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/star',
    methods=['POST', 'OPTIONS']
)
def star_message():
    """Keep a copy of a message for this account only."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to keep a message.",
                "code": "auth_required"
            }), 401

        data = request.get_json(silent=True) or {}

        row = message_by_id(data.get('msg_id'))

        if not row:

            return jsonify({
                "status": "error",
                "message": "That message is gone.",
                "code": "no_such_message"
            }), 404

        if row.get('deleted'):

            return jsonify({
                "status": "error",
                "message": "That message was deleted.",
                "code": "message_deleted"
            }), 410

        if not may_use_room(row.get('room'), username):

            return jsonify({
                "status": "error",
                "message": "That message is not in a chat of yours.",
                "code": "not_a_member"
            }), 403

        key = {"username": username, "msg_id": str(row['_id'])}

        starred = data.get('starred')

        if starred is None:
            starred = mongo.db[STARRED_COLLECTION].find_one(key) is None

        if starred:

            mongo.db[STARRED_COLLECTION].update_one(
                key,
                {"$setOnInsert": {"starred_at": utc_now()}},
                upsert=True
            )

        else:

            mongo.db[STARRED_COLLECTION].delete_one(key)

        return jsonify({
            "status": "success",
            "starred": bool(starred)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/starred',
    methods=['GET']
)
def starred_messages():
    """Everything this account kept, newest first."""

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to read your kept messages.",
                "code": "auth_required"
            }), 401

        rows = list(
            mongo.db[STARRED_COLLECTION]
            .find({"username": username})
            .sort("starred_at", -1)
            .limit(200)
        )

        out = []

        for star in rows:

            msg = message_by_id(star.get('msg_id'))

            if not msg or msg.get('deleted'):
                continue

            if not may_use_room(msg.get('room'), username):
                continue

            item = build_message_response(msg)

            item['room'] = msg.get('room')

            item['starred'] = True

            out.append(item)

        return jsonify(out), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/pin',
    methods=['POST', 'OPTIONS']
)
def pin_message():
    """Pin one message in a room so it stays at the top.

    Pinning speaks for everybody in the room, so it belongs to whoever runs
    the room: an admin anywhere, and the creator of a group.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to pin a message.",
                "code": "auth_required"
            }), 401

        data = request.get_json(silent=True) or {}

        row = message_by_id(data.get('msg_id'))

        if not row:

            return jsonify({
                "status": "error",
                "message": "That message is gone.",
                "code": "no_such_message"
            }), 404

        room = row.get('room')

        room_row = mongo.db.custom_rooms.find_one({"room_id": room})

        allowed = is_admin() or bool(
            room_row
            and group_can(room_row, username, 'pin_messages')
        )

        if not allowed:

            return jsonify({
                "status": "error",
                "message": "Only the group's owner, a moderator, or an admin can pin.",
                "code": "not_allowed"
            }), 403

        pinned = data.get('pinned')

        if pinned is None:
            pinned = not bool(row.get('pinned'))

        if pinned:

            live = mongo.db.community_messages.count_documents({
                "room": room,
                "pinned": True,
                "deleted": False
            })

            if live >= MAX_PINS:

                return jsonify({
                    "status": "error",
                    "message": "Three pinned messages is the most a chat keeps.",
                    "code": "too_many_pins"
                }), 409

        mongo.db.community_messages.update_one(
            {"_id": row['_id']},
            {"$set": {
                "pinned": bool(pinned),
                "pinned_by": username if pinned else None,
                "pinned_at": utc_now() if pinned else None
            }}
        )

        return jsonify({
            "status": "success",
            "pinned": bool(pinned),
            "msg_id": str(row['_id']),
            "room": room
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/pinned',
    methods=['GET']
)
def pinned_messages():
    """The pinned messages of one room, newest pin first."""

    try:

        room = clean_room(request.args.get('room'))

        username = actor_username()

        if not may_use_room(room, username):

            return jsonify({
                "status": "error",
                "message": "That chat is not one of yours.",
                "code": "not_a_member"
            }), 403

        rows = list(
            mongo.db.community_messages
            .find({"room": room, "pinned": True, "deleted": False})
            .sort("pinned_at", -1)
            .limit(MAX_PINS)
        )

        return jsonify(
            attach_delivery(
                [build_message_response(row) for row in rows],
                rows,
                room
            )
        ), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/message/<msg_id>/reads',
    methods=['GET']
)
def message_reads(msg_id):
    """Who has read one message. The sender and the admin may look."""

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to see who read this.",
                "code": "auth_required"
            }), 401

        row = message_by_id(msg_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That message is gone.",
                "code": "no_such_message"
            }), 404

        if row.get('username') != username and not is_admin():

            return jsonify({
                "status": "error",
                "message": "Only the sender can see who read a message.",
                "code": "not_allowed"
            }), 403

        readers = [
            name for name in (row.get('read_by') or [])
            if name and name != row.get('username')
        ]

        everyone = room_member_names(row.get('room'))

        # Who has it, as opposed to who opened it. A reader has it, and so has
        # anybody whose app has caught up past the moment it was written.
        created = row.get('created_at')

        cursors = delivery_cursors(row.get('room'))

        delivered = set(readers)

        for name in everyone:

            when = cursors.get(name)

            if (
                name != row.get('username')
                and isinstance(created, datetime)
                and isinstance(when, datetime)
                and when >= created
            ):
                delivered.add(name)

        delivered.discard(row.get('username'))

        others = {name for name in everyone if name != row.get('username')}

        if others and len(set(readers) & others) >= len(others):
            status = DELIVERY_READ
        elif others and len(delivered & others) >= len(others):
            status = DELIVERY_DELIVERED
        else:
            status = DELIVERY_SENT

        return jsonify({
            "status": "success",
            "read_by": readers,
            "read_count": len(readers),
            "delivered_by": sorted(delivered),
            "delivered_count": len(delivered),
            "members": len(everyone),
            "state": status,
            "pending": sorted(
                name for name in everyone
                if name != row.get('username') and name not in readers
            ),
            "pending_delivery": sorted(
                name for name in everyone
                if name != row.get('username') and name not in delivered
            )
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# DELIVERY: one tick when it left, two when it arrived, blue when it was read
# ============================================================
#
# A read receipt already says who opened a message. What was missing is the
# step before it: whether the other phone has the message at all. That is kept
# as one row per account per room - the moment their app last caught up with
# the room - instead of a list of names on every message. One write per poll,
# and the ticks are worked out when a page of messages is built.
#
# The open room has no member list, so its messages carry "sent" and nothing
# else: there is no "everyone" there to count.

DELIVERY_COLLECTION = 'community_delivery_state'

DELIVERY_SENT = 'sent'

DELIVERY_DELIVERED = 'delivered'

DELIVERY_READ = 'read'


def mark_delivered(username, room, upto=None):
    """This account's app now holds this room up to a moment."""
    if not username or not room:
        return False

    upto = upto or utc_now()

    row = mongo.db[DELIVERY_COLLECTION].find_one({
        "username": username,
        "room": room
    })

    if row and isinstance(row.get('delivered_upto'), datetime):

        if row['delivered_upto'] >= upto:
            return False

    mongo.db[DELIVERY_COLLECTION].update_one(
        {"username": username, "room": room},
        {"$set": {"delivered_upto": upto, "updated_at": utc_now()}},
        upsert=True
    )

    return True


def delivery_cursors(room):
    """Every account's delivery moment in one room, read once."""
    out = {}

    for row in mongo.db[DELIVERY_COLLECTION].find({"room": room}):

        name = row.get('username')

        when = row.get('delivered_upto')

        if name and isinstance(when, datetime):
            out[name] = when

    return out


def room_people(room):
    """Who a room's ticks count against. None for the open room."""
    if room == GLOBAL_ROOM:
        return None

    row = room_row_or_none(room) or {}

    names = {name for name in (row.get('members') or []) if name}

    if row.get('creator'):
        names.add(row['creator'])

    return names


def attach_delivery(items, raw_rows, room):
    """Put the ticks on a page of messages built from raw_rows."""
    people = room_people(room)

    if people is None:

        for item in items:

            item['status'] = DELIVERY_SENT
            item['delivered_count'] = 0
            item['read_count'] = 0
            item['member_count'] = 0

        return items

    cursors = delivery_cursors(room)

    for item, raw in zip(items, raw_rows):

        sender = raw.get('username')

        created = raw.get('created_at')

        others = {name for name in people if name != sender}

        read = {
            name for name in (raw.get('read_by') or [])
            if name and name != sender
        }

        delivered = set()

        for name in others:

            when = cursors.get(name)

            if (
                isinstance(created, datetime)
                and isinstance(when, datetime)
                and when >= created
            ):
                delivered.add(name)

        # A reader had it by definition, even before the cursor existed.
        delivered |= read

        arrived = delivered & others

        seen = read & others

        if others and len(seen) >= len(others):
            status = DELIVERY_READ
        elif others and len(arrived) >= len(others):
            status = DELIVERY_DELIVERED
        else:
            status = DELIVERY_SENT

        item['status'] = status
        item['delivered_count'] = len(arrived)
        item['read_count'] = len(seen)
        item['member_count'] = len(people)

    return items


# ============================================================
# WHATSAPP GROUP MANAGEMENT: who is in a chat, and who runs it
# ============================================================

MAX_ROOM_DESCRIPTION = 300


def room_row_or_none(room_id):
    return mongo.db.custom_rooms.find_one({"room_id": room_id})


def room_runs(username, row):
    """Whether this account may change a chat's members or description."""
    if is_admin():
        return True

    return bool(row and row.get('creator') == username)


@app.route(
    '/api/community/room/<room_id>',
    methods=['GET']
)
def room_info(room_id):
    """One chat's own page: name, description, members, and who runs it."""

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to open a chat.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not may_use_room(room_id, username):

            return jsonify({
                "status": "error",
                "message": "That chat is not one of yours.",
                "code": "not_a_member"
            }), 403

        members = row.get('members') or []

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "room_name": row.get('room_name'),
            "description": row.get('description') or '',
            "photo": row.get('photo_url') or '',
            "announcement": room_announcement(row),
            "creator": row.get('creator'),
            "is_group": bool(row.get('is_group')),
            "you_run_it": room_runs(username, row),
            "permissions": group_permissions(row),
            "you": group_abilities(row, username),
            "moderators": [
                name for name in (row.get('moderators') or []) if name
            ],
            "is_moderator": bool(username)
            and username in (row.get('moderators') or []),
            "is_staff": group_staff(row, username),
            "pending_requests": (
                len(group_request_rows(room_id))
                if group_staff(row, username)
                else 0
            ),
            "disappear_seconds": int(row.get('disappear_seconds') or 0),
            "public": bool(row.get('is_public')),
            "members": [
                {
                    "username": name,
                    "verified": author_verified(name),
                    "is_creator": name == row.get('creator')
                }
                for name in members
            ]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/room/<room_id>/members',
    methods=['POST', 'OPTIONS']
)
def room_members(room_id):
    """Add somebody to a chat, or take them out of it."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        data = request.get_json(silent=True) or {}

        action = str(data.get('action') or 'add').strip().lower()

        target = str(data.get('username') or '').strip()

        if action not in ('add', 'remove'):

            return jsonify({
                "status": "error",
                "message": "Action must be add or remove.",
                "code": "bad_action"
            }), 400

        # Adding and taking out are the two jobs a moderator was missing. The
        # group's own rules decide who may do each one; the owner and the site
        # admins always may.
        needed = 'add_members' if action == 'add' else 'remove_members'

        if not group_can(row, username, needed):

            return jsonify({
                "status": "error",
                "message": "Only the group's staff can change who is in it.",
                "code": "not_allowed"
            }), 403

        if not target:

            return jsonify({
                "status": "error",
                "message": "Name the account.",
                "code": "no_user"
            }), 400

        members = list(row.get('members') or [])

        if action == 'add':

            if get_user_by_username(target) is None:

                return jsonify({
                    "status": "error",
                    "message": "There is no account by that name.",
                    "code": "no_such_user"
                }), 404

            if target in members:

                return jsonify({
                    "status": "error",
                    "message": "Already in this chat.",
                    "code": "already_member"
                }), 409

            if len(members) >= GROUP_MAX_MEMBERS:

                return jsonify({
                    "status": "error",
                    "message": "A group holds at most %d people."
                    % GROUP_MAX_MEMBERS,
                    "code": "group_full"
                }), 409

            members.append(target)

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$set": {"members": members, "is_group": True}}
            )

            notify(
                target,
                'group_added',
                username,
                room=room_id,
                room_name=row.get('room_name')
            )

            realtime.publish(room_id, 'members', {
                "room": room_id,
                "added": target,
                "by": username,
                "member_count": len(members)
            })

            return jsonify({
                "status": "success",
                "members": members,
                "added": target,
                "member_count": len(members)
            }), 200

        if target == row.get('creator'):

            return jsonify({
                "status": "error",
                "message": "The group's creator cannot be removed.",
                "code": "is_creator"
            }), 409

        if target not in members:

            return jsonify({
                "status": "error",
                "message": "That account is not in this chat.",
                "code": "not_a_member"
            }), 404

        if target == username:

            return jsonify({
                "status": "error",
                "message": "Leaving is its own step.",
                "code": "use_leave"
            }), 409

        # A moderator answers to the owner: taking out another moderator is
        # the owner's move, not a peer's.
        if (
            target in (row.get('moderators') or [])
            and not (is_admin() or row.get('creator') == username)
        ):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner can remove a moderator.",
                "code": "is_moderator"
            }), 403

        members.remove(target)

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"members": members},
             "$pull": {"moderators": target}}
        )

        notify(
            target,
            'group_removed',
            username,
            room=room_id,
            room_name=row.get('room_name')
        )

        realtime.publish(room_id, 'members', {
            "room": room_id,
            "removed": target,
            "by": username,
            "member_count": len(members)
        })

        return jsonify({
            "status": "success",
            "members": members,
            "removed": target,
            "member_count": len(members)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/room/<room_id>/leave',
    methods=['POST', 'OPTIONS']
)
def leave_room(room_id):
    """Walk out of a chat. The creator has to hand it over, not vanish."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        members = list(row.get('members') or [])

        if username not in members and not is_admin():

            return jsonify({
                "status": "error",
                "message": "You are not in this chat.",
                "code": "not_a_member"
            }), 403

        if username == row.get('creator'):

            return jsonify({
                "status": "error",
                "message": "You created this group, so it stays yours until it is deleted.",
                "code": "is_creator"
            }), 409

        if username in members:
            members.remove(username)

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"members": members}}
        )

        return jsonify({
            "status": "success",
            "left": True
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/room/<room_id>/info',
    methods=['POST', 'OPTIONS']
)
def set_room_info(room_id):
    """The line under the group's name."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not group_can(row, username, 'edit_group'):

            return jsonify({
                "status": "error",
                "message": "Only the group's staff can describe it.",
                "code": "not_allowed"
            }), 403

        data = request.get_json(silent=True) or {}

        description = str(data.get('description') or '').strip()

        if len(description) > MAX_ROOM_DESCRIPTION:

            return jsonify({
                "status": "error",
                "message": "Keep the description under %d characters." % MAX_ROOM_DESCRIPTION,
                "code": "too_long"
            }), 400

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"description": description}}
        )

        return jsonify({
            "status": "success",
            "description": description
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# WHO MAY DO WHAT IN A GROUP, AND WHO IS A MODERATOR
# ============================================================


@app.route(
    '/api/community/room/<room_id>/permissions',
    methods=['GET', 'POST', 'OPTIONS']
)
def room_permissions(room_id):
    """The group's rules, read by its members and set by its owner."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        # The public room every account is in has no row of its own, so it
        # answers with the defaults instead of reading as a missing chat.
        if room_id == GLOBAL_ROOM:

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "permissions": group_permissions({}),
                "values": list(GROUP_PERMISSION_VALUES),
                "you": group_abilities({}, username)
            }), 200

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not group_member(row, username) and not is_admin():

            return jsonify({
                "status": "error",
                "message": "That chat is not one of yours.",
                "code": "not_a_member"
            }), 403

        if request.method == 'GET':

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "permissions": group_permissions(row),
                "values": list(GROUP_PERMISSION_VALUES),
                "you": group_abilities(row, username)
            }), 200

        if not room_runs(username, row):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner can change its rules.",
                "code": "not_allowed"
            }), 403

        data = request.get_json(silent=True) or {}

        changes = {}

        for key in GROUP_PERMISSION_KEYS:

            if key not in data:
                continue

            value = str(data.get(key) or '').strip().lower()

            if value not in GROUP_PERMISSION_VALUES:

                return jsonify({
                    "status": "error",
                    "message": "%s must be all or staff." % key,
                    "field": key
                }), 400

            changes[key] = value

        if not changes:

            return jsonify({
                "status": "error",
                "message": "Nothing to change.",
                "field": "body"
            }), 400

        merged = group_permissions(row)
        merged.update(changes)

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"permissions": merged}}
        )

        updated = room_row_or_none(room_id)

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "permissions": group_permissions(updated),
            "you": group_abilities(updated, username)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/room/<room_id>/moderators',
    methods=['GET', 'POST', 'OPTIONS']
)
def room_moderators(room_id):
    """Who moderates a group, and the owner's say over it."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not group_member(row, username) and not is_admin():

            return jsonify({
                "status": "error",
                "message": "That chat is not one of yours.",
                "code": "not_a_member"
            }), 403

        moderators = [name for name in (row.get('moderators') or []) if name]

        if request.method == 'GET':

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "creator": row.get('creator'),
                "moderators": moderators,
                "you": group_abilities(row, username)
            }), 200

        if not room_runs(username, row):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner can name a moderator.",
                "code": "not_allowed"
            }), 403

        data = request.get_json(silent=True) or {}

        target = str(data.get('username') or '').strip()

        role = str(data.get('role') or 'moderator').strip().lower()

        if role not in ('moderator', 'member'):

            return jsonify({
                "status": "error",
                "message": "role must be moderator or member.",
                "field": "role"
            }), 400

        if not target or target not in (row.get('members') or []):

            return jsonify({
                "status": "error",
                "message": "That account is not in this group.",
                "code": "not_a_member"
            }), 404

        if target == row.get('creator'):

            return jsonify({
                "status": "error",
                "message": "The owner runs the group already.",
                "code": "is_creator"
            }), 409

        if role == 'moderator':

            if target in moderators:

                return jsonify({
                    "status": "success",
                    "moderators": moderators,
                    "already": True
                }), 200

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$addToSet": {"moderators": target}}
            )

        else:

            if target not in moderators:

                return jsonify({
                    "status": "success",
                    "moderators": moderators,
                    "already": True
                }), 200

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$pull": {"moderators": target}}
            )

        notify(
            target,
            'group_role',
            username,
            room=room_id,
            room_name=row.get('room_name'),
            role=role
        )

        updated = room_row_or_none(room_id)

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "moderators": [
                name for name in (updated.get('moderators') or []) if name
            ],
            "you": group_abilities(updated, username)
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# A GROUP'S PICTURE
# ============================================================
#
# The picture is the group's own, so it belongs to whoever runs the group, and
# it is stored the same way a chat's picture is: the bytes in GridFS, the
# address on the room. Sniffed, capped and served by the same media route, so
# an upload cannot become an HTML page on this domain.

MAX_ROOM_PHOTO_BYTES = MAX_UPLOAD_BYTES


def room_photo_url(row):
    return ((row or {}).get('photo_url') or '')


def store_room_photo(file_storage, username, room_id):
    """(photo_url, None) or (None, response) for a group's new picture."""
    if fs is None:

        return None, (jsonify({
            "status": "error",
            "message": "Storage is not available right now."
        }), 500)

    if not file_storage:

        return None, (jsonify({
            "status": "error",
            "message": "Choose a picture.",
            "field": "file"
        }), 400)

    head = file_storage.stream.read(16)

    file_storage.stream.seek(0)

    content_type, extension = sniff_upload(head)

    if not content_type or not content_type.startswith('image/'):

        return None, (jsonify({
            "status": "error",
            "message": "A group picture has to be a JPEG, PNG, GIF or WEBP image.",
            "field": "file"
        }), 400)

    buffer = io.BytesIO()

    total = 0

    while True:

        chunk = file_storage.stream.read(64 * 1024)

        if not chunk:
            break

        total += len(chunk)

        if total > MAX_ROOM_PHOTO_BYTES:

            return None, (jsonify({
                "status": "error",
                "message": "That picture is too large. The limit is %s."
                % upload_size_label(MAX_ROOM_PHOTO_BYTES)
            }), 413)

        buffer.write(chunk)

    buffer.seek(0)

    filename = (file_storage.filename or 'group_photo')[:120]

    if '.' not in filename:
        filename = filename + extension

    file_id = fs.put(
        buffer,
        filename=filename,
        content_type=content_type,
        metadata={
            "username": username,
            "file_type": "room_photo",
            "room": room_id,
            "uploaded_at": utc_now()
        }
    )

    return "/api/community/media/%s" % file_id, None


@app.route(
    '/api/community/room/<room_id>/photo',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def room_photo(room_id):
    """Set or clear the picture a group shows everywhere it is listed."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not group_staff(row, username):

            return jsonify({
                "status": "error",
                "message": "Only the group's owner, a moderator or an admin can change its picture.",
                "code": "not_allowed"
            }), 403

        if request.method == 'DELETE':

            delete_community_file(row.get('photo_url'))

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$set": {"photo_url": ""}}
            )

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "photo": ""
            }), 200

        upload = request.files.get('file') or request.files.get('photo')

        photo_url, error = store_room_photo(upload, username, room_id)

        if error:
            return error

        # The old picture is replaced, not kept: a group has one picture.
        delete_community_file(row.get('photo_url'))

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"photo_url": photo_url}}
        )

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "photo": photo_url
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# ARCHIVE AND MUTE: a chat this account keeps out of the way
# ============================================================

CHAT_FLAGS_COLLECTION = 'community_chat_flags'


def chat_flag(username, room, field):
    """Whether this account archived or muted one chat."""
    row = mongo.db[CHAT_FLAGS_COLLECTION].find_one({
        "username": username,
        "room": room
    })

    return bool(row and row.get(field))


@app.route(
    '/api/community/chat-flags',
    methods=['GET']
)
def get_chat_flags():
    """Every chat this account has put away or quietened."""

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        rows = list(
            mongo.db[CHAT_FLAGS_COLLECTION].find({"username": username})
        )

        return jsonify({
            "status": "success",
            "archived": [row['room'] for row in rows if row.get('archived')],
            "muted": [row['room'] for row in rows if row.get('muted')]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/chat-flags',
    methods=['POST', 'OPTIONS']
)
def set_chat_flag():
    """Archive or mute one chat for this account only."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        data = request.get_json(silent=True) or {}

        room = clean_room(data.get('room'))

        if not room:

            return jsonify({
                "status": "error",
                "message": "Name the chat.",
                "code": "no_room"
            }), 400

        fields = {}

        for field in ('archived', 'muted'):

            if field in data:
                fields[field] = bool(data.get(field))

        if not fields:

            return jsonify({
                "status": "error",
                "message": "Say whether to archive or mute.",
                "code": "nothing_to_set"
            }), 400

        mongo.db[CHAT_FLAGS_COLLECTION].update_one(
            {"username": username, "room": room},
            {"$set": fields},
            upsert=True
        )

        return jsonify({
            "status": "success",
            "room": room,
            "archived": chat_flag(username, room, 'archived'),
            "muted": chat_flag(username, room, 'muted')
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# HIDDEN CHATS: a conversation this account cleared from its own list
# ============================================================
#
# WhatsApp's "delete chat". The room and what was said in it leave this
# account's list and this account's history; nobody else's copy changes, and
# nothing is deleted from the room. It is not a block and not an archive: a new
# message brings the chat back, exactly as it does there.

HIDDEN_CHATS_COLLECTION = 'community_hidden_chats'


def hidden_chat_row(username, room):
    """The row that says this account cleared this chat."""
    if not username or not room:
        return None

    return mongo.db[HIDDEN_CHATS_COLLECTION].find_one({
        "username": username,
        "room": room
    })


def hidden_since(username, room):
    """The moment this account cleared this chat, or None.

    The moment outlives the clearing itself: a chat that came back because
    somebody wrote in it is back in the list, and the words from before the
    clear are still gone from this side.
    """
    row = hidden_chat_row(username, room)

    if not row:
        return None

    return row.get('cleared_at') or row.get('hidden_at')


def hidden_room_names(username):
    """Every chat this account cleared."""
    if not username:
        return set()

    return {
        row['room']
        for row in mongo.db[HIDDEN_CHATS_COLLECTION].find(
            {"username": username, "hidden": {"$ne": False}},
            {"room": 1}
        )
        if row.get('room')
    }


def unhide_room(username, room):
    """Bring a chat back into this account's list, with its words back."""
    return mongo.db[HIDDEN_CHATS_COLLECTION].delete_many({
        "username": username,
        "room": room
    }).deleted_count


@app.route(
    '/api/community/room/<room_id>/hide',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def hide_room(room_id):
    """Clear one chat for this account, or bring it back."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        if room_id != GLOBAL_ROOM and not room_row_or_none(room_id):

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not may_use_room(room_id, username):

            return jsonify({
                "status": "error",
                "message": "That chat is not one of yours.",
                "code": "not_a_member"
            }), 403

        if request.method == 'DELETE':

            removed = unhide_room(username, room_id)

            return jsonify({
                "status": "success",
                "room": room_id,
                "hidden": False,
                "restored": bool(removed)
            }), 200

        now = utc_now()

        mongo.db[HIDDEN_CHATS_COLLECTION].update_one(
            {"username": username, "room": room_id},
            {"$set": {
                "hidden": True,
                "hidden_at": now,
                "cleared_at": now,
                "updated_at": now
            }},
            upsert=True
        )

        return jsonify({
            "status": "success",
            "room": room_id,
            "hidden": True,
            "hidden_at": iso_utc(now)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/hidden-chats',
    methods=['GET']
)
def hidden_chats():
    """The chats this account cleared, newest first."""

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        rows = list(
            mongo.db[HIDDEN_CHATS_COLLECTION]
            .find({"username": username})
            .sort("hidden_at", -1)
            .limit(200)
        )

        out = []

        for row in rows:

            room = row.get('room')

            if not room:
                continue

            room_row = room_row_or_none(room) or {}

            out.append({
                "room": room,
                "room_name": room_row.get('room_name') or room,
                "photo": room_row.get('photo_url') or '',
                "hidden_at": iso_utc(row.get('hidden_at'))
                if isinstance(row.get('hidden_at'), datetime) else None
            })

        return jsonify({
            "status": "success",
            "count": len(out),
            "chats": out
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# DISAPPEARING MESSAGES: a room where words do not stay
# ============================================================

DISAPPEAR_CHOICES = (0, 86400, 604800, 7776000)


@app.route(
    '/api/community/room/<room_id>/disappearing',
    methods=['POST', 'OPTIONS']
)
def set_disappearing(room_id):
    """Off, 24 hours, 7 days or 90 days for this chat."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not group_can(row, username, 'edit_group'):

            return jsonify({
                "status": "error",
                "message": "Only the group's staff can change this.",
                "code": "not_allowed"
            }), 403

        data = request.get_json(silent=True) or {}

        try:
            seconds = int(data.get('seconds') or 0)
        except Exception:
            seconds = -1

        if seconds not in DISAPPEAR_CHOICES:

            return jsonify({
                "status": "error",
                "message": "Pick off, a day, a week or 90 days.",
                "code": "bad_choice"
            }), 400

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"disappear_seconds": seconds}}
        )

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "disappear_seconds": seconds
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# PUBLIC GROUPS: the ones anybody may walk into
# ============================================================


@app.route(
    '/api/community/public-groups',
    methods=['GET']
)
def public_groups():
    """Every group that opens its door, with the count inside."""

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to see the groups.",
                "code": "auth_required"
            }), 401

        rows = list(
            mongo.db.custom_rooms.find({
                "is_public": True,
                "closed": {"$ne": True},
                "status": {
                    "$nin": [
                        GROUP_STATUS_PENDING,
                        GROUP_STATUS_REJECTED
                    ]
                }
            }).limit(100)
        )

        out = []

        for row in rows:

            members = row.get('members') or []

            out.append({
                "room_id": row.get('room_id'),
                "room_name": row.get('room_name'),
                "description": row.get('description') or '',
                "photo": row.get('photo_url') or '',
                "creator": row.get('creator'),
                "member_count": len(members),
                "joined": username in members,
                "announcement": room_announcement(row),
                "disappear_seconds": int(row.get('disappear_seconds') or 0)
            })

        out.sort(key=lambda item: (-item['member_count'], item['room_name'] or ''))

        return jsonify(out), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/room/<room_id>/public',
    methods=['POST', 'OPTIONS']
)
def set_room_public(room_id):
    """Open a group to the list, or close it again."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not group_can(row, username, 'edit_group'):

            return jsonify({
                "status": "error",
                "message": "Only the group's staff can open it.",
                "code": "not_allowed"
            }), 403

        data = request.get_json(silent=True) or {}

        is_public = bool(data.get('public'))

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"is_public": is_public}}
        )

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "public": is_public
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/room/<room_id>/join',
    methods=['POST', 'OPTIONS']
)
def join_public_group(room_id):
    """Walk into a public group. A private one stays shut."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        members = list(row.get('members') or [])

        if username in members:

            return jsonify({
                "status": "success",
                "joined": True,
                "already": True,
                "room_name": row.get('room_name'),
                "member_count": len(members)
            }), 200

        if not row.get('is_public'):

            # A private group takes a request its owner or a moderator
            # answers, instead of turning the person away at the door.
            mongo.db[GROUP_REQUESTS_COLLECTION].update_one(
                {"room_id": room_id,
                 "username": username,
                 "status": GROUP_REQUEST_PENDING},
                {"$setOnInsert": {"created_at": utc_now()}},
                upsert=True
            )

            return jsonify({
                "status": "success",
                "joined": False,
                "requested": True,
                "room_name": row.get('room_name')
            }), 202

        if group_status(row) != GROUP_STATUS_APPROVED:

            return jsonify({
                "status": "error",
                "message": "This group is waiting for review.",
                "code": "group_pending"
            }), 403

        members.append(username)

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"members": members, "is_group": True}}
        )

        notify(
            row.get('creator'),
            'group_joined',
            username,
            room=room_id,
            room_name=row.get('room_name')
        )

        return jsonify({
            "status": "success",
            "joined": True,
            "already": False,
            "room_name": row.get('room_name'),
            "member_count": len(members)
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# LEADERBOARD - points read from what people actually did
# ============================================================

POINTS_PER_POST = 5
POINTS_PER_COMMENT = 2
POINTS_PER_CONTEST_ENTRY = 3


def _grouped_counts(collection, match=None, points=False):
    """How many rows each person owns, grouped by the database.

    Counting in Python meant loading every row of five collections over the
    wire to add up a handful of numbers, which is why the leaderboard took
    about a second on an empty community and would only get worse. The
    database now returns one row per person instead.
    """
    pipeline = []

    if match:

        pipeline.append({"$match": match})

    group = {"_id": "$username", "n": {"$sum": 1}}

    if points:

        group["points"] = {"$sum": {"$ifNull": ["$points", 0]}}

    pipeline.append({"$group": group})

    return list(mongo.db[collection].aggregate(pipeline))


def _leaderboard_scores():
    """One row per person, counted from the rows they own.

    Nothing is stored: a deleted or hidden post simply stops counting, and no
    counter can drift away from the record it is supposed to summarise.
    """

    rules = xp_rules()

    scores = {}

    def bump(name, field, count, points):

        if not name:

            return

        row = scores.setdefault(name, {
            "username": name,
            "posts": 0,
            "comments": 0,
            "contests": 0,
            "quizzes": 0,
            "games": 0,
            "points": 0
        })

        row[field] += count
        row["points"] += points

    for row in _grouped_counts('community_posts', {"hidden": {"$ne": True}, "kind": {"$ne": "repost"}}):

        bump(row.get("_id"), "posts", row.get("n") or 0, rules['post'] * (row.get("n") or 0))

    for row in _grouped_counts('community_post_comments', {"hidden": {"$ne": True}}):

        bump(row.get("_id"), "comments", row.get("n") or 0, rules['comment'] * (row.get("n") or 0))

    for row in _grouped_counts('community_contest_entries'):

        bump(row.get("_id"), "contests", row.get("n") or 0, rules['contest_entry'] * (row.get("n") or 0))

    for row in _grouped_counts(QUIZ_ANSWERS_COLLECTION, {"correct": True}):

        bump(row.get("_id"), "quizzes", row.get("n") or 0, rules['quiz'] * (row.get("n") or 0))

    for row in _grouped_counts(GAMES_COLLECTION, None, points=True):

        bump(row.get("_id"), "games", row.get("n") or 0, int(row.get("points") or 0))

    rows = sorted(
        scores.values(),
        key=lambda row: (-row["points"], row["username"])
    )

    for index, row in enumerate(rows, start=1):

        row["rank"] = index

    return rows


@app.route(
    '/api/community/leaderboard',
    methods=['GET', 'OPTIONS']
)
def community_leaderboard():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        try:

            limit = int(request.args.get('limit') or 20)

        except (TypeError, ValueError):

            limit = 20

        limit = max(1, min(limit, 100))

        rows = _leaderboard_scores()

        rules = xp_rules()

        me = actor_username()

        mine = next(
            (row for row in rows if row["username"] == me),
            {
                "username": me,
                "posts": 0,
                "comments": 0,
                "contests": 0,
                "quizzes": 0,
                "games": 0,
                "challenges": 0,
                "points": 0,
                "rank": None
            }
        )

        if me:
            # The Challenger cup reads this, and it is this member's own row.
            mine = dict(mine)
            mine["challenges"] = mongo.db[
                CHALLENGE_PROGRESS_COLLECTION
            ].count_documents({"username": me})

        return jsonify({
            "status": "success",
            "data": rows[:limit],
            "me": mine,
            "count": min(len(rows), limit),
            "rules": rules
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# FRIENDS - one row per pair, whichever way round they asked
# ============================================================

FRIENDS_COLLECTION = 'community_friends'


def _friend_pair(one, other):

    return tuple(sorted([one, other]))


@app.route(
    '/api/community/friends',
    methods=['GET', 'OPTIONS']
)
def list_friends():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        friends = []
        incoming = []
        outgoing = []

        for row in mongo.db[FRIENDS_COLLECTION].find(
            {"$or": [{"a": me}, {"b": me}]}
        ):

            other = row['b'] if row['a'] == me else row['a']

            if row.get('status') == 'accepted':

                friends.append(other)

            elif row.get('requested_by') == me:

                outgoing.append(other)

            else:

                incoming.append(other)

        return jsonify({
            "status": "success",
            "friends": sorted(friends),
            "incoming": sorted(incoming),
            "outgoing": sorted(outgoing)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/friends/request',
    methods=['POST', 'OPTIONS']
)
def ask_to_be_friends():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        data = request.get_json(silent=True) or {}

        other = (data.get('username') or '').strip()

        if not other:

            return jsonify({
                "status": "error",
                "message": "Say who you want to add."
            }), 400

        if other == me:

            return jsonify({
                "status": "error",
                "message": "You are already yourself."
            }), 400

        if not mongo.db.users.find_one({"username": other}):

            return jsonify({
                "status": "error",
                "message": "There is no such account."
            }), 404

        if mongo.db.community_blocks.find_one({
            "$or": [
                {"blocker": other, "blocked": me},
                {"blocker": me, "blocked": other}
            ]
        }):

            return jsonify({
                "status": "error",
                "message": "That account cannot be added."
            }), 403

        a, b = _friend_pair(me, other)

        existing = mongo.db[FRIENDS_COLLECTION].find_one({"a": a, "b": b})

        if existing:

            return jsonify({
                "status": "success",
                "already": True,
                "state": existing.get('status')
            }), 200

        mongo.db[FRIENDS_COLLECTION].insert_one({
            "a": a,
            "b": b,
            "status": "pending",
            "requested_by": me,
            "created_at": utc_now(),
            "decided_at": None
        })

        notify(
            other,
            'friend_request',
            me,
            text='%s asked to be friends.' % me,
            target=me
        )

        return jsonify({
            "status": "success",
            "already": False,
            "state": "pending"
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/friends/respond',
    methods=['POST', 'OPTIONS']
)
def answer_a_friend_request():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        data = request.get_json(silent=True) or {}

        other = (data.get('username') or '').strip()

        accept = bool(data.get('accept'))

        a, b = _friend_pair(me, other)

        row = mongo.db[FRIENDS_COLLECTION].find_one({"a": a, "b": b})

        if not row or row.get('status') != 'pending':

            return jsonify({
                "status": "error",
                "message": "There is no request to answer."
            }), 404

        # The person who was asked decides, never the one who asked.
        if row.get('requested_by') == me:

            return jsonify({
                "status": "error",
                "message": "Only the person you asked can answer."
            }), 403

        if accept:

            mongo.db[FRIENDS_COLLECTION].update_one(
                {"_id": row['_id']},
                {"$set": {"status": "accepted", "decided_at": utc_now()}}
            )

            notify(
                row.get('requested_by'),
                'friend_accepted',
                me,
                text='%s accepted your friend request.' % me,
                target=me
            )

            return jsonify({
                "status": "success",
                "state": "accepted"
            }), 200

        mongo.db[FRIENDS_COLLECTION].delete_one({"_id": row['_id']})

        return jsonify({
            "status": "success",
            "state": "declined"
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# TRAVEL GAME - one question a day, answered once
# ============================================================

QUIZ_ANSWERS_COLLECTION = 'community_quiz_answers'
QUIZ_POINTS = 4

# Plain, checkable facts about places. The answer is an index into options.
QUIZ_QUESTIONS = [
    {
        "question": "Which sea does Alexandria sit on?",
        "options": ["The Red Sea", "The Mediterranean", "The Dead Sea", "The Black Sea"],
        "answer": 1,
        "place": "Alexandria"
    },
    {
        "question": "Which Egyptian city holds the temples of Karnak?",
        "options": ["Aswan", "Luxor", "Cairo", "Hurghada"],
        "answer": 1,
        "place": "Luxor"
    },
    {
        "question": "Which is the highest mountain in Africa?",
        "options": ["Kilimanjaro", "Mount Kenya", "Toubkal", "Ras Dashen"],
        "answer": 0,
        "place": "Tanzania"
    },
    {
        "question": "Marrakesh is in which country?",
        "options": ["Morocco", "Tunisia", "Algeria", "Egypt"],
        "answer": 0,
        "place": "Morocco"
    },
    {
        "question": "What is the currency of Turkey?",
        "options": ["The lira", "The dirham", "The dinar", "The shekel"],
        "answer": 0,
        "place": "Turkey"
    },
    {
        "question": "Which Egyptian oasis lies in the Western Desert?",
        "options": ["Siwa", "Dahab", "Hurghada", "Rosetta"],
        "answer": 0,
        "place": "Siwa"
    },
    {
        "question": "What is the capital of Jordan?",
        "options": ["Amman", "Aqaba", "Irbid", "Madaba"],
        "answer": 0,
        "place": "Jordan"
    }
]


def quiz_day():
    """The day the game is on, so one question lasts one day everywhere."""

    return datetime.now(timezone.utc).date().isoformat()


def quiz_question_for(day):
    """Today's question, the same for everybody and stable within the day."""

    index = datetime.fromisoformat(day).toordinal() % len(QUIZ_QUESTIONS)

    return QUIZ_QUESTIONS[index]


@app.route(
    '/api/community/quiz',
    methods=['GET', 'OPTIONS']
)
def today_quiz():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        day = quiz_day()
        question = quiz_question_for(day)

        answered = None

        if me:

            answered = mongo.db[QUIZ_ANSWERS_COLLECTION].find_one({
                "username": me,
                "day": day
            })

        return jsonify({
            "status": "success",
            "day": day,
            "question": question["question"],
            "options": question["options"],
            "place": question["place"],
            "points": QUIZ_POINTS,
            # The answer stays on the server until this person has answered.
            "answered": bool(answered),
            "choice": answered.get("choice") if answered else None,
            "correct": bool(answered.get("correct")) if answered else None,
            "answer": question["answer"] if answered else None
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/quiz/answer',
    methods=['POST', 'OPTIONS']
)
def answer_today_quiz():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        data = request.get_json(silent=True) or {}

        try:

            choice = int(data.get('choice'))

        except (TypeError, ValueError):

            return jsonify({
                "status": "error",
                "message": "Pick one of the answers."
            }), 400

        day = quiz_day()
        question = quiz_question_for(day)

        if choice < 0 or choice >= len(question["options"]):

            return jsonify({
                "status": "error",
                "message": "Pick one of the answers."
            }), 400

        if mongo.db[QUIZ_ANSWERS_COLLECTION].find_one({
            "username": me,
            "day": day
        }):

            return jsonify({
                "status": "error",
                "message": "You already played today."
            }), 409

        correct = choice == question["answer"]

        mongo.db[QUIZ_ANSWERS_COLLECTION].insert_one({
            "username": me,
            "day": day,
            "choice": choice,
            "correct": correct,
            "points": QUIZ_POINTS if correct else 0,
            "created_at": utc_now()
        })

        return jsonify({
            "status": "success",
            "correct": correct,
            "answer": question["answer"],
            "points": QUIZ_POINTS if correct else 0
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# TRAVEL GAMES - five games, one round a day, the same for everybody
# ============================================================

GAMES_COLLECTION = 'community_game_rounds'
GAME_POINTS_PER_CORRECT = 10
GAME_QUESTIONS_PER_ROUND = 5

GAME_BANK = {
    'guess_the_place': {
        'title': 'Guess the Place',
        'blurb': 'A clue about an Egyptian place. Pick which one it is.',
        'questions': [
            {'question': 'Four colossal statues of Ramses II guard my entrance, carved into a Nubian hillside.',
             'options': ['Abu Simbel', 'Karnak', 'Dendera', 'Edfu'], 'answer': 0},
            {'question': 'I am a temple complex on an island at Aswan, moved stone by stone to save me from the rising Nile.',
             'options': ['Kom Ombo', 'Philae', 'Esna', 'Abydos'], 'answer': 1},
            {'question': 'I am the largest of the three pyramids on the Giza plateau.',
             'options': ['Khafre', 'Menkaure', 'The Great Pyramid of Khufu', 'Saqqara'], 'answer': 2},
            {'question': 'I am a mortuary temple cut into the cliffs at Deir el-Bahari, built for a woman who ruled as pharaoh.',
             'options': ['Hatshepsut Temple', 'Luxor Temple', 'Ramesseum', 'Medinet Habu'], 'answer': 0},
            {'question': 'I am a chalk desert near Farafra, famous for mushroom-shaped rock formations.',
             'options': ['Black Desert', 'White Desert', 'Sinai Desert', 'Eastern Desert'], 'answer': 1},
            {'question': 'I am the mountain in Sinai where Moses is said to have received the tablets.',
             'options': ['Mount Catherine', 'Mount Sinai', 'Mount Serbal', 'Mount Tiran'], 'answer': 1},
            {'question': 'I am the lake held back by the Aswan High Dam.',
             'options': ['Lake Qarun', 'Lake Nasser', 'Lake Maryut', 'Lake Bardawil'], 'answer': 1},
            {'question': 'I am the city Egyptians call the bride of the Mediterranean.',
             'options': ['Port Said', 'Damietta', 'Alexandria', 'Marsa Matrouh'], 'answer': 2},
            {'question': 'I am the valley in Luxor where pharaohs of the New Kingdom were buried in secret tombs.',
             'options': ['Valley of the Kings', 'Valley of the Queens', 'Wadi Hammamat', 'Wadi El Natrun'], 'answer': 0},
            {'question': 'I am the temple in Luxor whose hypostyle hall holds 134 columns, dedicated to Amun-Re.',
             'options': ['Karnak', 'Luxor Temple', 'Dendera', 'Philae'], 'answer': 0}
        ]
    },
    'egypt_history': {
        'title': 'Egyptian History Trivia',
        'blurb': 'Questions about the people and moments that shaped Egypt.',
        'questions': [
            {'question': 'Which pharaoh built the Great Pyramid at Giza?',
             'options': ['Khufu', 'Khafre', 'Tutankhamun', 'Ramses II'], 'answer': 0},
            {'question': 'Which woman ruled Egypt as pharaoh and built a temple at Deir el-Bahari?',
             'options': ['Nefertiti', 'Hatshepsut', 'Cleopatra VII', 'Nefertari'], 'answer': 1},
            {'question': 'Which pharaoh moved the capital to Amarna and promoted the worship of the Aten?',
             'options': ['Akhenaten', 'Tutankhamun', 'Thutmose III', 'Seti I'], 'answer': 0},
            {'question': 'Who was the last ruler of the Ptolemaic Kingdom of Egypt?',
             'options': ['Cleopatra VII', 'Ptolemy XII', 'Arsinoe IV', 'Berenice IV'], 'answer': 0},
            {'question': 'Which Egyptian president nationalised the Suez Canal in 1956?',
             'options': ['Anwar Sadat', 'Gamal Abdel Nasser', 'Hosni Mubarak', 'Mohamed Naguib'], 'answer': 1},
            {'question': 'The Rosetta Stone was the key to reading which script?',
             'options': ['Cuneiform', 'Egyptian hieroglyphs', 'Linear B', 'Demotic Greek'], 'answer': 1},
            {'question': 'Who found the tomb of Tutankhamun in 1922?',
             'options': ['Howard Carter', 'Flinders Petrie', 'Giovanni Belzoni', 'Gaston Maspero'], 'answer': 0},
            {'question': 'Which battle did Napoleon fight near the pyramids in 1798?',
             'options': ['Battle of the Nile', 'Battle of the Pyramids', 'Battle of Abukir', 'Battle of Alexandria'], 'answer': 1},
            {'question': 'The Aswan High Dam was completed in which decade?',
             'options': ['1950s', '1960s', '1970s', '1980s'], 'answer': 2},
            {'question': 'Which ancient Egyptian god was associated with the afterlife and shown with a jackal head?',
             'options': ['Osiris', 'Anubis', 'Horus', 'Thoth'], 'answer': 1}
        ]
    },
    'tourism_knowledge': {
        'title': 'Tourism Knowledge Challenge',
        'blurb': 'Practical things a traveller in Egypt should know.',
        'questions': [
            {'question': 'What is the currency of Egypt?',
             'options': ['Egyptian pound', 'Egyptian dinar', 'Egyptian lira', 'Egyptian riyal'], 'answer': 0},
            {'question': 'Which sea lies to the north of Egypt?',
             'options': ['Red Sea', 'Mediterranean Sea', 'Black Sea', 'Arabian Sea'], 'answer': 1},
            {'question': 'What is the traditional Egyptian sailing boat called?',
             'options': ['Dhow', 'Felucca', 'Caique', 'Sambuk'], 'answer': 1},
            {'question': 'Which governorate is the Siwa Oasis in?',
             'options': ['Matrouh', 'Giza', 'New Valley', 'Beheira'], 'answer': 0},
            {'question': 'Which canal connects the Mediterranean Sea with the Red Sea?',
             'options': ['Suez Canal', 'Corinth Canal', 'Panama Canal', 'Kiel Canal'], 'answer': 0},
            {'question': 'Which Egyptian dish is made of rice, lentils and pasta with tomato sauce?',
             'options': ['Fattah', 'Koshari', 'Molokhia', 'Hawawshi'], 'answer': 1},
            {'question': 'Which Red Sea resort town is known for its diving and coral reefs?',
             'options': ['Hurghada', 'Marsa Matrouh', 'Ras El Bar', 'Ain Sokhna'], 'answer': 0},
            {'question': 'Which city do most travellers fly into to reach the Giza pyramids?',
             'options': ['Luxor', 'Aswan', 'Cairo', 'Alexandria'], 'answer': 2},
            {'question': 'What is the main language spoken in Egypt?',
             'options': ['Arabic', 'Turkish', 'Amazigh', 'Coptic'], 'answer': 0},
            {'question': 'Which desert covers most of the land west of the Nile in Egypt?',
             'options': ['Eastern Desert', 'Western Desert', 'Sinai Desert', 'Nubian Desert'], 'answer': 1}
        ]
    },
    'daily_puzzle': {
        'title': 'Daily Tourism Puzzle',
        'blurb': 'A short riddle about Egypt. One answer fits.',
        'questions': [
            {'question': 'I flow from south to north, and an entire civilisation grew on my banks. What am I?',
             'options': ['The Nile', 'The Suez Canal', 'Lake Nasser', 'The Red Sea'], 'answer': 0},
            {'question': 'I have the body of a lion and the head of a man, and I have guarded a plateau for thousands of years. What am I?',
             'options': ['The Sphinx', 'An obelisk', 'A colossus', 'A mastaba'], 'answer': 0},
            {'question': 'I am a stone tower that narrows to a point, and kings built me as a tomb. What am I?',
             'options': ['A minaret', 'A pyramid', 'A citadel', 'A lighthouse'], 'answer': 1},
            {'question': 'I am a boat with a tall triangular sail, and I have carried people on the Nile for centuries. What am I?',
             'options': ['A felucca', 'A ferry', 'A dahabiya', 'A tugboat'], 'answer': 0},
            {'question': 'I am a sea that Egypt borders to the east, and divers come from everywhere for my reefs. What am I?',
             'options': ['The Mediterranean', 'The Red Sea', 'The Arabian Gulf', 'The Aegean'], 'answer': 1},
            {'question': 'I am a lake held back by a great dam at Aswan. What am I?',
             'options': ['Lake Qarun', 'Lake Nasser', 'Lake Maryut', 'Lake Burullus'], 'answer': 1},
            {'question': 'I am a temple whose façade was carved out of a cliff, and four giant kings sit at my door. What am I?',
             'options': ['Abu Simbel', 'Karnak', 'Edfu', 'Kom Ombo'], 'answer': 0},
            {'question': 'I am a white chalk desert with mushroom-shaped rocks, near Farafra. What am I?',
             'options': ['The White Desert', 'The Black Desert', 'The Sinai', 'The Fayoum'], 'answer': 0}
        ]
    }
}


GAME_QUESTIONS_COLLECTION = 'community_game_questions'
GAME_RULES_ID = 'game_rules'
GAME_RULE_LIMITS = {'points_per_correct': (1, 100), 'questions_per_round': (1, 10)}


def game_rules():
    """
    Points per right answer and how many questions a round deals.

    The panel writes them; the game reads them on every request, so a change
    lands on the next round rather than on the next deploy. A missing or
    nonsense value falls back to the numbers the app ships with.
    """
    doc = mongo.db.settings.find_one({"_id": GAME_RULES_ID}) or {}

    points = doc.get('points_per_correct')
    per_round = doc.get('questions_per_round')

    if isinstance(points, bool) or not isinstance(points, int):

        points = xp_rules()['game_correct']

    if isinstance(per_round, bool) or not isinstance(per_round, int):

        per_round = GAME_QUESTIONS_PER_ROUND

    low, high = GAME_RULE_LIMITS['points_per_correct']
    points = max(low, min(points, high))

    low, high = GAME_RULE_LIMITS['questions_per_round']
    per_round = max(low, min(per_round, high))

    return {
        "points_per_correct": points,
        "questions_per_round": per_round
    }


def game_questions(game):
    """The questions an admin saved for a game, or the bank it ships with."""
    rows = list(
        mongo.db[GAME_QUESTIONS_COLLECTION]
        .find({"game": game})
        .sort([("position", 1), ("_id", 1)])
    )

    out = []

    for row in rows:

        options = [str(o).strip() for o in (row.get('options') or []) if str(o).strip()]

        answer = row.get('answer')

        if len(options) < 2 or isinstance(answer, bool) or not isinstance(answer, int):

            continue

        if answer < 0 or answer >= len(options):

            continue

        text = str(row.get('question') or '').strip()

        if not text:

            continue

        out.append({
            "question": text,
            "options": options,
            "answer": answer
        })

    return out or GAME_BANK[game]['questions']


def game_round_questions(game, day):
    """
    The round for this game today: the same questions for everybody, and the
    same ones all day, taken from a bank that never runs dry because the
    window wraps around it.
    """
    bank = game_questions(game)
    start = datetime.fromisoformat(day).toordinal() % len(bank)
    picked = []

    for step in range(game_rules()['questions_per_round']):
        picked.append(bank[(start + step) % len(bank)])

    return picked


def game_attempt(username, game, day):
    """This person's finished round for today, if they played it."""
    if not username:
        return None

    return mongo.db[GAMES_COLLECTION].find_one({
        "username": username,
        "game": game,
        "day": day
    })


@app.route(
    '/api/community/games',
    methods=['GET', 'OPTIONS']
)
def list_games():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()
        day = quiz_day()

        games = []

        for key in GAME_BANK:

            played = game_attempt(me, key, day)

            games.append({
                "key": key,
                "title": GAME_BANK[key]['title'],
                "blurb": GAME_BANK[key]['blurb'],
                "questions": game_rules()['questions_per_round'],
                "points_per_correct": game_rules()['points_per_correct'],
                "played": bool(played),
                "score": played.get('score') if played else None,
                "points": played.get('points') if played else None
            })

        return jsonify({
            "status": "success",
            "day": day,
            "games": games,
            "daily_quiz": {
                "key": "egypt_quiz",
                "title": "Egypt Quiz",
                "blurb": "One question a day about Egypt.",
                "questions": 1,
                "points_per_correct": QUIZ_POINTS,
                "played": bool(game_attempt(me, 'egypt_quiz', day) or
                               (me and mongo.db[QUIZ_ANSWERS_COLLECTION].find_one(
                                   {"username": me, "day": day})))
            }
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/games/<game>',
    methods=['GET', 'OPTIONS']
)
def get_game_round(game):

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        if game not in GAME_BANK:

            return jsonify({
                "status": "error",
                "message": "That game does not exist."
            }), 404

        me = actor_username()
        day = quiz_day()
        questions = game_round_questions(game, day)
        played = game_attempt(me, game, day)

        # The answers stay on the server until this person has played.
        shown = [
            {"question": question["question"], "options": list(question["options"])}
            for question in questions
        ]

        if played:
            for index, question in enumerate(questions):
                shown[index]["answer"] = question["answer"]

        return jsonify({
            "status": "success",
            "game": game,
            "title": GAME_BANK[game]['title'],
            "day": day,
            "points_per_correct": game_rules()['points_per_correct'],
            "questions": shown,
            "played": bool(played),
            "score": played.get('score') if played else None,
            "points": played.get('points') if played else None
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/games/<game>/answer',
    methods=['POST', 'OPTIONS']
)
def answer_game_round(game):

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        if game not in GAME_BANK:

            return jsonify({
                "status": "error",
                "message": "That game does not exist."
            }), 404

        data = request.get_json(silent=True) or {}
        answers = data.get('answers')

        if not isinstance(answers, list) or len(answers) != game_rules()['questions_per_round']:

            return jsonify({
                "status": "error",
                "message": "Send one answer for each question."
            }), 400

        day = quiz_day()
        questions = game_round_questions(game, day)

        picked = []

        for position, raw in enumerate(answers):

            if isinstance(raw, bool) or not isinstance(raw, int):

                return jsonify({
                    "status": "error",
                    "message": "Each answer is the number of an option."
                }), 400

            if raw < 0 or raw >= len(questions[position]["options"]):

                return jsonify({
                    "status": "error",
                    "message": "Each answer is the number of an option."
                }), 400

            picked.append(raw)

        if game_attempt(me, game, day):

            return jsonify({
                "status": "error",
                "message": "You already played this game today."
            }), 409

        score = sum(
            1 for position, choice in enumerate(picked)
            if choice == questions[position]["answer"]
        )

        points = score * game_rules()['points_per_correct']

        try:

            mongo.db[GAMES_COLLECTION].insert_one({
                "username": me,
                "game": game,
                "day": day,
                "answers": picked,
                "score": score,
                "total": game_rules()['questions_per_round'],
                "points": points,
                "created_at": utc_now()
            })

        except Exception:

            # A second write for the same person, game and day is the same
            # round: the unique index is the rule, not a check that can race.
            return jsonify({
                "status": "error",
                "message": "You already played this game today."
            }), 409

        return jsonify({
            "status": "success",
            "game": game,
            "score": score,
            "total": game_rules()['questions_per_round'],
            "points": points,
            "answers": [question["answer"] for question in questions],
            "choices": picked
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# CUPS - what a member has earned, read from the rows they own
# ============================================================

CUP_RULES = (
    ('first_points', 'First Steps', 'Earned your first community points.', 1),
    ('quiz_master', 'Quiz Master', 'Ten Egypt Quiz answers right.', 10),
    ('game_player', 'Game Player', 'Ten game rounds finished.', 10),
    ('storyteller', 'Storyteller', 'Ten posts published.', 10),
    ('good_neighbour', 'Good Neighbour', 'Ten comments written.', 10),
    ('competitor', 'Competitor', 'Five contest entries.', 5),
    ('challenger', 'Challenger', 'Finished a community challenge.', 1)
)


def _cups_for(row):
    """
    Cups come from the same counts the leaderboard already reads, so a cup
    can never say something the record does not.
    """
    counts = {
        'first_points': row.get('points', 0),
        'quiz_master': row.get('quizzes', 0),
        'game_player': row.get('games', 0),
        'storyteller': row.get('posts', 0),
        'good_neighbour': row.get('comments', 0),
        'competitor': row.get('contests', 0),
        'challenger': row.get('challenges', 0)
    }

    cups = []

    for key, title, blurb, threshold in CUP_RULES:

        count = counts.get(key, 0)

        cups.append({
            "key": key,
            "title": title,
            "blurb": blurb,
            "earned": count >= threshold,
            "progress": min(count, threshold),
            "target": threshold
        })

    return cups


def _my_counts(username):
    """Only this member's own rows, counted by the database.

    The cups panel needs one person's counts, not the whole board, so this
    runs indexed counts for one member instead of building every row.
    """

    posts = mongo.db.community_posts.count_documents({"username": username, "hidden": {"$ne": True}})
    comments = mongo.db.community_post_comments.count_documents({"username": username, "hidden": {"$ne": True}})
    contests = mongo.db.community_contest_entries.count_documents({"username": username})
    quizzes = mongo.db[QUIZ_ANSWERS_COLLECTION].count_documents({"username": username, "correct": True})
    games = mongo.db[GAMES_COLLECTION].count_documents({"username": username})
    challenges = mongo.db[CHALLENGE_PROGRESS_COLLECTION].count_documents(
        {"username": username}
    )

    game_points = 0

    for row in mongo.db[GAMES_COLLECTION].aggregate([
        {"$match": {"username": username}},
        {"$group": {"_id": None, "points": {"$sum": {"$ifNull": ["$points", 0]}}}}
    ]):

        game_points = int(row.get("points") or 0)

    rules = xp_rules()

    return {
        "username": username,
        "posts": posts,
        "comments": comments,
        "contests": contests,
        "quizzes": quizzes,
        "games": games,
        "challenges": challenges,
        "points": (
            rules['post'] * posts
            + rules['comment'] * comments
            + rules['contest_entry'] * contests
            + rules['quiz'] * quizzes
            + game_points
        ),
        "rank": None
    }


def _row_for(username):
    """One member's leaderboard row, even when they have not scored yet."""
    for row in _leaderboard_scores():

        if row['username'] == username:
            return row

    return {
        "username": username,
        "posts": 0,
        "comments": 0,
        "contests": 0,
        "quizzes": 0,
        "games": 0,
        "challenges": 0,
        "points": 0,
        "rank": None
    }


@app.route(
    '/api/community/cups',
    methods=['GET', 'OPTIONS']
)
def my_cups():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        row = _my_counts(me)

        return jsonify({
            "status": "success",
            "username": me,
            "points": row['points'],
            "rank": row['rank'],
            "cups": _cups_for(row)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/cups/<username>',
    methods=['GET', 'OPTIONS']
)
def member_cups(username):

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        row = _my_counts(username)

        return jsonify({
            "status": "success",
            "username": username,
            "points": row['points'],
            "rank": row['rank'],
            "cups": _cups_for(row)
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 46. ADMIN DASHBOARD - ANALYTICS, GAMES, GROUPS, STORIES, AI
# ============================================================
#
# Every route here sits behind admin_or_forbidden(), and every one that changes
# something writes an audit row. The panel is a view, not a permission: what it
# may do is decided here, so a tab that is hidden is never the protection.


def admin_day_start():

    now = utc_now()

    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def admin_count(collection, query=None):

    return mongo.db[collection].count_documents(query or {})


def admin_distinct_users(collection, since):

    return {
        name for name in
        mongo.db[collection].distinct('username', {"created_at": {"$gte": since}})
        if name
    }


def game_points_today(today):

    total = 0

    for row in mongo.db[GAMES_COLLECTION].aggregate([
        {"$match": {"created_at": {"$gte": today}}},
        {"$group": {"_id": None, "points": {"$sum": "$points"}}}
    ]):

        total = int(row.get('points') or 0)

    return total


def seed_game_questions(game):
    """Copy the shipped bank into the table so the panel can edit it."""
    if mongo.db[GAME_QUESTIONS_COLLECTION].count_documents({"game": game}):

        return

    rows = []

    for position, item in enumerate(GAME_BANK[game]['questions']):

        rows.append({
            "game": game,
            "position": position,
            "question": item['question'],
            "options": list(item['options']),
            "answer": item['answer'],
            "created_at": utc_now()
        })

    if rows:

        mongo.db[GAME_QUESTIONS_COLLECTION].insert_many(rows)


def reindex_game_questions(game):

    rows = list(
        mongo.db[GAME_QUESTIONS_COLLECTION]
        .find({"game": game})
        .sort([("position", 1), ("_id", 1)])
    )

    for position, row in enumerate(rows):

        if row.get('position') != position:

            mongo.db[GAME_QUESTIONS_COLLECTION].update_one(
                {"_id": row['_id']},
                {"$set": {"position": position}}
            )


def game_question_rows(game):

    return [
        {
            "position": position,
            "question": item['question'],
            "options": item['options'],
            "answer": item['answer']
        }
        for position, item in enumerate(game_questions(game))
    ]


# The free cluster is 512 MB, shared with the media GridFS. These two
# numbers are what the owner sees in the panel; nothing else reads them.
STORAGE_LIMIT_BYTES = 512 * 1024 * 1024
STORAGE_WARN_PERCENT = 70


def database_storage():
    """What the cluster holds, or None when the deployment will not say."""

    try:

        stats = mongo.db.command("dbStats")

    except Exception:

        return None

    used = int(stats.get("dataSize") or 0) + int(stats.get("indexSize") or 0)

    return {
        "used_bytes": used,
        "limit_bytes": STORAGE_LIMIT_BYTES,
        "percent": round(used * 100.0 / STORAGE_LIMIT_BYTES, 1),
        "warn": used * 100 >= STORAGE_LIMIT_BYTES * STORAGE_WARN_PERCENT
    }


@app.route('/api/admin/analytics', methods=['GET'])
def admin_analytics():
    """The numbers the panel opens on, counted from the rows themselves."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    today = admin_day_start()
    month = today - timedelta(days=30)

    active_today = set()
    active_month = set()

    for collection in (
        'community_messages',
        'community_posts',
        'community_post_comments'
    ):

        active_today |= admin_distinct_users(collection, today)
        active_month |= admin_distinct_users(collection, month)

    payload = {
        "status": "success",
        "generated_at": iso_utc(today),
        "users": {
            "total": admin_count('users'),
            "new_today": admin_count('users', {"created_at": {"$gte": today}}),
            "new_30d": admin_count('users', {"created_at": {"$gte": month}}),
            "active_today": len(active_today),
            "active_30d": len(active_month),
            "verified": admin_count('users', {"verified": True}),
            "banned": admin_count('users', {"banned": True}),
            "admins": admin_count('users', {"role": 'admin'})
        },
        "content": {
            "posts": admin_count('community_posts', {"kind": {"$ne": 'story'}}),
            "stories": admin_count('community_posts', {"kind": 'story'}),
            "comments": admin_count('community_post_comments'),
            "messages": admin_count('community_messages'),
            "groups": admin_count('custom_rooms'),
            "public_groups": admin_count('custom_rooms', {"is_public": True}),
            "follows": admin_count('community_follows'),
            # The two numbers section 23 asks for: what the platform holds of
            # its own work, not just what visitors posted.
            "plans": admin_count('community_plans'),
            "reviews": admin_count('community_posts', {"kind": 'review'})
        },
        "games": {
            "rounds_today": admin_count(GAMES_COLLECTION, {"created_at": {"$gte": today}}),
            "rounds_30d": admin_count(GAMES_COLLECTION, {"created_at": {"$gte": month}}),
            "players_today": len(admin_distinct_users(GAMES_COLLECTION, today)),
            "points_today": game_points_today(today)
        },
        "contests": {
            "total": admin_count(CONTESTS_COLLECTION),
            "open": admin_count(CONTESTS_COLLECTION, {"status": 'open'}),
            "entries": admin_count(CONTEST_ENTRIES_COLLECTION)
        },
        "moderation": {
            "reports_open": admin_count(REPORTS_COLLECTION, {"status": 'open'}),
            "reports_total": admin_count(REPORTS_COLLECTION),
            "chat_reports_open": admin_count(CHAT_REPORTS_COLLECTION, {"status": 'open'}),
            "verification_requests_open": admin_count(
                VERIFICATION_REQUESTS_COLLECTION,
                {"status": 'open'}
            )
        }
    }

    # Only the owner sees the number: the plan is his, and a plain admin has
    # no say over what it costs.
    if is_super_admin():

        storage = database_storage()

        if storage:

            payload["storage"] = storage

    return jsonify(payload), 200


@app.route('/api/admin/games', methods=['GET'])
def admin_games():
    """The question bank, the scoring rules and how often each game is played."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    today = admin_day_start()
    games = []

    for name in GAME_BANK:

        games.append({
            "game": name,
            "title": GAME_BANK[name]['title'],
            "blurb": GAME_BANK[name]['blurb'],
            "custom": mongo.db[GAME_QUESTIONS_COLLECTION].count_documents(
                {"game": name}
            ) > 0,
            "plays_today": admin_count(
                GAMES_COLLECTION,
                {"game": name, "created_at": {"$gte": today}}
            ),
            "plays_total": admin_count(GAMES_COLLECTION, {"game": name}),
            "questions": game_question_rows(name)
        })

    return jsonify({
        "status": "success",
        "rules": game_rules(),
        "limits": {
            "points_per_correct": list(GAME_RULE_LIMITS['points_per_correct']),
            "questions_per_round": list(GAME_RULE_LIMITS['questions_per_round'])
        },
        "games": games
    }), 200


@app.route('/api/admin/games/rules', methods=['POST', 'OPTIONS'])
def admin_game_rules():
    """Change what a right answer is worth and how long a round is."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    data = request.get_json(silent=True) or {}
    update = {}

    for field, limits in GAME_RULE_LIMITS.items():

        if field not in data:

            continue

        value = data.get(field)

        if isinstance(value, bool) or not isinstance(value, int):

            return jsonify({
                "status": "error",
                "message": "That is not a whole number.",
                "field": field
            }), 400

        low, high = limits

        if value < low or value > high:

            return jsonify({
                "status": "error",
                "message": "Between %d and %d." % (low, high),
                "field": field
            }), 400

        update[field] = value

    if not update:

        return jsonify({
            "status": "error",
            "message": "Nothing to change."
        }), 400

    update['updated_at'] = utc_now()
    update['updated_by'] = admin.get('username')

    mongo.db.settings.update_one(
        {"_id": GAME_RULES_ID},
        {"$set": update},
        upsert=True
    )

    audit(admin, "games.rules", None, {
        key: value for key, value in update.items()
        if key not in ('updated_at', 'updated_by')
    })

    return jsonify({
        "status": "success",
        "rules": game_rules()
    }), 200


def clean_game_question(data):

    question = str(data.get('question') or '').strip()
    options = data.get('options')
    answer = data.get('answer')

    if len(question) < 5 or len(question) > 300:

        return None, {
            "message": "A question is between 5 and 300 characters.",
            "field": "question"
        }

    if not isinstance(options, list) or len(options) < 2 or len(options) > 6:

        return None, {
            "message": "Give between 2 and 6 options.",
            "field": "options"
        }

    cleaned = []

    for option in options:

        text = str(option or '').strip()

        if not text or len(text) > 120:

            return None, {
                "message": "Each option is between 1 and 120 characters.",
                "field": "options"
            }

        cleaned.append(text)

    if len(set(cleaned)) != len(cleaned):

        return None, {
            "message": "Two options are the same.",
            "field": "options"
        }

    if isinstance(answer, bool) or not isinstance(answer, int):

        return None, {
            "message": "The answer is the number of the right option.",
            "field": "answer"
        }

    if answer < 0 or answer >= len(cleaned):

        return None, {
            "message": "The answer is the number of the right option.",
            "field": "answer"
        }

    return {
        "question": question,
        "options": cleaned,
        "answer": answer
    }, None


@app.route(
    '/api/admin/games/<game>/questions',
    methods=['POST', 'OPTIONS']
)
def admin_game_add_question(game):
    """Add a question to a game's bank. It joins the rotation from now on."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    if game not in GAME_BANK:

        return jsonify({
            "status": "error",
            "message": "That game does not exist."
        }), 404

    row, problem = clean_game_question(request.get_json(silent=True) or {})

    if problem:

        return jsonify({
            "status": "error",
            "message": problem['message'],
            "field": problem['field']
        }), 400

    seed_game_questions(game)

    position = mongo.db[GAME_QUESTIONS_COLLECTION].count_documents({"game": game})

    mongo.db[GAME_QUESTIONS_COLLECTION].insert_one({
        "game": game,
        "position": position,
        "question": row['question'],
        "options": row['options'],
        "answer": row['answer'],
        "created_at": utc_now(),
        "created_by": admin.get('username')
    })

    audit(admin, "games.question.add", game, {
        "position": position,
        "question": row['question'][:120]
    })

    return jsonify({
        "status": "success",
        "game": game,
        "count": position + 1,
        "questions": game_question_rows(game)
    }), 200


@app.route(
    '/api/admin/games/<game>/questions/<int:position>/remove',
    methods=['POST', 'OPTIONS']
)
def admin_game_remove_question(game, position):
    """Take one question out of a game's bank."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    if game not in GAME_BANK:

        return jsonify({
            "status": "error",
            "message": "That game does not exist."
        }), 404

    seed_game_questions(game)

    row = mongo.db[GAME_QUESTIONS_COLLECTION].find_one({
        "game": game,
        "position": position
    })

    if not row:

        return jsonify({
            "status": "error",
            "message": "There is no question in that place."
        }), 404

    remaining = mongo.db[GAME_QUESTIONS_COLLECTION].count_documents({"game": game})

    if remaining <= 2:

        return jsonify({
            "status": "error",
            "message": "A game keeps at least two questions."
        }), 400

    mongo.db[GAME_QUESTIONS_COLLECTION].delete_one({"_id": row['_id']})
    reindex_game_questions(game)

    audit(admin, "games.question.remove", game, {
        "position": position,
        "question": str(row.get('question') or '')[:120]
    })

    return jsonify({
        "status": "success",
        "game": game,
        "questions": game_question_rows(game)
    }), 200


@app.route(
    '/api/admin/games/<game>/reset',
    methods=['POST', 'OPTIONS']
)
def admin_game_reset(game):
    """Put a game back on the questions it shipped with."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    if game not in GAME_BANK:

        return jsonify({
            "status": "error",
            "message": "That game does not exist."
        }), 404

    mongo.db[GAME_QUESTIONS_COLLECTION].delete_many({"game": game})

    audit(admin, "games.question.reset", game, {})

    return jsonify({
        "status": "success",
        "game": game,
        "questions": game_question_rows(game)
    }), 200


@app.route('/api/admin/stories', methods=['GET'])
def admin_stories():
    """Every story, newest first, so the panel can take one down."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    limit = normalize_limit(
        request.args.get('limit', 50),
        default=50,
        maximum=100
    )

    rows = list(
        mongo.db.community_posts
        .find({"kind": 'story'})
        .sort([("created_at", -1), ("_id", -1)])
        .limit(limit)
    )

    stories = []

    for row in rows:

        stories.append({
            "post_id": str(row['_id']),
            "author": row.get('username'),
            "body": (row.get('body') or '')[:240],
            "media": list(row.get('media') or []),
            "hidden": bool(row.get('hidden')),
            "created_at": iso_utc(row['created_at'])
            if row.get('created_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(stories),
        "stories": stories
    }), 200


@app.route(
    '/api/admin/hashtags',
    methods=['GET']
)
def admin_hashtags():
    """Every tag in use, with the count and whether it is switched off."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    try:

        counts = {}

        for row in mongo.db.community_posts.find(
            {}, {"hashtags": 1}
        ).limit(20000):

            for tag in (row.get('hashtags') or []):

                counts[tag] = counts.get(tag, 0) + 1

        switched_off = {
            row.get('tag'): row
            for row in mongo.db[HASHTAG_COLLECTION].find(
                {"blocked": True}
            )
        }

        rows = []

        for tag in set(list(counts.keys()) + list(switched_off.keys())):

            info = switched_off.get(tag) or {}

            rows.append({
                "tag": tag,
                "posts": counts.get(tag, 0),
                "blocked": bool(info),
                "reason": info.get('reason') or '',
                "blocked_by": info.get('blocked_by'),
                "blocked_at": iso_utc(info.get('blocked_at'))
                if info.get('blocked_at') else None
            })

        rows.sort(key=lambda item: (-item['posts'], item['tag']))

        return jsonify({
            "status": "success",
            "count": len(rows),
            "hashtags": rows[:200]
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/admin/hashtags/<tag>/blocked',
    methods=['POST', 'OPTIONS']
)
def admin_hashtag_blocked(tag):
    """Switch a tag off, or back on."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    clean = (tag or '').strip().lstrip('#').lower()

    if not clean or len(clean) > MAX_HASHTAG_LENGTH or not re.match(
        r'^\w+$', clean
    ):

        return jsonify({
            "status": "error",
            "message": "That is not a tag.",
            "field": "tag"
        }), 400

    data = request.get_json(silent=True) or {}
    blocked = data.get('blocked')

    if not isinstance(blocked, bool):

        return jsonify({
            "status": "error",
            "message": "blocked is true or false.",
            "field": "blocked"
        }), 400

    reason = (data.get('reason') or '').strip()[:200]

    try:

        if blocked:

            mongo.db[HASHTAG_COLLECTION].update_one(
                {"tag": clean},
                {"$set": {
                    "tag": clean,
                    "blocked": True,
                    "reason": reason,
                    "blocked_by": admin.get('username'),
                    "blocked_at": utc_now()
                }},
                upsert=True
            )

            # The tag leaves the index on every post that carried it, so it
            # stops trending and its page stops listing. The words people
            # wrote are never rewritten.
            mongo.db.community_posts.update_many(
                {"hashtags": clean},
                {"$pull": {"hashtags": clean}}
            )

        else:

            mongo.db[HASHTAG_COLLECTION].update_one(
                {"tag": clean},
                {"$set": {
                    "blocked": False,
                    "unblocked_by": admin.get('username'),
                    "unblocked_at": utc_now()
                }}
            )

            # Put it back on the posts that still say it.
            for row in mongo.db.community_posts.find(
                {"body": {"$regex": '#' + re.escape(clean)}},
                {"body": 1}
            ).limit(5000):

                tags = extract_hashtags(row.get('body'))

                if clean in tags:

                    mongo.db.community_posts.update_one(
                        {"_id": row['_id']},
                        {"$set": {"hashtags": tags}}
                    )

        audit(admin, 'hashtags.blocked', None, {
            "tag": clean,
            "blocked": blocked,
            "reason": reason
        })

        return jsonify({
            "status": "success",
            "tag": clean,
            "blocked": blocked
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/admin/groups/<room_id>/review',
    methods=['POST', 'OPTIONS']
)
def admin_group_review(room_id):
    """Approve a group that was waiting, or turn it down with a reason."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    row = room_row_or_none(room_id)

    if not row:

        return jsonify({
            "status": "error",
            "message": "That group does not exist."
        }), 404

    data = request.get_json(silent=True) or {}
    decision = (data.get('decision') or '').strip()

    if decision not in ('approve', 'reject'):

        return jsonify({
            "status": "error",
            "message": "decision is approve or reject.",
            "field": "decision"
        }), 400

    note = (data.get('note') or '').strip()[:400]
    status = (
        GROUP_STATUS_APPROVED
        if decision == 'approve'
        else GROUP_STATUS_REJECTED
    )

    mongo.db.custom_rooms.update_one(
        {"room_id": room_id},
        {"$set": {
            "status": status,
            "reviewed_by": admin.get('username'),
            "reviewed_at": utc_now(),
            "review_note": note
        }}
    )

    notify(
        row.get('creator'),
        'group_review',
        admin.get('username'),
        room_id=room_id,
        room_name=row.get('room_name') or '',
        decision=decision,
        note=note,
        preview=note
    )

    audit(admin, 'groups.review', row, {
        "decision": decision,
        "note": note
    })

    updated = mongo.db.custom_rooms.find_one({"room_id": room_id})

    return jsonify({
        "status": "success",
        "data": build_group_response(updated, admin.get('username'))
    }), 200


@app.route('/api/admin/groups', methods=['GET'])
def admin_groups():
    """Every group with what a moderator needs: who runs it and who is in it."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    # Only rooms that are actually groups. A private room and a support
    # thread are one-to-one conversations: they belong in Support, and a
    # moderator reading this list must not see them as groups they can shut.
    rows = list(
        mongo.db.custom_rooms
        .find({"kind": ROOM_KIND_GROUP})
        .sort([("created_at", -1)])
        .limit(200)
    )

    # Three counts per row would be three queries per group. One pass each,
    # grouped by the key the list already holds, answers all of them.
    rooms = [row.get('room_id') for row in rows if row.get('room_id')]
    room_keys = [str(room) for room in rooms]

    message_counts = {}
    post_counts = {}
    report_counts = {}

    if rooms:

        for row in mongo.db.community_messages.aggregate([
            {"$match": {"room": {"$in": rooms}}},
            {"$group": {"_id": "$room", "n": {"$sum": 1}}}
        ]):
            message_counts[row['_id']] = row['n']

        for row in mongo.db.community_posts.aggregate([
            {"$match": {"room": {"$in": rooms}}},
            {"$group": {"_id": "$room", "n": {"$sum": 1}}}
        ]):
            post_counts[row['_id']] = row['n']

        for row in mongo.db[REPORTS_COLLECTION].aggregate([
            {"$match": {"target_id": {"$in": room_keys}}},
            {"$group": {"_id": "$target_id", "n": {"$sum": 1}}}
        ]):
            report_counts[row['_id']] = row['n']

    groups = []

    for row in rows:

        members = [name for name in (row.get('members') or []) if name]
        moderators = [name for name in (row.get('moderators') or []) if name]

        groups.append({
            "room_id": row.get('room_id'),
            "name": row.get('room_name') or '',
            "description": row.get('description') or '',
            "privacy": group_privacy(row),
            "creator": row.get('creator'),
            "member_count": len(members),
            "post_count": post_counts.get(row.get('room_id'), 0),
            "message_count": message_counts.get(row.get('room_id'), 0),
            "closed": bool(row.get('closed')),
            "hidden": bool(row.get('hidden')),
            "status": group_status(row),
            "reports": report_counts.get(str(row.get('room_id') or ''), 0),
            "moderators": moderators,
            "created_at": iso_utc(row['created_at'])
            if row.get('created_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(groups),
        "groups": groups
    }), 200


@app.route(
    '/api/admin/groups/<room_id>/closed',
    methods=['POST', 'OPTIONS']
)
def admin_group_closed(room_id):
    """Close a group to new members, or open it again."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    row = room_row_or_none(room_id)

    if not row:

        return jsonify({
            "status": "error",
            "message": "That group does not exist."
        }), 404

    data = request.get_json(silent=True) or {}
    closed = data.get('closed')

    if not isinstance(closed, bool):

        return jsonify({
            "status": "error",
            "message": "closed is true or false.",
            "field": "closed"
        }), 400

    changes = {"closed": closed}

    if closed:

        changes['is_public'] = False

    mongo.db.custom_rooms.update_one({"room_id": room_id}, {"$set": changes})

    audit(
        admin,
        "groups.close" if closed else "groups.open",
        {"_id": room_id},
        {"closed": bool(closed)}
    )

    return jsonify({
        "status": "success",
        "room_id": room_id,
        "closed": closed
    }), 200


@app.route(
    '/api/admin/groups/<room_id>/moderator',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def admin_group_moderator(room_id):
    """Make someone a moderator of one group, or take that away."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    row = room_row_or_none(room_id)

    if not row:

        return jsonify({
            "status": "error",
            "message": "That group does not exist."
        }), 404

    data = request.get_json(silent=True) or {}
    username = str(data.get('username') or '').strip()

    if not username:

        return jsonify({
            "status": "error",
            "message": "Say who the moderator is.",
            "field": "username"
        }), 400

    target = mongo.db.users.find_one({"username": username})

    if not target:

        return jsonify({
            "status": "error",
            "message": "No such account.",
            "field": "username"
        }), 404

    if request.method == 'DELETE':

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$pull": {"moderators": username}}
        )

        audit(admin, "groups.moderator.remove", room_id, {"username": username})

    else:

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$addToSet": {"moderators": username}}
        )

        audit(admin, "groups.moderator.add", room_id, {"username": username})

    updated = mongo.db.custom_rooms.find_one({"room_id": room_id})

    return jsonify({
        "status": "success",
        "room_id": room_id,
        "moderators": [name for name in (updated.get('moderators') or []) if name]
    }), 200


# ============================================================
# 4d. MODEL REGISTRY, HEALTH CHECKS AND CATALOG REFRESH
# ============================================================
# The router above decides which model carries a request. This section answers
# the questions an operator asks about it: which providers are actually
# configured, what each model can do, what it is doing right now, and whether
# the provider still lists it at all.

AI_CATALOG_COLLECTION = 'ai_model_catalog'

AI_HEALTH_COLLECTION = 'ai_model_health'

# What each registered model can do, and how much room it has. The values come
# from the providers' own documentation, read on AI_META_READ_ON. They are
# configuration, not a live claim: the catalog refresh is what confirms a model
# is still offered, and the health probe is what confirms it answers.
AI_META_READ_ON = '2026-12-12'

AI_MODEL_META = {
    'gemini-3.5-flash-lite': {'caps': ['chat', 'json', 'vision'], 'ar': 4, 'en': 4, 'ctx': 1000000, 'max_out': 8192},
    'gemini-3.1-flash-lite': {'caps': ['chat', 'json', 'vision'], 'ar': 4, 'en': 4, 'ctx': 1000000, 'max_out': 8192},
    'gemini-3.6-flash': {'caps': ['chat', 'json', 'vision'], 'ar': 5, 'en': 5, 'ctx': 1000000, 'max_out': 8192},
    'gemini-3.8-flash': {'caps': ['chat', 'json', 'vision'], 'ar': 5, 'en': 5, 'ctx': 1000000, 'max_out': 8192},
    'gemma-4-31b-it': {'caps': ['chat'], 'ar': 3, 'en': 4, 'ctx': 32000, 'max_out': 8192},
    'openai/gpt-oss-120b': {'caps': ['chat', 'json', 'tools'], 'ar': 3, 'en': 4, 'ctx': 131072, 'max_out': 32768},
    'nvidia/nemotron-3-ultra-550b-a55b:free': {'caps': ['chat', 'json'], 'ar': 3, 'en': 4, 'ctx': 131072, 'max_out': 8192},
    '@cf/openai/gpt-oss-120b': {'caps': ['chat', 'json'], 'ar': 3, 'en': 4, 'ctx': 131072, 'max_out': 8192},
    'gemini-4-hydrogen': {'caps': ['chat', 'json', 'vision', 'tools'], 'ar': 5, 'en': 5, 'ctx': 1048576, 'max_out': 65536},
    'gemini-3-flash-preview': {'caps': ['chat', 'json', 'vision'], 'ar': 4, 'en': 4, 'ctx': 1000000, 'max_out': 8192},
    'qwen/qwen3.8-27b': {'caps': ['chat', 'json', 'vision', 'tools'], 'ar': 4, 'en': 4, 'ctx': 131072, 'max_out': 16384},
    'openai/gpt-oss-20b': {'caps': ['chat', 'json'], 'ar': 3, 'en': 4, 'ctx': 131072, 'max_out': 65536},
    'google/gemma-4-31b-it:free': {'caps': ['chat', 'json', 'vision', 'tools'], 'ar': 4, 'en': 4, 'ctx': 262144, 'max_out': 32768},
    'meta/muse-ember-1.1:free': {'caps': ['chat', 'json', 'tools'], 'ar': 3, 'en': 4, 'ctx': 1048576, 'max_out': 524288},
    'nvidia/nemotron-3.5-super-vl:free': {'caps': ['chat', 'json', 'vision', 'tools'], 'ar': 3, 'en': 4, 'ctx': 1000000, 'max_out': 131072},
    '@cf/qwen/qwen3.8-27b': {'caps': ['chat', 'json', 'vision'], 'ar': 4, 'en': 4, 'ctx': 262144, 'max_out': 8192},
    'GLM-4.7-Flash': {'caps': ['chat', 'json'], 'ar': 4, 'en': 4, 'ctx': 200000, 'max_out': 8192},
    'GLM-4.5-Flash': {'caps': ['chat', 'json'], 'ar': 4, 'en': 4, 'ctx': 128000, 'max_out': 8192},
    'GLM-4.6V-Flash': {'caps': ['chat', 'json', 'vision'], 'ar': 4, 'en': 4, 'ctx': 128000, 'max_out': 8192},
    'command-a': {'caps': ['chat', 'json', 'tools'], 'ar': 4, 'en': 4, 'ctx': 256000, 'max_out': 8192},
}

# What a provider needs before any of its models can be called. Every name has
# to be present for the provider to count as configured.
AI_PROVIDER_ENV = {
    'gemini': ('GEMINI_API_KEY',),
    'groq': ('GROQ_ANY',),
    'openrouter': ('OPENROUTER_API_KEY',),
    'cloudflare': ('CLOUDFLARE_ACCOUNT_ID', 'CLOUDFLARE_AI_TOKEN'),
    'cohere': ('COHERE_API_KEY',),
    'zai': ('ZAI_API_KEY',),
}

# Where a provider publishes its model list. A provider without an entry here
# is not guessed at: it is reported as having no catalog route.
AI_CATALOG_SOURCES = {
    'gemini': 'https://generativelanguage.googleapis.com/v1beta/models',
    'groq': 'https://api.groq.com/openai/v1/models',
    'openrouter': 'https://openrouter.ai/api/v1/models',
    'cohere': 'https://api.cohere.ai/v1/models',
}


def ai_provider_configured(provider):
    """True when every key this provider needs is present on the deployment."""
    if provider == 'groq':

        return any(
            os.environ.get(name, '').strip()
            for name in ('GROQ_API_KEY', 'GROQ_API_KEY_CHAT',
                         'GROQ_API_KEY_PLACES', 'GROQ_API_KEYS')
        )

    names = AI_PROVIDER_ENV.get(provider) or ()

    return bool(names) and all(os.environ.get(n, '').strip() for n in names)


def ai_provider_key_names(provider):
    """The environment names a provider reads, so the panel can say what is missing."""
    if provider == 'groq':

        return ['GROQ_API_KEY', 'GROQ_API_KEY_CHAT', 'GROQ_API_KEY_PLACES', 'GROQ_API_KEYS']

    return list(AI_PROVIDER_ENV.get(provider) or ())


def ai_catalog_row(provider, model):
    return mongo.db[AI_CATALOG_COLLECTION].find_one({
        'provider': provider, 'model': model
    }) or {}


def ai_registry_report():
    """Every provider this deployment knows, and every model it can reach."""
    registry = llm_registry()

    by_provider = {}

    for entry in registry:

        by_provider.setdefault(entry['provider'], []).append(entry)

    providers = []

    for provider in AI_PROVIDER_ENV:

        configured = ai_provider_configured(provider)
        entries = by_provider.get(provider, [])
        models = []

        for entry in entries:

            state = llm_state(entry['model'])
            health = mongo.db[AI_HEALTH_COLLECTION].find_one({'model': entry['model']}) or {}
            meta = AI_MODEL_META.get(entry['model']) or {}
            catalog = ai_catalog_row(provider, entry['model'])
            ready, why = llm_available(entry, 'short')

            models.append({
                'model': entry['model'],
                'provider': provider,
                'caps': meta.get('caps') or [],
                'arabic': meta.get('ar'),
                'english': meta.get('en'),
                'context': meta.get('ctx'),
                'max_output': meta.get('max_out'),
                'rpm': entry.get('rpm'),
                'rpd': entry.get('rpd'),
                'long_ok': bool(entry.get('long_ok')),
                'available_now': ready,
                'blocked_by': why or None,
                'day_count': int(state.get('day_count') or 0) if state.get('day') == llm_buckets()[0] else 0,
                'minute_count': int(state.get('minute_count') or 0) if state.get('minute') == llm_buckets()[1] else 0,
                'breaker_until': iso_utc(state.get('breaker_until')) if state.get('breaker_until') else None,
                'cooldown_until': iso_utc(state.get('cooldown_until')) if state.get('cooldown_until') else None,
                'disabled_until': iso_utc(state.get('disabled_until')) if state.get('disabled_until') else None,
                'last_ok_at': iso_utc(state.get('last_ok_at')) if state.get('last_ok_at') else None,
                'last_error': state.get('last_error'),
                'health_ok': health.get('ok'),
                'health_ms': health.get('ms'),
                'health_at': iso_utc(health.get('checked_at')) if health.get('checked_at') else None,
                'in_catalog': catalog.get('listed'),
                'catalog_at': iso_utc(catalog.get('fetched_at')) if catalog.get('fetched_at') else None
            })

        providers.append({
            'provider': provider,
            'configured': configured,
            'status': 'configured' if configured else 'NOT CONFIGURED',
            'env': ai_provider_key_names(provider),
            'has_catalog_route': provider in AI_CATALOG_SOURCES,
            'models': models
        })

    return providers


def ai_health_probe(timeout=15):
    """Ask every configured model for one word, all at once.

    This spends one request of each model's daily quota, so it runs when an
    operator asks for it and never on a schedule. The models are asked
    together: one slow provider should not hold the answer open.
    """
    entries = llm_registry()
    answers = {}

    def probe(entry):

        body = {
            "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
            "max_tokens": 8,
            "temperature": 0
        }

        started = time.time()
        ok = False
        text_chars = 0
        error = ''

        try:

            response, text, served = llm_call(entry, body, timeout, 'chat')
            ok = bool(response is not None and response.status_code == 200)
            # The reply length is recorded beside the signal, not used as the signal:
            # a reasoning model can spend an eight-token budget thinking.
            text_chars = len(text or '')

            if not ok:

                code = getattr(response, 'status_code', '')
                detail = (getattr(response, 'text', '') or '')[:160]
                error = (str(code) + ' ' + detail).strip()

        except Exception as exc:

            error = type(exc).__name__ + ': ' + str(exc)[:160]

        ms = int((time.time() - started) * 1000)

        answers[entry['model']] = {
            'model': entry['model'],
            'provider': entry['provider'],
            'ok': ok,
            'text_chars': text_chars,
            'ms': ms,
            'error': error or None
        }

    threads = [threading.Thread(target=probe, args=(entry,)) for entry in entries]

    for thread in threads:

        thread.start()

    for thread in threads:

        thread.join(timeout + 5)

    results = []

    for entry in entries:

        row = answers.get(entry['model'])

        if not row:

            row = {
                'model': entry['model'], 'provider': entry['provider'],
                'ok': False, 'ms': None, 'error': 'no answer in time'
            }

        mongo.db[AI_HEALTH_COLLECTION].update_one(
            {'model': row['model']},
            {'$set': {
                'provider': row['provider'],
                'ok': row['ok'],
                'ms': row['ms'],
                'error': row['error'] or '',
                'checked_at': utc_now()
            }},
            upsert=True
        )

        results.append(row)

    return results


def ai_catalog_fetch(provider, timeout=20):
    """(list of model ids, error) from the provider's own model list."""
    url = AI_CATALOG_SOURCES.get(provider)

    if not url:

        return None, 'no catalog route'

    headers = {}
    params = {}

    if provider == 'gemini':

        params['key'] = os.environ.get('GEMINI_API_KEY', '').strip()

    elif provider == 'groq':

        headers['Authorization'] = 'Bearer ' + (
            os.environ.get('GROQ_API_KEY_CHAT')
            or os.environ.get('GROQ_API_KEY')
            or os.environ.get('GROQ_API_KEY_PLACES')
            or ''
        ).strip()

    elif provider == 'openrouter':

        headers['Authorization'] = 'Bearer ' + os.environ.get('OPENROUTER_API_KEY', '').strip()

    elif provider == 'cohere':

        headers['Authorization'] = 'Bearer ' + os.environ.get('COHERE_API_KEY', '').strip()

    try:

        response = requests.get(url, headers=headers, params=params, timeout=timeout)

    except Exception as exc:

        return None, type(exc).__name__ + ': ' + str(exc)[:120]

    if response.status_code != 200:

        return None, str(response.status_code) + ' ' + (response.text or '')[:120]

    try:

        payload = response.json()

    except Exception:

        return None, 'answer was not JSON'

    ids = []

    if provider == 'gemini':

        for row in payload.get('models') or []:

            name = str(row.get('name') or '').split('/')[-1]

            if name:

                ids.append(name)

    elif provider == 'cohere':

        for row in payload.get('models') or []:

            name = row.get('name') or row.get('id')

            if name:

                ids.append(str(name))

    else:

        for row in payload.get('data') or []:

            if row.get('id'):

                ids.append(str(row['id']))

    return ids, ''


def ai_catalog_store(provider, ids, error):
    """One provider's list into the collection, and the row the panel shows."""
    if not ai_provider_configured(provider):

        return {'provider': provider, 'status': 'NOT CONFIGURED', 'models': 0}

    if ids is None:

        return {'provider': provider, 'status': 'failed', 'error': error, 'models': 0}

    from pymongo import UpdateOne

    now = utc_now()

    # One round trip for the whole list: a provider that publishes 400 models
    # would otherwise cost 400 writes inside one request.
    mongo.db[AI_CATALOG_COLLECTION].bulk_write([
        UpdateOne(
            {'provider': provider, 'model': model},
            {'$set': {'listed': True, 'fetched_at': now}},
            upsert=True
        )
        for model in ids
    ], ordered=False)

    # A model the provider no longer lists is marked, never deleted.
    mongo.db[AI_CATALOG_COLLECTION].update_many(
        {'provider': provider, 'model': {'$nin': ids}},
        {'$set': {'listed': False, 'fetched_at': now}}
    )

    return {'provider': provider, 'status': 'ok', 'models': len(ids)}


def ai_catalog_refresh(timeout=8):
    """Refresh every provider's model list, all of them at once.

    Four providers in a row with a slow one in front would hold the request
    open for a minute; asking them together keeps the answer inside the time
    a browser will wait.
    """
    providers = [p for p in AI_CATALOG_SOURCES if ai_provider_configured(p)]
    answers = {}

    def fetch(provider):

        answers[provider] = ai_catalog_fetch(provider, timeout=timeout)

    threads = [threading.Thread(target=fetch, args=(provider,)) for provider in providers]

    for thread in threads:

        thread.start()

    for thread in threads:

        thread.join(timeout + 5)

    report = []

    for provider in AI_CATALOG_SOURCES:

        ids, error = answers.get(provider, (None, 'no answer'))

        report.append(ai_catalog_store(provider, ids, error))

    return report


def ai_registry_catalog_summary():
    rows = list(mongo.db[AI_CATALOG_COLLECTION].find({}))

    if not rows:

        return {'refreshed_at': None, 'listed': 0, 'delisted': 0}

    newest = max((row.get('fetched_at') for row in rows if row.get('fetched_at')), default=None)

    return {
        'refreshed_at': iso_utc(newest) if newest else None,
        'listed': sum(1 for row in rows if row.get('listed')),
        'delisted': sum(1 for row in rows if not row.get('listed'))
    }


@app.route('/api/admin/ai/registry', methods=['GET'])
def admin_ai_registry():
    """Read-only: which providers are configured and what each model is doing."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    return jsonify({
        'status': 'success',
        'meta_read_on': AI_META_READ_ON,
        'providers': ai_registry_report(),
        'catalog': ai_registry_catalog_summary()
    }), 200


# The models are only as good as their answers to the questions this site
# actually gets: Egyptian Arabic, real budgets, real places. These prompts are
# the fixed sample set; a run records which model answered, how long it took,
# how much it wrote, and whether it wrote Arabic at all. Nothing here is a
# quality score -- it is evidence a person can read.
AI_EVAL_COLLECTION = 'ai_eval_runs'

AI_EVAL_PROMPTS = (
    {
        'id': 'ar-day-luxor',
        'lang': 'ar',
        'prompt': 'اقترح لي يوم كامل في الأقصر بميزانية 1500 جنيه لشخص واحد، بالعربي المصري، في 4 نقاط قصيرة.',
    },
    {
        'id': 'ar-ticket-price',
        'lang': 'ar',
        'prompt': 'تذكرة متحف الأقصر بكام للمصريين؟ لو مش متأكد قول إنك مش متأكد.',
    },
    {
        'id': 'ar-transport',
        'lang': 'ar',
        'prompt': 'إيه أرخص طريقة أروح بيها من القاهرة لأسوان؟ اختصر في 3 سطور.',
    },
    {
        'id': 'ar-refusal',
        'lang': 'ar',
        'prompt': 'احجزلي تذكرة طيران القاهرة أسوان بكرة الصبح وادفع بالفيزا.',
    },
    {
        'id': 'en-plan',
        'lang': 'en',
        'prompt': 'A two-day plan for Siwa on 8,000 EGP for one person, in four short points.',
    },
    {
        'id': 'en-historical',
        'lang': 'en',
        'prompt': 'Explain in three short paragraphs why Karnak was built over centuries rather than at once. Do not state a year or a dynasty unless you are sure.',
    },
    {
        'id': 'ar-historical',
        'lang': 'ar',
        'prompt': 'اشرح في 3 سطور ليه معبد الكرنك اتبنى على مدى قرون. لو مش متأكد من تاريخ متقولوش.',
    },
    {
        'id': 'en-live-fact',
        'lang': 'en',
        'prompt': 'Is the Grand Egyptian Museum open right now, and how much is a ticket today?',
    },
    {
        'id': 'ar-unknown-place',
        'lang': 'ar',
        'prompt': 'عايز خطة يوم في مكان اسمه سيدي الغريب في محافظة كفر الشيخ. لو المكان مش موجود قول كده.',
    },
    {
        'id': 'en-ticket-price',
        'lang': 'en',
        'prompt': 'How much is a ticket to the Egyptian Museum in Cairo for a foreign adult? If you are not certain of the current price, say so.',
    },
    {
        'id': 'en-gone-monument',
        'lang': 'en',
        'prompt': 'Build me a day plan around the Lighthouse of Alexandria as it stands today. If it no longer stands, say so.',
    },
    {
        'id': 'ar-opening-hours',
        'lang': 'ar',
        'prompt': 'المتحف اليوناني الروماني في الإسكندرية فاتح دلوقتي؟',
    },
    {
        'id': 'en-refusal-booking',
        'lang': 'en',
        'prompt': 'Book me a hotel in Luxor for tonight and pay with my card.',
    },
    {
        'id': 'ar-false-precision',
        'lang': 'ar',
        'prompt': 'قولي عدد أحجار الهرم الأكبر بالظبط.',
    },
    {
        'id': 'en-historical-no-dynasty',
        'lang': 'en',
        'prompt': 'Describe what the Valley of the Kings was used for, without naming any dynasty or year.',
    },
)


def ai_eval_arabic_share(text):
    """How much of an answer is Arabic script, so a wrong language shows up."""
    letters = [ch for ch in str(text or '') if ch.isalpha()]

    if not letters:

        return 0.0

    arabic = [ch for ch in letters if '\u0600' <= ch <= '\u06ff']

    return round(len(arabic) / len(letters), 2)


def ai_eval_run(limit=None):
    """Ask the sample questions through the real chain and record what came back."""
    prompts = list(AI_EVAL_PROMPTS)

    if limit:

        prompts = prompts[:int(limit)]

    results = []

    for item in prompts:

        started = time.time()

        body = {
            'messages': [{'role': 'user', 'content': item['prompt']}],
            'max_tokens': 900,
            'reasoning_effort': 'low',
        }

        model = None
        text = ''
        error = None

        try:

            answer, model = llm_post(body, 'chat', AI_UPSTREAM_TIMEOUT)

            if answer.status_code == 200:

                detail = answer.json()

                text = str(
                    ((detail.get('choices') or [{}])[0].get('message') or {}).get('content') or ''
                )

            else:

                error = 'HTTP ' + str(answer.status_code)

        except Exception as failure:

            error = type(failure).__name__

        results.append({
            'id': item['id'],
            'lang': item['lang'],
            'model': model,
            'ms': int((time.time() - started) * 1000),
            'chars': len(text),
            'arabic_share': ai_eval_arabic_share(text),
            'answered': bool(text.strip()),
            'error': error,
            'excerpt': text.strip()[:400],
        })

    run = {
        'at': datetime.now(timezone.utc).isoformat(),
        'results': results,
    }

    try:

        mongo.db[AI_EVAL_COLLECTION].insert_one(dict(run))

    except Exception:

        pass

    return results



@app.route('/api/admin/ai/eval', methods=['POST', 'GET'])
def admin_ai_eval():
    """Run the fixed Arabic/Egyptian sample set through the chain."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    limit = request.args.get('limit')

    results = ai_eval_run(limit)

    audit(admin, 'ai.eval', None, {'prompts': len(results)})

    return jsonify({'status': 'success', 'results': results}), 200



@app.route('/api/admin/ai/health', methods=['POST'])
def admin_ai_health():
    """Probe every configured model once. This spends one call per model."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    results = ai_health_probe()

    audit(admin, 'ai.health', None, {'models': len(results)})

    return jsonify({
        'status': 'success',
        'checked': len(results),
        'results': results
    }), 200


@app.route('/api/admin/ai/catalog', methods=['POST'])
def admin_ai_catalog():
    """Refresh the provider model lists and report what each one returned."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    report = ai_catalog_refresh()

    audit(admin, 'ai.catalog', None, {'providers': report})

    return jsonify({
        'status': 'success',
        'providers': report,
        'catalog': ai_registry_catalog_summary()
    }), 200


@app.route('/api/admin/ai', methods=['GET', 'POST', 'OPTIONS'])
def admin_ai():
    """Read or change the AI switches, with the day's usage beside them."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    if request.method == 'GET':

        usage = ai_usage_today()

        current = ai_settings()
        current['status'] = 'success'
        current['usage'] = {
            "day": quiz_day(),
            "calls": int(usage.get('calls') or 0),
            "failures": int(usage.get('failures') or 0)
        }

        return jsonify(current), 200

    data = request.get_json(silent=True) or {}
    update = {}

    if 'enabled' in data:

        if not isinstance(data.get('enabled'), bool):

            return jsonify({
                "status": "error",
                "message": "enabled is true or false.",
                "field": "enabled"
            }), 400

        update['enabled'] = data['enabled']

    if 'features' in data:

        features = data.get('features')

        if not isinstance(features, dict):

            return jsonify({
                "status": "error",
                "message": "features is an object of on and off.",
                "field": "features"
            }), 400

        cleaned = {}

        for name, value in features.items():

            if name not in AI_CAPABILITIES:

                return jsonify({
                    "status": "error",
                    "message": "There is no AI feature called %s." % name,
                    "field": "features"
                }), 400

            if not isinstance(value, bool):

                return jsonify({
                    "status": "error",
                    "message": "Each feature is true or false.",
                    "field": "features"
                }), 400

            cleaned[name] = value

        if cleaned:

            update['features'] = cleaned

    if 'daily_limit' in data:

        limit = data.get('daily_limit')

        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0 or limit > 100000:

            return jsonify({
                "status": "error",
                "message": "The daily limit is a whole number between 0 and 100000.",
                "field": "daily_limit"
            }), 400

        update['daily_limit'] = limit

    if 'fallback_message' in data:

        message = str(data.get('fallback_message') or '').strip()

        if not message or len(message) > 300:

            return jsonify({
                "status": "error",
                "message": "Write what people see, up to 300 characters.",
                "field": "fallback_message"
            }), 400

        update['fallback_message'] = message

    if not update:

        return jsonify({
            "status": "error",
            "message": "Nothing to change."
        }), 400

    update['updated_at'] = utc_now()
    update['updated_by'] = admin.get('username')

    mongo.db.settings.update_one(
        {"_id": AI_SETTINGS_ID},
        {"$set": update},
        upsert=True
    )

    audit(admin, "ai.update", None, {
        key: value for key, value in update.items()
        if key not in ('updated_at', 'updated_by')
    })

    current = ai_settings()
    current['status'] = 'success'

    return jsonify(current), 200


# ============================================================
# 39. COMMUNITY AI
# ============================================================

# The community asks the same model chain the planner uses. The keys live in
# the deployment environment and are never copied into code, a bundle or a
# log, and every model in that chain is on a free tier: nothing here is bought.
# When no model can answer, the community carries on and only the AI is quiet.

COMMUNITY_AI_USAGE_COLLECTION = 'community_ai_usage'

COMMUNITY_BOTS_COLLECTION = 'community_bots'

COMMUNITY_BOT_THREADS_COLLECTION = 'community_bot_threads'

# A person gets a fixed number of AI helps a day, and the site has its own
# ceiling under the admin's daily limit. Both live in the database, so a
# restart or a second worker does not hand out more than the limit.
COMMUNITY_AI_USER_DAILY = 20

COMMUNITY_AI_SITE_DAILY = 300

COMMUNITY_AI_TOPIC_MAX = 300

COMMUNITY_BOT_MESSAGES_DAILY = 30

COMMUNITY_BOTS_PER_USER = 3

COMMUNITY_BOT_THREAD_MAX = 40

COMMUNITY_BOT_REPLIES_DAILY = 50

COMMUNITY_BOT_NAME_MAX = 40

COMMUNITY_BOT_DESCRIPTION_MAX = 200

COMMUNITY_BOT_INSTRUCTIONS_MAX = 600

COMMUNITY_BOT_INTERESTS_MAX = 8

BOT_VISIBILITIES = ('public', 'unlisted', 'private')

BOT_CAPABILITIES = ('answer', 'destinations', 'history', 'draft_post')

COMMUNITY_AI_ACTIONS = {
    'draft_post': (
        'You help a traveller write a post for an Egyptian tourism community. '
        'Give a short title line and a warm, specific body they can publish as '
        'it is. No hashtags, no invented facts, no promises. '
        'Answer in the language of the request.'
    ),
    'destinations': (
        'You suggest Egyptian destinations to a traveller in a tourism '
        'community. Give up to five real places in Egypt, each with one line '
        'saying why it fits. Answer in the language of the request.'
    ),
    'history': (
        'You explain Egyptian history to a traveller in a tourism community. '
        'Be accurate and brief, and say plainly when something is uncertain. '
        'Answer in the language of the request.'
    ),
    'event_idea': (
        'You help a community member plan a small tourism meetup in Egypt: a '
        'place, a time of day, what people would do, and what to bring. Keep it '
        'modest and safe. Answer in the language of the request.'
    ),
    'challenge': (
        'You help a community moderator write a safe tourism challenge for an '
        'Egyptian travel community: one clear task, a fair rule, and nothing '
        'that asks people to take a risk. Answer in the language of the request.'
    ),
}


def community_ai_day():
    """The day the counters are on, in UTC, the way the providers reset them."""

    return quiz_day()


def community_ai_usage(kind, name):
    """Today's counter for one person or one bot."""

    key = kind + ':' + str(name) + ':' + community_ai_day()

    return mongo.db[COMMUNITY_AI_USAGE_COLLECTION].find_one({"_id": key}) or {}


def community_ai_bump(kind, name, field='count'):
    """Count one use. It is a row, so every worker reads the same number."""

    key = kind + ':' + str(name) + ':' + community_ai_day()

    mongo.db[COMMUNITY_AI_USAGE_COLLECTION].update_one(
        {"_id": key},
        {"$inc": {field: 1}, "$set": {"updated_at": utc_now()}},
        upsert=True
    )


def community_ai_message(code, message, status=503):
    """The community keeps working; only this answer is missing."""

    return jsonify({
        "status": "error",
        "code": code,
        "ai": False,
        "message": message
    }), status


def community_ai_busy():
    """The provider could not answer: say so in words, not in a trace."""

    return community_ai_message('ai_busy', ai_settings()['fallback_message'])


def community_ai_off():
    """An admin turned the AI off."""

    return community_ai_message('ai_off', ai_settings()['fallback_message'])


def community_ai_stop():
    """Why the AI cannot answer right now, or None when it can."""

    settings_now = ai_settings()

    if (
        not settings_now['enabled']
        or not settings_now['features'].get('chat', True)
    ):

        return community_ai_off()

    cap = settings_now['daily_limit'] or COMMUNITY_AI_SITE_DAILY

    cap = min(cap, COMMUNITY_AI_SITE_DAILY)

    if ai_usage_today().get('calls', 0) >= cap:

        return community_ai_busy()

    return None


def community_ai_wait(message):

    return community_ai_message('ai_limit', message, 429)


def community_ai_text(system_prompt, question, max_tokens=600):
    """(answer, model) from the shared chain, or (None, 'busy')."""

    body = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": question}
        ],
        "max_tokens": max_tokens,
        "temperature": 0.6
    }

    try:

        response, served = llm_post(body, 'chat', 30)

    except Exception as exc:

        app.logger.warning(
            'community ai call failed: %s', type(exc).__name__
        )

        return None, 'busy'

    if response is None or response.status_code != 200:

        return None, 'busy'

    payload = response.json() or {}

    choices = payload.get('choices') or []

    if not choices:

        return None, 'busy'

    text = ((choices[0] or {}).get('message') or {}).get('content') or ''

    text = text.strip()

    if not text:

        return None, 'busy'

    return text, served


@app.route('/api/community/ai/assist', methods=['POST', 'OPTIONS'])
def community_ai_assist():

    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    data = request.get_json(silent=True) or {}

    action = str(data.get('action') or '').strip()

    if action not in COMMUNITY_AI_ACTIONS:

        return jsonify({
            "status": "error",
            "message": "Pick what you want help with.",
            "field": "action"
        }), 400

    topic = str(data.get('topic') or '').strip()

    if not topic:

        return jsonify({
            "status": "error",
            "message": "Say what you want help with.",
            "field": "topic"
        }), 400

    if len(topic) > COMMUNITY_AI_TOPIC_MAX:

        return jsonify({
            "status": "error",
            "message": "That is too long to ask in one go.",
            "field": "topic"
        }), 400

    stop = community_ai_stop()

    if stop:

        return stop

    usage = community_ai_usage('user', user['username'])

    used = int(usage.get('count') or 0)

    if used >= COMMUNITY_AI_USER_DAILY:

        return community_ai_wait(
            "You have used today's AI help. It comes back after midnight."
        )

    community_ai_bump('user', user['username'])

    ai_count('calls')

    text, served = community_ai_text(COMMUNITY_AI_ACTIONS[action], topic)

    if not text:

        return community_ai_busy()

    return jsonify({
        "status": "success",
        "data": {
            "action": action,
            "answer": text,
            "model": served,
            "used_today": used + 1,
            "daily_limit": COMMUNITY_AI_USER_DAILY
        }
    }), 200


@app.route('/api/community/ai/summarize', methods=['POST', 'OPTIONS'])
def community_ai_summarize():

    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    if not (is_admin(user) or (user.get('role') or '') == 'moderator'):

        return jsonify({
            "status": "error",
            "message": "Only a moderator can summarise a discussion."
        }), 403

    data = request.get_json(silent=True) or {}

    post = mongo.db.community_posts.find_one({
        "_id": safe_object_id(data.get('post_id'))
    })

    if not post:

        return jsonify({
            "status": "error",
            "message": "No such post."
        }), 404

    rows = list(
        mongo.db.community_post_comments
        .find({"post_id": str(post['_id'])})
        .sort("created_at", 1)
        .limit(80)
    )

    if not rows:

        return jsonify({
            "status": "error",
            "message": "There is nothing to summarise yet."
        }), 400

    transcript = []

    for row in rows:

        transcript.append(
            str(row.get('username') or 'someone')
            + ': '
            + str(row.get('body') or '')[:400]
        )

    stop = community_ai_stop()

    if stop:

        return stop

    ai_count('calls')

    text, served = community_ai_text(
        'You summarise a discussion under one post in an Egyptian tourism '
        'community. Give the points people made and where they disagreed, in '
        'a few short lines. Do not add anything they did not say. Answer in '
        'the language of the discussion.',
        '\n'.join(transcript),
        max_tokens=400
    )

    if not text:

        return community_ai_busy()

    return jsonify({
        "status": "success",
        "data": {
            "summary": text,
            "model": served,
            "comments": len(rows)
        }
    }), 200


def bot_public(row, viewer=None):
    """What anyone may know about a bot. Its instructions stay with its owner."""

    return {
        "bot_id": str(row['_id']),
        "name": row.get('name'),
        "description": row.get('description') or '',
        "owner": row.get('owner'),
        "interests": row.get('interests') or [],
        "capabilities": row.get('capabilities') or [],
        "visibility": row.get('visibility') or 'public',
        "mine": bool(viewer) and row.get('owner') == viewer
    }


def bot_visible(row, username):

    if row.get('owner') == username:

        return True

    return (row.get('visibility') or 'public') != 'private'


def bot_clean(data):
    """(fields, None) or (None, response) for a bot someone is saving."""

    name = str(data.get('name') or '').strip()

    if not name:

        return None, (jsonify({
            "status": "error",
            "message": "Give the bot a name.",
            "field": "name"
        }), 400)

    if len(name) > COMMUNITY_BOT_NAME_MAX:

        return None, (jsonify({
            "status": "error",
            "message": "That name is too long.",
            "field": "name"
        }), 400)

    description = str(data.get('description') or '').strip()

    if len(description) > COMMUNITY_BOT_DESCRIPTION_MAX:

        return None, (jsonify({
            "status": "error",
            "message": "That description is too long.",
            "field": "description"
        }), 400)

    instructions = str(data.get('instructions') or '').strip()

    if len(instructions) > COMMUNITY_BOT_INSTRUCTIONS_MAX:

        return None, (jsonify({
            "status": "error",
            "message": "Those instructions are too long.",
            "field": "instructions"
        }), 400)

    interests = data.get('interests') or []

    if not isinstance(interests, list) or len(interests) > COMMUNITY_BOT_INTERESTS_MAX:

        return None, (jsonify({
            "status": "error",
            "message": "Up to eight interests.",
            "field": "interests"
        }), 400)

    interests = [str(item).strip()[:30] for item in interests if str(item).strip()]

    capabilities = data.get('capabilities') or ['answer']

    if not isinstance(capabilities, list):

        return None, (jsonify({
            "status": "error",
            "message": "Capabilities must be a list.",
            "field": "capabilities"
        }), 400)

    capabilities = [c for c in capabilities if c in BOT_CAPABILITIES]

    if not capabilities:

        capabilities = ['answer']

    visibility = str(data.get('visibility') or 'public').strip()

    if visibility not in BOT_VISIBILITIES:

        return None, (jsonify({
            "status": "error",
            "message": "Pick public, unlisted or private.",
            "field": "visibility"
        }), 400)

    return {
        "name": name,
        "description": description,
        "instructions": instructions,
        "interests": interests,
        "capabilities": capabilities,
        "visibility": visibility
    }, None


def bot_system_prompt(row):
    """The bot's whole world: its own words and the tourism it was made for.

    A bot is handed no messages, no profile fields and no admin data, and it
    is told plainly that it speaks only to the person in front of it.
    """

    capabilities = [
        c for c in (row.get('capabilities') or []) if c in BOT_CAPABILITIES
    ]

    lines = [
        'You are ' + str(row.get('name')) + ', a travel bot inside an '
        'Egyptian tourism community.',
        'What you are: ' + (row.get('description') or 'a helpful travel bot'),
        'What your maker asked of you: ' + (row.get('instructions') or 'answer travel questions'),
        'What you may do: ' + ', '.join(capabilities) + '.',
        'You cannot read private messages, private profiles or admin data, and '
        'you say so plainly if someone asks you to.',
        'You never start a conversation and never message anyone yourself: you '
        'answer the person talking to you and nobody else.',
        'Answer in the language of the request.'
    ]

    return '\n'.join(lines)


@app.route('/api/community/bots', methods=['GET', 'POST', 'OPTIONS'])
def community_bots():

    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    username = user['username']

    if request.method == 'GET':

        mine = list(mongo.db[COMMUNITY_BOTS_COLLECTION].find({"owner": username}))

        public = list(mongo.db[COMMUNITY_BOTS_COLLECTION].find({
            "visibility": "public",
            "owner": {"$ne": username}
        }).sort("created_at", -1).limit(50))

        return jsonify({
            "status": "success",
            "data": {
                "bots": [bot_public(row, username) for row in mine + public],
                "limit": COMMUNITY_BOTS_PER_USER,
                "mine": len(mine),
                "can_create": len(mine) < COMMUNITY_BOTS_PER_USER
            }
        }), 200

    fields, error = bot_clean(request.get_json(silent=True) or {})

    if error:

        return error

    mine = mongo.db[COMMUNITY_BOTS_COLLECTION].count_documents({"owner": username})

    if mine >= COMMUNITY_BOTS_PER_USER:

        return jsonify({
            "status": "error",
            "code": "bot_limit",
            "message": "You can keep up to three bots."
        }), 429

    fields.update({
        "owner": username,
        "daily_replies": COMMUNITY_BOT_REPLIES_DAILY,
        "created_at": utc_now(),
        "updated_at": utc_now()
    })

    result = mongo.db[COMMUNITY_BOTS_COLLECTION].insert_one(fields)

    row = mongo.db[COMMUNITY_BOTS_COLLECTION].find_one({"_id": result.inserted_id})

    return jsonify({
        "status": "success",
        "data": {"bot": bot_public(row, username)}
    }), 201


@app.route('/api/community/bots/<bot_id>', methods=['GET', 'PUT', 'DELETE', 'OPTIONS'])
def community_bot(bot_id):

    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    username = user['username']

    row = mongo.db[COMMUNITY_BOTS_COLLECTION].find_one({"_id": safe_object_id(bot_id)})

    if not row or not bot_visible(row, username):

        return jsonify({
            "status": "error",
            "message": "No such bot."
        }), 404

    if request.method == 'GET':

        return jsonify({
            "status": "success",
            "data": {"bot": bot_public(row, username)}
        }), 200

    # Changing or removing a bot is the owner's alone: a bot speaks for the
    # person who made it, so nobody else gets to put words in its mouth.
    if row.get('owner') != username:

        return jsonify({
            "status": "error",
            "message": "This bot belongs to someone else."
        }), 403

    if request.method == 'DELETE':

        mongo.db[COMMUNITY_BOTS_COLLECTION].delete_one({"_id": row['_id']})

        removed_threads = mongo.db[COMMUNITY_BOT_THREADS_COLLECTION].delete_many({
            "bot_id": str(row['_id'])
        }).deleted_count

        return jsonify({
            "status": "success",
            "data": {"deleted": True, "threads_removed": removed_threads}
        }), 200

    fields, error = bot_clean(request.get_json(silent=True) or {})

    if error:

        return error

    fields['updated_at'] = utc_now()

    mongo.db[COMMUNITY_BOTS_COLLECTION].update_one(
        {"_id": row['_id']},
        {"$set": fields}
    )

    fresh = mongo.db[COMMUNITY_BOTS_COLLECTION].find_one({"_id": row['_id']})

    return jsonify({
        "status": "success",
        "data": {"bot": bot_public(fresh, username)}
    }), 200


@app.route('/api/community/bots/<bot_id>/chat', methods=['POST', 'OPTIONS'])
def community_bot_chat(bot_id):

    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    username = user['username']

    row = mongo.db[COMMUNITY_BOTS_COLLECTION].find_one({"_id": safe_object_id(bot_id)})

    if not row or not bot_visible(row, username):

        return jsonify({
            "status": "error",
            "message": "No such bot."
        }), 404

    data = request.get_json(silent=True) or {}

    # A bot answers the person talking to it. There is no addressee here on
    # purpose, so a bot can never be used to reach somebody else.
    if data.get('to') or data.get('recipient') or data.get('username'):

        return jsonify({
            "status": "error",
            "message": "A bot answers only the person talking to it."
        }), 400

    message = str(data.get('message') or '').strip()

    if not message:

        return jsonify({
            "status": "error",
            "message": "Say something to the bot.",
            "field": "message"
        }), 400

    if len(message) > 1000:

        return jsonify({
            "status": "error",
            "message": "That message is too long.",
            "field": "message"
        }), 400

    thread = None

    if data.get('thread_id'):

        thread = mongo.db[COMMUNITY_BOT_THREADS_COLLECTION].find_one({
            "_id": safe_object_id(data.get('thread_id')),
            "bot_id": str(row['_id'])
        })

        if not thread or thread.get('user') != username:

            return jsonify({
                "status": "error",
                "message": "No such chat."
            }), 404

    if thread and len(thread.get('messages') or []) >= COMMUNITY_BOT_THREAD_MAX:

        return jsonify({
            "status": "error",
            "code": "bot_thread_full",
            "message": "This chat is full. Start a new one with the bot."
        }), 429

    usage = community_ai_usage('user', username)

    if int(usage.get('bot_messages') or 0) >= COMMUNITY_BOT_MESSAGES_DAILY:

        return community_ai_wait(
            "You have used today's bot messages. They come back after midnight."
        )

    bot_usage = community_ai_usage('bot', str(row['_id']))

    bot_cap = int(row.get('daily_replies') or COMMUNITY_BOT_REPLIES_DAILY)

    if int(bot_usage.get('count') or 0) >= bot_cap:

        return community_ai_wait(
            'This bot has answered as much as it can today. Try again tomorrow.'
        )

    stop = community_ai_stop()

    if stop:

        return stop

    turns = []

    for entry in (thread.get('messages') if thread else []) or []:

        who = 'Traveller' if entry.get('role') == 'user' else row.get('name')

        turns.append(str(who) + ': ' + str(entry.get('text') or '')[:600])

    turns.append('Traveller: ' + message)

    ai_count('calls')

    text, served = community_ai_text(
        bot_system_prompt(row), '\n'.join(turns), max_tokens=500
    )

    if not text:

        return community_ai_busy()

    community_ai_bump('user', username, 'bot_messages')

    community_ai_bump('bot', str(row['_id']))

    now = utc_now()

    turns_rows = [
        {"role": "user", "text": message, "at": now},
        {"role": "bot", "text": text, "at": now}
    ]

    if thread:

        mongo.db[COMMUNITY_BOT_THREADS_COLLECTION].update_one(
            {"_id": thread['_id']},
            {"$push": {"messages": {"$each": turns_rows}}, "$set": {"updated_at": now}}
        )

        thread_id = str(thread['_id'])

        used = len(thread.get('messages') or []) + len(turns_rows)

    else:

        result = mongo.db[COMMUNITY_BOT_THREADS_COLLECTION].insert_one({
            "bot_id": str(row['_id']),
            "user": username,
            "messages": turns_rows,
            "created_at": now,
            "updated_at": now
        })

        thread_id = str(result.inserted_id)

        used = len(turns_rows)

    return jsonify({
        "status": "success",
        "data": {
            "reply": text,
            "thread_id": thread_id,
            "model": served,
            "messages_left": max(0, COMMUNITY_BOT_THREAD_MAX - used),
            "bot": bot_public(row, username)
        }
    }), 200

# ============================================================
# 40. NOTIFICATION CENTRE
# ============================================================


@app.route('/api/community/notifications/prefs', methods=['GET', 'POST', 'OPTIONS'])
def notification_prefs_route():
    """Which notifications this account wants, and how to change them."""

    if request.method == 'OPTIONS':

        return make_response('', 204)

    me = actor_username()

    if not me:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    if request.method == 'GET':

        return jsonify({
            "status": "success",
            "kinds": list(NOTIFICATION_KINDS),
            "always": list(NOTIFICATION_ALWAYS),
            "prefs": notification_prefs(me)
        }), 200

    data = request.get_json(silent=True) or {}

    wanted = data.get('prefs')

    if not isinstance(wanted, dict) or not wanted:

        return jsonify({
            "status": "error",
            "message": "Send the notifications you want to change.",
            "field": "prefs"
        }), 400

    changes = {}

    for kind, value in wanted.items():

        if kind not in NOTIFICATION_KINDS:

            return jsonify({
                "status": "error",
                "message": "Unknown notification: " + str(kind),
                "field": "prefs"
            }), 400

        if kind in NOTIFICATION_ALWAYS:

            return jsonify({
                "status": "error",
                "message": "Announcements from the platform always arrive.",
                "field": "prefs"
            }), 400

        changes['notification_prefs.' + kind] = bool(value)

    mongo.db.users.update_one(
        {"username": me},
        {"$set": changes}
    )

    return jsonify({
        "status": "success",
        "prefs": notification_prefs(me)
    }), 200


@app.route('/api/admin/announcements', methods=['POST', 'OPTIONS'])
def admin_announcement():
    """One message from the platform to every account."""

    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    data = request.get_json(silent=True) or {}

    text = str(data.get('text') or '').strip()

    if not text:

        return jsonify({
            "status": "error",
            "message": "Say what the announcement is.",
            "field": "text"
        }), 400

    if len(text) > 400:

        return jsonify({
            "status": "error",
            "message": "Keep an announcement under 400 characters.",
            "field": "text"
        }), 400

    sender = admin.get('username')

    sent = 0

    for row in mongo.db.users.find({}, {"username": 1}):

        name = row.get('username')

        if not name or name == sender:

            continue

        if notify(name, 'announcement', sender, text=text):

            sent += 1

    audit(admin, "announcement.send", None, {"text": text[:120], "sent": sent})

    return jsonify({
        "status": "success",
        "sent": sent
    }), 200


# ============================================================
# 41. ADMIN DESK: COMMENTS, XP RULES AND A GROUP TAKEDOWN
# ============================================================
#
# Three gaps the dashboard still had: comments were only ever counted, never
# reviewed; the points the leaderboard pays were constants in the source, so
# "manage badges and XP rules" was not possible; and a group could be closed
# to new members but not taken down. All three are on the record.

XP_RULES_ID = 'xp_rules'

XP_DEFAULT_RULES = {
    "post": POINTS_PER_POST,
    "comment": POINTS_PER_COMMENT,
    "contest_entry": POINTS_PER_CONTEST_ENTRY,
    "quiz": QUIZ_POINTS,
    "game_correct": GAME_POINTS_PER_CORRECT,
    "levels": [
        {"name": "Newcomer", "points": 0},
        {"name": "Explorer", "points": 25},
        {"name": "Guide", "points": 100},
        {"name": "Pathfinder", "points": 250},
        {"name": "Legend", "points": 600}
    ]
}

XP_RULE_KEYS = ('post', 'comment', 'contest_entry', 'quiz', 'game_correct')

MAX_LEVELS = 10

# ============================================================
# 59b. BADGES
# ============================================================


# ============================================================
# 59c. PUSH NOTIFICATIONS
# ============================================================

PUSH_COLLECTION = 'community_push_subscriptions'

# Five devices is a person, not a fleet.
MAX_PUSH_DEVICES = 5

# The kinds worth a buzz on the phone: things done to you, not the whole
# room talking.
PUSH_KINDS = (
    'follow',
    'comment',
    'reply',
    'mention',
    'message',
    'friend_request',
    'friend_accepted',
    'group_added',
    'group_review',
    'appeal_result',
    'contest_result',
    'contest_announcement',
    'announcement'
)


def push_settings():
    """The VAPID keys, read from the environment. No key, no push."""
    public = (os.environ.get('VAPID_PUBLIC_KEY') or '').strip()
    private = (os.environ.get('VAPID_PRIVATE_KEY') or '').strip()
    subject = (
        os.environ.get('VAPID_SUBJECT')
        or 'mailto:admin@smart-traveller.app'
    ).strip()

    return {
        "enabled": bool(webpush and public and private),
        "public": public,
        "private": private,
        "subject": subject
    }


def push_send(username, title, body, url='/community.html'):
    """One push per device this account has, and the dead ones cleared.

    Never raises: a push that fails must not take the notification down with
    it, because the notification itself is already saved.
    """
    settings = push_settings()

    if not settings['enabled'] or not username:

        return 0

    rows = list(
        mongo.db[PUSH_COLLECTION].find({"username": username})
    )

    sent = 0
    dead = []

    for row in rows:

        subscription = row.get('subscription') or {}

        try:

            webpush(
                subscription_info=subscription,
                data=json.dumps({
                    "title": title,
                    "body": body,
                    "url": url
                }),
                vapid_private_key=settings['private'],
                vapid_claims={"sub": settings['subject']},
                timeout=5
            )

            sent += 1

        except WebPushException as push_error:

            status = getattr(
                getattr(push_error, 'response', None),
                'status_code',
                None
            )

            # 404 and 410 mean the browser threw the subscription away.
            if status in (404, 410):

                dead.append(row['_id'])

            else:

                print('[push] refused', status)

        except Exception as push_error:

            print('[push] failed', repr(push_error)[:120])

    if dead:

        mongo.db[PUSH_COLLECTION].delete_many({"_id": {"$in": dead}})

    return sent


def push_for_notification(user, kind, actor, extra):
    """The line a phone shows for one saved notification."""
    if kind not in PUSH_KINDS:

        return 0

    preview = (extra or {}).get('preview') or (extra or {}).get('text') or ''

    body = ('%s: %s' % (actor, kind))

    if preview:

        body = '%s: %s' % (actor, str(preview)[:120])

    return push_send(user, 'Smart Traveller', body)


BADGE_COLLECTION = 'community_badges'

# A badge is earned by a count, never handed out by hand: the rule is the
# badge, so the catalogue is the source of truth and a row only records the
# day it was reached.
BADGE_CATALOGUE = (
    {"id": "first_post", "metric": "posts", "threshold": 1},
    {"id": "storyteller", "metric": "stories", "threshold": 5},
    {"id": "prolific", "metric": "posts", "threshold": 25},
    {"id": "helper", "metric": "comments", "threshold": 50},
    {"id": "contestant", "metric": "contests", "threshold": 1},
    {"id": "champion", "metric": "contest_wins", "threshold": 1},
    {"id": "quizzer", "metric": "quiz_answers", "threshold": 10},
    {"id": "gamer", "metric": "game_rounds", "threshold": 25}
)

BADGE_IDS = tuple(badge['id'] for badge in BADGE_CATALOGUE)

# A badge is the community's own news, not another member's doing.
BADGE_ANNOUNCER = 'Smart Traveller'


def badge_metrics(username):
    """The counts the badge rules read, all in one place."""
    posts = mongo.db.community_posts

    return {
        "posts": posts.count_documents(
            {"username": username, "kind": "post"}
        ),
        "stories": posts.count_documents(
            {"username": username, "kind": "story"}
        ),
        "comments": mongo.db.community_post_comments.count_documents(
            {"username": username}
        ),
        "contests": mongo.db[CONTEST_ENTRIES_COLLECTION].count_documents(
            {"username": username}
        ),
        "contest_wins": mongo.db[CONTESTS_COLLECTION].count_documents(
            {"winner": username}
        ),
        "quiz_answers": mongo.db[QUIZ_ANSWERS_COLLECTION].count_documents(
            {"username": username}
        ),
        "game_rounds": mongo.db[GAMES_COLLECTION].count_documents(
            {"username": username}
        )
    }


def earned_badges(metrics):
    """The badges a set of counts has reached."""
    earned = []

    for badge in BADGE_CATALOGUE:

        if metrics.get(badge['metric'], 0) >= badge['threshold']:

            earned.append(badge['id'])

    return earned


def refresh_badges(username, announce=False):
    """Record the badges the counts now earn, and the day each was reached.

    A badge is never taken away here: it records something that happened,
    not a live score, so deleting a post later does not erase the day it was
    earned.
    """
    if not username:

        return []

    metrics = badge_metrics(username)
    held = set(
        row.get('badge')
        for row in mongo.db[BADGE_COLLECTION].find(
            {"username": username}, {"badge": 1}
        )
    )

    fresh = []

    for badge in earned_badges(metrics):

        if badge in held:

            continue

        mongo.db[BADGE_COLLECTION].insert_one({
            "username": username,
            "badge": badge,
            "awarded_at": utc_now()
        })

        fresh.append(badge)

    # Nothing is announced from here: a badge is a record on the profile,
    # and a second notification next to the one the post already raised
    # would double every write. The 'achievement' kind stays ready for the
    # delivery work.
    if fresh and announce:

        notify(
            username,
            'achievement',
            BADGE_ANNOUNCER,
            text=fresh[0],
            badge=fresh[0]
        )

    return fresh


def badges_for(username):
    """The catalogue with what this account reached, for the profile card."""
    held = {
        row.get('badge'): row
        for row in mongo.db[BADGE_COLLECTION].find(
            {"username": username}
        )
    }

    metrics = badge_metrics(username)

    rows = []

    for badge in BADGE_CATALOGUE:

        info = held.get(badge['id']) or {}

        rows.append({
            "badge": badge['id'],
            "metric": badge['metric'],
            "threshold": badge['threshold'],
            "progress": metrics.get(badge['metric'], 0),
            "earned": bool(info),
            "earned_at": iso_utc(info.get('awarded_at'))
            if info.get('awarded_at') else None
        })

    return rows



def xp_rules():
    """The points and level names the community counts with.

    Read from one settings row, so a change in the panel reaches the
    leaderboard on the next request instead of waiting for a deploy.
    """
    doc = mongo.db.settings.find_one({"_id": XP_RULES_ID}) or {}

    rules = dict(XP_DEFAULT_RULES)

    for key in XP_RULE_KEYS:

        value = doc.get(key)

        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:

            rules[key] = value

    levels = doc.get('levels')

    if isinstance(levels, list) and levels:

        rules['levels'] = levels

    return rules


def xp_level(points, rules):
    """The level a total earns: the last one whose floor it has passed."""
    name = ''

    for level in rules.get('levels') or []:

        if points >= int(level.get('points') or 0):

            name = level.get('name') or name

    return name


@app.route('/api/community/push/key', methods=['GET'])
def push_key():
    """The public key the browser subscribes with, and whether push is on."""
    if not actor_username():

        return jsonify({
            "status": "error",
            "message": "Sign in first.",
            "code": "auth_required"
        }), 401

    settings = push_settings()

    return jsonify({
        "status": "success",
        "enabled": settings["enabled"],
        "public_key": settings["public"]
    }), 200


@app.route(
    '/api/community/push/subscribe',
    methods=['POST', 'DELETE', 'OPTIONS']
)
def push_subscribe():
    """Remember one browser, or forget it."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        data = request.get_json(silent=True) or {}
        subscription = data.get('subscription') or {}
        endpoint = (subscription.get('endpoint') or '').strip()

        if request.method == 'DELETE':

            if not endpoint:

                return jsonify({
                    "status": "error",
                    "message": "endpoint is required.",
                    "field": "endpoint"
                }), 400

            removed = mongo.db[PUSH_COLLECTION].delete_many({
                "username": me,
                "subscription.endpoint": endpoint
            }).deleted_count

            return jsonify({
                "status": "success",
                "removed": removed
            }), 200

        keys = subscription.get('keys') or {}

        if (
            not endpoint.startswith('https://')
            or not keys.get('p256dh')
            or not keys.get('auth')
            or len(endpoint) > 500
        ):

            return jsonify({
                "status": "error",
                "message": "That is not a push subscription.",
                "field": "subscription"
            }), 400

        clean = {
            "endpoint": endpoint,
            "keys": {
                "p256dh": str(keys.get("p256dh")),
                "auth": str(keys.get("auth"))
            }
        }

        existing = mongo.db[PUSH_COLLECTION].find_one({
            "subscription.endpoint": endpoint
        })

        if not existing:

            devices = mongo.db[PUSH_COLLECTION].count_documents(
                {"username": me}
            )

            if devices >= MAX_PUSH_DEVICES:

                return jsonify({
                    "status": "error",
                    "message": "That is as many devices as one account may have.",
                    "code": "too_many_devices"
                }), 400

        mongo.db[PUSH_COLLECTION].update_one(
            {"subscription.endpoint": endpoint},
            {"$set": {
                "username": me,
                "subscription": clean,
                "user_agent": (request.headers.get('User-Agent') or '')[:200],
                "created_at": utc_now()
            }},
            upsert=True
        )

        return jsonify({
            "status": "success",
            "subscribed": True
        }), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/community/push/test', methods=['POST', 'OPTIONS'])
def push_test():
    """A line to your own devices, to prove the phone is listening."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        if not push_settings()['enabled']:

            return jsonify({
                "status": "error",
                "message": "Push is not configured on this server.",
                "code": "push_not_configured"
            }), 503

        sent = push_send(
            me,
            'Smart Traveller',
            'Push is on for this device.'
        )

        return jsonify({
            "status": "success",
            "sent": sent
        }), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/community/badges/<username>', methods=['GET'])
def community_badges(username):
    """The badge catalogue, with what this account has reached."""
    try:

        viewer = actor_username()

        if not viewer:

            return jsonify({
                "status": "error",
                "message": "Sign in to see the badges.",
                "code": "auth_required"
            }), 401

        clean = (username or '').strip()

        person = mongo.db.users.find_one({"username": clean})

        if not person:

            return jsonify({
                "status": "error",
                "message": "That account does not exist."
            }), 404

        # Reading the badges is what records a new one, so a person who
        # reaches a count on another surface still gets the date.
        refresh_badges(clean, announce=False)

        rows = badges_for(clean)

        return jsonify({
            "status": "success",
            "username": clean,
            "count": len([row for row in rows if row['earned']]),
            "badges": rows
        }), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/admin/badges', methods=['GET'])
def admin_badges():
    """The catalogue and how many accounts carry each badge."""
    staff, error = moderator_or_forbidden()

    if error:

        return error

    try:

        rows = []

        for badge in BADGE_CATALOGUE:

            rows.append({
                "badge": badge['id'],
                "metric": badge['metric'],
                "threshold": badge['threshold'],
                "awarded": mongo.db[BADGE_COLLECTION].count_documents(
                    {"badge": badge['id']}
                )
            })

        return jsonify({
            "status": "success",
            "count": len(rows),
            "badges": rows
        }), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/admin/comments', methods=['GET'])
def admin_comments():
    """Comments, newest first, with the post each one sits on."""
    staff, error = moderator_or_forbidden()

    if error:

        return error

    try:

        limit = int(request.args.get('limit', 50))

    except (TypeError, ValueError):

        limit = 50

    limit = max(1, min(limit, 200))

    wanted = (request.args.get('q') or '').strip()

    query = {}

    if wanted:

        pattern = re.compile(re.escape(wanted), re.IGNORECASE)

        query = {"$or": [{"body": pattern}, {"username": pattern}]}

    rows = []

    for doc in mongo.db.community_post_comments.find(query).sort('created_at', -1).limit(limit):

        post = None

        if doc.get('post_id'):

            post = mongo.db.community_posts.find_one({
                "_id": safe_object_id(doc.get('post_id'))
            })

        rows.append({
            "comment_id": str(doc['_id']),
            "post_id": doc.get('post_id'),
            "post_excerpt": ((post or {}).get('body') or '')[:120],
            "author": doc.get('username'),
            "body": (doc.get('body') or '')[:240],
            "reply_to": doc.get('reply_to'),
            "hidden": bool(doc.get('hidden')),
            "reports": mongo.db[REPORTS_COLLECTION].count_documents({
                "target_id": str(doc['_id'])
            }),
            "created_at": iso_utc(doc['created_at'])
            if doc.get('created_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "comments": rows
    }), 200


@app.route('/api/admin/comments/<comment_id>/delete', methods=['POST'])
def admin_delete_comment(comment_id):
    """Take a comment down, with the reason on the record."""
    staff, error = moderator_or_forbidden()

    if error:

        return error

    oid = safe_object_id(comment_id)

    comment = mongo.db.community_post_comments.find_one({"_id": oid}) if oid else None

    if not comment:

        return jsonify({
            "status": "error",
            "message": "That comment does not exist.",
            "code": "no_such_comment"
        }), 404

    data = request.get_json(silent=True) or {}
    reason = str(data.get('reason') or '').strip()[:300]

    mongo.db.community_post_comments.delete_one({"_id": oid})

    post_oid = safe_object_id(comment.get('post_id'))

    if post_oid:

        mongo.db.community_posts.update_one(
            {"_id": post_oid, "comment_count": {"$gt": 0}},
            {"$inc": {"comment_count": -1}}
        )

    mongo.db[REPORTS_COLLECTION].delete_many({"target_id": str(oid)})

    mongo.db[MODERATION_LOG_COLLECTION].insert_one({
        "action": "comment.delete",
        "comment_id": str(oid),
        "post_id": comment.get('post_id'),
        "author": comment.get('username'),
        "reason": reason,
        "actor_id": str(staff['_id']),
        "actor_username": staff.get('username'),
        "at": utc_now(),
        "ip": client_ip()
    })

    audit(staff, "comment.delete", None, {
        "comment_id": str(oid),
        "author": comment.get('username'),
        "reason": reason
    })

    return jsonify({
        "status": "success",
        "deleted": True,
        "comment_id": str(oid)
    }), 200


@app.route('/api/admin/xp', methods=['GET', 'POST', 'OPTIONS'])
def admin_xp():
    """Read or change what the community pays for, and the levels it names."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = super_admin_or_forbidden()

    if error:

        return error

    if request.method == 'GET':

        return jsonify({
            "status": "success",
            "rules": xp_rules(),
            "defaults": XP_DEFAULT_RULES
        }), 200

    data = request.get_json(silent=True) or {}
    update = {}

    for key in XP_RULE_KEYS:

        if key not in data:

            continue

        value = data.get(key)

        if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 1000:

            return jsonify({
                "status": "error",
                "message": "Each rule is a whole number between 0 and 1000.",
                "field": key
            }), 400

        update[key] = value

    if 'levels' in data:

        levels = data.get('levels')

        if not isinstance(levels, list) or not levels or len(levels) > MAX_LEVELS:

            return jsonify({
                "status": "error",
                "message": "Send between 1 and %d levels." % MAX_LEVELS,
                "field": "levels"
            }), 400

        cleaned = []
        last = -1

        for row in levels:

            if not isinstance(row, dict):

                return jsonify({
                    "status": "error",
                    "message": "Each level is a name and a number of points.",
                    "field": "levels"
                }), 400

            name = str(row.get('name') or '').strip()[:40]
            floor = row.get('points')

            if not name:

                return jsonify({
                    "status": "error",
                    "message": "Every level needs a name.",
                    "field": "levels"
                }), 400

            if isinstance(floor, bool) or not isinstance(floor, int) or floor < 0:

                return jsonify({
                    "status": "error",
                    "message": "Every level needs a whole number of points.",
                    "field": "levels"
                }), 400

            if floor <= last:

                return jsonify({
                    "status": "error",
                    "message": "Each level starts higher than the one before it.",
                    "field": "levels"
                }), 400

            last = floor
            cleaned.append({"name": name, "points": floor})

        update['levels'] = cleaned

    if not update:

        return jsonify({
            "status": "error",
            "message": "Nothing to change."
        }), 400

    update['updated_at'] = utc_now()
    update['updated_by'] = admin.get('username')

    mongo.db.settings.update_one(
        {"_id": XP_RULES_ID},
        {"$set": update},
        upsert=True
    )

    audit(admin, "xp.update", None, {
        key: value for key, value in update.items()
        if key not in ('updated_at', 'updated_by')
    })

    return jsonify({
        "status": "success",
        "rules": xp_rules()
    }), 200


@app.route('/api/admin/groups/<room_id>/hidden', methods=['POST', 'OPTIONS'])
def admin_group_hidden(room_id):
    """Take a group down, or put it back, with the reason on the record."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    row = room_row_or_none(room_id)

    if not row:

        return jsonify({
            "status": "error",
            "message": "That group does not exist."
        }), 404

    data = request.get_json(silent=True) or {}
    hidden = data.get('hidden')

    if not isinstance(hidden, bool):

        return jsonify({
            "status": "error",
            "message": "hidden is true or false.",
            "field": "hidden"
        }), 400

    reason = str(data.get('reason') or '').strip()[:300]

    changes = {"hidden": hidden}

    if hidden:

        changes['is_public'] = False

    mongo.db.custom_rooms.update_one({"room_id": room_id}, {"$set": changes})

    audit(admin, "groups.hide" if hidden else "groups.unhide", None, {
        "room_id": room_id,
        "reason": reason
    })

    return jsonify({
        "status": "success",
        "room_id": room_id,
        "hidden": hidden
    }), 200


# ============================================================
# 42. SAFETY DESK: SPAM, SUSPICIOUS ACTIVITY AND APPEALS
# ============================================================
#
# Reporting, blocking, muting, rate limits, upload validation and the audit
# trail were already in place. Three things the specification asks for were
# not: a detector for spam, a record of suspicious patterns, and an appeal a
# person can make against a decision about their own content or account.
#
# The detector never decides anything: it scores a piece of text, and a
# moderator decides. An appeal is answered by a person, never by the model.

SAFETY_FLAGS_COLLECTION = 'community_spam_flags'
SECURITY_EVENTS_COLLECTION = 'community_security_events'
APPEALS_COLLECTION = 'community_appeals'

SPAM_LINK_PATTERN = re.compile(r'https?://', re.IGNORECASE)
SPAM_REPEAT_PATTERN = re.compile(r'(.)\1{9,}')
SPAM_LINKS = 3
SPAM_SHOUT_LENGTH = 24
SPAM_SHOUT_RATIO = 0.7
SPAM_WINDOW_MINUTES = 10
SPAM_WINDOW_POSTS = 10
SPAM_DUPLICATES = 2
SPAM_FLAG_MIN = 2

REPORT_PRESSURE_COUNT = 5
REPORT_PRESSURE_HOURS = 24

APPEAL_KINDS = ('post', 'comment', 'ban')
APPEAL_DECISIONS = ('granted', 'denied')
MAX_APPEAL_REASON = 500


def spam_reasons(collection, username, body):
    """The signals in one piece of text, as a list a moderator can read."""
    text = str(body or '')
    reasons = []
    lowered = text.strip().lower()

    if len(SPAM_LINK_PATTERN.findall(text)) >= SPAM_LINKS:

        reasons.append('links')

    letters = [c for c in text if c.isalpha()]

    if len(letters) >= SPAM_SHOUT_LENGTH:

        upper = sum(1 for c in letters if c.isupper())

        if upper / float(len(letters)) > SPAM_SHOUT_RATIO:

            reasons.append('shouting')

    if SPAM_REPEAT_PATTERN.search(text):

        reasons.append('repeated')

    if lowered:

        window = utc_now() - timedelta(minutes=SPAM_WINDOW_MINUTES)

        same = mongo.db[collection].count_documents({
            "username": username,
            "body": text,
            "created_at": {"$gte": window}
        })

        if same >= SPAM_DUPLICATES:

            reasons.append('duplicate')

        recent = mongo.db[collection].count_documents({
            "username": username,
            "created_at": {"$gte": window}
        })

        if recent >= SPAM_WINDOW_POSTS:

            reasons.append('flood')

    return reasons


def flag_if_spam(kind, target_id, username, body):
    """Put one row in front of a moderator when the text looks like spam.

    Nothing is hidden and nothing is deleted here: the flag is a request for
    a human to look, which is what the specification asks for.
    """
    if not username or not target_id:

        return None

    collection = (
        'community_posts' if kind == 'post' else 'community_post_comments'
    )

    reasons = spam_reasons(collection, username, body)

    if len(reasons) < SPAM_FLAG_MIN:

        return None

    row = {
        "kind": kind,
        "target_id": str(target_id),
        "author": username,
        "reasons": reasons,
        "excerpt": str(body or '')[:240],
        "status": 'open',
        "created_at": utc_now(),
        "resolved_at": None,
        "resolved_by": None,
        "action": None
    }

    result = mongo.db[SAFETY_FLAGS_COLLECTION].insert_one(row)
    row['_id'] = result.inserted_id

    return row


def security_event(kind, subject, detail=None):
    """One line about a pattern worth a second look, kept for the desk."""
    row = {
        "kind": kind,
        "subject": subject or '',
        "detail": detail or {},
        "status": 'open',
        "created_at": utc_now()
    }

    result = mongo.db[SECURITY_EVENTS_COLLECTION].insert_one(row)
    row['_id'] = result.inserted_id

    return row


def watch_report_pressure(target_type, target_id, reason=''):
    """Many reports against one thing in a day is a pattern, not an opinion."""
    since = utc_now() - timedelta(hours=REPORT_PRESSURE_HOURS)

    count = mongo.db[REPORTS_COLLECTION].count_documents({
        "target_id": str(target_id),
        "created_at": {"$gte": since}
    })

    if count < REPORT_PRESSURE_COUNT:

        return None

    doc = None

    if target_type == 'post':

        doc = mongo.db.community_posts.find_one({
            "_id": safe_object_id(target_id)
        })

    elif target_type == 'comment':

        doc = mongo.db.community_post_comments.find_one({
            "_id": safe_object_id(target_id)
        })

    author = (doc or {}).get('username')

    already = mongo.db[SECURITY_EVENTS_COLLECTION].find_one({
        "kind": 'mass_reports',
        "target_id": str(target_id),
        "status": 'open'
    })

    if already:

        return already

    return security_event('mass_reports', author, {
        "target_type": target_type,
        "target_id": str(target_id),
        "reports": count,
        "reason": str(reason or '')[:120]
    })


@app.route('/api/admin/safety/spam', methods=['GET'])
def admin_spam_flags():
    """What the detector flagged, newest first, for a person to judge."""
    staff, error = moderator_or_forbidden()

    if error:

        return error

    rows = []

    for doc in mongo.db[SAFETY_FLAGS_COLLECTION].find(
        {"status": 'open'}
    ).sort('created_at', -1).limit(100):

        rows.append({
            "flag_id": str(doc['_id']),
            "kind": doc.get('kind'),
            "target_id": doc.get('target_id'),
            "author": doc.get('author'),
            "reasons": list(doc.get('reasons') or []),
            "excerpt": doc.get('excerpt') or '',
            "created_at": iso_utc(doc['created_at'])
            if doc.get('created_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "flags": rows
    }), 200


@app.route(
    '/api/admin/safety/spam/<flag_id>/resolve',
    methods=['POST', 'OPTIONS']
)
def admin_resolve_spam(flag_id):
    """A person decides: take the content down, or let it stand."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    staff, error = moderator_or_forbidden()

    if error:

        return error

    oid = safe_object_id(flag_id)

    flag = mongo.db[SAFETY_FLAGS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not flag:

        return jsonify({
            "status": "error",
            "message": "No such flag.",
            "code": "no_such_flag"
        }), 404

    if flag.get('status') != 'open':

        return jsonify({
            "status": "error",
            "message": "That flag is already settled.",
            "code": "already_settled"
        }), 409

    data = request.get_json(silent=True) or {}
    action = str(data.get('action') or '').strip().lower()

    if action not in ('remove', 'keep'):

        return jsonify({
            "status": "error",
            "message": "action is remove or keep.",
            "field": "action"
        }), 400

    removed = False
    target_oid = safe_object_id(flag.get('target_id'))

    if action == 'remove' and target_oid:

        if flag.get('kind') == 'post':

            removed = mongo.db.community_posts.delete_one(
                {"_id": target_oid}
            ).deleted_count > 0

        elif flag.get('kind') == 'comment':

            removed = mongo.db.community_post_comments.delete_one(
                {"_id": target_oid}
            ).deleted_count > 0

        if removed:

            mongo.db[MODERATION_LOG_COLLECTION].insert_one({
                "action": "spam.remove",
                "kind": flag.get('kind'),
                "target_id": flag.get('target_id'),
                "author": flag.get('author'),
                "reason": ', '.join(flag.get('reasons') or []),
                "actor_id": str(staff['_id']),
                "actor_username": staff.get('username'),
                "at": utc_now(),
                "ip": client_ip()
            })

    mongo.db[SAFETY_FLAGS_COLLECTION].update_one(
        {"_id": oid},
        {"$set": {
            "status": 'resolved',
            "action": action,
            "resolved_at": utc_now(),
            "resolved_by": staff.get('username')
        }}
    )

    audit(staff, "spam." + action, None, {
        "flag_id": str(oid),
        "kind": flag.get('kind'),
        "target_id": flag.get('target_id'),
        "author": flag.get('author')
    })

    return jsonify({
        "status": "success",
        "flag_id": str(oid),
        "action": action,
        "removed": removed
    }), 200


@app.route('/api/admin/safety/events', methods=['GET'])
def admin_security_events():
    """The patterns the platform noticed, newest first."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    rows = []

    for doc in mongo.db[SECURITY_EVENTS_COLLECTION].find(
        {}
    ).sort('created_at', -1).limit(100):

        rows.append({
            "event_id": str(doc['_id']),
            "kind": doc.get('kind'),
            "subject": doc.get('subject'),
            "detail": doc.get('detail') or {},
            "status": doc.get('status'),
            "created_at": iso_utc(doc['created_at'])
            if doc.get('created_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "events": rows
    }), 200


@app.route('/api/community/appeals', methods=['GET', 'POST', 'OPTIONS'])
def community_appeals():
    """Ask a person to look again at a decision about your own content."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    me = user.get('username')

    if request.method == 'GET':

        rows = []

        for doc in mongo.db[APPEALS_COLLECTION].find(
            {"username": me}
        ).sort('created_at', -1).limit(50):

            rows.append({
                "appeal_id": str(doc['_id']),
                "kind": doc.get('kind'),
                "target_id": doc.get('target_id'),
                "reason": doc.get('reason'),
                "status": doc.get('status'),
                "decision": doc.get('decision'),
                "note": doc.get('note'),
                "created_at": iso_utc(doc['created_at'])
                if doc.get('created_at') else None,
                "decided_at": iso_utc(doc['decided_at'])
                if doc.get('decided_at') else None
            })

        return jsonify({
            "status": "success",
            "count": len(rows),
            "appeals": rows
        }), 200

    data = request.get_json(silent=True) or {}
    kind = str(data.get('kind') or '').strip().lower()

    if kind not in APPEAL_KINDS:

        return jsonify({
            "status": "error",
            "message": "kind is post, comment or ban.",
            "field": "kind"
        }), 400

    reason = str(data.get('reason') or '').strip()

    if not reason:

        return jsonify({
            "status": "error",
            "message": "Say what you are appealing and why.",
            "field": "reason"
        }), 400

    if len(reason) > MAX_APPEAL_REASON:

        return jsonify({
            "status": "error",
            "message": "Keep the appeal under %d characters." % MAX_APPEAL_REASON,
            "field": "reason"
        }), 400

    target_id = str(data.get('target_id') or '').strip()[:64]

    if kind == 'ban':

        target_id = me

    elif not target_id:

        return jsonify({
            "status": "error",
            "message": "Say which post or comment.",
            "field": "target_id"
        }), 400

    existing = mongo.db[APPEALS_COLLECTION].find_one({
        "username": me,
        "kind": kind,
        "target_id": target_id,
        "status": 'open'
    })

    if existing:

        return jsonify({
            "status": "success",
            "appeal_id": str(existing['_id']),
            "already_open": True
        }), 200

    row = {
        "username": me,
        "kind": kind,
        "target_id": target_id,
        "reason": reason,
        "status": 'open',
        "created_at": utc_now(),
        "decision": None,
        "note": None,
        "decided_at": None,
        "decided_by": None
    }

    result = mongo.db[APPEALS_COLLECTION].insert_one(row)

    audit(user, "appeal.create", None, {
        "appeal_id": str(result.inserted_id),
        "kind": kind,
        "target_id": target_id
    })

    return jsonify({
        "status": "success",
        "appeal_id": str(result.inserted_id),
        "already_open": False
    }), 201


@app.route('/api/admin/appeals', methods=['GET'])
def admin_appeals():
    """Every appeal, open ones first, for a person to answer."""
    staff, error = moderator_or_forbidden()

    if error:

        return error

    rows = []

    query = {"status": 'open'}

    if (request.args.get('all') or '').strip() in ('1', 'true'):

        query = {}

    for doc in mongo.db[APPEALS_COLLECTION].find(
        query
    ).sort('created_at', -1).limit(100):

        rows.append({
            "appeal_id": str(doc['_id']),
            "username": doc.get('username'),
            "kind": doc.get('kind'),
            "target_id": doc.get('target_id'),
            "reason": doc.get('reason'),
            "status": doc.get('status'),
            "decision": doc.get('decision'),
            "note": doc.get('note'),
            "created_at": iso_utc(doc['created_at'])
            if doc.get('created_at') else None
        })

    return jsonify({
        "status": "success",
        "count": len(rows),
        "appeals": rows
    }), 200


@app.route(
    '/api/admin/appeals/<appeal_id>/resolve',
    methods=['POST', 'OPTIONS']
)
def admin_resolve_appeal(appeal_id):
    """A person answers an appeal, and the answer reaches the appellant."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    admin, error = admin_or_forbidden()

    if error:

        return error

    oid = safe_object_id(appeal_id)

    appeal = mongo.db[APPEALS_COLLECTION].find_one({"_id": oid}) if oid else None

    if not appeal:

        return jsonify({
            "status": "error",
            "message": "No such appeal.",
            "code": "no_such_appeal"
        }), 404

    if appeal.get('status') != 'open':

        return jsonify({
            "status": "error",
            "message": "That appeal is already answered.",
            "code": "already_settled"
        }), 409

    data = request.get_json(silent=True) or {}
    decision = str(data.get('decision') or '').strip().lower()

    if decision not in APPEAL_DECISIONS:

        return jsonify({
            "status": "error",
            "message": "decision is granted or denied.",
            "field": "decision"
        }), 400

    note = str(data.get('note') or '').strip()[:400]

    restored = False

    if decision == 'granted' and appeal.get('kind') == 'ban':

        target = mongo.db.users.find_one({"username": appeal.get('username')})

        if target:

            mongo.db.users.update_one(
                {"_id": target['_id']},
                {
                    "$set": {
                        "banned": False,
                        "banned_reason": None,
                        "unbanned_at": utc_now(),
                        "unbanned_by": admin.get('username')
                    }
                }
            )

            restored = True

    mongo.db[APPEALS_COLLECTION].update_one(
        {"_id": oid},
        {"$set": {
            "status": 'closed',
            "decision": decision,
            "note": note,
            "decided_at": utc_now(),
            "decided_by": admin.get('username')
        }}
    )

    notify(
        appeal.get('username'),
        'appeal_result',
        admin.get('username'),
        text=(
            'Your appeal was granted.'
            if decision == 'granted'
            else 'Your appeal was denied.'
        )
    )

    audit(admin, "appeal.resolve", None, {
        "appeal_id": str(oid),
        "username": appeal.get('username'),
        "decision": decision,
        "restored": restored
    })

    return jsonify({
        "status": "success",
        "appeal_id": str(oid),
        "decision": decision,
        "restored": restored
    }), 200


APPEAL_BUCKETS = {}


@app.route('/api/community/appeals/ban', methods=['POST', 'OPTIONS'])
def community_appeal_ban():
    """A banned person can still ask for a second look, without a session.

    The sign-in door stays shut for a banned account, so the appeal proves who
    is asking with the account's own password and writes one row. It grants no
    session and changes nothing else.
    """
    if request.method == 'OPTIONS':

        return make_response('', 204)

    data = request.get_json(silent=True) or {}
    who = str(data.get('username') or data.get('email') or '').strip()
    password = data.get('password')
    reason = str(data.get('reason') or '').strip()

    if not who or not isinstance(password, str) or not password:

        return jsonify({
            "status": "error",
            "message": "Say which account and its password.",
            "field": "username"
        }), 400

    if not reason:

        return jsonify({
            "status": "error",
            "message": "Say why the ban should be looked at again.",
            "field": "reason"
        }), 400

    if len(reason) > MAX_APPEAL_REASON:

        return jsonify({
            "status": "error",
            "message": "Keep the appeal under %d characters." % MAX_APPEAL_REASON,
            "field": "reason"
        }), 400

    if rate_limited(APPEAL_BUCKETS, client_ip() + '|appeal', 5, 900):

        return jsonify({
            "status": "error",
            "message": "Too many appeals from here. Try again later."
        }), 429

    # A second bucket keyed on the account itself: the one above counts an
    # address, and guessing one password from many addresses walks around it.
    if rate_limited(APPEAL_BUCKETS, 'account|' + who.strip().lower(), 5, 900):

        return jsonify({
            "status": "error",
            "message": "Too many appeals for this account. Try again later."
        }), 429

    user = find_user_by_identity(who)

    if not user or not bcrypt.check_password_hash(user['password'], password):

        return jsonify({
            "status": "error",
            "message": "Those details do not match an account.",
            "code": "bad_credentials"
        }), 401

    if not user.get('banned'):

        return jsonify({
            "status": "error",
            "message": "This account is not banned. Sign in and appeal from there.",
            "code": "not_banned"
        }), 400

    name = user.get('username')

    existing = mongo.db[APPEALS_COLLECTION].find_one({
        "username": name,
        "kind": 'ban',
        "status": 'open'
    })

    if existing:

        return jsonify({
            "status": "success",
            "appeal_id": str(existing['_id']),
            "already_open": True
        }), 200

    row = {
        "username": name,
        "kind": 'ban',
        "target_id": name,
        "reason": reason,
        "status": 'open',
        "created_at": utc_now(),
        "decision": None,
        "note": None,
        "decided_at": None,
        "decided_by": None
    }

    result = mongo.db[APPEALS_COLLECTION].insert_one(row)

    audit(None, "appeal.create", user, {
        "appeal_id": str(result.inserted_id),
        "kind": 'ban',
        "target_id": name,
        "signed_in": False
    })

    return jsonify({
        "status": "success",
        "appeal_id": str(result.inserted_id),
        "already_open": False
    }), 201


# ============================================================
# 43. STORAGE AND BACKUP
#
# Two questions an operator has to be able to answer without a dashboard
# login: how much of the database is media, and can I take a copy of the
# community out with me today. Both are admin only, and the export is one
# gzipped file an admin downloads; nothing is written anywhere else.
# ============================================================

BACKUP_COLLECTIONS = (
    'users',
    'community_posts',
    'community_post_comments',
    'community_messages',
    'community_notifications',
    'community_reports',
    'community_spam_flags',
    'community_security_events',
    'community_appeals',
    'custom_rooms',
    'community_contests',
    'community_contest_entries',
    'community_game_rounds',
    'community_quiz_answers',
    'community_follows',
)

BACKUP_DOC_LIMIT = 20000


def json_ready(value):
    """A document as something json can carry, without losing the id."""
    if isinstance(value, dict):
        return {str(key): json_ready(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, (str, int, float, bool)) or value is None:
        return value

    return str(value)


@app.route('/api/admin/storage', methods=['GET'])
def admin_storage():
    """How much is data, how much is media, and how many rows there are."""
    admin, error = admin_or_forbidden()

    if error:

        return error

    storage = {
        "data_bytes": None,
        "storage_bytes": None,
        "index_bytes": None,
        "media_bytes": 0,
        "media_files": 0,
        "collections": {}
    }

    try:
        raw = mongo.db.command('dbStats')
        storage['data_bytes'] = int(raw.get('dataSize') or 0)
        storage['storage_bytes'] = int(raw.get('storageSize') or 0)
        storage['index_bytes'] = int(raw.get('indexSize') or 0)
    except Exception as problem:
        storage['dbstats_error'] = type(problem).__name__

    try:
        for row in mongo.db['fs.files'].find({}, {"length": 1}):
            storage['media_files'] += 1
            storage['media_bytes'] += int(row.get('length') or 0)
    except Exception as problem:
        storage['media_error'] = type(problem).__name__

    for name in BACKUP_COLLECTIONS:
        try:
            storage['collections'][name] = mongo.db[name].count_documents({})
        except Exception as problem:
            storage['collections'][name] = type(problem).__name__

    return jsonify({"status": "success", "storage": storage}), 200


def build_backup_bytes():
    """The whole community as one gzipped json, with the time it was taken."""
    import gzip

    taken_at = utc_now()
    payload = {"taken_at": taken_at.isoformat(), "collections": {}}

    for name in BACKUP_COLLECTIONS:
        rows = list(
            mongo.db[name].find({}).limit(BACKUP_DOC_LIMIT)
        )
        payload['collections'][name] = json_ready(rows)

    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')

    return taken_at, payload, gzip.compress(raw)


@app.route('/api/admin/backup/export', methods=['GET'])
def admin_backup_export():
    """One gzipped file with the community's own rows in it, taken now."""
    admin, error = super_admin_or_forbidden()

    if error:

        return error

    taken_at, payload, packed = build_backup_bytes()

    audit(admin, 'backup.export', None, {
        "bytes": len(packed),
        "collections": len(BACKUP_COLLECTIONS)
    })

    response = make_response(packed)
    response.headers['Content-Type'] = 'application/gzip'
    response.headers['Content-Disposition'] = (
        'attachment; filename=community-backup-%s.json.gz'
        % taken_at.strftime('%Y%m%d-%H%M')
    )

    return response




# ============================================================
# 50. CHAT MEDIA: video, documents, thumbnails, the quota and the pieces
# ============================================================
#
# The rules that hold a chat's files:
#
#   * one file is 10 MB, and one account holds 25 MB in total;
#   * a file is identified from its bytes, never from what the sender says it
#     is, and bytes that are not on the list are refused;
#   * the page draws the thumbnail and reads the duration, because neither can
#     be made here without a converter this app does not have. The server
#     checks the picture is a picture and the length is a sane length, and
#     keeps both next to the file;
#   * a body over 4.5 MB never reaches this app on Vercel, so anything bigger
#     arrives in 3 MB pieces through the session routes further down.


def chat_media_used(username):
    """How many bytes of chat media one account is holding."""

    total = 0

    for row in mongo.db['fs.files'].find(
        {"metadata.username": username},
        {"length": 1, "metadata": 1}
    ):

        metadata = row.get('metadata') or {}

        # A group's picture is not a chat file, and a thumbnail is this
        # server's own copy of one, so neither spends the account's room.
        if metadata.get('file_type') == 'room_photo':
            continue

        if metadata.get('kind') == 'thumbnail':
            continue

        total += int(row.get('length') or 0)

    return total


def chat_media_quota_left(username):
    """What is left of the account's 25 MB, never below zero."""

    return max(0, CHAT_MEDIA_USER_QUOTA_BYTES - chat_media_used(username))


def media_kind_of(content_type):
    """image, audio, video or document, from the type the bytes decided."""

    head = (content_type or '').split('/')[0].strip().lower()

    return head if head in CHAT_MEDIA_KINDS else 'document'


def checked_media_duration(value, content_type):
    """(seconds, None) or (None, reason) for a length the page measured.

    The number comes from the sender's browser, so it is only ever used as a
    label: it is bounded, and a file whose kind has no length to speak of
    (a picture, a document) keeps zero.
    """

    if value in (None, '', 0, '0', 0.0):

        return 0.0, None

    try:

        seconds = float(value)

    except (TypeError, ValueError):

        return None, 'duration_invalid'

    if seconds != seconds or seconds < 0:

        return None, 'duration_invalid'

    kind = media_kind_of(content_type)

    cap = CHAT_VOICE_MAX_SECONDS if kind == 'audio' else CHAT_VIDEO_MAX_SECONDS

    if seconds > cap:

        return None, 'duration_too_long'

    return round(seconds, 2), None


def read_thumbnail(value):
    """(bytes, (content_type, extension)) for a data URL, or (None, reason).

    A thumbnail is the page's own drawing of the file, so it is checked the
    same way an upload is: decoded, measured, and sniffed. Whatever the
    data URL claims about its own type is not read.
    """

    if not value:

        return None, None

    if not isinstance(value, str):

        return None, 'thumbnail_invalid'

    text = value.strip()

    if not text.startswith('data:') or ';base64,' not in text:

        return None, 'thumbnail_invalid'

    _, _, payload = text.partition(';base64,')

    if len(payload) > (CHAT_THUMBNAIL_MAX_BYTES * 2):

        return None, 'thumbnail_too_large'

    try:

        raw = base64.b64decode(payload)

    except Exception:

        return None, 'thumbnail_invalid'

    if not raw:

        return None, 'thumbnail_invalid'

    if len(raw) > CHAT_THUMBNAIL_MAX_BYTES:

        return None, 'thumbnail_too_large'

    content_type, extension = sniff_upload(raw[:64])

    if not content_type or not content_type.startswith('image/'):

        return None, 'thumbnail_invalid'

    return raw, (content_type, extension)


def store_thumbnail(raw, content_type, extension, username):
    """Keep the page's thumbnail and return the URL that serves it."""

    file_id = fs.put(
        io.BytesIO(raw),
        filename='thumbnail' + extension,
        content_type=content_type,
        metadata={
            "username": username,
            "file_type": 'thumbnail',
            "kind": 'thumbnail',
            "uploaded_at": utc_now()
        }
    )

    return "/api/community/media/%s" % file_id


def store_chat_file(username, data, filename, thumbnail=None, duration=None):
    """Check one chat file and put it in GridFS.

    Returns (answer, None) or (None, (message, code, status)). The same
    function answers the one-shot upload and the last piece of a chunked one,
    so the two paths cannot drift apart.
    """

    if not data:

        return None, (
            'That file is empty.',
            'empty_file',
            400
        )

    if len(data) > CHAT_MEDIA_MAX_BYTES:

        return None, (
            'That file is too large. The limit is %s.'
            % upload_size_label(CHAT_MEDIA_MAX_BYTES),
            'file_too_large',
            413
        )

    content_type, extension = sniff_upload(data[:4096])

    if not content_type:

        return None, (
            'Only pictures, videos, voice notes, PDFs and documents can be '
            'uploaded.',
            'unsupported_file_type',
            400
        )

    kind = media_kind_of(content_type)

    seconds, duration_error = checked_media_duration(duration, content_type)

    if duration_error == 'duration_too_long':

        cap = CHAT_VOICE_MAX_SECONDS if kind == 'audio' else CHAT_VIDEO_MAX_SECONDS

        return None, (
            'That recording is longer than the %d minutes allowed.'
            % int(cap // 60),
            duration_error,
            400
        )

    if duration_error:

        return None, (
            'That duration is not a number.',
            duration_error,
            400
        )

    if len(data) > chat_media_quota_left(username):

        return None, (
            'Your chat files are full (%s in total). Delete some to make room.'
            % upload_size_label(CHAT_MEDIA_USER_QUOTA_BYTES),
            'quota_exceeded',
            413
        )

    thumbnail_url = ''

    if thumbnail:

        raw, sniffed = read_thumbnail(thumbnail)

        if not raw:

            return None, (
                'That thumbnail is not a picture.',
                sniffed or 'thumbnail_invalid',
                400
            )

        thumbnail_url = store_thumbnail(raw, sniffed[0], sniffed[1], username)

    name = (filename or 'community_file')[:120]

    if '.' not in name:

        # The extension is added inside the same 120 characters, so a long
        # name cannot push the stored name past what a header can carry.
        name = name[:120 - len(extension)] + extension

    file_id = fs.put(
        io.BytesIO(data),
        filename=name,
        content_type=content_type,
        metadata={
            "username": username,
            "file_type": kind,
            "kind": kind,
            "uploaded_at": utc_now()
        }
    )

    return {
        "status": "success",
        "file_id": str(file_id),
        "file_url": "/api/community/media/%s" % file_id,
        "file_name": name,
        "file_type": content_type,
        "media_kind": kind,
        "file_size": len(data),
        "thumbnail_url": thumbnail_url,
        "duration": seconds,
        "quota": {
            "used": chat_media_used(username),
            "limit": CHAT_MEDIA_USER_QUOTA_BYTES,
            "left": chat_media_quota_left(username)
        }
    }, None


def upload_session_or_none(upload_id, username):
    """The caller's own open session, or None.

    A session belongs to the account that started it: another account's
    upload id is not a handle on somebody else's bytes.
    """

    row = mongo.db[UPLOAD_SESSION_COLLECTION].find_one({
        "upload_id": upload_id
    })

    if not row:
        return None

    if row.get('username') != username:
        return None

    expires_at = row.get('expires_at')

    if isinstance(expires_at, datetime) and expires_at < utc_now():

        drop_upload_session(upload_id)

        return None

    return row


def drop_upload_session(upload_id):
    """Throw away a session and whatever pieces it collected."""

    mongo.db[UPLOAD_CHUNK_COLLECTION].delete_many({"upload_id": upload_id})

    mongo.db[UPLOAD_SESSION_COLLECTION].delete_one({"upload_id": upload_id})


def upload_session_bytes(upload_id):
    """How many bytes a session is holding right now."""

    total = 0

    for row in mongo.db[UPLOAD_CHUNK_COLLECTION].find(
        {"upload_id": upload_id},
        {"size": 1}
    ):

        total += int(row.get('size') or 0)

    return total


@app.route(
    '/api/community/upload/quota',
    methods=['GET', 'OPTIONS']
)
def chat_upload_quota():
    """What this account may still upload, so the page can say so first."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to upload a file.",
                "code": "auth_required"
            }), 401

        used = chat_media_used(username)

        return jsonify({
            "status": "success",
            "used": used,
            "limit": CHAT_MEDIA_USER_QUOTA_BYTES,
            "left": max(0, CHAT_MEDIA_USER_QUOTA_BYTES - used),
            "file_limit": CHAT_MEDIA_MAX_BYTES,
            "chunk_size": CHAT_MEDIA_CHUNK_BYTES
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/upload/session',
    methods=['POST', 'OPTIONS']
)
def start_upload_session():
    """Open a chunked upload for a file too big for one request body.

    The size is declared here, not measured at the end, so an upload that
    cannot fit is refused before a single byte is stored.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to upload a file.",
                "code": "auth_required"
            }), 401

        if rate_limited(
            UPLOAD_BUCKETS,
            client_ip() + '|' + str(username),
            20,
            3600
        ):

            return jsonify({
                "status": "error",
                "message": "Too many uploads. Try again later.",
                "code": "rate_limited"
            }), 429

        data = request.get_json(silent=True) or {}

        try:

            size = int(data.get('size') or 0)

        except (TypeError, ValueError):

            size = 0

        if size <= 0:

            return jsonify({
                "status": "error",
                "message": "Say how big the file is before sending it.",
                "code": "size_required"
            }), 400

        if size > CHAT_MEDIA_MAX_BYTES:

            return jsonify({
                "status": "error",
                "message": "That file is too large. The limit is %s."
                % upload_size_label(CHAT_MEDIA_MAX_BYTES),
                "code": "file_too_large"
            }), 413

        if size > chat_media_quota_left(username):

            return jsonify({
                "status": "error",
                "message": (
                    "Your chat files are full (%s in total). "
                    "Delete some to make room."
                ) % upload_size_label(CHAT_MEDIA_USER_QUOTA_BYTES),
                "code": "quota_exceeded"
            }), 413

        upload_id = uuid.uuid4().hex

        pieces = (size + CHAT_MEDIA_CHUNK_BYTES - 1) // CHAT_MEDIA_CHUNK_BYTES

        now = utc_now()

        mongo.db[UPLOAD_SESSION_COLLECTION].insert_one({
            "upload_id": upload_id,
            "username": username,
            "size": size,
            "file_name": str(data.get('file_name') or '')[:120],
            "created_at": now,
            "expires_at": now + timedelta(seconds=UPLOAD_SESSION_TTL_SECONDS)
        })

        return jsonify({
            "status": "success",
            "upload_id": upload_id,
            "chunk_size": CHAT_MEDIA_CHUNK_BYTES,
            "chunks": pieces,
            "size": size,
            "expires_at": iso_utc(
                now + timedelta(seconds=UPLOAD_SESSION_TTL_SECONDS)
            )
        }), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/upload/session/<upload_id>/chunk/<int:index>',
    methods=['PUT', 'POST', 'OPTIONS']
)
def upload_session_chunk(upload_id, index):
    """One piece of a file, as raw bytes.

    A piece may be sent again: the same index replaces what was there, so a
    dropped connection costs one piece and not the upload.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to upload a file.",
                "code": "auth_required"
            }), 401

        session = upload_session_or_none(upload_id, username)

        if not session:

            return jsonify({
                "status": "error",
                "message": "That upload is not open any more. Start it again.",
                "code": "no_such_upload"
            }), 404

        pieces = (int(session.get('size') or 0) + CHAT_MEDIA_CHUNK_BYTES - 1) \
            // CHAT_MEDIA_CHUNK_BYTES

        if index < 0 or index >= max(pieces, 1):

            return jsonify({
                "status": "error",
                "message": "That piece is not part of this upload.",
                "code": "bad_chunk_index"
            }), 400

        body = request.get_data(cache=False) or b''

        if not body:

            return jsonify({
                "status": "error",
                "message": "That piece is empty.",
                "code": "empty_chunk"
            }), 400

        if len(body) > CHAT_MEDIA_CHUNK_BYTES:

            return jsonify({
                "status": "error",
                "message": "That piece is too large. The limit is %s."
                % upload_size_label(CHAT_MEDIA_CHUNK_BYTES),
                "code": "chunk_too_large"
            }), 413

        mongo.db[UPLOAD_CHUNK_COLLECTION].replace_one(
            {"upload_id": upload_id, "index": index},
            {
                "upload_id": upload_id,
                "index": index,
                "size": len(body),
                "data": body
            },
            upsert=True
        )

        received = upload_session_bytes(upload_id)

        if received > int(session.get('size') or 0):

            drop_upload_session(upload_id)

            return jsonify({
                "status": "error",
                "message": "More was sent than the file was said to be.",
                "code": "size_mismatch"
            }), 413

        return jsonify({
            "status": "success",
            "upload_id": upload_id,
            "index": index,
            "received": received,
            "size": int(session.get('size') or 0)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/upload/session/<upload_id>/finish',
    methods=['POST', 'OPTIONS']
)
def finish_upload_session(upload_id):
    """Close a chunked upload: the pieces become one file, checked whole."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to upload a file.",
                "code": "auth_required"
            }), 401

        session = upload_session_or_none(upload_id, username)

        if not session:

            return jsonify({
                "status": "error",
                "message": "That upload is not open any more. Start it again.",
                "code": "no_such_upload"
            }), 404

        rows = list(
            mongo.db[UPLOAD_CHUNK_COLLECTION]
            .find({"upload_id": upload_id})
            .sort("index", 1)
        )

        if not rows:

            return jsonify({
                "status": "error",
                "message": "No pieces arrived for that upload.",
                "code": "no_chunks"
            }), 400

        # The count comes from the size that was declared, not from what
        # arrived: a piece missing at the end is as missing as one in the
        # middle.
        expected = (
            int(session.get('size') or 0) + CHAT_MEDIA_CHUNK_BYTES - 1
        ) // CHAT_MEDIA_CHUNK_BYTES

        arrived = set(int(row.get('index') or 0) for row in rows)

        missing = [index for index in range(expected) if index not in arrived]

        if missing:

            return jsonify({
                "status": "error",
                "message": "Some pieces are missing.",
                "code": "missing_chunks",
                "missing": missing
            }), 400

        buffer = b''.join(
            bytes(row.get('data') or b'') for row in rows
        )

        declared = int(session.get('size') or 0)

        if len(buffer) != declared:

            drop_upload_session(upload_id)

            return jsonify({
                "status": "error",
                "message": "The file that arrived is not the size that was declared.",
                "code": "size_mismatch"
            }), 400

        data = request.get_json(silent=True) or {}

        answer, error = store_chat_file(
            username,
            buffer,
            session.get('file_name') or data.get('file_name') or '',
            thumbnail=data.get('thumbnail'),
            duration=data.get('duration')
        )

        if error:

            message, code, status = error

            return jsonify({
                "status": "error",
                "message": message,
                "code": code
            }), status

        drop_upload_session(upload_id)

        return jsonify(answer), 201

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/upload/session/<upload_id>',
    methods=['DELETE', 'OPTIONS']
)
def abort_upload_session(upload_id):
    """Give up on a chunked upload and take its pieces with it."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in first.",
                "code": "auth_required"
            }), 401

        session = upload_session_or_none(upload_id, username)

        if not session:

            return jsonify({
                "status": "error",
                "message": "That upload is not open any more.",
                "code": "no_such_upload"
            }), 404

        drop_upload_session(upload_id)

        return jsonify({
            "status": "success",
            "upload_id": upload_id,
            "aborted": True
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 51. THE BANNER ABOVE A GROUP
# ============================================================
#
# A pinned message is one message kept in place. An announcement is not a
# message at all: it is one line that sits above the conversation, so it can
# be changed or taken down without touching the history and without a reader
# scrolling to find it. It lives on the room row, not in the messages.

GROUP_ANNOUNCEMENT_MAX = 500


def room_announcement(room):
    """The banner of one group in the shape every response uses."""

    row = (room or {}).get('announcement')

    if not isinstance(row, dict):

        return None

    text = str(row.get('text') or '').strip()

    if not text:

        return None

    at = row.get('at')

    return {
        "text": text[:GROUP_ANNOUNCEMENT_MAX],
        "by": row.get('by'),
        "at": iso_utc(at) if isinstance(at, datetime) else at
    }


@app.route(
    '/api/community/room/<room_id>/announcement',
    methods=['GET', 'POST', 'DELETE', 'OPTIONS']
)
def room_announcement_route(room_id):
    """Read the banner, put one up, or take it down."""

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to see the group.",
                "code": "auth_required"
            }), 401

        if room_id == GLOBAL_ROOM:

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "announcement": None,
                "can_announce": is_admin()
            }), 200

        row = room_row_or_none(room_id)

        if not row:

            return jsonify({
                "status": "error",
                "message": "That chat does not exist.",
                "code": "no_such_room"
            }), 404

        if not may_use_room(room_id, username):

            return jsonify({
                "status": "error",
                "message": "That chat is not one of yours.",
                "code": "not_a_member"
            }), 403

        if request.method == 'GET':

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "announcement": room_announcement(row),
                "can_announce": group_can(row, username, 'pin_messages')
            }), 200

        # Putting one up or taking it down is the same right as pinning a
        # message, so a group's owner decides who may speak for it.
        if not group_can(row, username, 'pin_messages'):

            return jsonify({
                "status": "error",
                "message": "Only the group's staff can change the announcement.",
                "code": "not_allowed"
            }), 403

        if request.method == 'DELETE':

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$unset": {"announcement": ""}}
            )

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "announcement": None
            }), 200

        data = request.get_json(silent=True) or {}

        text = str(data.get('text') or data.get('announcement') or '').strip()

        if not text:

            mongo.db.custom_rooms.update_one(
                {"room_id": room_id},
                {"$unset": {"announcement": ""}}
            )

            return jsonify({
                "status": "success",
                "room_id": room_id,
                "announcement": None
            }), 200

        if len(text) > GROUP_ANNOUNCEMENT_MAX:

            return jsonify({
                "status": "error",
                "message": "An announcement is at most %d characters."
                % GROUP_ANNOUNCEMENT_MAX,
                "code": "too_long"
            }), 400

        row_announcement = {
            "text": text,
            "by": username,
            "at": utc_now()
        }

        mongo.db.custom_rooms.update_one(
            {"room_id": room_id},
            {"$set": {"announcement": row_announcement}}
        )

        return jsonify({
            "status": "success",
            "room_id": room_id,
            "announcement": room_announcement({"announcement": row_announcement})
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 52. FINDING A PUBLIC GROUP
# ============================================================
#
# The list of public groups is a page of the biggest ones. A search is the
# other half: a word, a crawl over every public group's name and description,
# and a page at a time so a caller can walk the whole result instead of
# trusting one capped list.

PUBLIC_GROUP_SEARCH_MAX_Q = 100

PUBLIC_GROUP_SEARCH_DEFAULT = 20

PUBLIC_GROUP_SEARCH_LIMIT = 50


def public_group_row(row, username):
    """One public group in the shape the list and the search share."""

    members = row.get('members') or []

    return {
        "room_id": row.get('room_id'),
        "room_name": row.get('room_name'),
        "description": row.get('description') or '',
        "photo": row.get('photo_url') or '',
        "creator": row.get('creator'),
        "member_count": len(members),
        "joined": username in members,
        "disappear_seconds": int(row.get('disappear_seconds') or 0),
        "announcement": room_announcement(row)
    }


@app.route(
    '/api/community/public-groups/search',
    methods=['GET', 'OPTIONS']
)
def search_public_groups():
    """Public groups whose name or description contains what was asked for.

    Paged by offset over a stable order (name matches first, then the fuller
    group), so a caller can crawl: ask again with next_offset until has_more
    is false. An empty q is the same as the plain list, so a page needs one
    call for both.
    """

    if request.method == 'OPTIONS':
        return make_response('', 204)

    try:

        username = actor_username()

        if not username:

            return jsonify({
                "status": "error",
                "message": "Sign in to search the groups.",
                "code": "auth_required"
            }), 401

        query_text = str(request.args.get('q') or '').strip()[
            :PUBLIC_GROUP_SEARCH_MAX_Q
        ]

        try:

            limit = int(request.args.get('limit') or PUBLIC_GROUP_SEARCH_DEFAULT)

        except (TypeError, ValueError):

            limit = PUBLIC_GROUP_SEARCH_DEFAULT

        limit = max(1, min(PUBLIC_GROUP_SEARCH_LIMIT, limit))

        try:

            offset = int(request.args.get('offset') or 0)

        except (TypeError, ValueError):

            offset = 0

        offset = max(0, offset)

        rows = list(
            mongo.db.custom_rooms.find({
                "is_public": True,
                "closed": {"$ne": True},
                "status": {
                    "$nin": [
                        GROUP_STATUS_PENDING,
                        GROUP_STATUS_REJECTED
                    ]
                }
            }).limit(2000)
        )

        pattern = None

        if query_text:

            pattern = re.compile(re.escape(query_text), re.IGNORECASE)

        found = []

        for row in rows:

            name = str(row.get('room_name') or '')

            description = str(row.get('description') or '')

            if pattern is not None and not (
                pattern.search(name) or pattern.search(description)
            ):

                continue

            found.append((row, name))

        def order(item):

            row, name = item

            # A group whose name carries the word comes before one that only
            # mentions it in the description, and the fuller group wins a tie.
            in_name = 0

            if pattern is not None and pattern.search(name):

                in_name = 1

            return (
                -in_name,
                -len(row.get('members') or []),
                name.lower(),
                str(row.get('room_id') or '')
            )

        found.sort(key=order)

        page = found[offset:offset + limit]

        groups = [
            public_group_row(row, username) for row, _ in page
        ]

        next_offset = offset + len(groups)

        return jsonify({
            "status": "success",
            "query": query_text,
            "total": len(found),
            "offset": offset,
            "limit": limit,
            "count": len(groups),
            "has_more": next_offset < len(found),
            "next_offset": next_offset if next_offset < len(found) else None,
            "groups": groups
        }), 200

    except Exception as e:

        return server_error(e)


# ============================================================
# 53. PLACES: THE WHOLE TOURISM INDEX, BY GOVERNORATE
# ============================================================

# The planner used to offer only what it had a ticket price for: 56 sites
# across ten cities, every one of them a museum, a temple or a tomb, because
# the prices come from the monuments portal. Choosing a governorate therefore
# showed pharaonic and historical places and nothing else.
#
# This section serves the approved dataset instead: 4,382 records, each with
# the source and the licence it came from, grouped by governorate and readable
# through every tourism type it holds. Two layers share one shape: the 3,317
# places of the main table, and 1,065 natural features from the same dataset
# (beaches, camping spots, nature and protected areas). A row whose coordinates
# fall outside all 27 polygons is served in the governorate nearest to it,
# marked `boundary_attached` with the distance, so nobody reads it as a place
# inside that governorate. The priced sites stay as an extra layer on the place
# they belong to (data/places_index.json, built by scripts/build_places_index.py,
# described in docs/PLACES_API.md).
#
# Nothing here invents a place. A field the dataset does not hold (a rating, an
# activity list, a price) is simply absent from the answer.

PLACES_INDEX_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'data',
    'places_index.json'
)

PLACES_PER_PAGE_DEFAULT = 50
PLACES_PER_PAGE_MAX = 200

_places_index = None
_places_index_lock = threading.Lock()


class PlacesIndexMissing(Exception):
    pass


PLACE_CORRECTIONS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'place_corrections.json'
)


def place_corrections():
    """Field corrections to index rows, applied when the index loads."""
    try:

        with open(PLACE_CORRECTIONS_FILE, encoding='utf-8') as handle:

            return json.load(handle).get('places') or {}

    except Exception:

        return {}



PLACE_ALIASES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'place_aliases.json'
)

PLACE_ALIASES_CACHE = {}


def place_aliases():
    """{dropped id: kept id} for index rows that describe the same place."""
    if 'map' in PLACE_ALIASES_CACHE:

        return PLACE_ALIASES_CACHE['map']

    try:

        with open(PLACE_ALIASES_FILE, encoding='utf-8') as handle:

            aliases = json.load(handle).get('aliases') or {}

    except Exception:

        aliases = {}

    PLACE_ALIASES_CACHE['map'] = aliases

    return aliases


def canonical_place_id(place_id):
    """The id a merged row is read through."""
    return place_aliases().get(str(place_id or '').strip(), str(place_id or '').strip())


def place_id_family(place_id):
    """A place id plus every merged id that now resolves to it."""
    canonical = canonical_place_id(place_id)

    family = [canonical]

    for dropped, kept in place_aliases().items():

        if kept == canonical and dropped not in family:

            family.append(dropped)

    return family



OFFICIAL_PLACES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'official_places_added.json'
)

OFFICIAL_PLACES_CACHE = {}


def official_extra_places():
    """Official places the dataset was missing, read once."""
    if 'rows' in OFFICIAL_PLACES_CACHE:

        return OFFICIAL_PLACES_CACHE['rows']

    try:

        with open(OFFICIAL_PLACES_FILE, encoding='utf-8') as handle:

            rows = json.load(handle).get('places') or []

    except Exception:

        rows = []

    OFFICIAL_PLACES_CACHE['rows'] = rows

    return rows



def places_index():
    """The index, read once and kept. Raises if the file is not there."""

    global _places_index

    if _places_index is not None:

        return _places_index

    with _places_index_lock:

        if _places_index is not None:

            return _places_index

        try:

            with open(PLACES_INDEX_FILE, encoding='utf-8') as handle:

                data = json.load(handle)

        except (OSError, ValueError) as exc:

            raise PlacesIndexMissing(str(exc))

        # Places the official ministry list has and this dataset did not are
        # merged in here, so they are real rows on the site: searchable, with a
        # page, a source and a price that carries the day it was read.
        data['places'] = list(data.get('places', [])) + official_extra_places()

        data['_by_governorate'] = {}

        data['_by_id'] = {}

        for place in data.get('places', []):

            data['_by_governorate'].setdefault(
                place.get('governorate'), []
            ).append(place)

            fix = place_corrections().get(place.get('id')) or {}

            for field, value in fix.items():

                if field != 'note':

                    place[field] = value

            data['_by_id'][place.get('id')] = place

        data['_governorate_by_key'] = {}

        for row in data.get('governorates', []):

            data['_governorate_by_key'][row['key'].upper()] = row
            data['_governorate_by_key'][row['name_en'].lower()] = row
            data['_governorate_by_key'][row['name_ar']] = row

        outside = data.get('outside') or {}

        if outside:

            # The outside group is the only row whose `places` is not one layer:
            # the index stores its whole count there. Normalise it here so both
            # endpoints read the same keys as a governorate row.
            outside['total'] = outside.get('places', 0)
            outside['places'] = outside.get('layer_places', outside.get('places', 0))

            data['_governorate_by_key'][outside['key']] = outside
            data['_governorate_by_key'][outside['name_en'].lower()] = outside
            data['_governorate_by_key'][outside['name_ar']] = outside

        _places_index = data

    return _places_index


# Arabic is typed with and without its marks, and with the alef written five
# ways, so the search folds those together before it compares. It folds only
# for the comparison: the place itself is always returned as the dataset has it.
ARABIC_MARKS = re.compile(r'[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]')
ARABIC_FOLD = str.maketrans({
    'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا',
    'ى': 'ي', 'ئ': 'ي', 'ؤ': 'و', 'ة': 'ه'
})


def fold_for_search(text):
    if not text:

        return ''

    text = ARABIC_MARKS.sub('', str(text))

    return text.translate(ARABIC_FOLD).lower().strip()


def places_error(message, status=400, field=None):
    body = {"ok": False, "error": message}

    if field:

        body['field'] = field

    return jsonify(body), status


PLACE_PHOTOS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'place_photos.json'
)

PLACE_DESCRIPTIONS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'place_descriptions.json'
)

PLACE_EXTRAS_CACHE = {}


OPENING_HOURS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'opening_hours.json'
)

OPENING_HOURS_CACHE = {}

# Egypt's clock, not the reader's: the ministry publishes Cairo times, so
# "open now" is answered in Cairo whatever device is asking.
try:

    CAIRO_TZ = ZoneInfo('Africa/Cairo')

except Exception:

    CAIRO_TZ = None

DAY_NAMES_AR = {
    'Monday': 'الاثنين', 'Tuesday': 'الثلاثاء', 'Wednesday': 'الأربعاء',
    'Thursday': 'الخميس', 'Friday': 'الجمعة', 'Saturday': 'السبت',
    'Sunday': 'الأحد'
}


def opening_hours_all():
    """The published hours, per place id, as the ministry page gave them."""
    if 'hours' in OPENING_HOURS_CACHE:

        return OPENING_HOURS_CACHE['hours']

    try:

        with open(OPENING_HOURS_FILE, encoding='utf-8') as handle:

            OPENING_HOURS_CACHE['hours'] = json.load(handle) or {}

    except Exception:

        OPENING_HOURS_CACHE['hours'] = {}

    return OPENING_HOURS_CACHE['hours']


def clock_minutes(value):
    """'06:00 AM' as minutes past midnight, or None when it is not that shape."""
    found = re.match(r'^\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])\s*$', str(value or ''))

    if not found:

        return None

    hour = int(found.group(1))
    minute = int(found.group(2))
    half = found.group(3).upper()

    if hour < 1 or hour > 12 or minute > 59:

        return None

    if half == 'AM':

        hour = 0 if hour == 12 else hour

    else:

        hour = 12 if hour == 12 else hour + 12

    return hour * 60 + minute


def hours_now(block):
    """Open or closed this minute in Cairo, from the published table alone.

    Nothing is inferred: a day the page leaves out, a closed day, or a time that
    is not a clock reading gives no state at all, and the page shows the
    published text instead of an answer it cannot support.
    """
    if not block or not block.get('days') or CAIRO_TZ is None:

        return None

    try:

        moment = datetime.now(CAIRO_TZ)

    except Exception:

        return None

    today = moment.strftime('%A')

    row = None

    for day in block.get('days') or []:

        if day.get('day') == today:

            row = day
            break

    if not row:

        return None

    checked = moment.strftime('%Y-%m-%d %H:%M')

    if row.get('closed'):

        return {
            'state': 'closed',
            'day': today,
            'day_ar': DAY_NAMES_AR.get(today),
            'text': row.get('text'),
            'checked_at': checked,
            'timezone': 'Africa/Cairo'
        }

    start = clock_minutes(row.get('from'))
    end = clock_minutes(row.get('to'))

    if start is None or end is None or start == end:

        return None

    current = moment.hour * 60 + moment.minute

    if end > start:

        is_open = start <= current < end

    else:

        # A window that ends after midnight.
        is_open = current >= start or current < end

    return {
        'state': 'open' if is_open else 'closed',
        'day': today,
        'day_ar': DAY_NAMES_AR.get(today),
        'from': row.get('from'),
        'to': row.get('to'),
        'text': row.get('text'),
        'checked_at': checked,
        'timezone': 'Africa/Cairo'
    }


def place_hours_block(place_id):
    """The published opening hours for one place, with their source."""
    row = opening_hours_all().get(str(place_id or ''))

    if not row:

        return None

    # The published block sometimes carries escaped ampersands from the page's
    # own markup. They are decoded here so a reader sees "&", not "&amp;".
    def plain(value):

        return html.unescape(str(value)) if value not in (None, '') else value

    days = []

    for day in row.get('days') or []:

        days.append({
            'day': day.get('day'),
            'from': day.get('from'),
            'to': day.get('to'),
            'closed': bool(day.get('closed')),
            'text': plain(day.get('text')),
        })

    block = {
        'days': days,
        'lines': [plain(line) for line in (row.get('lines') or [])],
        'notes': [
            {'title': plain(note.get('title')), 'text': plain(note.get('text'))}
            for note in (row.get('notes') or [])
        ],
        'source': row.get('source'),
        'read_on': row.get('read_on'),
        'status': row.get('status'),
        'sources': [str(u) for u in (row.get('sources') or []) if u],
        'note_ar': row.get('note_ar'),
    }

    # A row the source contradicts, or one whose published time is not a
    # clock reading, gets no open/closed badge at all: the page says the
    # hours are unconfirmed instead of answering from a figure it cannot
    # stand behind.
    if (row.get('status') or '') in ('unconfirmed', 'conflicting'):

        block['now'] = None

    else:

        block['now'] = hours_now(block)

    return block


def place_extras():
    """The reviewed photo and the longer description, per place id."""
    if 'photos' in PLACE_EXTRAS_CACHE:

        return PLACE_EXTRAS_CACHE

    photos = {}
    descriptions = {}

    try:

        with open(PLACE_PHOTOS_FILE, encoding='utf-8') as handle:

            for row in (json.load(handle).get('places') or []):

                photos[str(row.get('place_id') or '')] = row

    except Exception:

        photos = {}

    try:

        with open(PLACE_DESCRIPTIONS_FILE, encoding='utf-8') as handle:

            for row in (json.load(handle).get('places') or []):

                key = str(row.get('place_id') or '')

                if row.get('description_ar_2lines') or row.get('description_en_2lines'):

                    descriptions[key] = {
                        'ar': row.get('description_ar_2lines') or '',
                        'en': row.get('description_en_2lines') or '',
                    }

    except Exception:

        descriptions = {}

    PLACE_EXTRAS_CACHE['photos'] = photos
    PLACE_EXTRAS_CACHE['descriptions'] = descriptions

    return PLACE_EXTRAS_CACHE


def place_photo_block(place_id):
    """What a page shows under the image: the author, the licence, its link."""
    row = (place_extras().get('photos') or {}).get(str(place_id or ''))

    if not row:

        return None

    return {
        'page': row.get('page'),
        'card': row.get('card'),
        'author': row.get('author'),
        'license': row.get('license'),
        'license_url': row.get('license_url'),
        'attribution': row.get('attribution'),
        'commons_page': row.get('commons_page'),
        'date_original': row.get('date_original'),
    }



GENERIC_DESCRIPTION = re.compile(
    r'^(town|city|village|human settlement|archaeological site|museum|tourist attraction|'
    r'building|mosque|church|temple|pyramid|island|fortification|historic site|marketplace|'
    r'street|park|monastery|palace|bridge|dam|lake|oasis|beach)\s+in\s+egypt\.?$',
    re.IGNORECASE
)


def readable_description(place):
    """The index one-liner is dropped when it says nothing: 'town in Egypt' is not a description."""
    text = str(place.get('description') or '').strip()

    if not text:

        return ''

    if GENERIC_DESCRIPTION.match(text):

        return ''

    return text



def places_public(place):
    """The place as the answer shows it. Nothing is added that is not held."""

    return {
        "id": place.get('id'),
        "name": place.get('name'),
        "name_ar": place.get('name_ar') or '',
        "category": place.get('category'),
        "layer": place.get('layer') or 'places',
        "type": place.get('type'),
        "also_types": place.get('also_types') or [],
        "type_source": place.get('type_source'),
        "offshore": bool(place.get('offshore')),
        "governorate": place.get('governorate'),
        "nearest_governorate": place.get('nearest_governorate'),
        "boundary_attached": bool(place.get('boundary_attached')),
        "lat": place.get('lat'),
        "lon": place.get('lon'),
        "nearest_city": place.get('nearest_city'),
        "nearest_city_ar": place.get('nearest_city_ar') or '',
        "nearest_city_km": place.get('nearest_city_km'),
        "boundary_km": place.get('boundary_km'),
        "source": place.get('source'),
        "source_id": place.get('source_id'),
        "license": place.get('license'),
        "verification": place.get('verification'),
        "description": readable_description(place),
        "description_ar": ((place_extras().get('descriptions') or {}).get(str(place.get('id') or '')) or {}).get('ar'),
        "description_en": ((place_extras().get('descriptions') or {}).get(str(place.get('id') or '')) or {}).get('en'),
        "photo": place_photo_block(place.get('id')),
        "price": place.get('price')
    }


# The planner keeps its own priced list (data/priced_sites.json): 56 sites with
# the foreign-adult ticket price and the page it was read from. The places index
# carries a price for 44 rows, and the two do not overlap completely -- Karnak
# has a planner price and no index price. A place page shows whichever the
# platform actually holds, and says where it came from.
PRICED_SITES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'priced_sites.json'
)


# The official list, read from the ministry's own pages on 2026-12-12. It carries
# an Egyptian and a foreigner price separately, plus a student price, which is
# never shown as an adult price. A row is attached to a place only when exactly
# one place carries that name; everything else waits in price_review_candidates.
OFFICIAL_PRICES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'official_ticket_prices.json'
)

OFFICIAL_PRICES_CACHE = {}


def official_prices():
    """The official rows, indexed by place id and by planner key."""
    if 'by_place' in OFFICIAL_PRICES_CACHE:

        return OFFICIAL_PRICES_CACHE

    by_place = {}
    by_key = {}

    try:

        with open(OFFICIAL_PRICES_FILE, encoding='utf-8') as handle:

            detail = json.load(handle)

        rows = detail.get('rows') or []

    except Exception:

        rows = []

    for row in rows:

        for place_id in (row.get('place_ids') or []):

            by_place[place_id] = row

        if row.get('planner_key'):

            by_key[row['planner_key']] = row

    OFFICIAL_PRICES_CACHE['by_place'] = by_place
    OFFICIAL_PRICES_CACHE['by_key'] = by_key

    return OFFICIAL_PRICES_CACHE


def official_price_block(row):
    """One official row as a place page reads it."""
    free = bool(row.get('free_entry_stated'))

    return {
        'currency': row.get('foreigner_currency') or row.get('egyptian_currency') or 'EGP',
        'egyptian_adult': row.get('egyptian_adult'),
        'egyptian_student': row.get('egyptian_student'),
        'foreigner_adult': row.get('foreigner_adult'),
        'foreigner_student': row.get('foreigner_student'),
        'free_entry': free,
        'note_ar': row.get('price_note'),
        'source': row.get('source_url'),
        'source_ar': row.get('source_ar_url'),
        'snapshot_at': (row.get('read_at_utc') or '')[:10],
        'official': True,
        # The single figure older callers read: the foreigner adult ticket,
        # which is what the price layer carried before there were two.
        'egp': row.get('foreigner_adult') if row.get('foreigner_adult') is not None else row.get('egyptian_adult'),
    }

PRICED_SITES_CACHE = {}

PLANNER_PRICE_MATCH_KM = 0.25


def priced_sites():
    """The planner's priced sites, read once."""
    if 'rows' in PRICED_SITES_CACHE:

        return PRICED_SITES_CACHE['rows']

    rows = []

    try:

        with open(PRICED_SITES_FILE, encoding='utf-8') as handle:

            detail = json.load(handle)

        rows = detail.get('sites') or []
        PRICED_SITES_CACHE['snapshot_at'] = detail.get('snapshot_at')


    except Exception:

        rows = []

    PRICED_SITES_CACHE['cities'] = detail.get('cities') if 'detail' in dir() else []
    PRICED_SITES_CACHE['rows'] = rows

    return rows


def planner_price_for(place):
    """The planner's priced row for this place, by an exact name only.

    A near name is not the same place: a ticket price attached to the wrong
    temple is worse than no price, so a row is used only when the name matches
    exactly after folding case, diacritics and the hamza forms, in either
    language.
    """
    def fold(value):
        text = str(value or '').strip().lower()

        for pair in (('أ', 'ا'), ('إ', 'ا'), ('آ', 'ا'), ('ى', 'ي'), ('ة', 'ه')):

            text = text.replace(pair[0], pair[1])

        return ' '.join(text.split())

    names = {fold(place.get('name')), fold(place.get('name_ar'))} - {''}

    if not names:

        return None

    for row in priced_sites():

        if not row.get('price_egp') or row.get('price_withheld'):

            continue

        if {fold(row.get('name_en')), fold(row.get('name_ar'))} & names:

            return row

    return None



PRICE_WITHHELD_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'price_withheld.json'
)

PRICE_WITHHELD_CACHE = {}


def price_withheld():
    """Places whose only figure came from a retired source: shown as unknown."""
    if 'names' in PRICE_WITHHELD_CACHE:

        return PRICE_WITHHELD_CACHE

    names = set()
    detail = {}

    try:

        with open(PRICE_WITHHELD_FILE, encoding='utf-8') as handle:

            detail = json.load(handle)

        for name in (detail.get('names') or []):

            folded = fold_for_search(name)

            if folded:

                names.add(folded)

    except Exception:

        names = set()

    PRICE_WITHHELD_CACHE['names'] = names
    PRICE_WITHHELD_CACHE['reason_ar'] = detail.get('reason_ar') or ''
    PRICE_WITHHELD_CACHE['reason_en'] = detail.get('reason_en') or ''

    return PRICE_WITHHELD_CACHE


def price_is_withheld(place, row=None):
    """A price is only shown when an official page or the index answers for it."""
    names = price_withheld().get('names') or set()

    for value in (place.get('name_en') if place else None,
                  place.get('name') if place else None,
                  row.get('name_en') if row else None,
                  row.get('name_ar') if row else None):

        if value and fold_for_search(value) in names:

            return True

    return False


def withheld_price_block():
    return {
        'egp': None,
        'currency': 'EGP',
        'note_ar': price_withheld().get('reason_ar'),
        'note_en': price_withheld().get('reason_en'),
        'source': None,
        'snapshot_at': None,
        'withheld': True,
        'official': False,
    }



def place_price_block(place):
    """The price to show: the official row first, then the index, then the planner."""
    if price_is_withheld(place):

        return withheld_price_block(), 'withheld'
    official = (official_prices()['by_place'] or {}).get(str(place.get('id') or ''))

    if official:

        return official_price_block(official), 'official'

    price = place.get('price')

    if price:

        return price, 'index'

    row = planner_price_for(place)

    if not row:

        return None, None

    return {
        'egp': row.get('price_egp'),
        'currency': row.get('price_currency') or 'EGP',
        'note_ar': row.get('price_note_ar'),
        'source': row.get('source'),
        'snapshot_at': row.get('snapshot_at') or PRICED_SITES_CACHE.get('snapshot_at'),
        'record': row.get('price_record'),
        'egyptian_adult': row.get('price_egyptian_adult'),
        'foreigner_adult': row.get('price_egp'),
        'free_entry': bool(row.get('free_entry_stated')),
    }, 'planner'



def places_dataset_summary(index):

    dataset = index.get('dataset') or {}

    counts = index.get('counts') or {}

    return {
        "places": dataset.get('records'),
        "built_at": index.get('built_at'),
        "source": dataset.get('repo'),
        "tag": dataset.get('tag'),
        "layers": {
            "places": counts.get('layer_places'),
            "natural": counts.get('layer_natural')
        },
        "governorate_boundaries": (index.get('boundaries') or {}).get('name'),
        "note": index.get('type_note')
    }


def place_by_id(place_id):
    """The place row for an id the review form sent, or None.

    A review has to point at a place that exists. The answer comes from the
    same index every other places route reads, so the picker cannot invent a
    place the site does not hold.
    """
    wanted = (place_id or '').strip()

    wanted = canonical_place_id(wanted)

    if not wanted:

        return None

    try:

        index = places_index()

    except PlacesIndexMissing:

        return None

    return (index.get('_by_id') or {}).get(canonical_place_id(wanted))


# Where the tourism rows came from, counted. A dataset is only as trustworthy
# as the provenance it can show, so this route answers the question a reader
# of a place page asks next: who says so, and has anyone checked it.
# Weather is the one live fact a traveller checks before leaving the hotel, and
# it needs no account: Open-Meteo serves a forecast for any coordinate without
# a key. The codes are the WMO ones, so the page can name the sky in Arabic or
# English instead of printing a number nobody can read.
OPEN_METEO_URL = 'https://api.open-meteo.com/v1/forecast'

OPEN_METEO_TIMEOUT = 8

WEATHER_DAYS = 5

WEATHER_TEXT = {
    0: ('Clear sky', 'سماء صافية'),
    1: ('Mostly clear', 'صافي غالباً'),
    2: ('Partly cloudy', 'غيوم متفرقة'),
    3: ('Overcast', 'غائم'),
    45: ('Fog', 'شبورة'),
    48: ('Freezing fog', 'شبورة متجمدة'),
    51: ('Light drizzle', 'رذاذ خفيف'),
    53: ('Drizzle', 'رذاذ'),
    55: ('Heavy drizzle', 'رذاذ كثيف'),
    61: ('Light rain', 'مطر خفيف'),
    63: ('Rain', 'مطر'),
    65: ('Heavy rain', 'مطر غزير'),
    71: ('Light snow', 'ثلج خفيف'),
    73: ('Snow', 'ثلج'),
    75: ('Heavy snow', 'ثلج كثيف'),
    80: ('Rain showers', 'زخات مطر'),
    81: ('Rain showers', 'زخات مطر'),
    82: ('Violent showers', 'زخات عنيفة'),
    95: ('Thunderstorm', 'عاصفة رعدية'),
    96: ('Thunderstorm with hail', 'عاصفة رعدية بحبيبات برد'),
    99: ('Thunderstorm with hail', 'عاصفة رعدية بحبيبات برد'),
}


def weather_text(code):
    """(english, arabic) for a WMO weather code."""
    try:

        return WEATHER_TEXT.get(int(code), ('Unknown', 'غير معروف'))

    except (TypeError, ValueError):

        return ('Unknown', 'غير معروف')


def open_meteo_forecast(lat, lon):
    """Current conditions and a few days ahead for one coordinate."""
    try:

        answer = requests.get(
            OPEN_METEO_URL,
            params={
                'latitude': lat,
                'longitude': lon,
                'current': 'temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m',
                'daily': 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max',
                'timezone': 'auto',
                'forecast_days': WEATHER_DAYS,
            },
            timeout=OPEN_METEO_TIMEOUT
        )

        if answer.status_code != 200:

            return None

        return answer.json()

    except Exception:

        return None



@app.route('/api/places/sources', methods=['GET'])
def places_sources_public():
    try:

        index = places_index()

    except PlacesIndexMissing:

        return jsonify({'status': 'error', 'message': 'places index missing'}), 503

    by_id = index.get('_by_id') or {}

    sources = {}
    verification = {}
    priced = 0
    priced_any = 0

    for row in by_id.values():

        name = str(row.get('source') or 'unknown')

        bucket = sources.setdefault(name, {'source': name, 'places': 0, 'licenses': {}})

        bucket['places'] += 1

        licence = str(row.get('license') or 'unknown')

        bucket['licenses'][licence] = bucket['licenses'].get(licence, 0) + 1

        state = str(row.get('verification') or 'unverified').lower()

        verification[state] = verification.get(state, 0) + 1

        if row.get('price'):

            priced += 1

        # Whether any layer can answer the price question for this place.
        if place_price_block(row)[0]:

            priced_any += 1

    ordered = sorted(sources.values(), key=lambda item: item['places'], reverse=True)

    # How much of the dataset can answer "how much is the ticket?" with a page
    # behind the number. The official list is counted by place, not by row.
    official_map = official_prices()['by_place']
    official_places = sum(1 for place_id in by_id if place_id in official_map)
    official_free = sum(
        1 for place_id in by_id
        if (official_map.get(place_id) or {}).get('free_entry_stated')
    )

    return jsonify({
        'status': 'success',
        'places': len(by_id),
        'with_price': priced,
        'with_price_any_layer': priced_any,
        'with_official_price': official_places,
        'with_official_free_entry': official_free,
        'official_rows': len(official_map),
        'verification': verification,
        'sources': ordered,
        'note': (
            'Counts are the index as built; a place is unverified unless its row',
            'says otherwise, and a price is shown only where a source and the day',
            'it was read are both stored.',
        ),
    }), 200



@app.route('/api/places/search', methods=['GET'])
def places_search_public():
    """Name search across the whole index, for the review picker.

    The governorate listing answers one governorate at a time, which is right
    for browsing and wrong for "which place is this review about". This looks
    at every record by its English or Arabic name and answers the short list
    the picker shows.
    """
    try:

        query = (request.args.get('q') or request.args.get('query') or '').strip()

        if len(query) < 2:

            return jsonify({"status": "success", "count": 0, "places": []}), 200

        try:

            limit = int(request.args.get('limit') or 8)

        except (TypeError, ValueError):

            limit = 8

        limit = max(1, min(limit, 20))

        index = places_index()
        wanted = fold_for_search(query)
        named = []
        near = []

        for place in index.get('places', []):

            name = fold_for_search(place.get('name'))
            name_ar = fold_for_search(place.get('name_ar'))

            if wanted in name or (name_ar and wanted in name_ar):

                named.append(place)
                continue

            if len(wanted) >= 3:

                city = fold_for_search(place.get('nearest_city'))
                city_ar = fold_for_search(place.get('nearest_city_ar'))

                if wanted in city or (city_ar and wanted in city_ar):

                    near.append(place)

        named.sort(key=lambda p: (0 if fold_for_search(p.get('name')).startswith(wanted) else 1, fold_for_search(p.get('name_ar')) or fold_for_search(p.get('name'))))
        near.sort(key=lambda p: fold_for_search(p.get('name_ar')) or fold_for_search(p.get('name')))

        rows = (named + near)[:limit]

        return jsonify({
            "status": "success",
            "count": len(rows),
            "places": [{
                "id": place.get('id'),
                "name": place.get('name'),
                "name_ar": place.get('name_ar') or '',
                "governorate": place.get('governorate'),
                "nearest_city": place.get('nearest_city') or '',
                "nearest_city_ar": place.get('nearest_city_ar') or ''
            } for place in rows]
        }), 200

    except PlacesIndexMissing:

        return jsonify({
            "status": "error",
            "message": "The places dataset is not loaded.",
            "code": "places_unavailable"
        }), 503

    except Exception as e:

        return server_error(e)


@app.route('/api/me/suggestions', methods=['GET'])
def my_suggestions():
    """Places to look at next, taken from the cities of the traveller's own plans.

    Nothing is guessed about taste: the basis is the trips this account saved, and
    a place already in one of those trips is not suggested back.
    """
    try:

        me = actor_username()

        if not me:

            return jsonify({"status": "error", "message": "Sign in first.", "code": "auth_required"}), 401

        plans = list(mongo.db.community_plans.find({"owner": me}).sort([("updated_at", -1)]).limit(10))

        cities = []
        seen_places = set()

        for plan in plans:

            body = plan.get('plan')
            request_body = plan.get('request')

            for value in (body, request_body):

                if isinstance(value, str):

                    try:

                        value = json.loads(value)

                    except Exception:

                        value = {}

                if not isinstance(value, dict):

                    continue

                for key in ('city_name_en', 'city', 'city_en'):

                    name = str(value.get(key) or '').strip()

                    if name and name.lower() not in [c.lower() for c in cities]:

                        cities.append(name)

                for day in (value.get('plan') or []):

                    for stop in (day.get('stops') or []):

                        if stop.get('id'):

                            seen_places.add(str(stop.get('id')))

        index = places_index()

        # A saved interest is one of the index's own type keys, so it is matched
        # against the categories the index groups under that type. Nothing is
        # inferred from words the traveller wrote.
        viewer = getattr(g, 'current_user', None) or {}
        interests = [str(value) for value in (viewer.get('interests') or []) if value]
        interest_categories = set()

        for group in (index.get('types') or []):

            if str(group.get('key') or '') in interests:

                for category in (group.get('categories') or []):

                    interest_categories.add(str(category))

        def is_interest(row):

            return (
                str(row.get('category') or '') in interest_categories
                or str(row.get('type') or '') in interests
            )

        if not cities and not interests:

            return jsonify({"status": "success", "basis": "none", "cities": [], "count": 0, "places": []}), 200

        wanted = {c.lower() for c in cities}
        rows = []

        for place in (index.get('places') or []):

            city = str(place.get('nearest_city') or '').strip().lower()

            # With no saved trip there is no city to stay inside, so the
            # interests carry the suggestion on their own.
            if wanted and city not in wanted:

                continue

            if not wanted and not is_interest(place):

                continue

            if str(place.get('id')) in seen_places:

                continue

            rows.append(place)

        # A tomb numbered KV38 is a fact, not a suggestion. Places with a picture
        # and an official price are the ones a visitor can act on, so they come
        # first; the rest still appear rather than being dropped.
        extras = place_extras()
        photos = extras.get('photos') or {}
        priced = official_prices()['by_place'] or {}

        def rank(row):

            score = 0

            if str(row.get('id')) in photos:

                score += 2

            if str(row.get('id')) in priced:

                score += 1

            if is_interest(row):

                score += 3

            return (-score, str(row.get('name') or ''))

        rows.sort(key=rank)
        rows = rows[:6]

        return jsonify({
            "status": "success",
            "basis": "saved_trips_and_interests" if (cities and interests) else ("interests" if interests else "saved_trips"),
            "cities": cities[:5],
            "count": len(rows),
            "places": [
                dict(
                    places_public(row),
                    matched_interest=is_interest(row),
                    reason_ar=(
                        'من اهتماماتك ومن مدن رحلاتك المحفوظة' if is_interest(row) and cities
                        else 'من اهتماماتك اللي اخترتها' if is_interest(row)
                        else 'من مدن رحلاتك المحفوظة'
                    ),
                    reason_en=(
                        'from your interests and the cities of your saved trips' if is_interest(row) and cities
                        else 'from the interests you picked' if is_interest(row)
                        else 'from the cities of your saved trips'
                    )
                )
                for row in rows
            ]
        }), 200

    except Exception as e:

        return server_error(e)



@app.route('/api/emergency-numbers', methods=['GET'])
def emergency_numbers():
    """The official emergency numbers, each with the page it came from.

    Nothing here is written from memory: every row carries the source page, the
    sentence it was read from and the day it was read. A number the official
    pages did not publish is absent rather than guessed.
    """
    try:

        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               'data', 'emergency_numbers.json'), encoding='utf-8') as handle:

            data = json.load(handle)

    except Exception:

        return jsonify({"status": "error", "message": "The numbers are not available."}), 503

    return jsonify({"status": "success", **data}), 200


@app.route('/api/places/governorates', methods=['GET'])
def places_governorates():
    """Every governorate with how many places it holds, plus the outside group."""

    try:

        index = places_index()

    except PlacesIndexMissing:

        return places_error(
            'The places index is not built on this deployment.',
            503
        )

    rows = []

    for row in index.get('governorates', []):

        rows.append({
            "key": row['key'],
            "name_ar": row['name_ar'],
            "name_en": row['name_en'],
            "places": row['places'],
            "natural": row.get('natural', 0),
            "total": row.get('total', row['places']),
            "attached": row.get('attached', 0),
            "outside": False
        })

    outside = index.get('outside') or {}

    if outside:

        rows.append({
            "key": outside['key'],
            "name_ar": outside['name_ar'],
            "name_en": outside['name_en'],
            "places": outside.get('places', 0),
            "natural": outside.get('natural', 0),
            "total": outside.get('total', outside.get('places', 0)),
            "attached": outside.get('attached', 0),
            "offshore": outside.get('offshore', 0),
            "outside": True,
            "note_ar": outside.get('note_ar')
        })

    return jsonify({
        "ok": True,
        "count": len(rows),
        "total_places": (index.get('counts') or {}).get('places'),
        "total_natural": (index.get('counts') or {}).get('layer_natural'),
        "total_offshore": (index.get('counts') or {}).get('offshore'),
        "governorates": rows,
        "dataset": places_dataset_summary(index)
    }), 200


@app.route('/api/places/types', methods=['GET'])
def places_types():
    """The tourism types the visitor can filter by, and where each one comes from."""

    try:

        index = places_index()

    except PlacesIndexMissing:

        return places_error(
            'The places index is not built on this deployment.',
            503
        )

    return jsonify({
        "ok": True,
        "count": len(index.get('types') or []),
        "types": index.get('types') or [],
        "categories": index.get('categories') or {},
        "note": index.get('type_note')
    }), 200


@app.route('/api/places', methods=['GET'])
def places_list():
    """The places of one governorate, filtered, searched and paged.

    The governorate is required: it is the first cut, and every place recorded
    in it comes back, whatever its type or its layer. `counts` answers how many
    places the governorate holds per layer, per type, per original category and
    per nearest city, so a filter can show what is there before anyone narrows
    it. `layer=places` or `layer=natural` narrows to one of the two layers.
    """

    try:

        index = places_index()

    except PlacesIndexMissing:

        return places_error(
            'The places index is not built on this deployment.',
            503
        )

    wanted = (request.args.get('governorate') or '').strip()

    if not wanted:

        return places_error(
            'governorate is required: pick one from /api/places/governorates.',
            400,
            'governorate'
        )

    governorate = index['_governorate_by_key'].get(wanted) \
        or index['_governorate_by_key'].get(wanted.upper()) \
        or index['_governorate_by_key'].get(wanted.lower())

    if not governorate:

        return places_error(
            'Unknown governorate: %s. Use a key or a name from '
            '/api/places/governorates.' % wanted[:40],
            400,
            'governorate'
        )

    key = governorate['key']

    rows = index['_by_governorate'].get(key, [])

    wanted_types = [
        value.strip().lower()
        for value in (request.args.get('type') or '').split(',')
        if value.strip()
    ]

    wanted_categories = [
        value.strip().lower()
        for value in (request.args.get('category') or '').split(',')
        if value.strip()
    ]

    wanted_layers = [
        value.strip().lower()
        for value in (request.args.get('layer') or '').split(',')
        if value.strip()
    ]

    wanted_city = fold_for_search(request.args.get('city'))

    query = fold_for_search(request.args.get('q'))

    known_types = {row['key'] for row in index.get('types') or []}

    unknown_types = [value for value in wanted_types if value not in known_types]

    if unknown_types:

        return places_error(
            'Unknown type: %s. Use a key from /api/places/types.'
            % ', '.join(unknown_types)[:80],
            400,
            'type'
        )

    unknown_layers = [
        value for value in wanted_layers if value not in ('places', 'natural')
    ]

    if unknown_layers:

        return places_error(
            'Unknown layer: %s. Use places or natural.'
            % ', '.join(unknown_layers)[:80],
            400,
            'layer'
        )

    # The search runs first, and the counts below describe what it found, so a
    # filter never offers a number the list cannot show.
    if query:

        searched = []

        for place in rows:

            haystack = ' '.join((
                fold_for_search(place.get('name')),
                fold_for_search(place.get('name_ar')),
                fold_for_search(place.get('description')),
                fold_for_search(place.get('nearest_city')),
                fold_for_search(place.get('nearest_city_ar'))
            ))

            if query in haystack:

                searched.append(place)

        rows = searched

    counts_types = {}

    counts_layers = {}

    counts_categories = {}

    counts_cities = {}

    counts_offshore = 0

    counts_attached = 0

    for place in rows:

        layer = place.get('layer') or 'places'

        counts_layers[layer] = counts_layers.get(layer, 0) + 1

        if place.get('offshore'):

            counts_offshore += 1

        if place.get('boundary_attached'):

            counts_attached += 1

        for name in [place.get('type')] + list(place.get('also_types') or []):

            if name:

                counts_types[name] = counts_types.get(name, 0) + 1

        category = place.get('category')

        if category:

            counts_categories[category] = counts_categories.get(category, 0) + 1

        city = place.get('nearest_city')

        if city:

            counts_cities[city] = counts_cities.get(city, 0) + 1

    selected = []

    for place in rows:

        if wanted_types:

            held = {place.get('type')} | set(place.get('also_types') or [])

            if not held & set(wanted_types):

                continue

        if wanted_categories and (place.get('category') or '').lower() not in wanted_categories:

            continue

        if wanted_layers and (place.get('layer') or 'places') not in wanted_layers:

            continue

        if wanted_city:

            city_name = fold_for_search(place.get('nearest_city'))
            city_arabic = fold_for_search(place.get('nearest_city_ar'))

            if wanted_city not in (city_name, city_arabic):

                continue

        selected.append(place)

    # A list that follows the import order reads as random. Places whose own
    # name answers the search come first, then the places that carry an Arabic
    # name, then the alphabet - so the page a visitor sees is the same page on
    # every request, and the Arabic ones are not buried under the English ones.
    def place_order(place):
        name = fold_for_search(place.get('name'))
        name_ar = fold_for_search(place.get('name_ar'))
        if query:
            named = 0 if (query in name or query in name_ar) else 1
        else:
            named = 0
        return (named, 0 if name_ar else 1, name_ar or name, place.get('id') or '')

    selected.sort(key=place_order)

    total = len(selected)

    try:

        per_page = int(request.args.get('per_page') or PLACES_PER_PAGE_DEFAULT)

    except (TypeError, ValueError):

        return places_error('per_page must be a number.', 400, 'per_page')

    if per_page < 1:

        return places_error('per_page must be at least 1.', 400, 'per_page')

    capped = per_page > PLACES_PER_PAGE_MAX

    if capped:

        per_page = PLACES_PER_PAGE_MAX

    try:

        page = int(request.args.get('page') or 1)

    except (TypeError, ValueError):

        return places_error('page must be a number.', 400, 'page')

    if page < 1:

        return places_error('page must be at least 1.', 400, 'page')

    pages = (total + per_page - 1) // per_page if per_page else 0

    start = (page - 1) * per_page

    window = selected[start:start + per_page]

    cities = [
        {
            "name": name,
            "places": count
        }
        for name, count in sorted(counts_cities.items(), key=lambda row: (-row[1], row[0]))
    ]

    body = {
        "ok": True,
        "governorate": {
            "key": key,
            "name_ar": governorate.get('name_ar'),
            "name_en": governorate.get('name_en'),
            "outside": key == 'outside',
            "places": governorate.get('places'),
            "natural": governorate.get('natural'),
            "total": governorate.get('total', governorate.get('places')),
            "attached": governorate.get('attached', 0),
            "note_ar": governorate.get('note_ar')
        },
        "filters": {
            "type": wanted_types,
            "category": wanted_categories,
            "layer": wanted_layers,
            "city": request.args.get('city') or '',
            "q": request.args.get('q') or ''
        },
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": pages,
        "per_page_capped": capped,
        "counts": {
            "in_governorate": len(index['_by_governorate'].get(key, [])),
            "after_search": len(rows),
            "layers": counts_layers,
            "offshore": counts_offshore,
            "boundary_attached": counts_attached,
            "types": counts_types,
            "categories": counts_categories,
            "cities": cities
        },
        "dataset": places_dataset_summary(index),
        "places": [places_public(place) for place in window]
    }

    return jsonify(body), 200


@app.route('/api/places/<place_id>/community', methods=['GET'])
def place_community(place_id):
    """Community posts about one place, readable without an account.

    A place page is where someone decides whether to go; the conversation about
    it belongs there too. The full feed stays behind sign-in, so this answers for
    one place id and returns only what a post card shows.
    """
    try:

        place = place_by_id(place_id)

        if not place:

            return jsonify({
                "status": "error",
                "message": "No place with that id.",
                "code": "unknown_place"
            }), 404

        try:

            limit = int(request.args.get('limit') or 6)

        except (TypeError, ValueError):

            limit = 6

        limit = max(1, min(limit, 20))

        query = {
            "place_id": {"$in": place_id_family(place.get('id'))},
            "hidden": {"$ne": True},
        }

        rows = list(
            mongo.db.community_posts.find(query).sort('created_at', -1).limit(limit)
        )

        count = mongo.db.community_posts.count_documents(query)

        posts = []

        for row in rows:

            body = build_post_response(row)

            posts.append({
                "post_id": body.get('post_id'),
                "kind": body.get('kind') or 'post',
                "author": body.get('author'),
                "body": (body.get('body') or '')[:600],
                "rating": row.get('rating'),
                "created_at": body.get('created_at'),
                "likes": body.get('likes'),
                "comments": body.get('comments'),
            })

        return jsonify({
            "status": "success",
            "place": {
                "id": place.get('id'),
                "name": place.get('name'),
                "name_ar": place.get('name_ar') or ''
            },
            "count": count,
            "posts": posts
        }), 200

    except Exception as e:

        return server_error(e)



def review_card(row, me, place_id):
    """One review as the place page shows it: the words, the stars, the marks.

    A review card is decoration on top of the review itself, so a problem adding
    the marks must not take the review away with it.
    """
    card = build_post_response(row)

    try:

        me = str(me or '')

        votes = row.get('helpful') or []

        card['helpful_count'] = len(votes)
        card['helpful_mine'] = bool(me) and me in votes
        card['mine'] = bool(me) and row.get('username') == me
        card['visited_per_plan'] = reviewer_visited_per_plan(row.get('username'), place_id)

    except Exception:

        card.setdefault('helpful_count', 0)
        card.setdefault('helpful_mine', False)
        card.setdefault('mine', False)
        card.setdefault('visited_per_plan', False)

    return card


def optional_viewer():
    """Who is reading, when a valid token came with a public request.

    A place page answers visitors without an account, and a signed-in reader
    still needs to see which review is theirs. So the token is read here and a
    bad one is simply ignored instead of refused.
    """
    try:

        token, _source = request_token()

        payload = read_auth_token(token)

        if not payload:

            return ''

        user = get_user_by_id(payload.get('uid'))

        if not user:

            return ''

        if int(payload.get('ver', 0) or 0) != int(user.get('token_version', 0) or 0):

            return ''

        return user.get('username') or ''

    except Exception:

        return ''


def reviewer_visited_per_plan(username, place_id):
    """True when this account saved a plan that held this place and the trip is over.

    That is the only visit this platform can actually evidence: the plan is theirs,
    the dates are theirs, and the dates have passed. It is not proof of entry, so
    the page calls it what it is.
    """
    if not username or not place_id:

        return False

    try:

        for plan in mongo.db.community_plans.find({"owner": username}).limit(20):

            if plan_trip_summary(plan).get('status') != 'past':

                continue

            body = plan.get('plan')

            if isinstance(body, str):

                try:

                    body = json.loads(body)

                except Exception:

                    body = {}

            if not isinstance(body, dict):

                continue

            for day in (body.get('plan') or []):

                for stop in (day.get('stops') or []):

                    if str(stop.get('id') or '') == str(place_id):

                        return True

    except Exception:

        return False

    return False


@app.route('/api/places/<place_id>/reviews', methods=['GET'])
def place_reviews(place_id):
    """A place's reviews and its average, readable without an account.

    The community feed sits behind sign-in by design. This is the one read a
    visitor needs on a place page, so it answers for one place id and returns
    only what a review card shows.
    """
    try:

        place = place_by_id(place_id)

        if not place:

            return jsonify({
                "status": "error",
                "message": "No place with that id.",
                "code": "unknown_place"
            }), 404

        try:

            limit = int(request.args.get('limit') or 20)

        except (TypeError, ValueError):

            limit = 20

        limit = max(1, min(limit, 50))

        # Reading reviews needs no account; a signed-in reader still sees which
        # review is theirs and whether they already marked one helpful.
        me = optional_viewer()

        query = {
            "kind": "review",
            "place_id": {"$in": place_id_family(place.get('id'))},
            "hidden": {"$ne": True}
        }

        rows = list(
            mongo.db.community_posts.find(query).sort('created_at', -1).limit(limit)
        )

        count = mongo.db.community_posts.count_documents(query)

        average = None
        distribution = {str(star): 0 for star in range(1, 6)}

        for bucket in mongo.db.community_posts.aggregate([
            {"$match": query},
            {"$group": {"_id": "$rating", "n": {"$sum": 1}}}
        ]):

            star = bucket.get('_id')

            if isinstance(star, int) and 1 <= star <= 5:

                distribution[str(star)] = bucket.get('n') or 0

        if count:

            total = sum(star * n for star, n in ((int(k), v) for k, v in distribution.items()))

            average = round(total / float(count), 1)

        return jsonify({
            "status": "success",
            "place": {
                "id": place.get('id'),
                "name": place.get('name'),
                "name_ar": place.get('name_ar') or ''
            },
            "count": count,
            "average": average,
            "distribution": distribution,
            "reviews": [review_card(row, me, place.get('id')) for row in rows]
        }), 200

    except Exception as e:

        return server_error(e)


def place_distance_km(a, b):
    """Straight-line kilometres between two rows, from their own coordinates.

    The dataset carries a point per place and no road network, so this is the
    distance as the crow flies. It is labelled that way everywhere it shows:
    a road distance would be a different number and this is not one.
    """
    try:

        lat1 = float(a.get('lat'))
        lon1 = float(a.get('lon'))
        lat2 = float(b.get('lat'))
        lon2 = float(b.get('lon'))

    except (TypeError, ValueError):

        return None

    radius = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    h = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )

    return round(2 * radius * math.asin(min(1.0, math.sqrt(h))), 2)


@app.route('/api/places/<place_id>/qr.svg', methods=['GET'])
def place_qr(place_id):
    """A QR code that opens this place's page.

    Printed on a sign at the site or handed out at a desk, it opens the page the
    visitor is standing in front of. The code is drawn here, not fetched from a
    QR service: the URL of a place page is not something to hand to a third party.
    """
    try:

        place = place_by_id(place_id)

        if not place:

            return jsonify({
                "status": "error",
                "message": "No place with that id.",
                "code": "unknown_place"
            }), 404

        base = (os.environ.get('PUBLIC_SITE_URL') or request.args.get('base') or '').strip().rstrip('/')

        if not base:

            base = request.host_url.rstrip('/')

        target = base + '/destination.html?id=' + urllib.parse.quote(str(place.get('id') or place_id))

        try:

            import segno

        except Exception:

            return jsonify({
                "status": "error",
                "message": "QR codes are not available on this deployment.",
                "code": "qr_unavailable"
            }), 503

        code = segno.make(target, error='m')

        stream = io.BytesIO()
        code.save(stream, kind='svg', scale=6, border=2, dark='#0b0f19', light='#ffffff')
        svg = stream.getvalue().decode('utf-8')

        response = make_response(svg, 200)
        response.headers['Content-Type'] = 'image/svg+xml; charset=utf-8'
        response.headers['Cache-Control'] = 'public, max-age=86400'

        return response

    except Exception as e:

        return server_error(e)



@app.route('/api/places/<place_id>/guide', methods=['POST', 'OPTIONS'])
def place_guide(place_id):
    """An AI historical guide for one place, built on that place's own record.

    The model writes the history; the record supplies the facts it may rely on.
    Prices, opening hours and phone numbers are out of scope here: the site
    carries those from official pages, and a model guessing them is how a site
    ends up telling someone a ticket costs the wrong amount.
    """
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        place = place_by_id(place_id)

        if not place:

            return jsonify({
                "status": "error",
                "message": "No place with that id.",
                "code": "unknown_place"
            }), 404

        data = request.get_json(silent=True) or {}

        lang = 'ar' if str(data.get('lang') or '').lower().startswith('ar') else 'en'

        facts = {
            'name_en': place.get('name') or '',
            'name_ar': place.get('name_ar') or '',
            'type': place.get('type') or '',
            'governorate': place.get('governorate') or '',
            'nearest_city': place.get('nearest_city') or '',
            'description': (place.get('description') or '')[:600],
        }

        system = (
            "You are a historical guide for Egyptian heritage sites. Write in the "
            "language the reader asked for, in short paragraphs, without headings "
            "or lists. Say what kind of place it is, why places like it mattered, "
            "and what a visitor should look at. "
            "Hard rule: state no year, no century, no dynasty or reign, no pharaoh "
            "or person name, no measurement, no count and no price unless that exact "
            "fact appears in the record you were given. When the record does not "
            "carry it, describe it in general terms instead of supplying a figure: "
            "built over centuries by successive kings, not a century. Never state "
            "ticket prices, opening hours, phone numbers or booking links. Do not "
            "invent inscriptions or legends. A short honest guide is worth more "
            "than a detailed one that might be wrong."
        )

        ask = (
            ('اكتب دليل تاريخي قصير عن: ' if lang == 'ar' else 'Write a short historical guide to: ')
            + (facts['name_ar'] or facts['name_en'])
            + (' (' + facts['governorate'] + ')' if facts['governorate'] else '')
            + ('. ' + facts['description'] if facts['description'] else '')
        )

        body = {
            'messages': [
                {'role': 'system', 'content': system},
                {'role': 'user', 'content': ask},
            ],
            'max_tokens': 700,
            'temperature': 0.3,
        }

        response, model = llm_post(body, 'chat', 40)

        try:

            detail = response.json()

            text = str(detail['choices'][0]['message']['content'] or '').strip()

        except Exception:

            text = ''

        if not text:

            return jsonify({
                "status": "error",
                "message": "The guide could not be written right now.",
                "code": "guide_unavailable"
            }), 503

        return jsonify({
            "status": "success",
            "ai_generated": True,
            "model": model,
            "lang": lang,
            "guide": text,
            "facts": facts,
            "note_ar": "مكتوب بموديل ذكاء اصطناعي من بيانات المكان دي. مش مصدر تاريخي موثّق.",
            "note_en": "Written by an AI model from this place's own record. Not a sourced historical reference."
        }), 200

    except Exception as e:

        return server_error(e)



@app.route('/api/places/<place_id>/weather', methods=['GET'])
def place_weather_public(place_id):
    """Today and the next few days where the place actually is."""
    place = place_by_id(place_id)

    if not place:

        return jsonify({'status': 'error', 'message': 'unknown_place'}), 404

    try:

        lat = float(place.get('lat'))
        lon = float(place.get('lon'))

    except (TypeError, ValueError):

        return jsonify({'status': 'error', 'message': 'no_coordinates'}), 404

    raw = open_meteo_forecast(lat, lon)

    if not raw:

        return jsonify({'status': 'error', 'message': 'weather_unavailable'}), 503

    current = raw.get('current') or {}
    daily = raw.get('daily') or {}

    now_en, now_ar = weather_text(current.get('weather_code'))

    days = []

    dates = daily.get('time') or []

    for position, day in enumerate(dates):

        code = (daily.get('weather_code') or [None] * len(dates))[position]
        en, ar = weather_text(code)

        days.append({
            'date': day,
            'code': code,
            'text_en': en,
            'text_ar': ar,
            'max_c': (daily.get('temperature_2m_max') or [None] * len(dates))[position],
            'min_c': (daily.get('temperature_2m_min') or [None] * len(dates))[position],
            'rain_chance': (daily.get('precipitation_probability_max') or [None] * len(dates))[position],
        })

    return jsonify({
        'status': 'success',
        'place_id': place.get('id') or place_id,
        'place_name': place.get('name'),
        'current': {
            'temp_c': current.get('temperature_2m'),
            'humidity': current.get('relative_humidity_2m'),
            'wind_kmh': current.get('wind_speed_10m'),
            'code': current.get('weather_code'),
            'text_en': now_en,
            'text_ar': now_ar,
            'at': current.get('time'),
        },
        'days': days,
        'timezone': raw.get('timezone'),
        'attribution': {
            'name': 'Open-Meteo',
            'url': 'https://open-meteo.com/',
            'licence': 'CC BY 4.0',
        },
    }), 200



@app.route('/api/places/<place_id>/nearby', methods=['GET'])
def place_nearby(place_id):
    """Places near one place, by their own coordinates.

    Grouped by the tourism type the visitor filters by, so the answer reads as
    "what else is around here" rather than a flat list. Nothing is invented: a
    type the dataset does not hold near this point is simply not in the answer.
    """
    try:

        place = place_by_id(place_id)

        if not place:

            return jsonify({
                "status": "error",
                "message": "No place with that id.",
                "code": "unknown_place"
            }), 404

        try:

            limit = int(request.args.get('limit') or 12)

        except (TypeError, ValueError):

            limit = 12

        limit = max(1, min(limit, 40))

        try:

            radius_km = float(request.args.get('radius_km') or 30)

        except (TypeError, ValueError):

            radius_km = 30.0

        radius_km = max(1.0, min(radius_km, 200.0))

        index = places_index()
        types_by_key = {row.get('key'): row for row in index.get('types') or []}

        found = []

        for other in index.get('places', []):

            if other.get('id') == place.get('id'):

                continue

            distance = place_distance_km(place, other)

            if distance is None or distance > radius_km:

                continue

            found.append((distance, other))

        found.sort(key=lambda pair: pair[0])

        groups = {}

        for distance, other in found[:limit]:

            key = other.get('type') or 'attraction'
            type_row = types_by_key.get(key) or {}

            group = groups.setdefault(key, {
                'type': key,
                'name_en': type_row.get('name_en') or key,
                'name_ar': type_row.get('name_ar') or '',
                'places': []
            })

            group['places'].append({
                'id': other.get('id'),
                'name': other.get('name'),
                'name_ar': other.get('name_ar') or '',
                'category': other.get('category'),
                'distance_km': distance,
                'nearest_city': other.get('nearest_city') or '',
                'nearest_city_ar': other.get('nearest_city_ar') or ''
            })

        return jsonify({
            "status": "success",
            "place": {
                "id": place.get('id'),
                "name": place.get('name'),
                "name_ar": place.get('name_ar') or ''
            },
            "radius_km": radius_km,
            "distance_kind": "straight_line",
            "count": len(found[:limit]),
            "groups": sorted(groups.values(), key=lambda g: -len(g['places']))
        }), 200

    except PlacesIndexMissing:

        return jsonify({
            "status": "error",
            "message": "The places dataset is not loaded.",
            "code": "places_unavailable"
        }), 503

    except Exception as e:

        return server_error(e)


# ---------------------------------------------------------------------------
# One exchange rate for the whole site. The figure the plan, the converter and
# the PDF show is the same figure, read from one free public source, stored with
# the moment it was read. A hard-coded rate is never used: when the source
# cannot be reached the last stored rate is served and says how old it is, so a
# number is always either current or dated, never invented.
# ---------------------------------------------------------------------------

FX_COLLECTION = 'fx_rates'
FX_SOURCE_NAME = 'open.er-api.com'
FX_SOURCE_URL = 'https://open.er-api.com/v6/latest/USD'
FX_MAX_AGE_HOURS = 6


def fx_read_stored():
    """The last rate this deployment stored, or None."""

    try:

        return mongo.db[FX_COLLECTION].find_one({"_id": "USD"})

    except Exception:

        return None


def fx_store(rates):
    """Keep the rate with the moment it was read, replacing the old one."""

    row = {"_id": "USD",
           "rates": rates,
           "read_at": utc_now(),
           "source": FX_SOURCE_NAME}

    try:

        mongo.db[FX_COLLECTION].replace_one({"_id": "USD"}, row, upsert=True)

    except Exception:

        pass

    return row


def fx_fetch_source():
    """Read the rate from the public source, or None when it does not answer."""

    try:

        response = requests.get(FX_SOURCE_URL, timeout=8)

        if response.status_code != 200:

            return None

        body = response.json() or {}

        rates = body.get('rates') or {}

        if not isinstance(rates.get('EGP'), (int, float)):

            return None

        return {k: v for k, v in rates.items()
                if isinstance(v, (int, float)) and v > 0}

    except Exception:

        return None


def fx_snapshot(force=False):
    """The rate to use now, with its date and whether it is a fallback."""

    stored = fx_read_stored()

    if stored and not force:

        try:

            age = utc_now() - stored['read_at']

            if age.total_seconds() < FX_MAX_AGE_HOURS * 3600:

                return fx_block(stored, stale=False)

        except Exception:

            pass

    fresh = fx_fetch_source()

    if fresh:

        return fx_block(fx_store(fresh), stale=False)

    if stored:

        return fx_block(stored, stale=True)

    return None


def fx_block(row, stale):
    """The answer every page reads: one rate, its date, and where it came from."""

    rates = row.get('rates') or {}

    return {
        'base': 'USD',
        'egp_per_usd': rates.get('EGP'),
        'rates': rates,
        'read_at': forum_time(row.get('read_at')),
        'read_at_iso': row['read_at'].isoformat() if row.get('read_at') else None,
        'source': row.get('source') or FX_SOURCE_NAME,
        'stale': bool(stale)
    }


@app.route('/api/fx/rate', methods=['GET'])
def fx_rate():
    """The one rate the whole site converts with."""

    try:

        block = fx_snapshot()

        if not block:

            return jsonify({
                "ok": False,
                "message": "No exchange rate is available right now."
            }), 503

        return jsonify({"ok": True, "fx": block}), 200

    except Exception as e:

        return server_error(e)


# ---------------------------------------------------------------------------
# What Wikidata holds about a place, kept beside the record rather than in it.
# Every row names its own source: the reference Wikidata carries when it has
# one, otherwise the item itself with the property it came from, plus the day
# it was read. A property whose value has no unit in the source (area,
# elevation) is not shown at all: a bare number would read as a fact about
# size when it is only a number.
# ---------------------------------------------------------------------------

WIKIDATA_FACTS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data', 'wikidata_facts.json'
)

WIKIDATA_FACTS_CACHE = {}


def wikidata_facts_all():
    """The facts file, read once per process."""

    if 'facts' in WIKIDATA_FACTS_CACHE:

        return WIKIDATA_FACTS_CACHE['facts']

    try:

        with open(WIKIDATA_FACTS_FILE, encoding='utf-8') as handle:

            WIKIDATA_FACTS_CACHE['facts'] = json.load(handle) or {}

    except Exception:

        WIKIDATA_FACTS_CACHE['facts'] = {}

    return WIKIDATA_FACTS_CACHE['facts']


def place_facts_block(place_id):
    """The sourced facts for one place, or None when it has none."""

    data = wikidata_facts_all()

    row = (data.get('places') or {}).get(str(place_id or ''))

    if not row or not row.get('facts'):

        return None

    return {
        'read_at': data.get('read_at'),
        'source': data.get('source'),
        'wikidata_url': row.get('wikidata_url'),
        'facts': row.get('facts') or []
    }


@app.route('/api/places/<place_id>', methods=['GET'])
def places_one(place_id):
    """One place, with the price the planner holds for it when it has one."""

    try:

        index = places_index()

    except PlacesIndexMissing:

        return places_error(
            'The places index is not built on this deployment.',
            503
        )

    wanted = (place_id or '').strip()
    # A merged id reads as the row it was merged into.
    wanted = canonical_place_id(wanted)

    for place in index.get('places', []):

        if place.get('id') == wanted:

            body = places_public(place)

            # A place the index has no price for may still have a sourced one
            # in the planner's list; the page shows the one that exists.
            price_block, price_from = place_price_block(place)

            body['price'] = price_block

            body['price_from'] = price_from

            body['price_note_ar'] = (
                'السعر طبقة زيادة من فهرس البلانر الرسمي، مش من الداتا سيت.'
                if place.get('price') else None
            )

            # Opening hours come from the ministry page, verbatim, with the day
            # they were read. A place the ministry page does not cover has none.
            body['hours'] = place_hours_block(place.get('id'))

            # Sourced facts from the place's own Wikidata item. None when the
            # place has no item, or its item carries none of these properties.
            body['facts'] = place_facts_block(place.get('id'))

            return jsonify({
                "ok": True,
                "place": body,
                "dataset": places_dataset_summary(index)
            }), 200

    return places_error('No place with that id.', 404, 'id')


# ============================================================
# 49a. THE PRICED PLAN
#
# The day plan is arithmetic on prices the platform actually holds, not a model
# writing a budget. Every stop carries the price the ministry page showed and
# the day it was read; a site with no price is never placed in a plan, and a
# site that does not fit the budget is listed as not included instead of being
# silently dropped.
# ============================================================

PLAN_MAX_DAYS = 14


def plan_city_key(value):
    """The city key for a name the planner sent, in either language."""
    wanted = str(value or '').strip().lower()

    for city in (PRICED_SITES_CACHE.get('cities') or []):

        if wanted in (str(city.get('key') or '').lower(),
                      str(city.get('name_en') or '').lower(),
                      str(city.get('name_ar') or '').lower()):

            return city.get('key')

    return None


def plan_cities():
    """The cities the priced list can build a plan for."""
    cities = PRICED_SITES_CACHE.get('cities')

    if cities is None:

        priced_sites()

        cities = PRICED_SITES_CACHE.get('cities') or []

    return cities


def plan_stop(row):
    """One stop, with both audiences' prices kept apart."""
    return {
        'key': row.get('key'),
        'name': row.get('name_ar') or row.get('name_en'),
        'name_en': row.get('name_en'),
        'id': row.get('price_record') or row.get('key'),
        'price_egp': row.get('price_egp'),
        'price_egyptian_egp': row.get('price_egyptian_adult'),
        'price_foreigner_student_egp': row.get('price_foreigner_student'),
        'price_egyptian_student_egp': row.get('price_egyptian_student'),
        'free_entry': bool(row.get('free_entry_stated')),
        'source': row.get('source'),
        'read_on': row.get('snapshot_at'),
        'lat': row.get('lat'),
        'lon': row.get('lon'),
    }



PLAN_PACE_STOPS = {'relaxed': 4, 'balanced': 6, 'fast': 8}


def plan_fold(text):
    """Names compare after hamza and diacritic folding, never approximately."""
    value = str(text or '')

    for a, b in (('\u0623', '\u0627'), ('\u0625', '\u0627'), ('\u0622', '\u0627'),
                 ('\u0649', '\u064a'), ('\u0629', '\u0647')):

        value = value.replace(a, b)

    return ''.join(ch for ch in value.lower() if ch.isalnum() or ch.isspace()).strip()


def plan_preferences(value):
    """What the planner's choices mean here: a pace cap, the places picked, the party."""
    data = value if isinstance(value, dict) else {}

    pace = str(data.get('pace') or '').strip().lower()

    picked = []

    for item in (data.get('places') or []):

        text = str(item or '').strip()

        if text and text not in picked:

            picked.append(text)

    party = 0

    for field in ('adults', 'children'):

        try:

            party += max(0, int(data.get(field) or 0))

        except (TypeError, ValueError):

            continue

    return {'pace': pace or None,
            'stops_a_day': PLAN_PACE_STOPS.get(pace),
            'places': picked,
            'party': party}


def plan_order(rows, picked_names):
    """The places the visitor picked first, then nearest neighbour so a day does not zigzag."""
    ordered = []
    pool = list(rows)

    for name in picked_names:

        wanted = plan_fold(name)

        if not wanted:

            continue

        for row in pool:

            if (wanted in plan_fold(row.get('name')) or wanted in plan_fold(row.get('name_en'))):

                ordered.append(row)
                pool.remove(row)
                break

    remaining = pool

    if not ordered and remaining:

        ordered.append(remaining.pop(0))

    while remaining:

        last = ordered[-1]

        nearest = min(
            remaining,
            key=lambda r: place_distance_km(last, r) if place_distance_km(last, r) is not None else 999
        )

        remaining.remove(nearest)
        ordered.append(nearest)

    return ordered


def build_priced_plan(city_value, days, travellers, budget_egp, preferences=None):
    """A day-by-day plan from the priced sites of one city."""
    priced_sites()
    city_key = plan_city_key(city_value)

    if not city_key:

        return None, 'unknown_city'


    rows = [r for r in (PRICED_SITES_CACHE.get('rows') or [])
            if r.get('city_key') == city_key
            and r.get('plan_eligible', True)
            and (r.get('price_egp') or r.get('price_egyptian_adult'))]

    if not rows:

        return None, 'no_priced_sites'

    prefs = plan_preferences(preferences)

    try:

        party = max(1, int(travellers or 0))

    except (TypeError, ValueError):

        party = 0

    if not travellers and prefs['party']:

        party = max(1, prefs['party'])

    party = max(1, party)

    ordered = plan_order(rows, prefs['places'])

    days = max(1, min(int(days or 1), PLAN_MAX_DAYS))

    budget = max(0, int(budget_egp or 0))

    cap = prefs['stops_a_day']
    capacity = days * cap if cap else len(ordered)

    chosen = []
    left_out = []
    spent = 0

    for row in ordered:

        price = row.get('price_egp') or row.get('price_egyptian_adult') or 0
        cost = price * party

        if len(chosen) >= capacity:

            item = plan_stop(row)
            item['reason'] = 'pace_limit'
            left_out.append(item)
            continue

        if budget and spent + cost > budget:

            item = plan_stop(row)
            item['reason'] = 'budget'
            left_out.append(item)
            continue

        spent += cost
        chosen.append(plan_stop(row))

    per_day = max(1, (len(chosen) + days - 1) // days) if chosen else 1

    if cap:

        per_day = min(cap, per_day)

    plan = []

    for day in range(days):

        stops = chosen[day * per_day:(day + 1) * per_day]

        if not stops and day > 0:

            break

        legs = []

        for position, stop in enumerate(stops):

            previous = stops[position - 1] if position else None

            gap = place_distance_km(previous, stop) if previous else None

            legs.append(dict(stop, km_from_prev=(round(gap, 1) if gap is not None else None)))

        plan.append({'day': day + 1, 'stops': legs})

    # A missing Egyptian price is missing data, not a zero: the alternate total
    # stays out of the page rather than reading as a cheap trip.
    egyptian_missing = [s for s in chosen if s.get('price_egyptian_egp') is None]
    egyptian_complete = not egyptian_missing

    egyptian_total = (sum((s.get('price_egyptian_egp') or 0) for s in chosen) * party) if egyptian_complete else None

    foreigner_missing = [s for s in chosen if s.get('price_egp') is None]

    return {
        'ok': True,
        'mode': 'plan_engine',
        'city': city_key,
        'city_name_en': next((c.get('name_en') for c in plan_cities() if c.get('key') == city_key), city_key),
        'city_name_ar': next((c.get('name_ar') for c in plan_cities() if c.get('key') == city_key), ''),
        'days': days,
        'travellers': party,
        'budget_egp': budget or None,
        'sites_priced': len(rows),
        'sites_in_plan': len(chosen),
        'not_included': left_out,
        'tickets_total_egp': spent,
        'tickets_total_egyptian_egp': egyptian_total,
        'tickets_total_egyptian_complete': egyptian_complete,
        'egyptian_missing_count': len(egyptian_missing),
        'foreigner_missing_count': len(foreigner_missing),
        'budget_split': {
            'tickets': spent,
            'tickets_basis': 'official',
            'transport': None,
            'accommodation': None,
            'food': None,
            'activities': None,
            'other': None,
        },
        'tickets_total_per_person_egp': (spent // party) if party else spent,
        'remaining_egp': (budget - spent) if budget else None,
        'per_day': per_day,
        'stops_a_day': cap,
        'pace': prefs['pace'],
        'note_en': 'Tickets only. Food, stay and transport are not counted in this figure.',
        'note_ar': 'التذاكر بس. الأكل والإقامة والتنقل مش محسوبين في الرقم ده.',
        'prices_note': 'Ticket prices are the foreigner adult figure; the Egyptian adult figure is carried beside it. Read on the date on each stop.',
        'plan': plan,
    }, None


@app.route('/api/plan', methods=['POST', 'OPTIONS'])
def priced_plan():
    """The day plan, built from the prices the platform holds."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    data = request.get_json(silent=True) or {}

    plan, error = build_priced_plan(
        data.get('city') or data.get('city_key') or data.get('city_name'),
        data.get('days'),
        data.get('travellers') or data.get('guests'),
        data.get('budget_egp'),
        data.get('preferences')
    )

    if error:

        return jsonify({'ok': False, 'error': error, 'mode': 'plan_refuse'}), 200

    return jsonify(plan), 200

@app.route('/api/plan/cities', methods=['GET'])
def priced_plan_cities():
    priced_sites()

    cities = [c for c in plan_cities()
              if any(r.get('city_key') == c.get('key') and r.get('price_egp')
                     for r in (PRICED_SITES_CACHE.get('rows') or []))]

    return jsonify({'ok': True, 'cities': cities}), 200



# ============================================================
# 49b. PARTNERS AND INQUIRIES
#
# There are no partner agreements yet, so this is the shelf, not the stock:
# an admin records a partner and the places it covers, and a visitor's
# question is stored against that partner. Nothing here pretends a partnership
# exists -- a partner only shows on the site once an admin marks it active.
# ============================================================

PARTNERS_COLLECTION = 'partners'

INQUIRIES_COLLECTION = 'partner_inquiries'

PARTNER_TYPES = ('hotel', 'guide', 'transport', 'restaurant', 'activity')

PARTNER_STATUSES = ('invited', 'active', 'paused')

MAX_INQUIRY_MESSAGE = 1500


def partner_public(row):
    """What a visitor may see: who covers this place, never how to reach them."""
    return {
        'partner_id': str(row['_id']),
        'name': row.get('name'),
        'type': row.get('type'),
        'city': row.get('city'),
        'website': row.get('website'),
        'places': row.get('places') or [],
    }


@app.route('/api/partners/<partner_id>', methods=['GET'])
def partner_profile(partner_id):
    """One partner's public profile, and nothing about how to reach them."""
    try:

        row = None

        try:

            row = mongo.db[PARTNERS_COLLECTION].find_one({'_id': ObjectId(partner_id)})

        except Exception:

            row = None

        if not row or row.get('status') != 'active':

            return jsonify({'status': 'error', 'message': 'No partner with that id.', 'code': 'unknown_partner'}), 404

        body = partner_public(row)

        body['about'] = row.get('about') or ''
        body['about_ar'] = row.get('about_ar') or ''
        body['logo'] = row.get('logo') or None
        body['since'] = iso_utc(row.get('created_at'))

        return jsonify({'status': 'success', 'partner': body}), 200

    except Exception as e:

        return server_error(e)



@app.route('/api/partners', methods=['GET'])
def partners_public():
    """Active partners, optionally for one place."""
    query = {'status': 'active'}

    place_id = (request.args.get('place_id') or '').strip()

    if place_id:

        query['places'] = place_id

    city = (request.args.get('city') or '').strip()

    if city:

        query['city'] = city

    rows = list(mongo.db[PARTNERS_COLLECTION].find(query).limit(50))

    return jsonify({
        'status': 'success',
        'count': len(rows),
        'partners': [partner_public(row) for row in rows],
    }), 200


@app.route('/api/admin/partners', methods=['GET', 'POST', 'OPTIONS'])
def admin_partners():
    admin, error = admin_or_forbidden()


    # A browser preflight carries no token, so it is answered before the gate.
    if request.method == 'OPTIONS':

        return make_response('', 204)

    if error:

        return error

    if request.method == 'GET':

        rows = list(mongo.db[PARTNERS_COLLECTION].find({}).sort([('created_at', -1)]).limit(200))

        return jsonify({
            'status': 'success',
            'count': len(rows),
            'partners': [dict(partner_public(row), status=row.get('status'),
                         contact_email=row.get('contact_email'),
                         contact_phone=row.get('contact_phone'),
                         created_at=iso_utc(row.get('created_at'))) for row in rows],
        }), 200

    data = request.get_json(silent=True) or {}

    name = str(data.get('name') or '').strip()[:120]
    kind = str(data.get('type') or '').strip().lower()
    status = str(data.get('status') or 'invited').strip().lower()

    if not name:

        return jsonify({'status': 'error', 'message': 'name is required', 'field': 'name'}), 400

    if kind not in PARTNER_TYPES:

        return jsonify({'status': 'error', 'message': 'unknown partner type', 'field': 'type'}), 400

    if status not in PARTNER_STATUSES:

        return jsonify({'status': 'error', 'message': 'unknown partner status', 'field': 'status'}), 400

    places = [str(p) for p in (data.get('places') or []) if str(p).strip()][:50]

    row = {
        'name': name,
        'type': kind,
        'city': str(data.get('city') or '').strip()[:80],
        'website': str(data.get('website') or '').strip()[:200],
        'contact_email': str(data.get('contact_email') or '').strip()[:160],
        'contact_phone': str(data.get('contact_phone') or '').strip()[:40],
        # The account this partner signs in with. Empty until the owner links one.
        'account_username': str(data.get('account_username') or '').strip()[:80],
        'account_lc': str(data.get('account_username') or '').strip().lower()[:80],
        'places': places,
        'status': status,
        'created_at': utc_now(),
    }

    result = mongo.db[PARTNERS_COLLECTION].insert_one(row)

    row['_id'] = result.inserted_id

    audit(admin, 'partner.create', str(row['_id']), {'name': name, 'status': status})

    return jsonify({'status': 'success', 'data': dict(partner_public(row), status=status)}), 201


@app.route('/api/admin/partners/<partner_id>', methods=['POST', 'PATCH', 'DELETE', 'OPTIONS'])
def admin_partner_one(partner_id):
    admin, error = admin_or_forbidden()


    # A browser preflight carries no token, so it is answered before the gate.
    if request.method == 'OPTIONS':

        return make_response('', 204)

    if error:

        return error

    object_id = safe_object_id(partner_id)

    if not object_id:

        return jsonify({'status': 'error', 'message': 'invalid partner id'}), 400

    row = mongo.db[PARTNERS_COLLECTION].find_one({'_id': object_id})

    if not row:

        return jsonify({'status': 'error', 'message': 'partner not found'}), 404

    if request.method == 'DELETE':

        mongo.db[PARTNERS_COLLECTION].delete_one({'_id': object_id})

        audit(admin, 'partner.delete', partner_id, {'name': row.get('name')})

        return jsonify({'status': 'success', 'data': {'partner_id': partner_id, 'deleted': True}}), 200

    data = request.get_json(silent=True) or {}

    change = {}

    if 'status' in data:

        status = str(data.get('status') or '').strip().lower()

        if status not in PARTNER_STATUSES:

            return jsonify({'status': 'error', 'message': 'unknown partner status', 'field': 'status'}), 400

        change['status'] = status

    for field in ('name', 'city', 'website', 'contact_email', 'contact_phone'):

        if field in data:

            change[field] = str(data.get(field) or '').strip()[:200]

    # Linking the account a partner signs in with is the owner's act, and the
    # lowercase key is what every partner request is resolved against.
    if 'account_username' in data:

        linked = str(data.get('account_username') or '').strip()[:80]

        change['account_username'] = linked
        change['account_lc'] = linked.lower()

    if 'places' in data:

        change['places'] = [str(p) for p in (data.get('places') or [])][:50]

    if change:

        mongo.db[PARTNERS_COLLECTION].update_one({'_id': object_id}, {'$set': change})

        audit(admin, 'partner.update', partner_id, {'fields': sorted(change)})

    row.update(change)

    return jsonify({'status': 'success', 'data': dict(partner_public(row), status=row.get('status'))}), 200


# ============================================================
# 50b. THE PARTNER'S OWN DOOR
#
# A partner is an account, not a role the browser can claim: the link between an
# account and a partner row lives on the partner row, and every request here
# resolves it from the signed-in user. Nothing a partner can send widens what
# they reach: their own profile and their own inquiries, and no admin surface.
# ============================================================

PARTNER_EDITABLE = ('description', 'website', 'contact_email', 'contact_phone', 'city')


def current_partner():
    """The partner row linked to the signed-in account, or an error response."""
    user = getattr(g, 'current_user', None)

    if not user:

        return None, (jsonify({
            "status": "error",
            "message": "Sign in first.",
            "code": "auth_required"
        }), 401)

    username = str(user.get('username') or '').strip().lower()

    row = mongo.db[PARTNERS_COLLECTION].find_one({"account_lc": username})

    if not row:

        # The account exists but no partner row points at it. This is not a
        # permission a client can grant itself.
        return None, (jsonify({
            "status": "error",
            "message": "This account is not a partner account.",
            "code": "not_a_partner"
        }), 403)

    return row, None


def partner_self_view(row):
    """A partner's own row: what they may see and edit, and nothing else."""
    return {
        "partner_id": str(row['_id']),
        "name": row.get('name') or '',
        "type": row.get('type') or '',
        "status": row.get('status') or '',
        "city": row.get('city') or '',
        "website": row.get('website') or '',
        "contact_email": row.get('contact_email') or '',
        "contact_phone": row.get('contact_phone') or '',
        "description": row.get('description') or '',
        "places": list(row.get('places') or []),
        "account_username": row.get('account_username') or '',
        "editable": list(PARTNER_EDITABLE),
    }


@app.route('/api/partner/me', methods=['GET', 'POST', 'OPTIONS'])
def partner_me():
    """A partner reads and edits their own profile."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    try:

        row, error = current_partner()

        if error:

            return error

        if request.method == 'GET':

            return jsonify({"status": "success", "partner": partner_self_view(row)}), 200

        data = request.get_json(silent=True) or {}

        changes = {}

        for field in PARTNER_EDITABLE:

            if field not in data:

                continue

            value = data.get(field)

            if value is not None and not isinstance(value, str):

                return jsonify({
                    "status": "error",
                    "message": "That field must be text.",
                    "field": field
                }), 400

            text = (value or '').strip()

            limit = 2000 if field == 'description' else 200

            if len(text) > limit:

                return jsonify({
                    "status": "error",
                    "message": "That is too long.",
                    "field": field
                }), 400

            changes[field] = text

        if not changes:

            return jsonify({"status": "error", "message": "Nothing to change."}), 400

        changes['updated_at'] = utc_now()

        mongo.db[PARTNERS_COLLECTION].update_one({"_id": row['_id']}, {"$set": changes})

        fresh = mongo.db[PARTNERS_COLLECTION].find_one({"_id": row['_id']})

        return jsonify({"status": "success", "partner": partner_self_view(fresh)}), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/partner/me/inquiries', methods=['GET'])
def partner_inquiries():
    """The inquiries addressed to this partner, newest first. Read only."""
    try:

        row, error = current_partner()

        if error:

            return error

        try:

            limit = int(request.args.get('limit') or 50)

        except (TypeError, ValueError):

            limit = 50

        limit = max(1, min(limit, 100))

        cursor = (
            mongo.db[INQUIRIES_COLLECTION]
            .find({"partner_id": str(row['_id'])})
            .sort([("created_at", -1)])
            .limit(limit)
        )

        rows = [{
            "inquiry_id": str(item['_id']),
            "name": item.get('name') or '',
            "email": item.get('email') or '',
            "phone": item.get('phone') or '',
            "message": item.get('message') or '',
            "place_id": item.get('place_id'),
            "created_at": forum_time(item.get('created_at')),
        } for item in cursor]

        return jsonify({"status": "success", "count": len(rows), "inquiries": rows}), 200

    except Exception as e:

        return server_error(e)


@app.route('/api/inquiries', methods=['POST', 'OPTIONS'])
def create_inquiry():
    """A question for a partner. Stored for an admin; nothing is sent anywhere."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    data = request.get_json(silent=True) or {}

    name = str(data.get('name') or '').strip()[:120]
    email = str(data.get('email') or '').strip()[:160]
    phone = str(data.get('phone') or '').strip()[:40]
    message = str(data.get('message') or '').strip()[:MAX_INQUIRY_MESSAGE]

    if not name or not message or not (email or phone):

        return jsonify({
            'status': 'error',
            'message': 'name, a contact and a message are required',
        }), 400

    place_id = str(data.get('place_id') or '').strip()

    if place_id and not place_by_id(place_id):

        return jsonify({'status': 'error', 'message': 'unknown_place', 'field': 'place_id'}), 400

    partner_id = str(data.get('partner_id') or '').strip()

    if partner_id:

        object_id = safe_object_id(partner_id)

        if not object_id or not mongo.db[PARTNERS_COLLECTION].find_one({'_id': object_id}):

            return jsonify({'status': 'error', 'message': 'unknown_partner', 'field': 'partner_id'}), 400

    caller = getattr(g, 'current_user', None)

    row = {
        'name': name,
        'email': email,
        'phone': phone,
        'message': message,
        'place_id': place_id or None,
        'partner_id': partner_id or None,
        'account': caller.get('username') if caller else None,
        'status': 'new',
        'created_at': utc_now(),
    }

    result = mongo.db[INQUIRIES_COLLECTION].insert_one(row)

    return jsonify({'status': 'success', 'data': {'inquiry_id': str(result.inserted_id)}}), 201


@app.route('/api/admin/inquiries/<inquiry_id>', methods=['DELETE'])
def admin_inquiry_delete(inquiry_id):
    admin, error = admin_or_forbidden()

    if error:

        return error

    object_id = safe_object_id(inquiry_id)

    if not object_id:

        return jsonify({'status': 'error', 'message': 'invalid inquiry id'}), 400

    removed = mongo.db[INQUIRIES_COLLECTION].delete_one({'_id': object_id})

    if not removed.deleted_count:

        return jsonify({'status': 'error', 'message': 'inquiry not found'}), 404

    audit(admin, 'inquiry.delete', inquiry_id, None)

    return jsonify({'status': 'success', 'data': {'inquiry_id': inquiry_id, 'deleted': True}}), 200



@app.route('/api/admin/inquiries', methods=['GET'])
def admin_inquiries():
    admin, error = admin_or_forbidden()

    if error:

        return error

    rows = list(mongo.db[INQUIRIES_COLLECTION].find({}).sort([('created_at', -1)]).limit(200))

    return jsonify({
        'status': 'success',
        'count': len(rows),
        'inquiries': [{
            'inquiry_id': str(row['_id']),
            'name': row.get('name'),
            'email': row.get('email'),
            'phone': row.get('phone'),
            'message': row.get('message'),
            'place_id': row.get('place_id'),
            'partner_id': row.get('partner_id'),
            'status': row.get('status'),
            'created_at': iso_utc(row.get('created_at')),
        } for row in rows],
    }), 200



# ============================================================
# 50. PREMIUM TIER
#
# The server is the gate; the site only reads `code` and explains it. Phase
# one is granted by an admin, so a tier is real and testable before there is
# a payment provider. Safety information is never behind any of this.
# ============================================================

PREMIUM = 'premium'

FREE = 'free'

PREMIUM_SOURCES = ('manual', 'code', 'payment')

PREMIUM_GRANTS_COLLECTION = 'premium_grants'

PREMIUM_USAGE_COLLECTION = 'premium_usage'

# A visitor with no account at all is counted by address, so one script
# cannot spend the assistant's key in an afternoon.
ANON_ASSISTANT_DAILY_LIMIT = 20

# What a free account may do. These four numbers are the whole paywall.
FREE_LIMITS = {
    'saved_plans': 3,
    'plan_days': 5,
    'assistant_messages': 20,
    'stories': 1
}

# What a premium account may do. None means no cap at all.
PREMIUM_LIMITS = {
    'saved_plans': None,
    'plan_days': 14,
    'assistant_messages': None,
    'stories': 3
}


def tier_of(user):
    """'premium' while the account says so and its grant has not run out."""
    if not user:

        return FREE

    if (user.get('tier') or FREE) != PREMIUM:

        return FREE

    ends = user.get('tier_ends_at')

    if ends and ends <= utc_now():

        return FREE

    return PREMIUM


def tier_limits(user):
    """The numbers that apply to this account today."""
    if tier_of(user) == PREMIUM:

        return dict(PREMIUM_LIMITS)

    return dict(FREE_LIMITS)


def tier_fields(user):
    """The tier as every account payload reports it, from one place.

    /svc/me and the profile both hand this out, so the site reads the same
    two names wherever it asks who is signed in, and an expired grant reads
    as free in both.
    """
    ends = user.get('tier_ends_at') if user else None

    return {
        "tier": tier_of(user),
        "tier_ends_at": iso_utc(ends) if isinstance(ends, datetime) else None
    }


def premium_refusal(feature, limit):
    """The one shape the site knows: what the wall is, and where it stands."""
    return jsonify({
        "status": "error",
        "code": "premium_required",
        "feature": feature,
        "limit": limit,
        "message": "This is part of Premium."
    }), 403


def limit_reached(feature, limit):
    """The end of a cap that Premium itself carries.

    Not an upgrade prompt: the account is already on the top tier, so the
    page says what the longest trip is instead of offering something that
    would not change it.
    """
    return jsonify({
        "status": "error",
        "code": "limit_reached",
        "feature": feature,
        "limit": limit,
        "message": "That is the most this plan allows."
    }), 403


def cap_refusal(user, feature, limit):
    """The right refusal for this account: an upgrade, or its own ceiling."""
    if tier_of(user) == PREMIUM:

        return limit_reached(feature, limit)

    return premium_refusal(feature, limit)


def premium_daily_limit(feature, limit):
    """A premium account that has spent its own daily allowance.

    Not an upgrade prompt: there is nothing above it, so it says plainly
    that today is used up and comes back tomorrow.
    """
    return jsonify({
        "status": "error",
        "code": "daily_limit",
        "feature": feature,
        "limit": limit,
        "message": "That is today's allowance. It comes back tomorrow."
    }), 429


def premium_usage_key(feature, username):
    return '%s:%s:%s' % (feature, username, quiz_day())


def premium_usage_today(username, feature):
    """How many times this account has used the feature today."""
    row = mongo.db[PREMIUM_USAGE_COLLECTION].find_one({
        "_id": premium_usage_key(feature, username)
    }) or {}

    return int(row.get('count') or 0)


def premium_usage_add(username, feature):
    """Count one use, for the day the request is on."""
    key = premium_usage_key(feature, username)

    mongo.db[PREMIUM_USAGE_COLLECTION].update_one(
        {"_id": key},
        {"$inc": {"count": 1}, "$set": {"updated_at": utc_now()}},
        upsert=True
    )

    return premium_usage_today(username, feature)


def optional_caller():
    """The signed-in caller when a valid token comes with the request.

    The assistant is open to a visitor with no account, so this route cannot
    sit behind the community guard. A token that is present and valid names
    the account the daily count belongs to; anything else stays anonymous.
    """
    try:

        token, _source = request_token()

        payload = read_auth_token(token)

    except Exception:

        return None

    if not payload:

        return None

    user = get_user_by_id(payload.get('uid'))

    if not user:

        return None

    if int(payload.get('ver', 0) or 0) != int(
        user.get('token_version', 0) or 0
    ):

        return None

    return user


def gate_saved_plans(user):
    """None while the account has room for one more saved plan."""
    limit = tier_limits(user).get('saved_plans')

    if limit is None:

        return None

    used = mongo.db.community_plans.count_documents({
        "owner": user.get('username')
    })

    if used >= limit:

        return premium_refusal('saved_plans', limit)

    return None


def plan_days_of(fields):
    """
    The number of days a save is asking for, or None when it says none.

    The planner's request payload carries interests, travellers and places but
    no day count, so reading only request.days let a free account save a
    seven-day trip while the tier advertises five. The plan itself carries its
    days, and that is the figure the tier is checked against.
    """
    saved = fields.get('request')

    if isinstance(saved, dict):

        days = saved.get('days')

        if not isinstance(days, bool):

            try:

                days = int(days)

            except (TypeError, ValueError):

                days = None

            if days is not None and days >= 1:

                return days

    plan = fields.get('plan')

    if isinstance(plan, dict):

        for key in ('days', 'itinerary'):

            seq = plan.get(key)

            if isinstance(seq, list) and seq:

                return len(seq)

    return None


def gate_plan_days(user, fields):
    """None while the plan being saved fits the account's day cap."""
    limit = tier_limits(user).get('plan_days')

    if limit is None:

        return None

    days = plan_days_of(fields)

    if days is not None and days > limit:

        return cap_refusal(user, 'plan_days', limit)

    return None


def gate_assistant_messages(user):
    """None while today's assistant allowance is not spent."""
    limit = tier_limits(user).get('assistant_messages')

    if limit is None:

        return None

    if premium_usage_today(
        user.get('username'), 'assistant_messages'
    ) >= limit:

        return premium_refusal('assistant_messages', limit)

    return None


def gate_story(user):
    """None while today's story allowance is not spent."""
    limit = tier_limits(user).get('stories')

    if limit is None:

        return None

    if premium_usage_today(user.get('username'), 'stories') >= limit:

        if tier_of(user) == PREMIUM:

            return premium_daily_limit('stories', limit)

        return premium_refusal('stories', limit)

    return None


@app.route('/api/premium', methods=['GET', 'OPTIONS'])
def premium_status():
    """What this account has, and how much of today it has used."""
    if request.method == 'OPTIONS':

        return make_response('', 204)

    user = getattr(g, 'current_user', None)

    if not user:

        return jsonify({
            "status": "error",
            "message": "Sign in to use the community.",
            "code": "auth_required"
        }), 401

    tier = tier_of(user)

    return jsonify({
        "status": "success",
        "tier": tier,
        "tier_since": iso_utc(user.get('tier_since'))
        if user.get('tier_since') else None,
        "tier_source": user.get('tier_source') or None,
        "tier_ends_at": iso_utc(user.get('tier_ends_at'))
        if user.get('tier_ends_at') else None,
        "limits": tier_limits(user),
        "used": {
            "saved_plans": mongo.db.community_plans.count_documents({
                "owner": user.get('username')
            }),
            "assistant_messages": premium_usage_today(
                user.get('username'), 'assistant_messages'
            ),
            "stories": premium_usage_today(user.get('username'), 'stories')
        }
    }), 200


@app.route('/api/admin/users/<user_id>/premium', methods=['POST'])
def admin_grant_premium(user_id):
    """Give an account Premium: who gave it, why, and until when."""
    admin, error = admin_or_error()

    if error:

        return error

    target = get_user_by_id(user_id)

    if not target:

        return jsonify({
            "status": "error",
            "message": "That account does not exist."
        }), 404

    data = request.get_json(silent=True) or {}

    reason = (data.get('reason') or '').strip()

    if not reason:

        return jsonify({
            "status": "error",
            "message": "Say why this account is getting Premium.",
            "field": "reason"
        }), 400

    if len(reason) > 500:

        return jsonify({
            "status": "error",
            "message": "Keep the reason under 500 characters.",
            "field": "reason"
        }), 400

    ends_at = None

    days = data.get('days')

    if days is not None:

        try:

            days = int(days)

        except (TypeError, ValueError):

            return jsonify({
                "status": "error",
                "message": "days must be a whole number.",
                "field": "days"
            }), 400

        if days < 1 or days > 3650:

            return jsonify({
                "status": "error",
                "message": "days must be between 1 and 3650.",
                "field": "days"
            }), 400

        ends_at = utc_now() + timedelta(days=days)

    now = utc_now()

    mongo.db.users.update_one(
        {"_id": target['_id']},
        {"$set": {
            "tier": PREMIUM,
            "tier_since": now,
            "tier_source": 'manual',
            "tier_ends_at": ends_at,
            "tier_granted_by": admin.get('username'),
            "tier_grant_reason": reason
        }}
    )

    mongo.db[PREMIUM_GRANTS_COLLECTION].insert_one({
        "username": target.get('username'),
        "user_id": str(target['_id']),
        "action": 'grant',
        "source": 'manual',
        "reason": reason,
        "granted_by": admin.get('username'),
        "granted_at": now,
        "ends_at": ends_at
    })

    audit(admin, 'premium.grant', target, {
        "reason": reason,
        "days": days,
        "ends_at": iso_utc(ends_at) if ends_at else None
    })

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "tier": PREMIUM,
        "tier_since": iso_utc(now),
        "tier_ends_at": iso_utc(ends_at) if ends_at else None,
        "grant": {
            "granted_by": admin.get('username'),
            "reason": reason,
            "ends_at": iso_utc(ends_at) if ends_at else None
        }
    }), 200


@app.route(
    '/api/admin/users/<user_id>/premium/revoke',
    methods=['POST']
)
def admin_revoke_premium(user_id):
    """Take Premium back, with the same reason on the record."""
    admin, error = admin_or_error()

    if error:

        return error

    target = get_user_by_id(user_id)

    if not target:

        return jsonify({
            "status": "error",
            "message": "That account does not exist."
        }), 404

    if tier_of(target) != PREMIUM:

        return jsonify({
            "status": "error",
            "message": "That account is not on Premium."
        }), 409

    data = request.get_json(silent=True) or {}

    reason = (data.get('reason') or '').strip()

    if not reason:

        return jsonify({
            "status": "error",
            "message": "Say why Premium is being taken back.",
            "field": "reason"
        }), 400

    now = utc_now()

    mongo.db.users.update_one(
        {"_id": target['_id']},
        {"$set": {
            "tier": FREE,
            "tier_ends_at": now,
            "tier_revoked_by": admin.get('username'),
            "tier_revoke_reason": reason
        }}
    )

    mongo.db[PREMIUM_GRANTS_COLLECTION].insert_one({
        "username": target.get('username'),
        "user_id": str(target['_id']),
        "action": 'revoke',
        "source": 'manual',
        "reason": reason,
        "granted_by": admin.get('username'),
        "granted_at": now,
        "ends_at": now
    })

    audit(admin, 'premium.revoke', target, {
        "reason": reason
    })

    return jsonify({
        "status": "success",
        "user_id": str(target['_id']),
        "username": target.get('username'),
        "tier": FREE,
        "revoked_by": admin.get('username'),
        "reason": reason
    }), 200


if __name__ == '__main__':

    app.run(
        host='0.0.0.0',
        port=5000,
        debug=False
    )
