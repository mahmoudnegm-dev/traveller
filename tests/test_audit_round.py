"""Audit probes for the review round: guest/signed-in reachability of every
mutating route, and cross-account access on id-addressed reads.

This file is a probe harness: it records a matrix instead of asserting, and
writes it to /tmp/audit_probe.json for the review. Findings become real
assertions in test_audit_findings.py once confirmed.
"""
import ast
import json
import os

from conftest import main, make_user, auth

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'main.py')


def routes():
    tree = ast.parse(open(SRC, encoding='utf-8').read())
    out = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for dec in node.decorator_list:
            if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == 'route'):
                continue
            path = dec.args[0].value
            methods = ['GET']
            for kw in dec.keywords:
                if kw.arg == 'methods':
                    methods = [e.value for e in kw.value.elts]
            out.append((path, methods, node.name))
    return out


def fill(path):
    """Path with every parameter replaced by a placeholder id."""
    out = []
    for part in path.split('/'):
        if part.startswith('<'):
            name = part.strip('<>').split(':')[0]
            out.append('usera' if 'username' in name else '507f1f77bcf86cd799439011')
        else:
            out.append(part)
    return '/'.join(out)


def test_probe_matrix(client):
    a = make_user('usera')
    ha = auth(a)
    rows = []
    for path, methods, name in routes():
        for m in methods:
            if m in ('OPTIONS',):
                continue
            p = fill(path)
            try:
                g = client.open(p, method=m, json={})
                u = client.open(p, method=m, json={}, headers=ha)
                rows.append({
                    'method': m, 'path': p, 'func': name,
                    'guest': g.status_code, 'user': u.status_code,
                })
            except Exception as exc:  # a route that blows up is a finding too
                rows.append({'method': m, 'path': p, 'func': name,
                             'guest': 'EXC', 'user': 'EXC',
                             'exc': type(exc).__name__ + ': ' + str(exc)[:120]})
    with open('/tmp/audit_probe.json', 'w') as fh:
        json.dump(rows, fh, indent=1)
    assert rows
