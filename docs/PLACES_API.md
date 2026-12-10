# Places API

The tourism index behind the governorate picker: every place the approved
dataset holds, grouped by governorate, readable through the tourism type a
visitor actually chooses. Two layers share the one answer: the 3,317 places of
the main table, and 1,065 natural features from the same dataset (beaches,
camping spots, nature and protected areas). 4,382 records in all.

It replaces the old behaviour where a governorate offered only the 56 sites the
planner had a ticket price for (all museums, temples and tombs), and keeps those
prices as an extra detail on the place they belong to.

## Where the data comes from

| Field | Source |
| --- | --- |
| the places themselves | `mahmoudnegm-dev/smart-traveller-ai-data`, tag `dataset-v1.0.0`, `data/processed/places_normalized_part1..10.csv` (3,317 rows) |
| the natural layer | the same repo and tag, `data/geographic/natural_features_part1..4.csv` (1,096 rows, 1,065 kept) |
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
verification_status`. These fields are added:

- `layer` — `places` for the main table, `natural` for the natural features.
- `governorate` — the ISO 3166-2 key of the polygon the place falls in, or
  `outside`.
- `nearest_governorate` — for an `outside` row, the governorate whose boundary
  is closest, and `boundary_km`, the distance to it.
- `nearest_city` / `nearest_city_ar` / `nearest_city_km` — the closest of the 88
  cities and how far away it is. It is named "nearest", never "the city".
- `type` — the tourism type the visitor filters by, plus `type_source` and
  `also_types`.
- `offshore` — `true` on a row that sits in the water and is served as a dive
  site (see the offshore rule below).
- `boundary_attached` — `true` on a row whose coordinates fall outside all 27
  governorate polygons and which is therefore served in the governorate nearest
  to it, with `boundary_km` (how far outside that polygon it sits) and
  `nearest_governorate` (that governorate). The flag is what keeps such a row
  from being read as a place inside the governorate.

### Rows outside every polygon

178 rows fall outside all 27 governorate polygons: 104 from the main table and
74 natural features. Most are reefs and dive sites a few hundred metres off the
Red Sea and Sinai coast; a handful sit on the southern border. Each one is
served in the governorate nearest to it and marked `boundary_attached`, never
left in a bucket nobody browses and never quietly treated as an inside place:
the Red Sea takes 74 of them, South Sinai 57, Alexandria 15, Matrouh 14,
North Sinai 7, the New Valley 4, Aswan 4, Beheira 2 and Suez 1.

The `outside` key stays, empty, so an old link never breaks: it answers with
zero places and says in `note_ar` where its rows went. The governorates answer
carries the same information as `attached` on each row.

74 of the 104 main-table rows in that group sit within 15 km of the Red Sea or
South Sinai coast, in the water. A row like that is not an attraction a visitor
walks to, so it is served as `type: diving` with `type_source: offshore`,
keeping the type its own name or category gave it in `also_types`. The rule
touches no row inside a governorate, and none of the 74 natural features that
also fall outside a polygon: those keep the type their own feature class gives
them (a bay is a bay, a protected area is a protected area), and `offshore`
stays `false` on land.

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

From the natural feature's own subcategory (the whole natural layer):

| type | subcategories | records |
| --- | --- | --- |
| `beach` (شواطئ) | beach, beach_resort, bay | 136 |
| `nature` (طبيعة) | spring, peak, cave_entrance | 642 |
| `camping` (تخييم وسفاري) | camp_site | 248 |
| `protected` (محميات) | protected_area, nature_reserve | 39 |

One subcategory is left out on purpose: all 31 `hot_spring` rows carry names of
houses, blocks of flats and restaurants ("المنزل", "بلوك 63", "بيتي",
"Jacuzzi pool"), so the tag is wrong and a hot spring in Cairo would be a lie.
The exclusion is written into the index as `counts.natural_skipped`, so it can
be checked rather than assumed.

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
{"ok": true, "count": 28, "total_places": 4382,
 "total_natural": 1065, "total_offshore": 74,
 "governorates": [{"key": "EG-BA", "name_ar": "البحر الأحمر", "name_en": "Red Sea",
                   "places": 200, "natural": 229, "total": 429, "attached": 74,
                   "outside": false}, ...]}
```

