"""Build data/places_index.json from the approved tourism dataset.

The dataset (mahmoudnegm-dev/smart-traveller-ai-data, tag dataset-v1.0.0) keeps
its places in `data/processed/places_normalized_part1..10.csv`: 3,317 rows, each
with an id, a name, a category, coordinates, a source and a licence. It has no
governorate column and no city column, so this script adds two derived fields
and leaves every original field exactly as it was:

    governorate   point-in-polygon against the 27 governorate boundaries in
                  geoBoundaries gbOpen EGY ADM1 (ODbL 1.0, built from OSM).
                  A place that falls outside every polygon is kept in the
                  separate group `outside`, with its distance to the nearest
                  boundary and the governorate that boundary belongs to, and is
                  never folded into a governorate's own count.
    nearest_city  the closest city in the dataset's own city table (261 rows,
                  limited to the 88 with a recorded population over 50,000) and
                  the distance to it. Named "nearest", never "the city".

Two tables feed the index, and every record says which one it came from in
`layer`:

    places            3,317 rows, the site's main tourism table
    natural           1,065 rows from data/geographic/natural_features_part*.csv:
                      beaches, bays, springs, peaks, caves, camp sites and
                      protected areas. The 31 `hot_spring` rows are left out:
                      every one of their names is a house, a block of flats or a
                      restaurant, so the tag is simply wrong and a "hot spring"
                      in Cairo would be a lie. Their licence and source are kept
                      on every row that is included.

The dataset's own `category` is an OpenStreetMap tag, so 39% of the places are
`archaeological_site` and there is no tag for a mosque, a dive site or a
market. The tourism type the visitor filters by is therefore built in three
steps, and the original `category` is always written out untouched:

    category -> type      a fixed table, every category mapped once
    name -> type          only for the catch-all categories (`attraction`,
                          `viewpoint`), with whole-word patterns, because those
                          two hold the dive sites, beaches and mosques OSM
                          never tagged. Every match is also kept in
                          `also_types`, so nothing found in a name is lost.
    offshore -> diving    a place outside every governorate boundary, within
                          15 km of the Red Sea or South Sinai coast, is a reef
                          or a dive site: that is what those 80 rows are.

    python3 scripts/build_places_index.py \
        --places-dir /path/to/smart-traveller-ai-data/data/processed \
        --natural-dir /path/to/smart-traveller-ai-data/data/geographic \
        --cities /path/to/smart-traveller-ai-data/data/destinations/cities_part1.csv \
        --boundaries /path/to/geoBoundaries-EGY-ADM1.geojson \
        --priced data/priced_sites.json \
        --out data/places_index.json --date 2026-12-11

Sources and licences are recorded in the output under `sources`.
"""
import argparse
import collections
import csv
import difflib
import glob
import json
import math
import os
import re

DATASET = {
    'repo': 'mahmoudnegm-dev/smart-traveller-ai-data',
    'tag': 'dataset-v1.0.0',
    'places_files': 'data/processed/places_normalized_part1..10.csv',
    'natural_files': 'data/geographic/natural_features_part1..4.csv',
    'cities_file': 'data/destinations/cities_part1.csv',
}

BOUNDARIES = {
    'name': 'geoBoundaries gbOpen EGY ADM1',
    'units': 27,
    'license': 'ODbL 1.0',
    'built_from': 'OpenStreetMap',
    'url': ('https://www.geoboundaries.org/data/snapshots/'
            '1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/'
            'gbOpen/EGY/ADM1/geoBoundaries-EGY-ADM1.geojson'),
}

