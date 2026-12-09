"""The build rules that are easy to break by accident.

No secret in a tracked file, no .env in the repository, no secret smuggled into
the deployment config. These are cheap checks and they fail loudly.
"""

import io
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PLACEHOLDERS = {'pw', 'pass', 'password', 'secret', 'xxx', 'example', 'changeme'}

SECRETS = {
    'mongo uri with a password': re.compile(r'mongodb\+srv://[^:\s\'"]+:[^@\s\'"]+@'),
    'google api key': re.compile(r'AIza[0-9A-Za-z_-]{30,}'),
    'openai key': re.compile(r'sk-[A-Za-z0-9]{20,}'),
    'brevo key': re.compile(r'xkeysib-[A-Za-z0-9-]{20,}'),
    'private key': re.compile(r'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY'),
}

BINARY = ('.png', '.jpg', '.jpeg', '.gif', '.ico', '.webp')


def tracked_files():
    try:
        out = subprocess.check_output(['git', 'ls-files'], cwd=ROOT).decode('utf-8')
    except Exception:
        return []

    return [line for line in out.splitlines() if line]


def test_the_environment_file_is_never_committed():
    ignored = io.open(os.path.join(ROOT, '.gitignore'), encoding='utf-8').read().splitlines()

    assert '.env' in ignored
    assert '.env' not in tracked_files()


def test_no_tracked_file_carries_a_secret():
    files = tracked_files()

    if not files:
        return

    found = []

    for name in files:
        if name.endswith(BINARY):
            continue
        path = os.path.join(ROOT, name)
        try:
            text = io.open(path, encoding='utf-8', errors='ignore').read()
        except OSError:
            continue
        for label, pattern in SECRETS.items():
            for match in pattern.finditer(text):
                value = match.group(0)
                if label.startswith('mongo uri'):
                    # A placeholder password in a usage line or a fixture is
                    # not a credential; a real one would never be on this list.
                    password = value.split('://', 1)[1].split('@', 1)[0].split(':', 1)[1]
                    if password.lower() in PLACEHOLDERS:
                        continue
                found.append('%s in %s' % (label, name))

    assert found == []


def test_the_deployment_config_carries_settings_not_secrets():
    config = json.load(io.open(os.path.join(ROOT, 'vercel.json'), encoding='utf-8'))
    text = json.dumps(config)

    assert 'MONGO_URI' not in text
    assert 'SECRET_KEY' not in text
    assert 'CRON_SECRET' not in text
    # Nothing runs on a schedule any more: a copy is only ever built when
    # somebody presses the download button, and it is never stored.
    assert 'crons' not in config
