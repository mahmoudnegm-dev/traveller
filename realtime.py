"""Publish a chat event to the realtime relay.

The chat does not depend on this module. A message is saved whether or not the
relay hears about it, and the page goes back to polling on its own when the
socket is not there. Every call is bounded, and after a few failures in a row
the module stops calling for a minute, so a relay that is down costs a saved
message nothing but a little time.

Environment:
    REALTIME_PUBLISH_URL     https://st-realtime.<subdomain>.workers.dev/publish
    REALTIME_PUBLISH_SECRET  the same random secret the worker holds

With either one missing nothing is sent, and the site behaves exactly as it
does today.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PUBLISH_TIMEOUT_SECONDS = 2.5
USER_AGENT = 'SmartTraveller-Realtime/1.0'
FAILURES_BEFORE_PAUSE = 3
PAUSE_SECONDS = 60.0

_lock = threading.Lock()
_failures = 0
_paused_until = 0.0


def publish_url():
    return (os.environ.get('REALTIME_PUBLISH_URL') or '').strip()


def publish_secret():
    return (os.environ.get('REALTIME_PUBLISH_SECRET') or '').strip()


def enabled():
    return bool(publish_url() and publish_secret())


def host_of(url):
    """The host alone, so an answer can say where it pointed."""
    try:
        return urllib.parse.urlsplit(url).netloc
    except Exception:
        return ''


def _attempt(room, event, message, respect_pause=True, count=True):
    """One bounded call to the relay.

    Returns (heard, duration_ms, error). Never raises, and the error is the
    exception's own words - never the request's headers.
    """
    global _failures, _paused_until

    if not room:
        return False, 0, 'no_room'

    if not enabled():
        return False, 0, 'not_configured'

    if respect_pause:
        with _lock:
            if time.monotonic() < _paused_until:
                return False, 0, 'paused'

    try:
        body = json.dumps({
            'room': room,
            'event': event,
            'message': message
        }).encode('utf-8')
    except (TypeError, ValueError):
        return False, 0, 'unserialisable'

    heard = False
    error = ''
    started = time.monotonic()

    try:
        request = urllib.request.Request(publish_url(), data=body, method='POST')
        request.add_header('Content-Type', 'application/json')
        request.add_header('Authorization', 'Bearer ' + publish_secret())
        # Cloudflare answers Python's own user agent with 403 (error 1010), so
        # the relay refuses the publish before the Worker ever runs. A name of
        # our own is enough; the secret is what authorises the call.
        request.add_header('User-Agent', USER_AGENT)

        with urllib.request.urlopen(
            request,
            timeout=PUBLISH_TIMEOUT_SECONDS
        ) as answer:
            heard = 200 <= answer.status < 300
            if not heard:
                error = 'status_%d' % answer.status

    except urllib.error.HTTPError as exc:
        error = 'status_%d' % exc.code

    except Exception as exc:
        error = (type(exc).__name__ + ': ' + str(exc))[:200]

    duration_ms = int(round((time.monotonic() - started) * 1000))

    if count:
        with _lock:
            if heard:
                _failures = 0
                _paused_until = 0.0
            else:
                _failures += 1
                if _failures >= FAILURES_BEFORE_PAUSE:
                    _paused_until = time.monotonic() + PAUSE_SECONDS
                    _failures = 0

    return heard, duration_ms, error


def publish(room, event='message', message=None):
    """Tell the relay that something happened in a room. True when it heard.

    Never raises: a chat message that is already in the database must not fail
    because a notification did.
    """
    return _attempt(room, event, message)[0]


def probe(room='probe_room'):
    """One publish an admin asked for, and what came back.

    The live channel is silent by design, so a publish that never lands leaves
    nothing to read. This runs the same call once, outside the pause and
    without touching the failure counters, and says where it went, how long it
    took and what the call raised. The secret never appears in the answer.
    """
    heard, duration_ms, error = _attempt(
        room or 'probe_room',
        'probe',
        None,
        respect_pause=False,
        count=False
    )

    return {
        'ok': heard,
        'configured': enabled(),
        'host': host_of(publish_url()),
        'timeout_seconds': PUBLISH_TIMEOUT_SECONDS,
        'ms': duration_ms,
        'error': error
    }