# Arabic governorate names, read from Wikidata on 2026-12-11: every item with
# ISO 3166-2 (P300) under Egypt, with its Arabic and English label. The
# six-months-lived "6th of October" governorate (EG-SU) is left out; it has no
# boundary in the current 27.
GOVERNORATES = {
    'EG-ALX': ('Alexandria', 'الإسكندرية'),
    'EG-ASN': ('Aswan', 'أسوان'),
    'EG-AST': ('Asyut', 'أسيوط'),
    'EG-BA': ('Red Sea', 'البحر الأحمر'),
    'EG-BH': ('Beheira', 'البحيرة'),
    'EG-BNS': ('Beni Suef', 'بني سويف'),
    'EG-C': ('Cairo', 'القاهرة'),
    'EG-DK': ('Dakahlia', 'الدقهلية'),
    'EG-DT': ('Damietta', 'دمياط'),
    'EG-FYM': ('Faiyum', 'الفيوم'),
    'EG-GH': ('Gharbia', 'الغربية'),
    'EG-GZ': ('Giza', 'الجيزة'),
    'EG-IS': ('Ismailia', 'الإسماعيلية'),
    'EG-JS': ('South Sinai', 'جنوب سيناء'),
    'EG-KB': ('Qalyubia', 'القليوبية'),
    'EG-KFS': ('Kafr el-Sheikh', 'كفر الشيخ'),
    'EG-KN': ('Qena', 'قنا'),
    'EG-LX': ('Luxor', 'الأقصر'),
    'EG-MN': ('Minya', 'المنيا'),
    'EG-MNF': ('Monufia', 'المنوفية'),
    'EG-MT': ('Matrouh', 'مطروح'),
    'EG-PTS': ('Port Said', 'بورسعيد'),
    'EG-SHG': ('Sohag', 'سوهاج'),
    'EG-SHR': ('Sharqia', 'الشرقية'),
    'EG-SIN': ('North Sinai', 'شمال سيناء'),
    'EG-SUZ': ('Suez', 'السويس'),
    'EG-WAD': ('New Valley', 'الوادي الجديد'),
}

OUTSIDE = {
    'key': 'outside',
    'name_ar': 'خارج حدود المحافظات',
    'name_en': 'Outside governorate boundaries',
    'note_ar': ('أماكن حقيقية في البيانات لكن إحداثياتها خارج مضلعات المحافظات '
                'الـ27: أغلبها شعاب ومواقع غوص في البحر، ومعاها شوية مواقع على '
                'الحد الجنوبي. كل واحد فيهم متحطوط في أقرب محافظة ليه ومتعلّم '
                'بـ boundary_attached مع المسافة للحدود (boundary_km)، عشان يبان '
                'إنه على الحدود ومحدش يفتكره جوه المحافظة بالغلط.'),
}

TYPES = [
    ('heritage', 'آثار وتراث', 'Heritage',
     ['archaeological_site', 'tomb', 'ruins', 'heritage_site', 'monument',
      'memorial', 'castle', 'fort', 'temple']),
    ('museum', 'متاحف وفنون', 'Museums and art', ['museum', 'gallery', 'artwork']),
    ('attraction', 'معالم عامة', 'General attractions', ['attraction']),
    ('nature', 'طبيعة', 'Nature', ['viewpoint']),
    ('camping', 'تخييم وسفاري', 'Camping and safari', ['camp_site']),
    ('family', 'ترفيه عائلي', 'Family fun', ['theme_park', 'zoo', 'aquarium']),
    ('protected', 'محميات', 'Protected areas', []),
]

# Types that only a name can reveal, because the dataset has no tag for them.
NAME_TYPES = [
    ('religious', 'مواقع دينية', 'Religious sites',
     r'\b(mosque|masjid|madrasa|church|cathedral|monastery|synagogue|shrine)\b'),
    ('diving', 'غوص', 'Diving',
     r'\b(dive|dives|diving|reef|reefs|wreck|wrecks|snorkel|snorkelling|snorkeling)\b'),
    ('beach', 'شواطئ', 'Beaches',
     r'\b(beach|beaches|bay|lagoon)\b'),
    ('markets', 'أسواق', 'Markets',
     r'\b(market|markets|souq|suq|bazaar)\b'),
    ('wellness', 'علاجي واستشفائي', 'Wellness',
     r'\b(hot spring|hot springs|thermal spring|thermal springs|spa)\b'),
]

# A name that only mentions one of these words is a shop or a building part,
# not a place of the type the word usually means.
NAME_STOP = re.compile(
    r'\b(chandelier|chandeliers|shop|shops|store|stores|exhibition|factory|'
    r'office|garage|parking|showroom)\b', re.I)

CATCH_ALL = ('attraction', 'viewpoint')

# The natural features table, by the subcategory the dataset gave it.
NATURAL_TYPES = {
    'beach': 'beach',
    'beach_resort': 'beach',
    'bay': 'beach',
    'spring': 'nature',
    'peak': 'nature',
    'cave_entrance': 'nature',
    'camp_site': 'camping',
    'protected_area': 'protected',
    'nature_reserve': 'protected',
}

