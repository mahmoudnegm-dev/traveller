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
import urllib.request

PUBLISH_TIMEOUT_SECONDS = 1.0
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


def publish(room, event='message', message=None):
    """Tell the relay that something happened in a room. True when it heard.

    Never raises: a chat message that is already in the database must not fail
    because a notification did.
    """
    global _failures, _paused_until

    if not room or not enabled():
        return False

    with _lock:
        if time.monotonic() < _paused_until:
            return False

    try:
        body = json.dumps({
            'room': room,
            'event': event,
            'message': message
        }).encode('utf-8')
    except (TypeError, ValueError):
        return False

    heard = False

    try:
        request = urllib.request.Request(publish_url(), data=body, method='POST')
        request.add_header('Content-Type', 'application/json')
        request.add_header('Authorization', 'Bearer ' + publish_secret())

        with urllib.request.urlopen(
            request,
            timeout=PUBLISH_TIMEOUT_SECONDS
        ) as answer:
            heard = 200 <= answer.status < 300

    except Exception:
        heard = False

    with _lock:
        if heard:
            _failures = 0
            _paused_until = 0.0
        else:
            _failures += 1
            if _failures >= FAILURES_BEFORE_PAUSE:
                _paused_until = time.monotonic() + PAUSE_SECONDS
                _failures = 0

    return heard