Every row splits the same way: `places` is the main table, `natural` is the
natural layer, `total` is the two added up, and the three add up across the 28
rows (the empty `outside` row adds nothing). `attached` counts the rows in that
governorate that sit outside its own polygon, so the 178 attached rows are
visible in the numbers and not only on the places themselves.

### `GET /api/places/types`

The types a visitor can filter by, with the categories behind each one and how
many places hold it.

### `GET /api/places`

| parameter | meaning |
| --- | --- |
| `governorate` | **required**; an ISO key (`EG-LX`), an English name or an Arabic name. `outside` still answers, empty, for old links |
| `layer` | `places` or `natural`, comma separated for both |
| `type` | one or more type keys, comma separated |
| `category` | one or more original categories, comma separated |
| `city` | the nearest city name, English or Arabic |
| `q` | search inside the governorate, over the name, the Arabic name, the description and the nearest city. Arabic is matched with its marks removed and the alef forms folded together |
| `page` | 1-based, default 1 |
| `per_page` | default 50, capped at 200; the cap is reported as `per_page_capped` |

```json
{"ok": true,
 "governorate": {"key": "EG-JS", "name_ar": "جنوب سيناء", "name_en": "South Sinai",
                 "outside": false, "places": 179, "natural": 181, "total": 360,
                 "attached": 57, "note_ar": null},
 "total": 360, "page": 1, "per_page": 50, "pages": 8,
 "counts": {"in_governorate": 303, "after_search": 303,
            "layers": {"places": 179, "natural": 181}, "offshore": 12,
            "boundary_attached": 57,
            "types": {"nature": 140, "attraction": 52, ...},
            "categories": {"attraction": 59, ...},
            "cities": [{"name": "Sharm el-Sheikh", "places": 238}]},
 "places": [{"id": "...", "name": "...", "name_ar": "...", "category": "attraction",
             "layer": "places", "type": "beach", "also_types": [],
             "type_source": "name", "offshore": false,
             "governorate": "EG-JS", "nearest_governorate": null,
             "boundary_attached": false,
             "lat": 28.5, "lon": 34.5,
             "nearest_city": "Sharm el-Sheikh", "nearest_city_km": 12.3,
             "source": "OpenStreetMap", "source_id": "node/123",
             "license": "ODbL", "verification": "unverified",
             "price": null}]}
```

`counts` describes everything in the governorate that matches the search,
before the layer, type, category and city filters, so a filter can show what
exists before anyone narrows it. `total` is what the filters left.

### `GET /api/places/<place_id>`

One place by its dataset id, with the price layer when the planner holds one
for it.

## Rebuilding

```bash
python3 scripts/build_places_index.py \
    --places-dir <data repo>/data/processed \
    --natural-dir <data repo>/data/geographic \
    --cities <data repo>/data/destinations/cities_part1.csv \
    --boundaries geoBoundaries-EGY-ADM1.geojson \
    --priced data/priced_sites.json \
    --out data/places_index.json --date YYYY-MM-DD
```

`--natural-dir` is optional: without it the index is the main table alone.

`scripts/snapshot_priced_sites.py` refreshes the price snapshot from the
Worker's ten city answers.

## What this API does not do

- No ratings, no activities, no opening hours, no invented places. The dataset
  holds none of the first three.
- The restaurants table (1,311) is a separate dataset and is not part of this
  index.
- 1,953 of the 3,317 places and 470 of the 1,065 natural features have no
  Arabic name. They are returned with `name_ar` empty and the name as the
  dataset has it, never a guessed translation.
- No natural feature is given a price. The price layer comes from the planner's
  ticketed sites only.
