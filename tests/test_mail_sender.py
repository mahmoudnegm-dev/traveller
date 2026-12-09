"""The name in the inbox, and the address behind it.

Every mail the site sends is signed "Smart Traveller AI". The address is
whatever the transport is configured with, and a new member's confirmation
code goes out by the site's own mail first: EmailJS sends through whichever
account it was connected with, so it is only the last resort.
"""

import pytest

from conftest import main


class FakeAnswer:
    def __init__(self, status_code=201, text=''):
        self.status_code = status_code
        self.text = text


@pytest.fixture()
def brevo(monkeypatch):
    seen = []

    monkeypatch.setenv('BREVO_API_KEY', 'test-brevo-key')
    monkeypatch.setenv('SMTP_FROM', 'no-reply@smart-traveller.test')

    def post(url, headers=None, json=None, timeout=None):
        seen.append({'url': url, 'json': json, 'headers': headers})
        return FakeAnswer()

    monkeypatch.setattr(main.requests, 'post', post)

    return seen


def test_brevo_signs_the_message_with_the_site_name(brevo):
    assert main.deliver_mail(
        'member@example.com',
        'Reset your Smart Traveller password',
        'body'
    ) is True

    sent = brevo[0]['json']

    assert sent['sender']['name'] == 'Smart Traveller AI'
    assert sent['sender']['email'] == 'no-reply@smart-traveller.test'
    assert sent['subject'] == 'Reset your Smart Traveller password'


def test_smtp_puts_the_name_in_front_of_the_address(monkeypatch):
    posted = []

    class FakeServer:
        def __init__(self, host, port, timeout=None):
            self.host = host

        def ehlo(self):
            pass

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def sendmail(self, sender, to, message):
            posted.append({'sender': sender, 'to': to, 'message': message})

        def quit(self):
            pass

    monkeypatch.delenv('BREVO_API_KEY', raising=False)
    monkeypatch.setenv('SMTP_HOST', 'smtp.example.test')
    monkeypatch.setenv('SMTP_PORT', '587')
    monkeypatch.setenv('SMTP_USER', 'no-reply@smart-traveller.test')
    monkeypatch.setenv('SMTP_PASS', 'secret')
    monkeypatch.setenv('SMTP_FROM', 'no-reply@smart-traveller.test')
    monkeypatch.setattr(main.smtplib, 'SMTP', FakeServer)

    assert main.deliver_mail('member@example.com', 'Subject', 'body') is True

    head = posted[0]['message'].decode('utf-8').split('\r\n')[0]

    assert head == 'From: Smart Traveller AI <no-reply@smart-traveller.test>'


def test_a_confirmation_code_never_needs_the_emailjs_account(brevo, monkeypatch):
    touched = []

    monkeypatch.setattr(
        main, 'send_verify_via_emailjs',
        lambda *a, **k: touched.append(a) or True
    )

    assert main.send_verify_mail('new@example.com', 'newcomer', '123456') is True
    assert touched == []

    assert brevo[0]['json']['textContent'].count('123456') == 1


def test_with_no_transport_the_code_falls_back_to_emailjs(monkeypatch):
    for name in ('BREVO_API_KEY', 'SMTP_HOST', 'SMTP_FROM', 'SMTP_USER'):
        monkeypatch.delenv(name, raising=False)

    called = []

    monkeypatch.setattr(
        main, 'send_verify_via_emailjs',
        lambda to, username, code: called.append(to) or True
    )

    assert main.send_verify_mail('new@example.com', 'newcomer', '123456') is True
    assert called == ['new@example.com']


def test_the_name_is_one_constant(monkeypatch):
    monkeypatch.setenv('BREVO_API_KEY', 'test-brevo-key')
    monkeypatch.setenv('SMTP_FROM', 'no-reply@smart-traveller.test')

    seen = []

    monkeypatch.setattr(
        main.requests, 'post',
        lambda url, headers=None, json=None, timeout=None:
            seen.append(json) or FakeAnswer()
    )

    main.deliver_mail('a@example.com', 'Subject', 'body')

    assert seen[0]['sender']['name'] == main.MAIL_FROM_NAME == 'Smart Traveller AI'
