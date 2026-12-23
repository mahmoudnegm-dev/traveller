"""Merge index rows that describe one site twice, onto the richer record.

An OSM node and the Wikidata item for the same place are two rows: the same site
counted twice, and a duplicate stop waiting to happen in a plan. The pair test is
name key equality (the same folding the name lookup uses) plus a distance under
500 m, and only across sources - two Wikidata items or two OSM nodes are left
alone. The row that keeps the place is the one with a description, coordinates
and a Wikidata id; the other's source is kept on it as a secondary source.

The index counts move with the rows, and tests/test_places_api.py pins those
numbers, so run this with the test updates in the same commit.

    python scripts/merge_duplicate_places.py [--dry-run]
"""
import collections
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(HERE, 'data', 'places_index.json')
ARTICLES = {'el', 'al', 'the', 'of', 'de', 'la'}


def name_key(name):
    value = str(name or '').lower()
    value = re.sub(r'\([^)]*\)', ' ', value)
    value = ''.join(ch for ch in value if ch.isalnum() or ch.isspace())
    tokens = [t for t in value.split() if t not in ARTICLES]
    joined = ''.join(tokens).replace('ee', 'i').replace('y', 'i').replace('ou', 'u')
    return re.sub(r'(.)\1+', r'\1', joined)


def distance_km(a, b):
    try:
        la1, lo1 = float(a['lat']), float(a['lon'])
        la2, lo2 = float(b['lat']), float(b['lon'])
    except (KeyError, TypeError, ValueError):
        return None
    dx = (lo2 - lo1) * 111.3 * math.cos(math.radians((la1 + la2) / 2))
    dy = (la2 - la1) * 111.3
    return math.hypot(dx, dy)


def richness(place):
    score = 0
    if str(place.get('description') or '').strip():
        score += 4
    if str(place.get('name_ar') or '').strip():
        score += 2
    if place.get('lat') is not None:
        score += 2
    if str(place.get('id', '')).startswith('wd-'):
        score += 3
    if str(place.get('category') or '').strip():
        score += 1
    if str(place.get('nearest_city') or '').strip():
        score += 1
    return score + len([v for v in place.values() if v not in (None, '', [], {})]) / 100.0


def pairs(rows, radius_km=0.5):
    by_key = collections.defaultdict(list)
    for place in rows:
        key = name_key(place.get('name')) or name_key(place.get('name_ar'))
        if key:
            by_key[key].append(place)

    found = []
    for key, group in by_key.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if str(a['id'])[:3] == str(b['id'])[:3]:
                    continue
                apart = distance_km(a, b)
                if apart is not None and apart <= radius_km:
                    found.append((key, a, b, apart))
    return found


def merge(dry_run=False):
    data = json.load(open(PATH, encoding='utf-8'))
    rows = data['places']
    dropped = set()
    merged = []

    for key, a, b, apart in pairs(rows):
        if a['id'] in dropped or b['id'] in dropped:
            continue
        keep, gone = (a, b) if richness(a) >= richness(b) else (b, a)
        dropped.add(gone['id'])
        keep.setdefault('also_sources', []).append({
            'source': gone.get('source'),
            'source_id': gone.get('source_id'),
            'url': gone.get('url') or '',
            'id': gone['id'],
            'distance_m': int(round(apart * 1000)),
        })
        merged.append((keep['id'], gone['id'], keep.get('name')))

    if dry_run:
        return merged, len(rows) - len(dropped)

    data['places'] = [row for row in rows if row['id'] not in dropped]
    data['counts']['places'] = len(data['places'])
    data['counts']['duplicates_dropped'] = data['counts'].get('duplicates_dropped', 0) + len(dropped)
    open(PATH, 'w', encoding='utf-8').write(json.dumps(data, ensure_ascii=False))
    return merged, len(data['places'])


if __name__ == '__main__':
    merged, remaining = merge('--dry-run' in sys.argv)
    print('%d pairs merged, %d rows remain' % (len(merged), remaining))
    for kept, gone, name in merged:
        print('  kept %-20s dropped %-24s %s' % (kept, gone, name))
