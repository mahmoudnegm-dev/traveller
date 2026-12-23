"""A stop's type is the index's own category for that place.

The page used to ask Wikipedia for a summary of a bare name and print the
resulting type. A name is not an identity: the plan is Egyptian, and the same
lookup answered with entities from other countries. The type now travels on the
stop, taken from the verified index row, and is empty when there is none.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


@pytest.fixture(scope='module')
def client():
    main.app.config['TESTING'] = True
    return main.app.test_client()


@pytest.fixture(scope='module')
def index_rows():
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           'data', 'places_index.json'), encoding='utf-8') as fh:
        data = json.load(fh)
    rows = data if isinstance(data, list) else data.get('places') or data.get('rows')
    return rows


def _plan(client, governorate='EG-BA', days=3, per_day=6):
    resp = client.post('/api/plan', json={
        'governorate': governorate, 'days': days, 'places_per_day': per_day,
        'currency': 'EGP'})
    assert resp.status_code == 200, resp.data[:400]
    return resp.get_json()


def test_every_stop_carries_a_category(client):
    plan = _plan(client)
    stops = [s for d in plan['plan'] for s in d.get('stops') or []]
    assert stops, 'the plan came back empty'
    for stop in stops:
        assert 'category' in stop, stop.get('name')
        assert 'type' in stop, stop.get('name')


def test_category_is_the_index_category_for_that_place(client, index_rows):
    wanted = {}
    for row in index_rows:
        for key in ('name', 'name_en'):
            name = str(row.get(key) or '').strip().lower()
            if name:
                wanted.setdefault(name, set()).add(str(row.get('category') or ''))
    plan = _plan(client)
    stops = [s for d in plan['plan'] for s in d.get('stops') or []]
    checked = 0
    for stop in stops:
        category = str(stop.get('category') or '')
        if not category:
            continue
        known = set()
        for key in ('name', 'name_en'):
            known |= wanted.get(str(stop.get(key) or '').strip().lower(), set())
        if not known:
            continue
        assert category in known, (stop.get('name'), category, known)
        checked += 1
    assert checked, 'no stop category could be checked against the index'


def test_no_wikipedia_lookup_in_the_plan_path():
    source = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               'main.py'), encoding='utf-8').read()
    start = source.index('def plan_stop_photo(')
    end = source.index('PLAN_PACE_STOPS', start)
    block = source[start:end]
    for needle in ('wikipedia.org', 'wikidata.org', 'requests.get('):
        assert needle not in block, needle
