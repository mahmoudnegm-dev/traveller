#!/usr/bin/env python3
"""Remove duplicate and misplaced rows from the places index, and recount.

Two rules, both geometric and both printed with the count they removed:

  duplicate  same name in the same governorate, coordinates within 150 m
  misplaced  more than 100 km from its own governorate's centroid and closer
             to another governorate by a wide margin (under 40% of the distance)

Every count the site serves is then recomputed from the rows that remain -
per governorate and in the totals - so the governorate list can never claim a
number its own listing does not serve. No count is ever typed in by hand: run
this after any change to the file and the counters follow.

    python3 scripts/clean_places_index.py --path data/places_index.json
    python3 scripts/clean_places_index.py --dry-run

Run it once on a freshly built index. It is not idempotent: the centroids are
computed from the rows that are there, so a second run on an already cleaned
file finds a handful more rows just past the margin. Always --dry-run first.
"""

import argparse
import collections
import json
import math
import unicodedata


def fold(text):
    text = unicodedata.normalize('NFKD', str(text or '').lower())
    return ''.join(ch for ch in text if not unicodedata.combining(ch)).strip()


def metres_apart(lat_a, lon_a, lat_b, lon_b):
    dx = (lon_b - lon_a) * 111000.0 * math.cos(math.radians((lat_a + lat_b) / 2))
    dy = (lat_b - lat_a) * 111000.0
    return math.hypot(dx, dy)


def clean(data, duplicate_metres=150.0, far_km=100.0, closer_ratio=0.4):
    places = list(data.get('places') or [])

    kept, seen, dropped_duplicates = [], {}, []

    for place in places:
        key = (place.get('governorate'), fold(place.get('name')) or fold(place.get('name_ar')))
        if not key[1] or place.get('lat') is None:
            kept.append(place)
            continue
        bucket = seen.setdefault(key, [])
        twin = None
        for other in bucket:
            if metres_apart(other['lat'], other['lon'], place['lat'], place['lon']) <= duplicate_metres:
                twin = other
                break
        if twin is not None:
            dropped_duplicates.append(place)
            continue
        bucket.append(place)
        kept.append(place)

    centroids = collections.defaultdict(list)

    for place in kept:
        if place.get('lat') is not None:
            centroids[place.get('governorate')].append((place['lat'], place['lon']))

    centroids = {
        key: (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
        for key, points in centroids.items() if points
    }

    final, dropped_misplaced = [], []

    for place in kept:
        if place.get('lat') is None:
            final.append(place)
            continue
        own = centroids.get(place.get('governorate'))
        if not own:
            final.append(place)
            continue
        mine = metres_apart(own[0], own[1], place['lat'], place['lon'])
        nearest = min(
            ((metres_apart(c[0], c[1], place['lat'], place['lon']), key)
             for key, c in centroids.items() if key != place.get('governorate')),
            default=(float('inf'), None)
        )
        if mine > far_km * 1000 and nearest[0] < mine * closer_ratio:
            dropped_misplaced.append(place)
            continue
        final.append(place)

    data['places'] = final

    by_total, by_layer, by_attached = {}, {}, {}

    for place in final:
        key = place.get('governorate')
        by_total[key] = by_total.get(key, 0) + 1
        layers = by_layer.setdefault(key, {})
        layer = place.get('layer') or 'places'
        layers[layer] = layers.get(layer, 0) + 1
        if place.get('boundary_attached'):
            by_attached[key] = by_attached.get(key, 0) + 1

    for row in data.get('governorates') or []:
        key = row.get('key')
        layers = by_layer.get(key) or {}
        row['places'] = layers.get('places', 0)
        row['natural'] = layers.get('natural', 0)
        row['total'] = by_total.get(key, 0)
        row['attached'] = by_attached.get(key, 0)

    counts = dict(data.get('counts') or {})
    counts['places'] = sum(row['total'] for row in data.get('governorates') or [])
    counts['layer_places'] = sum(row['places'] for row in data.get('governorates') or [])
    counts['layer_natural'] = sum(row['natural'] for row in data.get('governorates') or [])
    counts['governorates'] = len(data.get('governorates') or [])
    counts['boundary_attached'] = sum(by_attached.values())
    counts['offshore'] = sum(1 for place in final if place.get('offshore'))
    data['counts'] = counts

    data['audit'] = {
        'before': len(places),
        'after': len(final),
        'dropped_duplicates': len(dropped_duplicates),
        'dropped_misplaced': len(dropped_misplaced),
        'rule_duplicate': 'same name, same governorate, within %g m' % duplicate_metres,
        'rule_misplaced': 'over %g km from its own centroid and under %g of that from another'
                          % (far_km, closer_ratio),
    }

    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--path', default='data/places_index.json')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--duplicate-metres', type=float, default=150.0)
    parser.add_argument('--far-km', type=float, default=100.0)
    parser.add_argument('--closer-ratio', type=float, default=0.4)
    args = parser.parse_args()

    with open(args.path, encoding='utf-8') as handle:
        data = json.load(handle)

    data = clean(data, args.duplicate_metres, args.far_km, args.closer_ratio)

    print(json.dumps(data['audit'], indent=1))
    print('counts', json.dumps(data['counts'], ensure_ascii=False))

    if args.dry_run:
        print('dry run: nothing written')
        return

    with open(args.path, 'w', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False)


if __name__ == '__main__':
    main()
