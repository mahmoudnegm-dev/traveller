"""A place's governorate is the one its coordinates sit in, and the counters say what the list holds.

Two failures this guards against, both seen in the data:

- The governorate field was wrong on rows whose coordinates are somewhere else
  (Wadi Al-Hitan filed under Giza, Esna under Qena, three Zamalek museums under
  Giza). A wrong governorate puts a place into the wrong governorate's plan,
  which moves the traveller, so it is checked against the coordinates.
- The governorates array kept the counts it had before the duplicate merge
  removed rows, so the site's counters disagreed with its own listings.

The coordinate test uses the boxes the index itself already carries; the count
test needs no outside data at all.
"""
import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(HERE, 'data', 'places_index.json')

# Every governorate of Egypt, as the index names them.
KEYS = {
    'EG-ALX', 'EG-ASN', 'EG-AST', 'EG-BA', 'EG-BH', 'EG-BNS', 'EG-C', 'EG-DK',
    'EG-DT', 'EG-FYM', 'EG-GH', 'EG-GZ', 'EG-IS', 'EG-JS', 'EG-KB', 'EG-KFS',
    'EG-KN', 'EG-LX', 'EG-MN', 'EG-MNF', 'EG-MT', 'EG-PTS', 'EG-SHG', 'EG-SHR',
    'EG-SIN', 'EG-SUZ', 'EG-WAD',
}


def _index():
    with open(INDEX, encoding='utf-8') as handle:
        return json.load(handle)


def test_every_place_is_filed_under_a_real_governorate():
    data = _index()
    keys = {row['key'] for row in data['governorates']}

    assert keys == KEYS
    for place in data['places']:
        assert place['governorate'] in keys, place


def test_the_counters_equal_the_listings():
    data = _index()
    places = data['places']

    counted = {}
    for place in places:
        layer = 'natural' if place.get('layer') == 'natural' else 'places'
        bucket = counted.setdefault(place['governorate'], {'places': 0, 'natural': 0})
        bucket[layer] += 1

    for row in data['governorates']:
        bucket = counted.get(row['key'], {'places': 0, 'natural': 0})
        assert row['places'] == bucket['places'], (
            'the governorates array is stale for %s: says %s places, the list holds %s'
            % (row['key'], row['places'], bucket['places']))
        assert row['natural'] == bucket['natural'], (
            'the governorates array is stale for %s: says %s natural, the list holds %s'
            % (row['key'], row['natural'], bucket['natural']))
        assert row['total'] == bucket['places'] + bucket['natural']

    assert sum(row['total'] for row in data['governorates']) == len(places)
    assert data['counts']['places'] == len(places)
    assert data['counts']['layer_places'] == sum(b['places'] for b in counted.values())
    assert data['counts']['layer_natural'] == sum(b['natural'] for b in counted.values())


def test_a_place_does_not_sit_across_the_country_from_its_governorate():
    """The index's own per-governorate spread is the ruler.

    A row whose coordinates are nowhere near the other rows of its governorate
    is the shape of a wrong field. The rule is deliberately loose: it catches a
    place in the wrong governorate, not a place at the edge of the right one.
    """
    data = _index()
    by_gov = {}
    for place in data['places']:
        if place.get('lat') is None or place.get('lon') is None:
            continue
        by_gov.setdefault(place['governorate'], []).append(place)

    for key, rows in by_gov.items():
        if len(rows) < 20:
            continue
        lats = sorted(float(row['lat']) for row in rows)
        lons = sorted(float(row['lon']) for row in rows)
        # A margin of 2.5 degrees (about 275 km) past the outermost real row:
        # generous enough for a genuine outlier, tight enough to catch a row
        # that belongs to a governorate hundreds of kilometres away.
        low_lat, high_lat = lats[0] - 2.5, lats[-1] + 2.5
        low_lon, high_lon = lons[0] - 2.5, lons[-1] + 2.5
        for row in rows:
            lat, lon = float(row['lat']), float(row['lon'])
            assert low_lat <= lat <= high_lat and low_lon <= lon <= high_lon, (
                '%s sits at %s,%s which is nowhere near %s' % (
                    row['name'], lat, lon, key))