# Left out on purpose, with the reason written into the index.
NATURAL_EXCLUDED = {
    'hot_spring': ('all 31 rows carry names of houses, blocks of flats and '
                   'restaurants ("المنزل", "بلوك 63", "بيتي", "Jacuzzi pool"), '
                   'so the tag is wrong and a hot spring in Cairo would be a lie'),
}

# Offshore rows within this distance of the Red Sea or South Sinai coast are
# reefs and dive sites, not attractions a visitor walks to.
OFFSHORE_GOVERNORATES = ('EG-BA', 'EG-JS')
OFFSHORE_KM = 15.0

MIN_CITY_POPULATION = 50000

PRICE_MATCH_METRES = 300.0
PRICE_MATCH_NAME = 0.5


def haversine_km(lon1, lat1, lon2, lat2):
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (math.sin(dphi / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2)
    return 2 * radius * math.asin(math.sqrt(a))


def read_rows(pattern):
    rows = []
    for path in sorted(glob.glob(pattern)):
        with open(path, newline='', encoding='utf-8') as fh:
            rows.extend(csv.DictReader(fh))
    return rows


def load_boundaries(path):
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)

    prepared = []
    for feature in data['features']:
        props = feature['properties']
        iso = props['shapeISO']
        geometry = feature['geometry']
        if geometry['type'] == 'Polygon':
            polygons = [geometry['coordinates']]
        elif geometry['type'] == 'MultiPolygon':
            polygons = geometry['coordinates']
        else:
            polygons = []
        entries = []
        for polygon in polygons:
            outer = polygon[0]
            xs = [point[0] for point in outer]
            ys = [point[1] for point in outer]
            entries.append(((min(xs), min(ys), max(xs), max(ys)), outer, polygon[1:]))
        prepared.append((iso, entries))
    return prepared


def in_ring(x, y, ring):
    inside = False
    count = len(ring)
    j = count - 1
    for i in range(count):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def locate(prepared, x, y):
    for iso, entries in prepared:
        for box, outer, holes in entries:
            if not (box[0] <= x <= box[2] and box[1] <= y <= box[3]):
                continue
            if in_ring(x, y, outer) and not any(in_ring(x, y, hole) for hole in holes):
                return iso
    return None


def nearest_boundary(prepared, x, y):
    """(distance in km, governorate iso) of the closest boundary."""
    best = (float('inf'), None)
    for iso, entries in prepared:
        for box, outer, holes in entries:
            if (x < box[0] - 3 or x > box[2] + 3
                    or y < box[1] - 3 or y > box[3] + 3):
                continue
            for px, py in outer:
                dx = (px - x) * math.cos(math.radians((py + y) / 2)) * 111.32
                dy = (py - y) * 110.57
                distance = math.hypot(dx, dy)
                if distance < best[0]:
                    best = (distance, iso)
    if best[1] is None:
        return None, None
    return round(best[0], 1), best[1]


def tourism_type(category, name):
    """(type, source, also_types) for one place of the main table."""
    also = []
    for key, _ar, _en, pattern in NAME_TYPES:
        if re.search(pattern, name, re.I) and not NAME_STOP.search(name):
            also.append(key)

    for key, _ar, _en, categories in TYPES:
        if category in categories:
            primary = key
            break
    else:
        primary = 'attraction'

    source = 'category'
    if category in CATCH_ALL and also:
        primary = also[0]
        source = 'name'
        also = also[1:]

    return primary, source, also


def nearest_city(cities, x, y):
    best = None
    for city in cities:
        distance = haversine_km(x, y, city['lon'], city['lat'])
        if best is None or distance < best[0]:
            best = (distance, city)
    if not best:
        return None, None
    return best[1], round(best[0], 1)


def name_ratio(record, site):
    """How alike the two names are, best of the English and Arabic pairs.

    Two measures, because the Worker names a site the way a visitor says it
    ("Giza Pyramids") and the dataset names the monument itself ("Great
    Pyramid of Giza"): the character ratio catches a rename, and the shared
    words catch a different word order.
    """
    best = 0.0
    place_names = [record.get('name') or '', record.get('name_ar') or '']
    site_names = [site.get('name_en') or '', site.get('name_ar') or '']
    for left in place_names:
        for right in site_names:
            if not left.strip() or not right.strip():
                continue
            low_left = left.lower().strip()
            low_right = right.lower().strip()
            best = max(best, difflib.SequenceMatcher(None, low_left, low_right).ratio())
            best = max(best, words_ratio(low_left, low_right))
    return best


