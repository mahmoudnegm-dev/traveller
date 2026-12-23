"""The daily mail check: does the site's own mail still leave?

A refresh token can die quietly, and every screen keeps promising a code that
never arrives. The check probes the token, sends a real message through the
whole chain once a week, and keeps its answer where /health and the admin
panel can see it.
"""

import pytest

from conftest import main


def stored():
    return main.mongo.db.app_settings.find_one({"_id": main.MAIL_HEALTH_SETTINGS_ID})


@pytest.fixture()
def mail_ok(monkeypatch):
    calls = []

    monkeypatch.setattr(main, 'gmail_token_probe',
                        lambda: (True, 'token alive (access token issued)'))

    def deliver(to_address, subject, body):
        calls.append({'to': to_address, 'subject': subject})
        main.note_mail_attempt('gmail api accepted the message')
        return True

    monkeypatch.setattr(main, 'deliver_mail', deliver)
    return calls


def test_first_run_probes_and_sends_once(client, mail_ok):
    answer = client.post('/api/mail/health', json={})

    assert answer.status_code == 200
    body = answer.get_json()
    assert body['ran'] is True
    assert body['mail']['ok'] is True
    assert 'token alive' in body['mail']['detail']

    # The real message went to the site's own fixed address, not a caller's.
    assert len(mail_ok) == 1
    assert mail_ok[0]['to'] == main.mail_health_address()

    doc = stored()
    assert doc['ok'] is True
    assert doc['token_ok'] is True
    assert doc['send_ok'] is True


def test_a_second_call_the_same_day_sends_nothing(client, mail_ok):
    client.post('/api/mail/health', json={})
    answer = client.post('/api/mail/health', json={})

    assert answer.status_code == 200
    assert answer.get_json()['ran'] is False
    assert len(mail_ok) == 1


def test_force_probes_again_but_does_not_re_send(client, mail_ok):
    client.post('/api/mail/health', json={})
    answer = client.post('/api/mail/health', json={'force': True})

    assert answer.get_json()['ran'] is True
    # A forced probe still respects the weekly send: the route is open to
    # anyone, and a stranger must not be able to turn it into a mail cannon.
    assert len(mail_ok) == 1


def test_a_dead_token_goes_red_and_says_why(client, monkeypatch):
    def dead():
        raise RuntimeError('gmail token HTTP 400 invalid_grant')

    monkeypatch.setattr(main, 'gmail_token_probe', dead)

    answer = client.post('/api/mail/health', json={})

    assert answer.status_code == 503
    body = answer.get_json()
    assert body['status'] == 'error'
    assert body['mail']['ok'] is False
    assert 'invalid_grant' in body['mail']['detail']
    assert stored()['ok'] is False


def test_a_refused_send_is_not_a_success(client, monkeypatch):
    monkeypatch.setattr(main, 'gmail_token_probe', lambda: (True, 'token alive'))

    def refused(to_address, subject, body):
        main.note_mail_attempt('gmail api HTTP 401 unauthorized')
        return False

    monkeypatch.setattr(main, 'deliver_mail', refused)

    answer = client.post('/api/mail/health', json={})

    assert answer.status_code == 503
    body = answer.get_json()
    assert body['mail']['ok'] is False
    assert 'send failed' in body['mail']['detail']
    assert '401' in body['mail']['detail']
    # The token was alive; only the send went wrong, and the detail says so.
    assert 'token alive' in body['mail']['detail']


def test_health_carries_the_mail_flag(client, mail_ok):
    client.post('/api/mail/health', json={})

    answer = client.get('/health')

    assert answer.status_code in (200, 503)
    assert answer.get_json()['mail']['ok'] is True


def test_the_admin_route_needs_an_admin(client):
    answer = client.get('/api/admin/mail-health')

    assert answer.status_code == 401


def test_the_probe_never_reads_the_mailbox(client):
    """The site asks for gmail.send and nothing wider.

    Reading the profile needs a read scope, so the probe must not be built on
    it: a token that cannot read is still a token that can send.
    """
    assert not hasattr(main, 'gmail_profile_probe')
    assert hasattr(main, 'gmail_token_probe')


def test_the_fallback_can_be_checked_on_its_own(client, mail_ok, monkeypatch):
    """While Gmail is healthy nothing calls EmailJS, so the route can ask."""
    seen = []

    def probe(to_address=None):
        seen.append(to_address)
        main.note_mail_attempt('emailjs accepted the message')
        return True, 'emailjs accepted the test message'

    monkeypatch.setattr(main, 'emailjs_probe', probe)

    answer = client.post('/api/mail/health', json={'transport': 'emailjs', 'force': True})

    assert answer.status_code == 200
    body = answer.get_json()
    assert body['ran'] is True
    assert body['mail']['emailjs_ok'] is True
    assert 'emailjs accepted' in body['mail']['emailjs_detail']
    # It went to the site's own address, never a caller's.
    assert seen == [main.mail_health_address()]


def test_a_dead_fallback_shows_without_claiming_mail_is_down(client, mail_ok, monkeypatch):
    client.post('/api/mail/health', json={})

    monkeypatch.setattr(main, 'emailjs_probe',
                        lambda to_address=None: (False, 'emailjs refused: emailjs HTTP 401'))

    answer = client.post('/api/mail/health', json={'transport': 'emailjs', 'force': True})

    assert answer.status_code == 503

    body = answer.get_json()
    assert body['mail']['emailjs_ok'] is False
    assert '401' in body['mail']['emailjs_detail']
    # The primary path is untouched by a fallback problem.
    assert body['mail']['ok'] is True


def test_an_unknown_transport_is_refused(client, mail_ok):
    answer = client.post('/api/mail/health', json={'transport': 'carrier-pigeon'})

    assert answer.status_code == 400
    assert answer.get_json()['code'] == 'bad_value'


@pytest.fixture()
def emailjs_env(monkeypatch):
    """Enough configuration for the fallback to look ready."""
    monkeypatch.setenv('EMAILJS_SERVICE_ID', 'service_test')
    monkeypatch.setenv('EMAILJS_PUBLIC_KEY', 'public_test')
    monkeypatch.setenv('EMAILJS_PRIVATE_KEY', 'private_test')


def test_the_fallback_check_rides_the_verify_mail(emailjs_env, monkeypatch):
    """The fallback is the account the confirmation code goes through.

    Its reset template belongs to the account it replaced, so a check built on
    that template fails on the template and says nothing about the account
    that actually sends now.
    """
    seen = []

    def verify(to_address, username, code):
        seen.append({'to': to_address, 'username': username, 'code': code})
        main.note_mail_attempt('emailjs accepted the verify code')
        return True

    monkeypatch.setattr(main, 'send_verify_via_emailjs', verify)

    ok, detail = main.emailjs_probe()

    assert ok is True
    assert 'emailjs accepted' in detail
    # It went to the site's own address, never a caller's.
    assert [item['to'] for item in seen] == [main.mail_health_address()]


def test_the_fallback_check_names_the_refusal(emailjs_env, monkeypatch):
    def verify(to_address, username, code):
        main.note_mail_attempt('emailjs verify HTTP 400 The template ID not found')
        return False

    monkeypatch.setattr(main, 'send_verify_via_emailjs', verify)

    ok, detail = main.emailjs_probe()

    assert ok is False
    assert '400' in detail
    assert 'template' in detail
