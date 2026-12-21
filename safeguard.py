"""SafeGuard 360 - the tourist safety system, added to the API from app_entry.

Phase 1 of the brief: a safety session, location sharing with explicit
consent, the latest 24 hours of location history, scheduled check-ins with a
configurable escalation, assistance cases with a real support workflow, a
Safety Operations Center for staff, roles enforced on the server, retention
and abuse protection.

It is installed the same way dm_rooms.py is: app_entry imports this module
and calls install_safeguard(main). Nothing in main.py changes, and every
helper that already exists there - the token, the user lookup, the audit log,
the mail sender, the database handle - is reused rather than copied.

What this module deliberately does NOT do:
  * no claim of any link to the police, the tourism police, an ambulance
    service or any government body. Support is the platform's own team;
  * no "protected"/"safe" verdict. States are factual: session active or
    paused, location permission required, last update at <time>;
  * no fabricated coordinates and no interpolation between real points;
  * no background worker is pretended. A sweep runs when the API is used and
    when the scheduled tick calls it; the UI says so in plain words.
"""

import os
import re
import secrets
import time
import threading
from datetime import datetime, timedelta

from flask import jsonify, request, g, send_from_directory
from bson import ObjectId


# ---------------------------------------------------------------- constants

SESSIONS = 'safety_sessions'
LOCATIONS = 'safety_locations'
CHECKINS = 'safety_checkins'
CASES = 'safety_cases'
EVENTS = 'safety_case_events'
MESSAGES = 'safety_case_messages'
NOTES = 'safety_case_notes'
CONTACTS = 'safety_trusted_contacts'
STAFF = 'safety_staff'
ACCESS_LOG = 'safety_access_log'
COUNTERS = 'safety_counters'
NOTIFICATIONS = 'community_notifications'

RETENTION_HOURS = int(os.environ.get('SAFETY_RETENTION_HOURS', '24') or 24)
CASE_RETENTION_DAYS = int(os.environ.get('SAFETY_CASE_RETENTION_DAYS', '90') or 90)

INTERVAL_CHOICES = (1, 2, 3, 4)          # hours
GRACE_CHOICES = (15, 30, 60)             # minutes after a missed check-in
DURATION_CHOICES = (4, 8, 12, 24)        # hours a session may run

CASE_STATUSES = (
    'new', 'pending_review', 'assigned', 'contacting', 'awaiting_tourist',
    'in_progress', 'escalated', 'resolved', 'closed',
)

# Every allowed move. A status that is not listed here cannot be reached from
# the one on the row, so a stale page cannot walk a case backwards.
TRANSITIONS = {
    'new': ('pending_review', 'assigned', 'closed'),
    'pending_review': ('assigned', 'closed'),
    'assigned': ('contacting', 'in_progress', 'closed'),
    'contacting': ('awaiting_tourist', 'in_progress', 'escalated', 'closed'),
    'awaiting_tourist': ('in_progress', 'escalated', 'closed'),
    'in_progress': ('awaiting_tourist', 'escalated', 'resolved', 'closed'),
    'escalated': ('in_progress', 'resolved', 'closed'),
    'resolved': ('closed',),
    'closed': (),
}

OPEN_STATUSES = ('new', 'pending_review', 'assigned', 'contacting',
                 'awaiting_tourist', 'in_progress', 'escalated')

REQUEST_TYPES = {
    'lost_destination': 'Lost or unable to find destination',
    'transport': 'Transportation problem',
    'medical_info': 'Medical assistance information',
    'lost_belongings': 'Lost belongings',
    'language': 'Communication or language problem',
    'safety_concern': 'Safety concern',
    'emergency': 'Emergency - immediate danger',
    'other': 'Other',
}

# The words that make a request an emergency even when the page failed to send
# the emergency type. Classification can raise a case, never lower one.
EMERGENCY_WORDS = (
    'emergency', 'urgent', 'help me', 'danger', 'dangerous', 'attack',
    'attacked', 'robbed', 'robbery', 'kidnap', 'accident', 'bleeding',
    'injured', 'hurt', 'hospital', 'fire', 'drowning', 'assault',
    'طوارئ', 'خطر', 'خطورة', 'مساعدة', 'هجوم', 'سرقة', 'اتسرقت', 'حادث',
    'مصاب', 'إسعاف', 'اسعاف', 'مستشفى', 'غرق', 'حريقة', 'حريق', 'اعتداء',
)

MAX_DESCRIPTION = 2000
MAX_MESSAGE = 2000
MAX_NOTE = 2000
MAX_POINTS_PER_CALL = 60
POINTS_PER_TEN_MINUTES = 240
MAX_CASES_PER_DAY = 12

# The one paragraph the platform must never bury.
EMERGENCY_NOTICE = (
    'Smart Traveller AI Support is not an emergency service. If you are in '
    'immediate danger, contact the local emergency services in Egypt now '
    '(police 122, ambulance 123, tourist police 126) and then tell us here.'
)
EMERGENCY_NOTICE_AR = (
    'دعم Smart Traveller AI ليس جهة طوارئ. لو انت في خطر فوري اتصل بخدمات '
    'الطوارئ المحلية في مصر حالًا (الشرطة 122، الإسعاف 123، شرطة السياحة 126) '
    'وبعدين بلّغنا هنا.'
)

CASE_REF_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


# ---------------------------------------------------------------- utilities

def _now():
    return datetime.utcnow()


def _iso(value):
    if not value:
        return None
    if isinstance(value, str):
        return value
    return value.replace(microsecond=0).isoformat() + 'Z'


