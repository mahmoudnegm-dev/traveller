"""A stop's line about a place is a real fact or nothing, never filler.

The page used to print "A heritage site in Red Sea. Source: Wikidata. At
26.4038, 34.1100." - a templated sentence with the source label and the
coordinates inside it. The source belongs in the attribution line and the
coordinates belong on the map, so the sentence is the record's own description,
one real fact from the record, or empty.
"""
import re

import pytest

COORDINATES = re.compile(r'\d+\.\d{3,}\s*[,،]\s*-?\d+\.\d{3,}')
TEMPLATE = re.compile(r'^(A|An)\s+(heritage site|attraction|museum|archaeological site)\s+in\s+', re.I)


def _stops(client, governorate, days=1, per_day=5):
    body = client.post('/api/plan', json={
        'governorate': governorate, 'days': days, 'places_per_day': per_day,
        'currency': 'EGP'}).get_json()

    return [stop for day in body['plan'] for stop in day.get('stops') or []]


@pytest.mark.parametrize('governorate', ['EG-BA', 'EG-LX', 'EG-ASN', 'EG-C'])
def test_no_stop_line_carries_the_source_label_or_coordinates(client, governorate):
    for stop in _stops(client, governorate):
        text = (stop.get('summary_en') or '') + ' ' + (stop.get('summary_ar') or '')
        name = stop.get('name')

        assert 'Source:' not in text, name
        assert 'المصدر:' not in text, name
        assert not COORDINATES.search(text), name


def test_a_stop_line_is_the_record_description_or_a_real_fact(client):
    for stop in _stops(client, 'EG-BA'):
        text = (stop.get('summary_en') or '').strip()

        if not text:
            continue

        # either the record's own words, or one fact about where it is
        assert not TEMPLATE.match(text), stop.get('name')


def test_the_sardinian_olbia_is_not_described_as_a_sardinian_town(client):
    for stop in _stops(client, 'EG-BA'):
        if (stop.get('name') or '').strip().lower() == 'olbia':
            text = (stop.get('summary_en') or '').lower()
            assert 'sardinia' not in text
            assert 'comune' not in text
            return