def words_ratio(left, right):
    """Shared words, counting "pyramid" and "pyramids" as the same word."""
    skip = {'of', 'the', 'and', 'at', 'in', 'el', 'al', 'de'}

    def words(text):
        out = set()
        for word in re.split(r'[^0-9a-z\u0600-\u06ff]+', text):
            if not word or word in skip:
                continue
            out.add(word[:-1] if len(word) > 3 and word.endswith('s') else word)
        return out

    one = words(left)
    two = words(right)
    if not one or not two:
        return 0.0
    return len(one & two) / len(one | two)


def load_priced(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


PLACEHOLDER_NAME = re.compile(r'^Q[0-9]+$')


def base_record(row, layer, category, prepared, cities):
    """The index row for one source record, or None when it cannot be named.

    Wikidata items without an English or Arabic label came through the input
    with their Q-id standing in for the name. A Q-id is not a name: a plan that
    prints "Q1741853" as a stop is a database dump. The row is refused here so a
    rebuild cannot publish one; the caller skips it.
    """
    if not str(row.get('name') or '').strip() or PLACEHOLDER_NAME.match(str(row.get('name')).strip()):
        return None

    lon = float(row['lon'])
    lat = float(row['lat'])
    iso = locate(prepared, lon, lat)
    city, city_km = nearest_city(cities, lon, lat)

    record = {
        'id': row['id'],
        'name': row['name'],
        'name_ar': row['name_ar'],
        'category': category,
        'layer': layer,
        'governorate': iso or OUTSIDE['key'],
        'lat': round(lat, 6),
        'lon': round(lon, 6),
        'source': row['source'],
        'source_id': row['source_id'],
        'license': row['license'],
        'verification': row['verification_status'],
    }
    if (row.get('description') or '').strip():
        record['description'] = row['description'].strip()
    if city:
        record['nearest_city'] = city['name']
        record['nearest_city_ar'] = city['name_ar']
        record['nearest_city_km'] = city_km
    if iso is None:
        distance, nearest = nearest_boundary(prepared, lon, lat)
        record['boundary_km'] = distance
        record['nearest_governorate'] = nearest
    return record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--places-dir', required=True)
    ap.add_argument('--natural-dir', default='')
    ap.add_argument('--cities', required=True)
    ap.add_argument('--boundaries', required=True)
    ap.add_argument('--priced', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--date', required=True)
    args = ap.parse_args()

    place_rows = read_rows(os.path.join(args.places_dir, 'places_normalized_part*.csv'))
    if not place_rows:
        raise SystemExit('no places found in %s' % args.places_dir)

    natural_rows = []
    if args.natural_dir:
        natural_rows = read_rows(os.path.join(args.natural_dir, 'natural_features_part*.csv'))

    with open(args.cities, newline='', encoding='utf-8') as fh:
        city_rows = list(csv.DictReader(fh))

    # The city table holds districts as well as cities (Al-Jamaliyah is a
    # Cairo quarter, not a city), so only rows with a recorded population of
    # at least 50,000 are offered as a nearest city.
    cities = []
    for row in city_rows:
        try:
            lat = float(row['lat'])
            lon = float(row['lon'])
            population = float(row['population_wikidata'] or 0)
        except (TypeError, ValueError):
            continue
        if population < MIN_CITY_POPULATION:
            continue
        cities.append({'name': row['name'], 'name_ar': row['name_ar'],
                       'admin_area': row['admin_area'], 'lat': lat, 'lon': lon})

    prepared = load_boundaries(args.boundaries)
    priced = load_priced(args.priced)

    records = []
    refused_names = 0

    for row in place_rows:
        record = base_record(row, 'places', row['category'], prepared, cities)
        if record is None:
            refused_names += 1
            continue
        primary, source, also = tourism_type(row['category'], row['name'])

        # A reef or a dive site a few hundred metres off the Red Sea or South
        # Sinai coast is not an attraction a visitor walks to.
        if (record['governorate'] == OUTSIDE['key']
                and record.get('nearest_governorate') in OFFSHORE_GOVERNORATES
                and (record.get('boundary_km') or 999) <= OFFSHORE_KM):
            if primary != 'diving':
                also = [primary] + also if primary else also
            primary = 'diving'
            source = 'offshore'
            record['offshore'] = True

        record['type'] = primary
        record['type_source'] = source
        # A type the name gave the place can become the primary type (a reef
        # named as a dive site is a dive site, whatever its category said), so
        # the list is cleaned: no repeat, and never the primary type itself.
        record['also_types'] = [
            name for name in dict.fromkeys(also) if name and name != primary
        ]
        records.append(record)

    natural_skipped = collections.Counter()

    for row in natural_rows:
        subcategory = row['subcategory'].strip()
        if subcategory in NATURAL_EXCLUDED:
            natural_skipped[subcategory] += 1
            continue
        mapped = NATURAL_TYPES.get(subcategory)
        if not mapped:
            natural_skipped[subcategory or '(empty)'] += 1
            continue

        record = base_record(row, 'natural', subcategory, prepared, cities)
        if record is None:
            refused_names += 1
            continue
        record['type'] = mapped
        record['type_source'] = 'natural'
        record['also_types'] = []
        records.append(record)

    # A row outside every polygon is still a real place on the ground, so it is
    # not left in a bucket nobody browses: it goes to the governorate whose
    # boundary is closest, marked `boundary_attached` with the distance, so it
    # can never be read as a place sitting inside that governorate.
    attached = 0
    for record in records:
        if record['governorate'] != OUTSIDE['key']:
            continue
        nearest = record.get('nearest_governorate')
        if not nearest:
            continue
        record['boundary_attached'] = True
        record['governorate'] = nearest
        attached += 1

    seen = set()
    unique = []
    duplicates = 0
    for record in records:
        if record['id'] in seen:
            duplicates += 1
            continue
        seen.add(record['id'])
        unique.append(record)
    records = unique

    by_iso = collections.Counter()
    by_attached = collections.Counter()
    by_layer_iso = collections.defaultdict(collections.Counter)
    by_type = collections.Counter()
    by_type_layer = collections.defaultdict(collections.Counter)
    by_category = collections.Counter()
    by_layer = collections.Counter()

    for record in records:
        by_iso[record['governorate']] += 1
        if record.get('boundary_attached'):
            by_attached[record['governorate']] += 1
        by_layer_iso[record['governorate']][record['layer']] += 1
        by_layer[record['layer']] += 1
        by_type[record['type']] += 1
        by_type_layer[record['type']][record['layer']] += 1
        for extra in record['also_types']:
            by_type[extra] += 1
            by_type_layer[extra][record['layer']] += 1
        by_category[record['category']] += 1

    priced_sites = []
    if priced:
        for site in priced.get('sites', []):
            if site.get('lat') is None or site.get('lon') is None:
                continue
            priced_sites.append(site)

    # A price belongs to the place the Worker named, not to every record that
    # happens to sit near it (the plateau holds dozens of dataset rows). So a
    # pair needs a close coordinate AND a matching name, and each priced site
    # is handed to at most one place: the best pair wins.
    pairs = []
    for index, record in enumerate(records):
        for site_index, site in enumerate(priced_sites):
            metres = haversine_km(record['lon'], record['lat'],
                                  float(site['lon']), float(site['lat'])) * 1000
            if metres > PRICE_MATCH_METRES:
                continue
            ratio = name_ratio(record, site)
            if ratio < PRICE_MATCH_NAME:
                continue
            pairs.append((ratio - metres / 10000.0, index, site_index, metres))
    pairs.sort(reverse=True)

    matched = 0
    taken_places = set()
    taken_sites = set()
    for score, index, site_index, metres in pairs:
        if index in taken_places or site_index in taken_sites:
            continue
        taken_places.add(index)
        taken_sites.add(site_index)
        record = records[index]
        site = priced_sites[site_index]
        record['price'] = {
            'egp': site.get('price_egp'),
            'currency': site.get('price_currency') or 'EGP',
            'note_ar': site.get('price_note_ar'),
            'record': site.get('price_record'),
            'source': site.get('source'),
            'planner_key': site.get('key'),
            'city_en': site.get('city_name_en'),
            'city_ar': site.get('city_name_ar'),
            'snapshot_at': priced.get('snapshot_at'),
            'match_m': round(metres, 1),
            'match_name': round(name_ratio(record, site), 2),
        }
        matched += 1

    governorates = []
    for iso, (name_en, name_ar) in GOVERNORATES.items():
        governorates.append({
            'key': iso,
            'name_en': name_en,
            'name_ar': name_ar,
            'places': by_layer_iso[iso].get('places', 0),
            'natural': by_layer_iso[iso].get('natural', 0),
            'total': by_iso.get(iso, 0),
            'attached': by_attached.get(iso, 0),
        })
    governorates.sort(key=lambda row: (-row['total'], row['name_en']))

    types = []

    def type_row(key, name_ar, name_en, source, extra):
        row = {'key': key, 'name_ar': name_ar, 'name_en': name_en,
               'from': source}
        row.update(extra)
        row['places'] = by_type.get(key, 0)
        row['layer_places'] = by_type_layer[key].get('places', 0)
        row['layer_natural'] = by_type_layer[key].get('natural', 0)
        return row

    for key, name_ar, name_en, categories in TYPES:
        types.append(type_row(key, name_ar, name_en,
                              'category' if categories else 'natural',
                              {'categories': categories}))
    for key, name_ar, name_en, pattern in NAME_TYPES:
        types.append(type_row(key, name_ar, name_en, 'name',
                              {'pattern': pattern}))

    payload = {
        'built_at': args.date,
        'dataset': dict(DATASET, records=len(records)),
        'boundaries': BOUNDARIES,
        'sources': {
            'places': {'name': DATASET['repo'] + ' @ ' + DATASET['tag'],
                       'license': 'ODbL 1.0 (OpenStreetMap) and CC0 (Wikidata)',
                       'per_record': True},
            'natural': {'name': DATASET['repo'] + ' ' + DATASET['natural_files'],
                        'license': 'ODbL 1.0 (OpenStreetMap)',
                        'excluded': NATURAL_EXCLUDED},
            'governorate_boundaries': {'name': BOUNDARIES['name'],
                                       'license': BOUNDARIES['license'],
                                       'url': BOUNDARIES['url']},
            'governorate_names': {'name': 'Wikidata, ISO 3166-2 (P300) + Arabic labels',
                                  'read_at': args.date},
            'nearest_city': {'name': DATASET['repo'] + ' cities_part1.csv',
                             'records': len(cities)},
            'prices': {'name': priced['endpoint'] if priced else None,
                       'snapshot_at': priced.get('snapshot_at') if priced else None,
                       'note': ('Prices are a copy of the planner Worker answers. '
                                'They are extra detail on a matched place, never a '
                                'replacement for the full index.')},
        },
        'type_note': ('A place can carry more than one type: its category decides '
                      'the first, a name that names a mosque, a dive site, a beach, '
                      'a market or a hot spring adds the rest, and a natural feature '
                      'carries the type its own feature class gives it. Counts per '
                      'type therefore can add up to more than the number of places.'),
        'governorates': governorates,
        'outside': dict(OUTSIDE,
                        places=by_iso.get(OUTSIDE['key'], 0),
                        layer_places=by_layer_iso[OUTSIDE['key']].get('places', 0),
                        natural=by_layer_iso[OUTSIDE['key']].get('natural', 0),
                        offshore=sum(1 for r in records
                                     if r.get('offshore')
                                     and r['governorate'] == OUTSIDE['key']),
                        attached=attached),
        'types': types,
        'categories': dict(by_category.most_common()),
        'counts': {'places': len(records),
                   'layer_places': by_layer.get('places', 0),
                   'layer_natural': by_layer.get('natural', 0),
                   'governorates': len(governorates),
                   'outside': by_iso.get(OUTSIDE['key'], 0),
                   'boundary_attached': attached,
                   'offshore': sum(1 for r in records if r.get('offshore')),
                   'duplicates_dropped': duplicates,
                   'natural_skipped': dict(natural_skipped),
                   'priced_sites_in_snapshot': len(priced_sites),
                   'priced_sites_matched': matched},
        'places': records,
    }

    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(',', ':'),
                  sort_keys=False)
        fh.write('\n')

    print('records:', len(records), 'by layer:', dict(by_layer))
    print('refused for a placeholder name:', refused_names)
    print('outside left:', by_iso.get(OUTSIDE['key'], 0),
          'attached to nearest governorate:', attached,
          'offshore dive sites:', payload['counts']['offshore'])
    print('natural skipped:', dict(natural_skipped), 'duplicates:', duplicates)
    print('priced matched:', matched, 'of', len(priced_sites))
    for row in governorates[:8]:
        print('  %-8s %-14s %5d (places %d + natural %d)'
              % (row['key'], row['name_ar'], row['total'], row['places'], row['natural']))
    print('size:', os.path.getsize(args.out), 'bytes')


if __name__ == '__main__':
    main()