def _parse_dt(value):
    """A client timestamp as naive UTC, or None when it is not usable."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace('Z', '+00:00')
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(tz=None).replace(tzinfo=None) - (
            datetime.now() - datetime.utcnow())
    return parsed


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    return value.strip()[:limit]


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _oid(value):
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def _new_ref():
    body = ''.join(secrets.choice(CASE_REF_ALPHABET) for _ in range(6))
    return 'SG-' + body


_RATE = {}
_RATE_LOCK = threading.Lock()


def _rate_hit(key, limit, window_seconds):
    """A small in-process counter. It is honest about being per instance."""
    now = time.time()
    with _RATE_LOCK:
        hits = [stamp for stamp in _RATE.get(key, []) if now - stamp < window_seconds]
        if len(hits) >= limit:
            _RATE[key] = hits
            return False
        hits.append(now)
        _RATE[key] = hits
    return True


# ---------------------------------------------------------------- install

def install_safeguard(main):
    """Register every /api/safety route on the existing app.

    Returns the number of routes added. `main` is the module the rest of the
    API lives in, so the token, the user lookup, the audit log and the mail
    sender stay in one place.
    """
    app = main.app

    def db(name):
        return main.mongo.db[name]

    # ---- indexes: the rules that a race cannot talk its way around
    try:
        db(LOCATIONS).create_index(
            [('user_id', 1), ('client_event_id', 1)], unique=True)
        db(LOCATIONS).create_index([('session_id', 1), ('recorded_at', 1)])
        db(LOCATIONS).create_index([('received_at', 1)])
        db(SESSIONS).create_index([('user_id', 1), ('status', 1)])
        db(SESSIONS).create_index([('next_checkin_at', 1)])
        db(CHECKINS).create_index([('session_id', 1), ('status', 1)])
        db(CASES).create_index([('ref', 1)], unique=True)
        db(CASES).create_index([('username', 1), ('created_at', -1)])
        db(CASES).create_index([('status', 1), ('priority', 1)])
        db(EVENTS).create_index([('case_id', 1), ('at', 1)])
        db(MESSAGES).create_index([('case_id', 1), ('at', 1)])
        db(NOTES).create_index([('case_id', 1), ('at', 1)])
        db(CONTACTS).create_index([('user_id', 1)])
        db(STAFF).create_index([('username', 1)], unique=True)
    except Exception as error:  # pragma: no cover - a missing index must not stop boot
        app.logger.warning('safeguard indexes: %s', error)

    # ------------------------------------------------------------ auth

    def signed_in():
        """(user, None) for a valid token, else (None, response).

        This is main.require_signed_in_user's job, but /api/safety is not in
        main's PROTECTED_PREFIXES, so the same checks run here and put the
        caller on g.current_user exactly as the rest of the API expects.
        """
        if request.method == 'OPTIONS':
            # A browser asks before it sends the real call. The answer has to
            # be a 2xx or the browser refuses the request outright, so this
            # returns an empty 200 and the CORS layer adds its headers.
            return None, ('', 200)
        token, source = main.request_token()
        payload = main.read_auth_token(token)
        if not payload:
            return None, (jsonify({
                'status': 'error',
                'message': 'Sign in to use SafeGuard 360.',
                'code': 'auth_required',
            }), 401)
        user = main.get_user_by_id(payload.get('uid'))
        if not user:
            return None, (jsonify({
                'status': 'error',
                'message': 'Sign in to use SafeGuard 360.',
                'code': 'auth_required',
            }), 401)
        if int(payload.get('ver', 0) or 0) != int(user.get('token_version', 0) or 0):
            return None, (jsonify({
                'status': 'error',
                'message': 'Sign in to use SafeGuard 360.',
                'code': 'auth_required',
            }), 401)
        g.current_user = user
        g.token_source = source
        return user, None

    def safety_role(user):
        """'manager', 'agent' or None - read from the database, not the page."""
        if not user:
            return None
        try:
            if main.is_admin(user):
                return 'manager'
        except Exception:
            pass
        row = db(STAFF).find_one({'username': user.get('username'), 'active': True})
        if row:
            return row.get('role')
        if (user.get('role') or '') == 'service':
            return 'agent'
        return None

    def staff_or_error(need_manager=False):
        user, error = signed_in()
        if error:
            return None, error
        role = safety_role(user)
        if not role:
            return None, (jsonify({
                'status': 'error',
                'message': 'Safety staff only.',
                'code': 'safety_staff_required',
            }), 403)
        if need_manager and role != 'manager':
            return None, (jsonify({
                'status': 'error',
                'message': 'A safety manager does this.',
                'code': 'safety_manager_required',
            }), 403)
        return user, None

    def json_body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------ events

    def add_event(case, kind, actor=None, detail=None):
        """One append-only timeline row. Nobody edits or deletes these."""
        db(EVENTS).insert_one({
            'case_id': case['_id'],
            'ref': case.get('ref'),
            'kind': kind,
            'actor': actor,
            'detail': detail or {},
            'at': _now(),
        })

    def audit_access(actor, case, kind, detail=None):
        """Who looked at a case or at somebody's coordinates, and when."""
        db(ACCESS_LOG).insert_one({
            'actor_username': (actor or {}).get('username'),
            'actor_id': str((actor or {}).get('_id') or ''),
            'case_ref': case.get('ref') if case else None,
            'kind': kind,
            'detail': detail or {},
            'at': _now(),
        })

    def notify(username, kind, title, body, link=None):
        """A row the existing notification bell already reads."""
        if not username:
            return
        row = {
            'user': username,
            'kind': 'safety',
            'actor': 'Safety',
            'created_at': _now(),
            'read_at': None,
            'title': title,
            'body': body,
            'link': link,
        }
        try:
            if hasattr(main, 'notification_allowed'):
                if not main.notification_allowed({'username': username}, 'safety'):
                    return
        except Exception:
            pass
        try:
            db(NOTIFICATIONS).insert_one(row)
        except Exception as error:
            app.logger.warning('safeguard notify: %s', error)

    def notify_staff(title, body, link, except_username=None):
        rows = list(db(STAFF).find({'active': True}))
        seen = set()
        for row in rows:
            name = row.get('username')
            if not name or name in seen or name == except_username:
                continue
            seen.add(name)
            notify(name, 'safety', title, body, link)

    def case_link(ref):
        return '/safety-case.html?ref=' + str(ref)

    # ------------------------------------------------------------ cases

    def create_case(user, req_type, description, share_latest, share_history,
                    source='tourist', priority=None, session_id=None,
                    extra=None):
        """Write one case with its first timeline row. Returns the row."""
        ref = _new_ref()
        for _ in range(6):
            if not db(CASES).find_one({'ref': ref}):
                break
            ref = _new_ref()
        kind = req_type if req_type in REQUEST_TYPES else 'other'
        if priority is None:
            priority = 'emergency' if kind == 'emergency' else 'normal'
        row = {
            'ref': ref,
            'user_id': str(user.get('_id')),
            'username': user.get('username'),
            'type': kind,
            'type_label': REQUEST_TYPES[kind],
            'priority': priority,
            'status': 'new',
            'source': source,
            'description': description,
            'share_latest_location': bool(share_latest),
            'share_history': bool(share_history),
            'session_id': session_id,
            'created_at': _now(),
            'updated_at': _now(),
            'assigned_to': None,
            'assigned_username': None,
            'closed_at': None,
            'resolution': None,
            'tourist_unread': 0,
            'staff_unread': 1,
        }
        if extra:
            row.update(extra)
        db(CASES).insert_one(row)
        add_event(row, 'created', user.get('username'), {
            'type': kind, 'priority': priority, 'source': source})
        notify(user.get('username'), 'safety',
               'Request received - ' + ref,
               'Your ' + REQUEST_TYPES[kind].lower() + ' request is open. '
               'Our support team sees it now.',
               case_link(ref))
        if priority in ('high', 'emergency'):
            notify_staff('New ' + ('emergency' if priority == 'emergency' else 'high priority')
                         + ' request ' + ref,
                         (user.get('username') or 'A tourist') + ': '
                         + REQUEST_TYPES[kind], case_link(ref))
        else:
            notify_staff('New assistance request ' + ref,
                         (user.get('username') or 'A tourist') + ': '
                         + REQUEST_TYPES[kind], case_link(ref))
        return row

    def looks_emergency(text):
        lowered = (text or '').lower()
        return any(word in lowered for word in EMERGENCY_WORDS)

    # ------------------------------------------------------------ check-ins

    def advance_session(session):
        """After a confirmation, the next check-in is one interval later."""
        interval = int(session.get('checkin_interval_min') or 60)
        base = _now()
        if session.get('next_checkin_at') and session['next_checkin_at'] > base:
            base = session['next_checkin_at']
        db(SESSIONS).update_one({'_id': session['_id']}, {'$set': {
            'next_checkin_at': base + timedelta(minutes=interval),
            'updated_at': _now(),
        }})

    def sweep(username=None):
        """Turn due check-ins into reminders, misses and (if enabled) cases.

        Runs on every safety call and from the scheduled tick. It is the only
        thing that moves a check-in forward, and it never invents a state: a
        row changes only because its own due time has passed.
        """
        now = _now()
        query = {'status': 'active'}
        if username:
            query['username'] = username
        counts = {'notified': 0, 'reminded': 0, 'missed': 0, 'cases': 0}
        for session in list(db(SESSIONS).find(query)):
            due = session.get('next_checkin_at')
            if not due or due > now:
                continue
            grace = int(session.get('grace_minutes') or 30)
            open_row = db(CHECKINS).find_one({
                'session_id': session['_id'],
                'status': {'$in': ['pending', 'reminded']},
            })
            if open_row is None:
                fresh = {
                    'session_id': session['_id'],
                    'user_id': session['user_id'],
                    'username': session.get('username'),
                    'due_at': due,
                    'reminder_at': due + timedelta(minutes=max(5, grace // 2)),
                    'escalate_at': due + timedelta(minutes=grace),
                    'status': 'pending',
                    'created_at': now,
                    'confirmed_at': None,
                    'reminded_at': None,
                    'missed_at': None,
                    'case_ref': None,
                }
                db(CHECKINS).insert_one(fresh)
                notify(session.get('username'), 'safety',
                       'Safety check-in due',
                       'Open SafeGuard 360 and confirm you are okay.',
                       '/safety.html')
                counts['notified'] += 1
                # It may already be past its grace window (a late sweep, or a
                # check-in that was due while nobody called). It is judged in
                # this same run instead of waiting for the next one.
                open_row = fresh
            if (open_row.get('status') == 'pending'
                    and now >= open_row.get('reminder_at', now)):
                db(CHECKINS).update_one({'_id': open_row['_id']}, {'$set': {
                    'status': 'reminded', 'reminded_at': now}})
                notify(session.get('username'), 'safety',
                       'Reminder: safety check-in',
                       'We have not had your check-in yet. Confirm you are '
                       'okay, or ask for help.', '/safety.html')
                counts['reminded'] += 1
            if now >= open_row.get('escalate_at', now):
                db(CHECKINS).update_one({'_id': open_row['_id']}, {'$set': {
                    'status': 'missed', 'missed_at': now}})
                counts['missed'] += 1
                # The schedule moves on: one missed check-in is one event, not
                # a reason to raise the same alarm again every minute.
                db(SESSIONS).update_one({'_id': session['_id']}, {'$set': {
                    'next_checkin_at': now + timedelta(
                        minutes=int(session.get('checkin_interval_min') or 60)),
                    'updated_at': now}})
                if session.get('escalation_enabled'):
                    user = {'_id': session['user_id'],
                            'username': session.get('username')}
                    case = create_case(
                        user, 'safety_concern',
                        'Missed safety check-in. The check-in due at '
                        + _iso(open_row.get('due_at')) + ' was not confirmed '
                        'within ' + str(grace) + ' minutes. This is not a '
                        'finding that the tourist is missing.',
                        bool(session.get('share_location')),
                        bool(session.get('share_location')),
                        source='checkin', priority='high',
                        session_id=session['_id'],
                        extra={'checkin_id': str(open_row['_id'])})
                    db(CHECKINS).update_one({'_id': open_row['_id']}, {'$set': {
                        'case_ref': case['ref']}})
                    add_event(case, 'checkin_missed', 'system', {
                        'due_at': _iso(open_row.get('due_at'))})
                    counts['cases'] += 1
        return counts

    def purge_expired():
        """Location rows past the retention window are deleted, not hidden."""
        cutoff = _now() - timedelta(hours=RETENTION_HOURS)
        try:
            result = db(LOCATIONS).delete_many({'received_at': {'$lt': cutoff}})
            return result.deleted_count
        except Exception as error:
            app.logger.warning('safeguard purge: %s', error)
            return 0

    # ============================================================ tourist

    def session_payload(session):
        if not session:
            return None
        return {
            'id': str(session['_id']),
            'status': session.get('status'),
            'started_at': _iso(session.get('started_at')),
            'paused_at': _iso(session.get('paused_at')),
            'ended_at': _iso(session.get('ended_at')),
            'checkin_interval_min': session.get('checkin_interval_min'),
            'grace_minutes': session.get('grace_minutes'),
            'duration_hours': session.get('duration_hours'),
            'escalation_enabled': bool(session.get('escalation_enabled')),
            'share_location': bool(session.get('share_location')),
            'notify_method': session.get('notify_method'),
            'next_checkin_at': _iso(session.get('next_checkin_at')),
            'ends_at': _iso(session.get('ends_at')),
            'consent_at': _iso((session.get('consent') or {}).get('at')),
        }

    def current_session(user):
        return db(SESSIONS).find_one(
            {'user_id': str(user['_id']), 'status': {'$in': ['active', 'paused']}},
            sort=[('started_at', -1)])

    def latest_location(user_id):
        return db(LOCATIONS).find_one(
            {'user_id': user_id}, sort=[('recorded_at', -1)])

    @app.route('/api/safety/config', methods=['GET', 'OPTIONS'])
    def sg_config():
        user, error = signed_in()
        if error:
            return error
        return jsonify({
            'status': 'ok',
            'phase': 'Phase 1 - platform support only',
            'retention_hours': RETENTION_HOURS,
            'case_retention_days': CASE_RETENTION_DAYS,
            'intervals': list(INTERVAL_CHOICES),
            'grace_options': list(GRACE_CHOICES),
            'durations': list(DURATION_CHOICES),
            'request_types': REQUEST_TYPES,
            'emergency_notice': EMERGENCY_NOTICE,
            'emergency_notice_ar': EMERGENCY_NOTICE_AR,
            'roles': {
                'you': safety_role(user) or 'tourist',
            },
            'limits': {
                'description': MAX_DESCRIPTION,
                'message': MAX_MESSAGE,
                'points_per_call': MAX_POINTS_PER_CALL,
            },
            'server_time': _iso(_now()),
        })

    @app.route('/api/safety/overview', methods=['GET', 'OPTIONS'])
    def sg_overview():
        user, error = signed_in()
        if error:
            return error
        sweep(user.get('username'))
        purge_expired()
        session = current_session(user)
        last = latest_location(str(user['_id']))
        checkin = None
        if session:
            checkin = db(CHECKINS).find_one(
                {'session_id': session['_id']}, sort=[('due_at', -1)])
        open_cases = db(CASES).count_documents(
            {'username': user.get('username'), 'status': {'$in': list(OPEN_STATUSES)}})
        contacts = list(db(CONTACTS).find(
            {'user_id': str(user['_id']), 'revoked_at': None}))
        stale = False
        if last and last.get('recorded_at'):
            stale = (_now() - last['recorded_at']) > timedelta(minutes=15)
        return jsonify({
            'status': 'ok',
            'server_time': _iso(_now()),
            'session': session_payload(session),
            'location': {
                'sharing': bool(session and session.get('status') == 'active'
                                and session.get('share_location')),
                'last_update_at': _iso((last or {}).get('recorded_at')),
                'last_received_at': _iso((last or {}).get('received_at')),
                'last': ({
                    'lat': last.get('lat'),
                    'lng': last.get('lng'),
                    'accuracy': last.get('accuracy'),
                    'recorded_at': _iso(last.get('recorded_at')),
                } if last else None),
                'stale': stale,
                'retention_hours': RETENTION_HOURS,
            },
            'checkin': ({
                'id': str(checkin['_id']),
                'status': checkin.get('status'),
                'due_at': _iso(checkin.get('due_at')),
                'escalate_at': _iso(checkin.get('escalate_at')),
                'case_ref': checkin.get('case_ref'),
            } if checkin else None),
            'open_cases': open_cases,
            'trusted_contacts': {
                'total': len(contacts),
                'verified': len([c for c in contacts if c.get('status') == 'verified']),
            },
            'emergency_notice': EMERGENCY_NOTICE,
            'emergency_notice_ar': EMERGENCY_NOTICE_AR,
        })

    @app.route('/api/safety/session/start', methods=['POST', 'OPTIONS'])
    def sg_session_start():
        user, error = signed_in()
        if error:
            return error
        data = json_body()
        if data.get('consent_location') is not True:
            return jsonify({
                'status': 'error',
                'message': 'Location sharing needs your explicit agreement.',
                'code': 'consent_required',
            }), 400
        interval = data.get('checkin_interval_min')
        if interval not in INTERVAL_CHOICES:
            interval = 1
        grace = data.get('grace_minutes')
        if grace not in GRACE_CHOICES:
            grace = 30
        duration = data.get('duration_hours')
        if duration not in DURATION_CHOICES:
            duration = 8
        if current_session(user):
            return jsonify({
                'status': 'error',
                'message': 'You already have a safety session open.',
                'code': 'session_exists',
            }), 409
        if not _rate_hit('session-start:' + str(user['_id']), 10, 600):
            return jsonify({'status': 'error', 'message': 'Too many attempts.',
                            'code': 'rate_limited'}), 429
        now = _now()
        row = {
            'user_id': str(user['_id']),
            'username': user.get('username'),
            'status': 'active',
            'started_at': now,
            'paused_at': None,
            'ended_at': None,
            'consent': {
                'location': True,
                'at': now,
                'text_version': 'safeguard-consent-1',
                'ip': main.client_ip(),
            },
            'share_location': True,
            'checkin_interval_min': int(interval) * 60,
            'grace_minutes': int(grace),
            'duration_hours': int(duration),
            'escalation_enabled': bool(data.get('escalation_enabled')),
            'notify_method': 'inapp',
            'next_checkin_at': now + timedelta(minutes=int(interval) * 60),
            'ends_at': now + timedelta(hours=int(duration)),
            'created_at': now,
            'updated_at': now,
        }
        db(SESSIONS).insert_one(row)
        return jsonify({'status': 'ok', 'session': session_payload(row)})

    @app.route('/api/safety/session/pause', methods=['POST', 'OPTIONS'])
    def sg_session_pause():
        user, error = signed_in()
        if error:
            return error
        session = current_session(user)
        if not session or session.get('status') != 'active':
            return jsonify({'status': 'error', 'message': 'No active session.',
                            'code': 'no_active_session'}), 409
        db(SESSIONS).update_one({'_id': session['_id']}, {'$set': {
            'status': 'paused', 'paused_at': _now(), 'updated_at': _now()}})
        session['status'] = 'paused'
        return jsonify({'status': 'ok', 'session': session_payload(session)})

    @app.route('/api/safety/session/resume', methods=['POST', 'OPTIONS'])
    def sg_session_resume():
        user, error = signed_in()
        if error:
            return error
        session = current_session(user)
        if not session or session.get('status') != 'paused':
            return jsonify({'status': 'error', 'message': 'No paused session.',
                            'code': 'no_paused_session'}), 409
        now = _now()
        db(SESSIONS).update_one({'_id': session['_id']}, {'$set': {
            'status': 'active', 'paused_at': None, 'updated_at': now,
            'next_checkin_at': now + timedelta(
                minutes=int(session.get('checkin_interval_min') or 60))}})
        session['status'] = 'active'
        session['next_checkin_at'] = now + timedelta(
            minutes=int(session.get('checkin_interval_min') or 60))
        return jsonify({'status': 'ok', 'session': session_payload(session)})

    @app.route('/api/safety/session/end', methods=['POST', 'OPTIONS'])
    def sg_session_end():
        user, error = signed_in()
        if error:
            return error
        data = json_body()
        if data.get('confirm') != 'end':
            return jsonify({
                'status': 'error',
                'message': 'Ending a session needs confirmation.',
                'code': 'confirm_required',
            }), 400
        session = current_session(user)
        if not session:
            return jsonify({'status': 'error', 'message': 'No open session.',
                            'code': 'no_session'}), 409
        now = _now()
        db(SESSIONS).update_one({'_id': session['_id']}, {'$set': {
            'status': 'ended', 'ended_at': now, 'updated_at': now}})
        db(CHECKINS).update_many(
            {'session_id': session['_id'], 'status': {'$in': ['pending', 'reminded']}},
            {'$set': {'status': 'cancelled', 'missed_at': None}})
        return jsonify({'status': 'ok',
                        'session': session_payload(dict(session, status='ended',
                                                        ended_at=now))})

    @app.route('/api/safety/session/settings', methods=['POST', 'OPTIONS'])
    def sg_session_settings():
        user, error = signed_in()
        if error:
            return error
        session = current_session(user)
        if not session:
            return jsonify({'status': 'error', 'message': 'No open session.',
                            'code': 'no_session'}), 409
        data = json_body()
        update = {'updated_at': _now()}
        if 'checkin_interval_min' in data:
            value = data.get('checkin_interval_min')
            if value not in INTERVAL_CHOICES:
                return jsonify({'status': 'error', 'message': 'Choose 1, 2, 3 or 4 hours.',
                                'code': 'bad_interval'}), 400
            update['checkin_interval_min'] = int(value) * 60
        if 'grace_minutes' in data:
            value = data.get('grace_minutes')
            if value not in GRACE_CHOICES:
                return jsonify({'status': 'error', 'message': 'Choose 15, 30 or 60 minutes.',
                                'code': 'bad_grace'}), 400
            update['grace_minutes'] = int(value)
        if 'escalation_enabled' in data:
            update['escalation_enabled'] = bool(data.get('escalation_enabled'))
        if 'share_location' in data:
            update['share_location'] = bool(data.get('share_location'))
        if 'checkin_interval_min' in update:
            update['next_checkin_at'] = _now() + timedelta(
                minutes=update['checkin_interval_min'])
            db(CHECKINS).update_many(
                {'session_id': session['_id'], 'status': {'$in': ['pending', 'reminded']}},
                {'$set': {'status': 'cancelled'}})
        db(SESSIONS).update_one({'_id': session['_id']}, {'$set': update})
        session.update(update)
        return jsonify({'status': 'ok', 'session': session_payload(session)})

    # ------------------------------------------------------- locations

    def valid_point(raw, session):
        """(point, problem). A point is stored only when every field holds."""
        if not isinstance(raw, dict):
            return None, 'not_an_object'
        lat = _num(raw.get('lat'))
        lng = _num(raw.get('lng'))
        if lat is None or lng is None:
            return None, 'missing_coordinates'
        if lat < -90 or lat > 90 or lng < -180 or lng > 180:
            return None, 'out_of_range'
        if lat == 0 and lng == 0:
            return None, 'null_island'
        recorded = _parse_dt(raw.get('recorded_at'))
        if recorded is None:
            return None, 'bad_timestamp'
        now = _now()
        if recorded > now + timedelta(minutes=5):
            return None, 'timestamp_in_future'
        if recorded < now - timedelta(hours=RETENTION_HOURS + 1):
            return None, 'timestamp_too_old'
        if session.get('started_at') and recorded < session['started_at'] - timedelta(minutes=10):
            return None, 'before_session'
        accuracy = _num(raw.get('accuracy'))
        if accuracy is not None and (accuracy < 0 or accuracy > 100000):
            accuracy = None
        client_id = _text(raw.get('client_event_id'), 64)
        if not client_id:
            return None, 'missing_event_id'
        source = raw.get('source')
        if source not in ('device', 'network', 'manual'):
            source = 'device'
        return {
            'lat': round(lat, 6),
            'lng': round(lng, 6),
            'accuracy': accuracy,
            'recorded_at': recorded,
            'client_event_id': client_id,
            'source': source,
        }, None

    @app.route('/api/safety/locations', methods=['POST', 'OPTIONS'])
    def sg_locations_post():
        user, error = signed_in()
        if error:
            return error
        session = current_session(user)
        if not session or session.get('status') != 'active':
            return jsonify({
                'status': 'error',
                'message': 'Location is only accepted during an active session.',
                'code': 'no_active_session',
            }), 409
        if not session.get('share_location'):
            return jsonify({
                'status': 'error',
                'message': 'Location sharing is off for this session.',
                'code': 'sharing_off',
            }), 409
        data = json_body()
        points = data.get('points')
        if not isinstance(points, list) or not points:
            return jsonify({'status': 'error', 'message': 'points is required.',
                            'code': 'bad_points'}), 400
        if len(points) > MAX_POINTS_PER_CALL:
            return jsonify({'status': 'error', 'message': 'Too many points in one call.',
                            'code': 'too_many_points'}), 400
        now = _now()
        accepted = []
        rejected = {}
        limited = 0
        for raw in points:
            point, problem = valid_point(raw, session)
            if problem:
                rejected[problem] = rejected.get(problem, 0) + 1
                continue
            if not _rate_hit('points:' + str(user['_id']),
                             POINTS_PER_TEN_MINUTES, 600):
                limited += 1
                continue
            point.update({
                'user_id': str(user['_id']),
                'username': user.get('username'),
                'session_id': session['_id'],
                'received_at': now,
            })
            accepted.append(point)
        inserted = 0
        duplicates = 0
        if accepted:
            try:
                result = db(LOCATIONS).insert_many(accepted, ordered=False)
                inserted = len(result.inserted_ids)
            except Exception as bulk_error:
                # A duplicate event id is the network retrying, not a second
                # position. The unique index refuses it and we count it.
                details = getattr(bulk_error, 'details', None) or {}
                inserted = int(details.get('nInserted') or 0)
                duplicates = len(accepted) - inserted
        return jsonify({
            'status': 'ok',
            'accepted': inserted,
            'duplicates': duplicates,
            'rejected': rejected,
            'rate_limited': limited,
            'server_time': _iso(now),
        })

    def gaps_between(points, step_minutes=10):
        """The real holes in a route. Nothing is filled in.

        Ten minutes without an update is a hole worth showing; the page never
        draws a line across one.
        """
        gaps = []
        threshold = max(10, int(step_minutes or 10))
        for previous, following in zip(points, points[1:]):
            delta = following['recorded_at'] - previous['recorded_at']
            if delta > timedelta(minutes=threshold):
                gaps.append({
                    'from': _iso(previous['recorded_at']),
                    'to': _iso(following['recorded_at']),
                    'minutes': int(delta.total_seconds() // 60),
                })
        return gaps

    def location_points(user_id, hours=RETENTION_HOURS, session_id=None):
        cutoff = _now() - timedelta(hours=hours)
        query = {'user_id': user_id, 'recorded_at': {'$gte': cutoff}}
        if session_id:
            query['session_id'] = session_id
        return list(db(LOCATIONS).find(query).sort('recorded_at', 1))

    @app.route('/api/safety/locations', methods=['GET', 'OPTIONS'])
    def sg_locations_get():
        user, error = signed_in()
        if error:
            return error
        purge_expired()
        session = current_session(user)
        points = location_points(str(user['_id']),
                                 session_id=session['_id'] if session else None)
        step = int((session or {}).get('checkin_interval_min') or 60)
        return jsonify({
            'status': 'ok',
            'retention_hours': RETENTION_HOURS,
            'session': session_payload(session),
            'count': len(points),
            'points': [{
                'lat': row['lat'],
                'lng': row['lng'],
                'accuracy': row.get('accuracy'),
                'recorded_at': _iso(row['recorded_at']),
                'received_at': _iso(row.get('received_at')),
                'source': row.get('source'),
            } for row in points],
            'gaps': gaps_between(points),
            'server_time': _iso(_now()),
        })

    # -------------------------------------------------------- check-ins

    @app.route('/api/safety/checkins', methods=['GET', 'OPTIONS'])
    def sg_checkins_get():
        user, error = signed_in()
        if error:
            return error
        sweep(user.get('username'))
        session = current_session(user)
        rows = []
        if session:
            for row in db(CHECKINS).find({'session_id': session['_id']}).sort('due_at', -1).limit(50):
                rows.append({
                    'id': str(row['_id']),
                    'status': row.get('status'),
                    'due_at': _iso(row.get('due_at')),
                    'confirmed_at': _iso(row.get('confirmed_at')),
                    'reminded_at': _iso(row.get('reminded_at')),
                    'missed_at': _iso(row.get('missed_at')),
                    'case_ref': row.get('case_ref'),
                })
        return jsonify({'status': 'ok', 'session': session_payload(session),
                        'checkins': rows, 'server_time': _iso(_now())})

    @app.route('/api/safety/checkins/confirm', methods=['POST', 'OPTIONS'])
    def sg_checkin_confirm():
        user, error = signed_in()
        if error:
            return error
        session = current_session(user)
        if not session:
            return jsonify({'status': 'error', 'message': 'No open session.',
                            'code': 'no_session'}), 409
        data = json_body()
        checkin_id = _oid(data.get('checkin_id'))
        query = {'session_id': session['_id'],
                 'status': {'$in': ['pending', 'reminded']}}
        if checkin_id:
            query['_id'] = checkin_id
        row = db(CHECKINS).find_one(query, sort=[('due_at', -1)])
        if not row:
            advance_session(session)
            return jsonify({'status': 'ok', 'confirmed': None,
                            'message': 'No check-in was waiting.',
                            'next_checkin_at': _iso(session.get('next_checkin_at'))})
        now = _now()
        db(CHECKINS).update_one({'_id': row['_id']}, {'$set': {
            'status': 'confirmed', 'confirmed_at': now}})
        advance_session(session)
        session = db(SESSIONS).find_one({'_id': session['_id']})
        return jsonify({'status': 'ok',
                        'confirmed': {'id': str(row['_id']), 'confirmed_at': _iso(now)},
                        'session': session_payload(session)})

    # ------------------------------------------------------------ cases

    def case_public(row, with_messages=False):
        data = {
            'ref': row.get('ref'),
            'type': row.get('type'),
            'type_label': REQUEST_TYPES.get(row.get('type'), 'Other'),
            'priority': row.get('priority'),
            'status': row.get('status'),
            'created_at': _iso(row.get('created_at')),
            'updated_at': _iso(row.get('updated_at')),
            'assigned': bool(row.get('assigned_username')),
            'assigned_username': row.get('assigned_username'),
            'share_latest_location': bool(row.get('share_latest_location')),
            'share_history': bool(row.get('share_history')),
            'resolution': row.get('resolution'),
            'closed_at': _iso(row.get('closed_at')),
            'unread': int(row.get('tourist_unread') or 0),
        }
        if with_messages:
            data['description'] = row.get('description')
            data['messages'] = [{
                'id': str(m['_id']),
                'from': m.get('from_role'),
                'author': m.get('author'),
                'body': m.get('body'),
                'at': _iso(m.get('at')),
                'read_at': _iso(m.get('read_at')),
            } for m in db(MESSAGES).find({'case_id': row['_id']}).sort('at', 1).limit(500)]
            data['events'] = [{
                'kind': e.get('kind'),
                'at': _iso(e.get('at')),
                'actor': e.get('actor'),
            } for e in db(EVENTS).find(
                {'case_id': row['_id'],
                 'kind': {'$nin': ['internal_note', 'assigned', 'status_changed']}}
            ).sort('at', 1).limit(200)]
        return data

    def own_case(user, ref):
        return db(CASES).find_one({'ref': str(ref), 'username': user.get('username')})

    @app.route('/api/safety/cases', methods=['GET', 'OPTIONS'])
    def sg_cases_list():
        user, error = signed_in()
        if error:
            return error
        limit = max(1, min(int(request.args.get('limit') or 20), 50))
        before = _parse_dt(request.args.get('before'))
        query = {'username': user.get('username')}
        if before:
            query['created_at'] = {'$lt': before}
        rows = list(db(CASES).find(query).sort('created_at', -1).limit(limit + 1))
        more = len(rows) > limit
        rows = rows[:limit]
        return jsonify({
            'status': 'ok',
            'cases': [case_public(row) for row in rows],
            'next_before': _iso(rows[-1]['created_at']) if more and rows else None,
        })

    @app.route('/api/safety/cases', methods=['POST', 'OPTIONS'])
    def sg_case_create():
        user, error = signed_in()
        if error:
            return error
        data = json_body()
        req_type = data.get('type')
        if req_type not in REQUEST_TYPES:
            return jsonify({'status': 'error', 'message': 'Choose what you need.',
                            'code': 'bad_type'}), 400
        description = _text(data.get('description'), MAX_DESCRIPTION)
        if len(description) < 3:
            return jsonify({'status': 'error',
                            'message': 'Tell us briefly what happened.',
                            'code': 'description_required'}), 400
        emergency = req_type == 'emergency' or looks_emergency(description)
        # An emergency is never turned away by a counter. Anything else is
        # capped so one account cannot flood the desk.
        if not emergency:
            day_ago = _now() - timedelta(days=1)
            recent = db(CASES).count_documents(
                {'username': user.get('username'), 'created_at': {'$gte': day_ago}})
            if recent >= MAX_CASES_PER_DAY:
                return jsonify({
                    'status': 'error',
                    'message': 'You already have several open requests. Our team '
                               'is on them. For an emergency, choose the emergency '
                               'type or contact local emergency services.',
                    'code': 'too_many_requests',
                }), 429
        session = current_session(user)
        latest = latest_location(str(user['_id']))
        row = create_case(
            user, req_type, description,
            bool(data.get('share_latest_location')) and bool(latest),
            bool(data.get('share_history')),
            source='tourist',
            priority='emergency' if emergency else 'normal',
            session_id=session['_id'] if session else None)
        return jsonify({
            'status': 'ok',
            'case': case_public(row),
            'emergency': emergency,
            'emergency_notice': EMERGENCY_NOTICE,
            'emergency_notice_ar': EMERGENCY_NOTICE_AR,
            'location_shared': bool(row.get('share_latest_location')),
            'server_time': _iso(_now()),
        })

    @app.route('/api/safety/cases/<ref>', methods=['GET', 'OPTIONS'])
    def sg_case_get(ref):
        user, error = signed_in()
        if error:
            return error
        row = own_case(user, ref)
        if not row:
            return jsonify({'status': 'error', 'message': 'No such case.',
                            'code': 'not_found'}), 404
        return jsonify({'status': 'ok', 'case': case_public(row, with_messages=True)})

    @app.route('/api/safety/cases/<ref>/messages', methods=['POST', 'OPTIONS'])
    def sg_case_message(ref):
        user, error = signed_in()
        if error:
            return error
        row = own_case(user, ref)
        if not row:
            return jsonify({'status': 'error', 'message': 'No such case.',
                            'code': 'not_found'}), 404
        if row.get('status') in ('closed',):
            return jsonify({'status': 'error', 'message': 'This case is closed.',
                            'code': 'case_closed'}), 409
        body = _text(json_body().get('body'), MAX_MESSAGE)
        if len(body) < 1:
            return jsonify({'status': 'error', 'message': 'Write a message.',
                            'code': 'empty_message'}), 400
        if not _rate_hit('case-msg:' + str(user['_id']), 40, 600):
            return jsonify({'status': 'error', 'message': 'Slow down.',
                            'code': 'rate_limited'}), 429
        now = _now()
        db(MESSAGES).insert_one({
            'case_id': row['_id'], 'ref': row.get('ref'),
            'from_role': 'tourist', 'author': user.get('username'),
            'body': body, 'at': now, 'read_at': None,
        })
        db(CASES).update_one({'_id': row['_id']}, {'$set': {
            'updated_at': now}, '$inc': {'staff_unread': 1}})
        add_event(row, 'tourist_message', user.get('username'))
        notify_staff('New message on ' + row['ref'],
                     (user.get('username') or 'A tourist') + ' wrote on their case.',
                     '/safety-ops.html?ref=' + row['ref'])
        return jsonify({'status': 'ok', 'at': _iso(now)})

    @app.route('/api/safety/cases/<ref>/read', methods=['POST', 'OPTIONS'])
    def sg_case_read(ref):
        user, error = signed_in()
        if error:
            return error
        row = own_case(user, ref)
        if not row:
            return jsonify({'status': 'error', 'message': 'No such case.',
                            'code': 'not_found'}), 404
        db(MESSAGES).update_many(
            {'case_id': row['_id'], 'from_role': 'agent', 'read_at': None},
            {'$set': {'read_at': _now()}})
        db(CASES).update_one({'_id': row['_id']}, {'$set': {'tourist_unread': 0}})
        return jsonify({'status': 'ok'})

    @app.route('/api/safety/cases/<ref>/close', methods=['POST', 'OPTIONS'])
    def sg_case_close(ref):
        user, error = signed_in()
        if error:
            return error
        row = own_case(user, ref)
        if not row:
            return jsonify({'status': 'error', 'message': 'No such case.',
                            'code': 'not_found'}), 404
        if row.get('status') not in ('new', 'pending_review'):
            return jsonify({
                'status': 'error',
                'message': 'Our team is already working on this one. Ask them to '
                           'close it instead.',
                'code': 'cannot_close',
            }), 409
        now = _now()
        db(CASES).update_one({'_id': row['_id']}, {'$set': {
            'status': 'closed', 'closed_at': now, 'updated_at': now,
            'resolution': 'closed_by_tourist'}})
        add_event(row, 'closed', user.get('username'), {'by': 'tourist'})
        return jsonify({'status': 'ok'})

    # ------------------------------------------------- trusted contacts

    EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,120}\.[A-Za-z]{2,}$')
    PHONE_RE = re.compile(r'^\+?[0-9][0-9 \-]{6,19}$')

    def contact_public(row):
        return {
            'id': str(row['_id']),
            'name': row.get('name'),
            'channel': row.get('channel'),
            'value': row.get('value'),
            'status': row.get('status'),
            'created_at': _iso(row.get('created_at')),
            'verified_at': _iso(row.get('verified_at')),
            'share_latest_location': bool(row.get('share_latest_location')),
            'notify_on_missed': bool(row.get('notify_on_missed')),
        }

    @app.route('/api/safety/contacts', methods=['GET', 'OPTIONS'])
    def sg_contacts_list():
        user, error = signed_in()
        if error:
            return error
        rows = db(CONTACTS).find(
            {'user_id': str(user['_id']), 'revoked_at': None}).sort('created_at', -1)
        return jsonify({'status': 'ok', 'contacts': [contact_public(r) for r in rows]})

    @app.route('/api/safety/contacts', methods=['POST', 'OPTIONS'])
    def sg_contact_add():
        user, error = signed_in()
        if error:
            return error
        data = json_body()
        name = _text(data.get('name'), 60)
        channel = data.get('channel')
        value = _text(data.get('value'), 160)
        if len(name) < 2:
            return jsonify({'status': 'error', 'message': "Write the contact's name.",
                            'code': 'name_required'}), 400
        if channel not in ('email', 'phone'):
            return jsonify({'status': 'error', 'message': 'Choose email or phone.',
                            'code': 'bad_channel'}), 400
        if channel == 'email' and not EMAIL_RE.match(value):
            return jsonify({'status': 'error', 'message': 'That email does not look right.',
                            'code': 'bad_email'}), 400
        if channel == 'phone' and not PHONE_RE.match(value):
            return jsonify({'status': 'error', 'message': 'That number does not look right.',
                            'code': 'bad_phone'}), 400
        if not _rate_hit('contact:' + str(user['_id']), 10, 3600):
            return jsonify({'status': 'error', 'message': 'Too many contacts added.',
                            'code': 'rate_limited'}), 429
        existing = db(CONTACTS).count_documents(
            {'user_id': str(user['_id']), 'revoked_at': None})
        if existing >= 5:
            return jsonify({'status': 'error',
                            'message': 'You can keep up to five trusted contacts.',
                            'code': 'too_many_contacts'}), 409
        token = secrets.token_urlsafe(24)
        now = _now()
        row = {
            'user_id': str(user['_id']),
            'username': user.get('username'),
            'name': name,
            'channel': channel,
            'value': value,
            'status': 'pending_verification',
            'token': token,
            'token_expires_at': now + timedelta(days=7),
            'created_at': now,
            'verified_at': None,
            'revoked_at': None,
            'share_latest_location': bool(data.get('share_latest_location')),
            'notify_on_missed': bool(data.get('notify_on_missed')),
            'delivery': [],
        }
        if channel == 'phone':
            # Phase 1 has no SMS gateway. Saying so is the honest answer: a
            # phone contact cannot be verified, so it never receives anything.
            row['status'] = 'channel_unavailable'
            db(CONTACTS).insert_one(row)
            return jsonify({
                'status': 'ok',
                'contact': contact_public(row),
                'message': 'Phone contacts need SMS, which the platform does not '
                           'send in Phase 1. Add an email address instead - it is '
                           'the only channel that can be verified today.',
                'delivered': False,
            })
        link = 'https://smart-ai.runasp.net/safety.html?verify_contact=' + token
        subject = 'Confirm your trusted contact on Smart Traveller AI'
        body = (
            (user.get('username') or 'A Smart Traveller AI member') +
            ' added you as a trusted contact on Smart Traveller AI SafeGuard 360.\n\n'
            'If you agree, open this page and sign in as this account to confirm:\n'
            + link + '\n\n'
            'The link expires in 7 days. If you were not expecting this, ignore '
            'this message: nothing is shared with you until it is confirmed.\n\n'
            'No location details are sent by email.\n')
        delivered = False
        note = 'not_sent'
        try:
            delivered = bool(main.deliver_mail(value, subject, body))
            note = 'accepted_by_mailer' if delivered else 'mailer_refused'
        except Exception as error:
            note = 'mailer_error: ' + str(error)[:120]
        row['delivery'] = [{'at': now, 'channel': 'email', 'status': note}]
        db(CONTACTS).insert_one(row)
        return jsonify({
            'status': 'ok',
            'contact': contact_public(row),
            'delivered': delivered,
            'delivery_note': note,
            'message': ('Verification email sent. Nothing is shared with this '
                        'contact until they confirm.')
                       if delivered else
                       ('We could not send the verification email just now. The '
                        'contact stays unverified and receives nothing.'),
        })

    @app.route('/api/safety/contacts/verify', methods=['POST', 'OPTIONS'])
    def sg_contact_verify():
        user, error = signed_in()
        if error:
            return error
        token = _text(json_body().get('token'), 200)
        if not token:
            return jsonify({'status': 'error', 'message': 'Token missing.',
                            'code': 'bad_token'}), 400
        row = db(CONTACTS).find_one({'token': token, 'revoked_at': None})
        if not row:
            return jsonify({'status': 'error', 'message': 'That link is not valid.',
                            'code': 'not_found'}), 404
        if row.get('user_id') != str(user['_id']):
            return jsonify({'status': 'error', 'message': 'That link belongs to '
                            'another account.', 'code': 'not_yours'}), 403
        if row.get('token_expires_at') and row['token_expires_at'] < _now():
            return jsonify({'status': 'error', 'message': 'That link has expired.',
                            'code': 'expired'}), 410
        now = _now()
        db(CONTACTS).update_one({'_id': row['_id']}, {'$set': {
            'status': 'verified', 'verified_at': now, 'token': None}})
        return jsonify({'status': 'ok', 'contact': contact_public(
            dict(row, status='verified', verified_at=now))})

    @app.route('/api/safety/contacts/<contact_id>', methods=['DELETE', 'OPTIONS'])
    def sg_contact_revoke(contact_id):
        user, error = signed_in()
        if error:
            return error
        oid = _oid(contact_id)
        row = db(CONTACTS).find_one({'_id': oid, 'user_id': str(user['_id'])}) if oid else None
        if not row:
            return jsonify({'status': 'error', 'message': 'No such contact.',
                            'code': 'not_found'}), 404
        db(CONTACTS).update_one({'_id': row['_id']}, {'$set': {
            'revoked_at': _now(), 'status': 'revoked', 'token': None}})
        return jsonify({'status': 'ok'})

    # ------------------------------------------------- consent / retention

    @app.route('/api/safety/consent', methods=['GET', 'OPTIONS'])
    def sg_consent_get():
        user, error = signed_in()
        if error:
            return error
        session = current_session(user)
        return jsonify({
            'status': 'ok',
            'session': session_payload(session),
            'consent': ({
                'location': bool(session.get('share_location')),
                'at': _iso((session.get('consent') or {}).get('at')),
                'text_version': (session.get('consent') or {}).get('text_version'),
            } if session else None),
            'retention_hours': RETENTION_HOURS,
            'case_retention_days': CASE_RETENTION_DAYS,
            'policy': {
                'collected': 'Coordinates, accuracy, the time the device recorded '
                             'them and the time the server received them, only '
                             'while a session is active and sharing is on.',
                'why': 'So you can see your own route and, if you ask for help, so '
                       'the support team can see what you authorized.',
                'who': 'You, and safety staff handling a case you opened and '
                       'authorized. Every staff read is written to an access log.',
                'kept': str(RETENTION_HOURS) + ' hours for locations. Case records '
                        'follow a separate policy of ' + str(CASE_RETENTION_DAYS) +
                        ' days after closure, because a case is evidence.',
                'stop': 'Pause or end the session, or turn sharing off. You can '
                        'also delete your location history now.',
                'delete': 'DELETE /api/safety/locations removes every stored point '
                          'for this account immediately.',
            },
        })

    @app.route('/api/safety/consent', methods=['POST', 'OPTIONS'])
    def sg_consent_set():
        user, error = signed_in()
        if error:
            return error
        data = json_body()
        share = data.get('share_location')
        if not isinstance(share, bool):
            return jsonify({'status': 'error', 'message': 'share_location is true or false.',
                            'code': 'bad_value'}), 400
        session = current_session(user)
        if not session:
            return jsonify({'status': 'error', 'message': 'No open session.',
                            'code': 'no_session'}), 409
        now = _now()
        db(SESSIONS).update_one({'_id': session['_id']}, {'$set': {
            'share_location': share, 'updated_at': now}})
        db(SESSIONS).update_one({'_id': session['_id']}, {'$push': {
            'consent_log': {'at': now, 'share_location': share,
                            'ip': main.client_ip()}}})
        return jsonify({'status': 'ok', 'sharing': share})

    @app.route('/api/safety/locations', methods=['DELETE', 'OPTIONS'])
    def sg_locations_delete():
        user, error = signed_in()
        if error:
            return error
        result = db(LOCATIONS).delete_many({'user_id': str(user['_id'])})
        db(ACCESS_LOG).insert_one({
            'actor_username': user.get('username'),
            'actor_id': str(user['_id']),
            'case_ref': None,
            'kind': 'tourist_deleted_locations',
            'detail': {'deleted': result.deleted_count},
            'at': _now(),
        })
        return jsonify({'status': 'ok', 'deleted': result.deleted_count})

    # ------------------------------------------------------------- tick

    @app.route('/api/safety/tick', methods=['GET', 'POST', 'OPTIONS'])
    def sg_tick():
        """The scheduled sweep. Idempotent, cheap, and safe to call twice.

        It is the backend scheduler's entry point: no browser timer is
        involved. Anyone may call it; it returns counts only, and a 45 second
        floor between runs keeps a flood from turning into database load.
        """
        now = _now()
        try:
            row = db(COUNTERS).find_one({'_id': 'tick'})
            if row and row.get('at') and (now - row['at']).total_seconds() < 45:
                return jsonify({'status': 'ok', 'skipped': True,
                                'server_time': _iso(now)})
            db(COUNTERS).update_one({'_id': 'tick'},
                                    {'$set': {'at': now}}, upsert=True)
        except Exception:
            pass
        counts = sweep()
        counts['purged'] = purge_expired()
        counts['server_time'] = _iso(now)
        return jsonify(dict(status='ok', **counts))

    # ================================================== operations center

    def visible_to(user, role):
        """The cases this staff member may see, as a Mongo query."""
        if role == 'manager':
            return {}
        return {'$or': [
            {'assigned_username': user.get('username')},
            {'assigned_username': None, 'status': {'$in': ['new', 'pending_review']}},
        ]}

    def may_open(user, role, case):
        if role == 'manager':
            return True
        if case.get('assigned_username') == user.get('username'):
            return True
        return case.get('assigned_username') is None and case.get('status') in (
            'new', 'pending_review')

    def ops_case(user, role, ref):
        """(case, error). Authorization is decided here, on the server."""
        case = db(CASES).find_one({'ref': str(ref)})
        if not case:
            return None, (jsonify({'status': 'error', 'message': 'No such case.',
                                   'code': 'not_found'}), 404)
        if not may_open(user, role, case):
            return None, (jsonify({
                'status': 'error',
                'message': 'This case belongs to another agent.',
                'code': 'not_assigned',
            }), 403)
        return case, None

    @app.route('/api/safety/ops/summary', methods=['GET', 'OPTIONS'])
    def sg_ops_summary():
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        scope = visible_to(user, role)
        def count(extra):
            query = dict(scope)
            query.update(extra)
            return db(CASES).count_documents(query)
        today = _now() - timedelta(hours=24)
        return jsonify({
            'status': 'ok',
            'role': role,
            'server_time': _iso(_now()),
            'counts': {
                'open': count({'status': {'$in': list(OPEN_STATUSES)}}),
                'emergency': count({'priority': 'emergency',
                                    'status': {'$in': list(OPEN_STATUSES)}}),
                'new': count({'status': 'new'}),
                'missed_checkins': count({'source': 'checkin',
                                          'status': {'$in': list(OPEN_STATUSES)}}),
                'awaiting_tourist': count({'status': 'awaiting_tourist'}),
                'assigned_to_me': count({'assigned_username': user.get('username'),
                                         'status': {'$in': list(OPEN_STATUSES)}}),
                'resolved_24h': count({'status': {'$in': ['resolved', 'closed']},
                                       'updated_at': {'$gte': today}}),
            },
            'staff': [{'username': r.get('username'), 'role': r.get('role'),
                       'active': bool(r.get('active'))}
                      for r in db(STAFF).find({})],
        })

    @app.route('/api/safety/ops/cases', methods=['GET', 'OPTIONS'])
    def sg_ops_cases():
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        query = dict(visible_to(user, role))
        status = request.args.get('status')
        if status in CASE_STATUSES:
            query['status'] = status
        priority = request.args.get('priority')
        if priority in ('normal', 'high', 'emergency'):
            query['priority'] = priority
        ref = _text(request.args.get('ref'), 20).upper()
        if ref:
            query['ref'] = {'$regex': '^' + re.escape(ref)}
        limit = max(1, min(int(request.args.get('limit') or 20), 50))
        before = _parse_dt(request.args.get('before'))
        if before:
            query['created_at'] = {'$lt': before}
        rows = list(db(CASES).find(query).sort('created_at', -1).limit(limit + 1))
        more = len(rows) > limit
        rows = rows[:limit]
        return jsonify({
            'status': 'ok',
            'role': role,
            'cases': [{
                'ref': r.get('ref'),
                'username': r.get('username'),
                'type': r.get('type'),
                'type_label': REQUEST_TYPES.get(r.get('type'), 'Other'),
                'priority': r.get('priority'),
                'status': r.get('status'),
                'created_at': _iso(r.get('created_at')),
                'updated_at': _iso(r.get('updated_at')),
                'assigned_username': r.get('assigned_username'),
                'staff_unread': int(r.get('staff_unread') or 0),
                'source': r.get('source'),
            } for r in rows],
            'next_before': _iso(rows[-1]['created_at']) if more and rows else None,
        })

    @app.route('/api/safety/ops/cases/<ref>', methods=['GET', 'OPTIONS'])
    def sg_ops_case(ref):
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        case, error = ops_case(user, role, ref)
        if error:
            return error
        audit_access(user, case, 'case_view')
        tourist = None
        try:
            tourist_row = db('users').find_one({'username': case.get('username')})
            if tourist_row:
                tourist = {
                    'username': tourist_row.get('username'),
                    'country': tourist_row.get('country'),
                    'joined_at': _iso(tourist_row.get('created_at')),
                    'verified': bool(tourist_row.get('verified')),
                }
        except Exception:
            pass
        locations = None
        if case.get('share_latest_location') or case.get('share_history'):
            points = location_points(case['user_id'],
                                     session_id=case.get('session_id'))
            if points:
                audit_access(user, case, 'location_view',
                             {'points': len(points),
                              'history': bool(case.get('share_history'))})
                if case.get('share_history'):
                    last = points[-1]
                    locations = {
                        'history': [{
                            'lat': p['lat'], 'lng': p['lng'],
                            'accuracy': p.get('accuracy'),
                            'recorded_at': _iso(p['recorded_at']),
                        } for p in points],
                        'gaps': gaps_between(points),
                        'latest': {'lat': last['lat'], 'lng': last['lng'],
                                   'accuracy': last.get('accuracy'),
                                   'recorded_at': _iso(last['recorded_at'])},
                    }
                else:
                    last = points[-1]
                    locations = {'history': None, 'gaps': [],
                                 'latest': {'lat': last['lat'], 'lng': last['lng'],
                                            'accuracy': last.get('accuracy'),
                                            'recorded_at': _iso(last['recorded_at'])}}
        checkins = []
        if case.get('session_id'):
            for row in db(CHECKINS).find({'session_id': case['session_id']}).sort('due_at', -1).limit(50):
                checkins.append({
                    'status': row.get('status'),
                    'due_at': _iso(row.get('due_at')),
                    'confirmed_at': _iso(row.get('confirmed_at')),
                    'missed_at': _iso(row.get('missed_at')),
                })
        return jsonify({
            'status': 'ok',
            'role': role,
            'case': case_public(case, with_messages=True),
            'tourist': tourist,
            'authorized_locations': locations,
            'location_authorization': {
                'latest': bool(case.get('share_latest_location')),
                'history': bool(case.get('share_history')),
            },
            'checkins': checkins,
            'notes': [{'id': str(n['_id']), 'author': n.get('author'),
                       'body': n.get('body'), 'at': _iso(n.get('at'))}
                      for n in db(NOTES).find({'case_id': case['_id']}).sort('at', 1).limit(200)],
            'events': [{'kind': e.get('kind'), 'actor': e.get('actor'),
                        'at': _iso(e.get('at')), 'detail': e.get('detail') or {}}
                       for e in db(EVENTS).find({'case_id': case['_id']}).sort('at', 1).limit(300)],
        })

    @app.route('/api/safety/ops/cases/<ref>/assign', methods=['POST', 'OPTIONS'])
    def sg_ops_assign(ref):
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        case, error = ops_case(user, role, ref)
        if error:
            return error
        target = _text(json_body().get('username'), 40) or user.get('username')
        if target != user.get('username'):
            if role != 'manager':
                return jsonify({'status': 'error',
                                'message': 'Only a safety manager assigns someone else.',
                                'code': 'manager_required'}), 403
            row = db(STAFF).find_one({'username': target, 'active': True})
            if not row:
                return jsonify({'status': 'error', 'message': 'That is not safety staff.',
                                'code': 'not_staff'}), 400
        now = _now()
        update = {'assigned_username': target, 'assigned_to': target,
                  'updated_at': now}
        if case.get('status') in ('new', 'pending_review'):
            update['status'] = 'assigned'
        db(CASES).update_one({'_id': case['_id']}, {'$set': update})
        add_event(case, 'assigned', user.get('username'), {'to': target})
        if target != user.get('username'):
            notify(target, 'safety', 'Case assigned to you: ' + case['ref'],
                   REQUEST_TYPES.get(case.get('type'), 'Case'), '/safety-ops.html?ref=' + case['ref'])
        notify(case.get('username'), 'safety', 'Support is on your request ' + case['ref'],
               'A support agent has picked up your request.', case_link(case['ref']))
        return jsonify({'status': 'ok', 'assigned_username': target})

    @app.route('/api/safety/ops/cases/<ref>/status', methods=['POST', 'OPTIONS'])
    def sg_ops_status(ref):
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        case, error = ops_case(user, role, ref)
        if error:
            return error
        data = json_body()
        target = data.get('status')
        if target not in CASE_STATUSES:
            return jsonify({'status': 'error', 'message': 'Unknown status.',
                            'code': 'bad_status'}), 400
        current = case.get('status')
        if target == current:
            return jsonify({'status': 'ok', 'status': current})
        if target not in TRANSITIONS.get(current, ()):
            return jsonify({
                'status': 'error',
                'message': 'A case cannot move from ' + str(current) + ' to ' + str(target) + '.',
                'code': 'bad_transition',
            }), 409
        now = _now()
        update = {'status': target, 'updated_at': now}
        if target in ('resolved', 'closed'):
            update['closed_at'] = now
            update['resolution'] = _text(data.get('resolution'), 200) or None
        db(CASES).update_one({'_id': case['_id']}, {'$set': update})
        add_event(case, 'status_changed', user.get('username'),
                  {'from': current, 'to': target})
        notify(case.get('username'), 'safety',
               'Your request ' + case['ref'] + ' is now ' + target.replace('_', ' '),
               'Open the case to see the details and reply.', case_link(case['ref']))
        return jsonify({'status': 'ok', 'status': target})

    @app.route('/api/safety/ops/cases/<ref>/notes', methods=['POST', 'OPTIONS'])
    def sg_ops_note(ref):
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        case, error = ops_case(user, role, ref)
        if error:
            return error
        body = _text(json_body().get('body'), MAX_NOTE)
        if len(body) < 2:
            return jsonify({'status': 'error', 'message': 'Write the note.',
                            'code': 'empty_note'}), 400
        now = _now()
        db(NOTES).insert_one({'case_id': case['_id'], 'ref': case['ref'],
                              'author': user.get('username'), 'body': body, 'at': now})
        add_event(case, 'internal_note', user.get('username'))
        db(CASES).update_one({'_id': case['_id']}, {'$set': {'updated_at': now}})
        return jsonify({'status': 'ok', 'at': _iso(now)})

    @app.route('/api/safety/ops/cases/<ref>/messages', methods=['POST', 'OPTIONS'])
    def sg_ops_message(ref):
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        case, error = ops_case(user, role, ref)
        if error:
            return error
        body = _text(json_body().get('body'), MAX_MESSAGE)
        if len(body) < 1:
            return jsonify({'status': 'error', 'message': 'Write a message.',
                            'code': 'empty_message'}), 400
        now = _now()
        db(MESSAGES).insert_one({'case_id': case['_id'], 'ref': case['ref'],
                                 'from_role': 'agent', 'author': user.get('username'),
                                 'body': body, 'at': now, 'read_at': None})
        db(CASES).update_one({'_id': case['_id']}, {'$set': {
            'updated_at': now}, '$inc': {'tourist_unread': 1}})
        add_event(case, 'support_message', user.get('username'))
        notify(case.get('username'), 'safety',
               'New message from support on ' + case['ref'],
               'Open your case to read it.', case_link(case['ref']))
        return jsonify({'status': 'ok', 'at': _iso(now)})

    @app.route('/api/safety/ops/cases/<ref>/summary', methods=['GET', 'OPTIONS'])
    def sg_ops_summary_case(ref):
        """A structured summary built only from rows that exist.

        Labelled 'rules': it reports what the data says and nothing more. It
        never calls a tourist missing, never calls them safe, and never
        invents a location.
        """
        user, error = staff_or_error()
        if error:
            return error
        role = safety_role(user)
        case, error = ops_case(user, role, ref)
        if error:
            return error
        points = location_points(case['user_id'], session_id=case.get('session_id')) \
            if (case.get('share_latest_location') or case.get('share_history')) else []
        gaps = gaps_between(points) if case.get('share_history') else []
        checkins = list(db(CHECKINS).find(
            {'session_id': case.get('session_id')}).sort('due_at', 1)) if case.get('session_id') else []
        missed = [c for c in checkins if c.get('status') == 'missed']
        messages = list(db(MESSAGES).find({'case_id': case['_id']}).sort('at', 1))
        facts = {
            'type': REQUEST_TYPES.get(case.get('type'), 'Other'),
            'priority': case.get('priority'),
            'status': case.get('status'),
            'opened_at': _iso(case.get('created_at')),
            'description_length': len(case.get('description') or ''),
            'location_points': len(points),
            'location_first': _iso(points[0]['recorded_at']) if points else None,
            'location_last': _iso(points[-1]['recorded_at']) if points else None,
            'location_gaps': gaps,
            'checkins_total': len(checkins),
            'checkins_missed': len(missed),
            'messages': len(messages),
        }
        lines = [
            'Request: ' + facts['type'] + ' (' + str(facts['priority']) + ' priority).',
            'Opened ' + str(facts['opened_at']) + ', now ' + str(facts['status']) + '.',
        ]
        if points:
            lines.append(str(len(points)) + ' authorized location updates, latest at '
                         + str(facts['location_last']) + '.')
            if gaps:
                lines.append(str(len(gaps)) + ' gap(s) in the route: '
                             + ', '.join(str(g['minutes']) + ' min' for g in gaps[:4]) + '.')
        else:
            lines.append('No location update is available for this case.')
        if checkins:
            lines.append(str(len(checkins)) + ' check-in(s), ' + str(len(missed))
                         + ' missed. A missed check-in is not a finding of danger.')
        if not case.get('share_history'):
            lines.append('The tourist did not authorize their 24-hour history.')
        return jsonify({
            'status': 'ok',
            'source': 'rules',
            'note': 'Built from the case rows only. Not a model output, and not a '
                    'judgement about the person.',
            'facts': facts,
            'lines': lines,
        })

    # ------------------------------------------------------- staff / audit

    @app.route('/api/safety/ops/staff', methods=['GET', 'OPTIONS'])
    def sg_ops_staff():
        user, error = staff_or_error(need_manager=True)
        if error:
            return error
        rows = []
        for row in db(STAFF).find({}).sort('username', 1):
            rows.append({'username': row.get('username'), 'role': row.get('role'),
                         'active': bool(row.get('active')),
                         'granted_by': row.get('granted_by'),
                         'granted_at': _iso(row.get('granted_at'))})
        return jsonify({'status': 'ok', 'staff': rows})

    @app.route('/api/safety/ops/staff', methods=['POST', 'OPTIONS'])
    def sg_ops_staff_set():
        """Only a platform admin hands out a safety role."""
        user, error = signed_in()
        if error:
            return error
        try:
            if not main.is_admin(user):
                return jsonify({'status': 'error',
                                'message': 'An administrator manages safety roles.',
                                'code': 'admin_required'}), 403
        except Exception:
            return jsonify({'status': 'error', 'message': 'An administrator manages '
                            'safety roles.', 'code': 'admin_required'}), 403
        data = json_body()
        target = _text(data.get('username'), 40)
        role = data.get('role')
        if not target:
            return jsonify({'status': 'error', 'message': 'username is required.',
                            'code': 'bad_username'}), 400
        if role not in ('agent', 'manager', 'none'):
            return jsonify({'status': 'error', 'message': 'role is agent, manager or none.',
                            'code': 'bad_role'}), 400
        account = db('users').find_one({'username': target})
        if not account:
            return jsonify({'status': 'error', 'message': 'No such account.',
                            'code': 'not_found'}), 404
        now = _now()
        if role == 'none':
            db(STAFF).update_one({'username': target}, {'$set': {
                'active': False, 'updated_at': now}})
        else:
            db(STAFF).update_one({'username': target}, {'$set': {
                'role': role, 'active': True, 'granted_by': user.get('username'),
                'granted_at': now, 'updated_at': now}}, upsert=True)
        try:
            main.audit(user, 'safety_role_' + role, account, {'role': role})
        except Exception:
            pass
        return jsonify({'status': 'ok'})

    @app.route('/api/safety/ops/audit', methods=['GET', 'OPTIONS'])
    def sg_ops_audit():
        user, error = staff_or_error(need_manager=True)
        if error:
            return error
        limit = max(1, min(int(request.args.get('limit') or 50), 200))
        query = {}
        ref = _text(request.args.get('ref'), 20).upper()
        if ref:
            query['case_ref'] = ref
        rows = list(db(ACCESS_LOG).find(query).sort('at', -1).limit(limit))
        return jsonify({'status': 'ok', 'entries': [{
            'actor': r.get('actor_username'),
            'case_ref': r.get('case_ref'),
            'kind': r.get('kind'),
            'detail': r.get('detail') or {},
            'at': _iso(r.get('at')),
        } for r in rows]})

    @app.route('/api/safety/ops/sessions/<username>/end', methods=['POST', 'OPTIONS'])
    def sg_ops_end_session(username):
        """A safety manager stops a session on the tourist's behalf.

        Needed when a session is left running (a lost phone, a browser that
        never came back): without it the sweep keeps raising check-ins and
        cases for nobody. The tourist is told, and the stop is on the record.
        """
        user, error = staff_or_error(need_manager=True)
        if error:
            return error
        target = db(SESSIONS).find_one(
            {'username': username, 'status': {'$in': ['active', 'paused']}},
            sort=[('started_at', -1)])
        if not target:
            return jsonify({'status': 'error', 'message': 'No open session for that account.',
                            'code': 'no_session'}), 404
        now = _now()
        db(SESSIONS).update_one({'_id': target['_id']}, {'$set': {
            'status': 'ended', 'ended_at': now, 'updated_at': now,
            'ended_by': user.get('username')}})
        db(CHECKINS).update_many(
            {'session_id': target['_id'], 'status': {'$in': ['pending', 'reminded']}},
            {'$set': {'status': 'cancelled'}})
        try:
            main.audit(user, 'safety_session_ended_by_staff', {'username': username},
                       {'session_id': str(target['_id'])})
        except Exception:
            pass
        notify(username, 'safety', 'Your safety session was closed by support',
               'A safety manager ended the session that was still open on your '
               'account. Location collection has stopped.', '/safety.html')
        return jsonify({'status': 'ok', 'ended': username,
                        'session_id': str(target['_id'])})

    @app.route('/api/safety/ops/retention', methods=['POST', 'OPTIONS'])
    def sg_ops_retention():
        user, error = staff_or_error(need_manager=True)
        if error:
            return error
        purged = purge_expired()
        return jsonify({'status': 'ok', 'purged': purged,
                        'retention_hours': RETENTION_HOURS})

    # ------------------------------------------------------------ pages
    # The three pages live here as well as in the site build, so a preview
    # deployment can be tested end to end without touching the live site.
    # The pages sit at the root of this repository, which is also where they
    # go on the site's own host, so there is one copy and one path to check.
    SITE_DIR = os.path.dirname(os.path.abspath(__file__))

    @app.route('/safety.html', methods=['GET'])
    def sg_page_safety():
        return send_from_directory(SITE_DIR, 'safety.html')

    @app.route('/safety-case.html', methods=['GET'])
    def sg_page_case():
        return send_from_directory(SITE_DIR, 'safety-case.html')

    @app.route('/safety-ops.html', methods=['GET'])
    def sg_page_ops():
        return send_from_directory(SITE_DIR, 'safety-ops.html')

    @app.route('/safeguard.css', methods=['GET'])
    def sg_asset_css():
        return send_from_directory(SITE_DIR, 'safeguard.css')

    @app.route('/safeguard.js', methods=['GET'])
    def sg_asset_js():
        return send_from_directory(SITE_DIR, 'safeguard.js')

    routes = [rule.rule for rule in app.url_map.iter_rules()
              if rule.rule.startswith('/api/safety')]
    return len(routes)
