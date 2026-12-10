"""Snapshot the planner's priced sites into data/priced_sites.json.

The old planner index (the Cloudflare Worker `st-traveller-api`, route
`/places?city=`) is the only place that holds official ticket prices: 56
sites across 10 cities, each with the egymonuments page its price came from.

This script reads a directory of saved `/places?city=` answers and writes one
flat snapshot, so the new places API can show a price as an extra layer on a
place that has one, without calling the Worker on every request.

    python3 scripts/snapshot_priced_sites.py --answers /tmp/priced \
        --out data/priced_sites.json --date 2026-12-11

The snapshot is a copy, not the source of truth: when the Worker's prices
change, re-run this script.
"""
import argparse
import glob
import json
import os

ENDPOINT = 'https://st-traveller-api.smart-traveller-ai.workers.dev/places?city='


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--answers', required=True,
                    help='directory of saved /places?city= JSON answers')
    ap.add_argument('--out', required=True)
    ap.add_argument('--date', required=True, help='the day the answers were fetched')
    args = ap.parse_args()

    cities = []
    sites = []
    for path in sorted(glob.glob(os.path.join(args.answers, '*.json'))):
        with open(path, encoding='utf-8') as fh:
            answer = json.load(fh)

        city = answer.get('city') or {}
        city_row = {
            'key': city.get('key'),
            'name_ar': city.get('name_ar'),
            'name_en': city.get('name_en'),
            'count': answer.get('count', 0),
            'priced': answer.get('priced', 0),
        }
        cities.append(city_row)

        for place in answer.get('places') or []:
            row = dict(place)
            row['city_key'] = city.get('key')
            row['city_name_ar'] = city.get('name_ar')
            row['city_name_en'] = city.get('name_en')
            sites.append(row)

    payload = {
        'snapshot_at': args.date,
        'endpoint': ENDPOINT,
        'note': ('A copy of the Worker answers for the ten cities the planner '
                 'offers. The Worker stays the source of truth; re-run the '
                 'snapshot when its prices change.'),
        'cities': cities,
        'sites': sites,
    }
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write('\n')

    print('cities:', len(cities), 'sites:', len(sites), '->', args.out)


if __name__ == '__main__':
    main()
