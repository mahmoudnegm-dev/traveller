# Places API

The tourism index behind the governorate picker: every place the approved
dataset holds, grouped by governorate, readable through the tourism type a
visitor actually chooses.

It replaces the old behaviour where a governorate offered only the 56 sites the
planner had a ticket price for (all museums, temples and tombs), and keeps those
prices as an extra detail on the place they belong to.

## Where the data comes from

| Field | Source |
| --- | --- |
| the places themselves | `mahmoudnegm-dev/smart-traveller-ai-data`, tag `dataset-v1.0.0`, `data/processed/places_normalized_part1..10.csv` (3,317 rows) |
| governorate | derived: point-in-polygon against geoBoundaries `gbOpen EGY ADM1` (27 units, ODbL 1.0, built from OSM) |
| governorate names in Arabic | Wikidata, ISO 3166-2 (`P300`) with the Arabic label, read 2026-12-11 |
| nearest city | the dataset's own `cities_part1.csv`, limited to the 88 cities with a recorded population of 50,000 or more |
| ticket prices | a snapshot of the planner Worker's `/places?city=` answers (56 sites, 10 cities), `data/priced_sites.json` |

Nothing else is added. A place has no rating, no activity list and no opening
hours, because the dataset holds none, and the API never fills the gap.

## What the build adds, and what it leaves alone

`scripts/build_places_index.py` reads the dataset and writes
`data/places_index.json`. Every original column is copied unchanged:
`id, name, name_ar, category, lat, lon, description, source, source_id, license,
verification_status`. Three fields are added:

- `governorate` — the ISO 3166-2 key of the polygon the place falls in, or
  `outside`.
- `nearest_city` / `nearest_city_ar` / `nearest_city_km` — the closest of the 88
  cities and how far away it is. It is named "nearest", never "the city".
- `type` — the tourism type the visitor filters by, plus `type_source` and
  `also_types`.

### The `outside` group

104 places fall outside all 27 governorate polygons. Most are reefs and dive
sites a few hundred metres off the Red Sea and Sinai coast; a handful sit on the
southern border. They are kept in one group named `outside` with
`boundary_km` (distance to the nearest governorate boundary) and are never
folded into a governorate.

### The type mapping

`category` is an OpenStreetMap tag, so 39% of the dataset is
`archaeological_site` and there is no tag at all for a mosque, a dive site or a
market. The type is built in two steps.

From the category (every category is mapped once):

| type | categories |
| --- | --- |
| `heritage` (آثار وتراث) | archaeological_site, tomb, ruins, heritage_site, monument, memorial, castle, fort, temple |
| `museum` (متاحف وفنون) | museum, gallery, artwork |
| `attraction` (معالم عامة) | attraction |
| `nature` (طبيعة) | viewpoint |
| `camping` (تخييم وسفاري) | camp_site |
| `family` (ترفيه عائلي) | theme_park, zoo, aquarium |

From the name, only for the two catch-all categories (`attraction`,
`viewpoint`), with whole-word patterns, because those two hold the dive sites,
beaches and mosques OSM never tagged:

| type | pattern |
| --- | --- |
| `religious` (مواقع دينية) | mosque, masjid, madrasa, church, cathedral, monastery, synagogue, shrine |
| `diving` (غوص) | dive, dives, diving, reef, reefs, wreck, wrecks |
| `beach` (شواطئ) | beach, beaches, bay, lagoon |
| `markets` (أسواق) | market, markets, souq, suq, bazaar |
| `wellness` (علاجي واستشفائي) | hot spring, hot springs, thermal spring, thermal springs, spa |

A name that also holds a retail word (chandelier, shop, store, exhibition,
factory, office, garage, parking, showroom) is not re-typed on its name alone.

Every name match is kept in `also_types`, even when the category decided the
type, so a mosque tagged `heritage_site` shows as heritage **and** carries the
religious tag. A filter on a type matches `type` or `also_types`, which means
the counts per type add up to more than the number of places.

### Prices

A priced site is attached to a place only when both agree: coordinates within
300 m **and** names that match (character similarity or shared words). 44 of the
55 priced sites with coordinates found their place. The other 11 stay unmatched
rather than landing a price on the wrong monument. The 12th site has no
coordinates in the Worker answer at all.

## Endpoints

All three are public and read-only.

### `GET /api/places/governorates`

Every governorate with its place count, plus the `outside` group.

```json
{"ok": true, "count": 28, "total_places": 3317,
 "governorates": [{"key": "EG-LX", "name_ar": "الأقصر", "name_en": "Luxor",
                   "places": 875, "outside": false}, ...]}
```

### `GET /api/places/types`

The types a visitor can filter by, with the categories behind each one and how
many places hold it.

### `GET /api/places`

| parameter | meaning |
| --- | --- |
| `governorate` | **required**; an ISO key (`EG-LX`), an English name or an Arabic name, or `outside` |
| `type` | one or more type keys, comma separated |
| `category` | one or more original categories, comma separated |
| `city` | the nearest city name, English or Arabic |
| `q` | search inside the governorate, over the name, the Arabic name, the description and the nearest city. Arabic is matched with its marks removed and the alef forms folded together |
| `page` | 1-based, default 1 |
| `per_page` | default 50, capped at 200; the cap is reported as `per_page_capped` |

```json
{"ok": true,
 "governorate": {"key": "EG-JS", "name_ar": "جنوب سيناء", "name_en": "South Sinai", "outside": false},
 "total": 138, "page": 1, "per_page": 50, "pages": 3,
 "counts": {"in_governorate": 138, "after_search": 138,
            "types": {"attraction": 52, "heritage": 33, ...},
            "categories": {"attraction": 59, ...},
            "cities": [{"name": "Sharm el-Sheikh", "places": 74}]},
 "places": [{"id": "...", "name": "...", "name_ar": "...", "category": "attraction",
             "type": "beach", "also_types": [], "type_source": "name",
             "governorate": "EG-JS", "lat": 28.5, "lon": 34.5,
             "nearest_city": "Sharm el-Sheikh", "nearest_city_km": 12.3,
             "source": "OpenStreetMap", "source_id": "node/123",
             "license": "ODbL", "verification": "unverified",
             "price": null}]}
```

`counts` describes everything in the governorate that matches the search,
before the type, category and city filters, so a filter can show what exists
before anyone narrows it. `total` is what the filters left.

### `GET /api/places/<place_id>`

One place by its dataset id, with the price layer when the planner holds one
for it.

## Rebuilding

```bash
python3 scripts/build_places_index.py \
    --places-dir <data repo>/data/processed \
    --cities <data repo>/data/destinations/cities_part1.csv \
    --boundaries geoBoundaries-EGY-ADM1.geojson \
    --priced data/priced_sites.json \
    --out data/places_index.json --date YYYY-MM-DD
```

`scripts/snapshot_priced_sites.py` refreshes the price snapshot from the
Worker's ten city answers.

## What this API does not do

- No ratings, no activities, no opening hours, no invented places. The dataset
  holds none of the first three.
- The natural features table (1,096 records, including 75 beaches) and the
  restaurants table (1,311) are separate datasets and are not part of this
  index. Beaches appear here only where a place's own name says so.
- 1,953 of the 3,317 places have no Arabic name. They are returned with
  `name_ar` empty and the English name, never a guessed translation.
