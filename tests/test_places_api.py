"""The places index: every place of the dataset, by governorate.

These tests pin the promise the governorate picker makes now: choose a
governorate and every place recorded there comes back, whatever its type or
its layer - not the 56 ticketed monuments the planner used to know. Two layers
share the one answer: the 3,317 places of the main table, and 1,065 natural
features (beaches, camping spots, nature and protected areas). They also pin
what the API must not do: invent a rating, invent an activity, invent a place,
or move a place into a governorate it does not sit in.
"""

from conftest import main

# The whole governorate, both layers, and the rows whose coordinates fall
# outside its polygon served in it and marked. The main table alone is 3,317
# records; the natural layer adds 1,065.
SEVEN = {
    'EG-C': 340,      # Cairo
    'EG-LX': 846,     # Luxor
    'EG-ASN': 210,    # Aswan
    'EG-BA': 395,     # Red Sea
    'EG-JS': 336,     # South Sinai
    'EG-ALX': 171,    # Alexandria
    'EG-MT': 186,     # Matrouh
}

PLACE_FIELDS = {
    'id', 'name', 'name_ar', 'category', 'layer', 'type', 'also_types',
    'type_source', 'offshore', 'governorate', 'nearest_governorate',
    'boundary_attached', 'lat', 'lon', 'nearest_city', 'nearest_city_ar',
    'nearest_city_km', 'boundary_km', 'source', 'source_id', 'license',
    'verification', 'description', 'description_en', 'description_ar',
    'photo', 'price',
}


def governorates(client):
    answer = client.get('/api/places/governorates')
    assert answer.status_code == 200, answer.get_json()
    return answer.get_json()


def listing(client, **params):
    query = '&'.join('%s=%s' % (key, value) for key, value in params.items())
    answer = client.get('/api/places?' + query)
    assert answer.status_code == 200, answer.get_json()
    return answer.get_json()


def test_every_place_is_in_one_group_and_the_counts_add_up(client):
    body = governorates(client)

    assert body['total_places'] == 3911
    assert body['total_natural'] == 785
    assert body['total_offshore'] == 70
    assert body['count'] == 28                      # 27 governorates + outside

    assert sum(row['places'] for row in body['governorates']) == 3126
    assert sum(row['natural'] for row in body['governorates']) == 785
    assert sum(row['total'] for row in body['governorates']) == 3911

    for row in body['governorates']:
        assert row['places'] + row['natural'] == row['total']

    outside = [row for row in body['governorates'] if row['outside']]
    assert len(outside) == 1
    assert outside[0]['key'] == 'outside'

    # Nothing is left in the bucket: every row that fell outside all 27 polygons
    # is served in the governorate nearest to it, marked, and the empty group
    # says where its 170 rows went.
    assert outside[0]['total'] == 0
    assert outside[0]['attached'] == 170
    assert outside[0]['note_ar']

    attached = sum(row['attached'] for row in body['governorates'] if not row['outside'])
    assert attached == 170


def test_the_seven_governorates_hold_the_numbers_the_dataset_holds(client):
    body = governorates(client)
    by_key = {row['key']: row['total'] for row in body['governorates']}

    for key, expected in SEVEN.items():
        assert by_key[key] == expected, (key, by_key[key], expected)

    assert sum(SEVEN.values()) == 2484

    # The main table and the natural layer both land in the same governorate,
    # and the rows attached from outside a polygon are counted in `attached`.
    by_layers = {row['key']: (row['places'], row['natural'], row['attached'])
                 for row in body['governorates']}
    assert by_layers['EG-BA'] == (183, 212, 68)
    assert by_layers['EG-JS'] == (172, 164, 57)
    assert by_layers['EG-MT'] == (83, 103, 12)
    assert by_layers['EG-LX'] == (845, 1, 0)


def test_a_governorate_comes_back_by_key_by_english_name_and_by_arabic_name(client):
    by_key = listing(client, governorate='EG-JS')
    by_english = listing(client, governorate='South Sinai')
    by_arabic = listing(client, governorate='جنوب سيناء')

    # The counts below include the official places merged from
    # data/official_places_added.json; the base index alone is smaller.
    assert by_key['total'] == by_english['total'] == by_arabic['total'] == 336
    assert by_key['governorate']['name_ar'] == 'جنوب سيناء'


def test_the_governorate_is_required_and_must_be_known(client):
    missing = client.get('/api/places')

    assert missing.status_code == 400
    assert missing.get_json()['field'] == 'governorate'

    unknown = client.get('/api/places?governorate=atlantis')

    assert unknown.status_code == 400
    assert unknown.get_json()['field'] == 'governorate'


def test_luxor_returns_every_type_it_holds_not_only_its_tombs(client):
    body = listing(client, governorate='EG-LX')

    # The counts below include the official places merged from
    # data/official_places_added.json; the base index alone is smaller.
    assert body['total'] == 846
    assert body['counts']['in_governorate'] == 846
    assert body['counts']['layers'] == {'places': 845, 'natural': 1}

    types = body['counts']['types']
    assert types['heritage'] == 772
    assert types['attraction'] == 59
    assert types['museum'] == 13  # two of the merged official rows are Luxor museums
    assert types['religious'] == 7
    assert types['camping'] == 1
    assert types['beach'] == 1
    assert types['protected'] == 1


def test_the_category_counts_of_a_governorate_add_up_to_its_total(client):
    body = listing(client, governorate='EG-C')

    # The counts below include the official places merged from
    # data/official_places_added.json; the base index alone is smaller.
    assert body['total'] == 340
    assert sum(body['counts']['categories'].values()) == 340
    assert body['counts']['categories']['attraction'] == 86
    assert body['counts']['categories']['museum'] == 72
    assert body['counts']['layers'] == {'places': 321, 'natural': 19}


def test_a_type_filter_returns_only_places_of_that_type(client):
    body = listing(client, governorate='EG-C', type='religious')

    assert body['total'] == 30
    assert body['total'] == body['counts']['types']['religious']

    for place in body['places']:
        assert 'religious' in [place['type']] + place['also_types']


def test_two_types_can_be_asked_for_at_once(client):
    body = listing(client, governorate='EG-JS', type='beach,diving')

    assert body['total'] == 85
    assert body['counts']['types']['beach'] == 48
    assert body['counts']['types']['diving'] == 38
    for place in body['places']:
        assert set([place['type']] + place['also_types']) & {'beach', 'diving'}

    red_sea = listing(client, governorate='EG-BA', type='beach,diving')

    assert red_sea['total'] == 86


def test_an_unknown_type_is_refused_with_the_field_that_is_wrong(client):
    answer = client.get('/api/places?governorate=EG-C&type=pharaonic')

    assert answer.status_code == 400
    assert answer.get_json()['field'] == 'type'


def test_the_original_category_can_be_filtered_too(client):
    body = listing(client, governorate='EG-JS', category='camp_site')

    assert body['total'] == 15
    for place in body['places']:
        assert place['category'] == 'camp_site'


def test_the_nearest_city_is_a_filter_and_a_shown_distance(client):
    body = listing(client, governorate='EG-JS', city='Sharm el-Sheikh')

    assert body['total'] == 276
    assert body['counts']['cities'][0] == {'name': 'Sharm el-Sheikh', 'places': 276}

    for place in body['places']:
        assert place['nearest_city'] == 'Sharm el-Sheikh'
        assert isinstance(place['nearest_city_km'], float)


def test_search_runs_inside_the_governorate_and_folds_the_arabic(client):
    karnak = listing(client, governorate='EG-LX', q='كرنك')
    karnak_english = listing(client, governorate='EG-LX', q='Karnak')
    with_alef = listing(client, governorate='EG-LX', q='الاقصر')
    with_hamza = listing(client, governorate='EG-LX', q='الأقصر')

    assert karnak['total'] == 4
    assert karnak_english['total'] == 7
    assert with_alef['total'] == with_hamza['total'] == 810

    for place in karnak['places']:
        assert 'كرنك' in (place['name_ar'] or '') or 'كرنك' in place['description']


def test_paging_walks_the_whole_governorate_without_hiding_anyone(client):
    first = listing(client, governorate='EG-C', per_page=10)

    assert first['total'] == 340
    assert first['pages'] == 34
    assert len(first['places']) == 10

    last = listing(client, governorate='EG-C', per_page=10, page=34)

    assert len(last['places']) == 10
    assert last['total'] == 340

    beyond = listing(client, governorate='EG-C', per_page=10, page=99)

    assert beyond['places'] == []
    assert beyond['total'] == 340


def test_a_huge_page_size_is_capped_and_says_so(client):
    body = listing(client, governorate='EG-C', per_page=5000)

    assert body['per_page'] == 200
    assert body['per_page_capped'] is True
    assert len(body['places']) == 200
    assert body['total'] == 340


def test_a_page_number_below_one_is_refused(client):
    answer = client.get('/api/places?governorate=EG-C&page=0')

    assert answer.status_code == 400
    assert answer.get_json()['field'] == 'page'


def test_the_outside_group_is_empty_and_says_where_its_rows_went(client):
    body = listing(client, governorate='outside', per_page=5)

    # The key still answers, so an old link never breaks, but every row that
    # fell outside all 27 polygons now sits in the governorate nearest to it.
    assert body['total'] == 0
    assert body['places'] == []
    assert body['governorate']['outside'] is True
    assert body['governorate']['attached'] == 170
    assert body['governorate']['note_ar']

    red_sea = listing(client, governorate='EG-BA', layer='places', per_page=200)
    attached = [place for place in red_sea['places'] if place['boundary_attached']]

    # 40 of the Red Sea's main-table rows sit outside its polygon and are
    # served here anyway; the rest of its attached rows are natural.
    assert len(attached) == 40

    for place in attached:
        assert place['governorate'] == 'EG-BA'
        assert place['nearest_governorate'] == 'EG-BA'
        assert isinstance(place['boundary_km'], float)


def test_no_rating_and_no_activities_are_invented(client):
    place = listing(client, governorate='EG-C', per_page=1)['places'][0]

    assert set(place) == PLACE_FIELDS
    assert 'rating' not in place
    assert 'activities' not in place
    assert 'stars' not in place


def test_a_place_without_an_arabic_name_keeps_the_english_one_and_an_empty_field(client):
    body = listing(client, governorate='EG-JS', per_page=200)

    without = [place for place in body['places'] if place['name_ar'] == '']
    assert without, 'the dataset has places with no Arabic name'
    assert all(place['name'] for place in without)


def test_every_place_carries_its_source_and_its_licence(client):
    body = listing(client, governorate='EG-LX', per_page=200)

    for place in body['places']:
        # The official additions carry the ministry site as their source, so a
        # place is traceable whether it came from the index or from the merge.
        assert place['source'] in ('OpenStreetMap', 'Wikidata', 'egymonuments.gov.eg')
        assert place['source_id']
        assert place['license']
        # The official additions are verified by the ministry list itself.
        assert place['verification'] in ('unverified', 'official')


def test_the_old_prices_are_an_extra_layer_not_the_index(client):
    priced = listing(client, governorate='EG-LX', q='Luxor Museum')
    museum = [place for place in priced['places'] if place['id'] == 'osm-node10810902994']

    assert museum, 'the Luxor Museum row should be in the index'
    price = museum[0]['price']
    assert price['egp'] == 400
    assert price['currency'] == 'EGP'
    assert price['source'].startswith('https://egymonuments')
    assert price['match_m'] < 300

    whole = listing(client, governorate='EG-LX', per_page=200)
    unpriced = [place for place in whole['places'] if place['price'] is None]
    assert unpriced, 'most places have no price and must say so'


def test_the_pyramids_keep_their_official_price_inside_the_full_index(client):
    body = listing(client, governorate='EG-GZ', q='Great Pyramid of Giza')

    match = [place for place in body['places'] if place['name'] == 'Great Pyramid of Giza']
    assert match, [place['name'] for place in body['places'][:5]]
    assert match[0]['price']['egp'] == 700
    assert match[0]['price']['planner_key'] == 'giza'


def test_one_place_by_id_and_a_clean_404_for_an_unknown_one(client):
    found = client.get('/api/places/osm-node10810902994')

    assert found.status_code == 200
    assert found.get_json()['place']['name'] == 'Luxor Museum'

    missing = client.get('/api/places/nope')

    assert missing.status_code == 404
    assert missing.get_json()['field'] == 'id'


def test_the_types_endpoint_lists_where_each_type_comes_from(client):
    answer = client.get('/api/places/types')

    assert answer.status_code == 200
    body = answer.get_json()
    assert body['count'] == 12

    by_key = {row['key']: row for row in body['types']}
    assert by_key['heritage']['from'] == 'category'
    assert by_key['religious']['from'] == 'name'
    assert by_key['protected']['from'] == 'natural'
    assert by_key['heritage']['places'] == 1959
    assert by_key['camping']['places'] == 509
    assert by_key['camping']['layer_natural'] == 248
    assert by_key['museum']['places'] == 233
    assert by_key['beach']['places'] == 158
    assert by_key['beach']['layer_natural'] == 136
    assert by_key['protected']['places'] == 39
    assert by_key['nature']['places'] == 709
    assert by_key['nature']['layer_natural'] == 642


def test_the_old_places_proxy_is_still_there(client):
    rules = {rule.rule for rule in main.app.url_map.iter_rules()}

    assert '/api/ai/places' in rules
    assert '/api/places' in rules
    assert '/api/places/governorates' in rules
    assert '/api/places/types' in rules
    assert '/api/places/<place_id>' in rules


def test_the_index_itself_is_sound():
    index = main.places_index()

    ids = [place['id'] for place in index['places']]
    # 3,874 rows in the index file plus the official places that carry a governorate
    # (61 of the 98 in the ministry list do not, and a row no governorate listing can
    # reach is kept out of the index) = 3,911 unique ids. The count moved from 4,445
    # when the index was cleaned: 376 rows were duplicates of another row with the
    # same name in the same governorate within 150 m, and 136 rows sat more than
    # 100 km from their own governorate and much closer to another. It moved again to
    # 3,911 when 22 pairs of one OSM row and one Wikidata row describing the same site
    # (same folded name, same governorate, under 500 m apart) were merged onto the
    # richer record by scripts/merge_duplicate_places.py.
    assert len(ids) == len(set(ids)) == 3911

    known = {row['key'] for row in index['governorates']}
    types = {row['key'] for row in index['types']}
    attached = []

    for place in index['places']:
        assert place['governorate'] in known
        assert place['type'] in types
        assert place['layer'] in ('places', 'natural')
        assert set(place['also_types'] or []) <= types

        if place.get('boundary_attached'):
            attached.append(place)

    # No row is left in a bucket: each one is in the governorate nearest to it,
    # with the distance it sits outside that governorate's polygon.
    assert len(attached) == 170

    for place in attached:
        assert place['nearest_governorate'] == place['governorate']
        assert place['boundary_km'] is not None


def test_the_natural_layer_carries_its_own_feature_types(client):
    red_sea = listing(client, governorate='EG-BA', layer='natural')

    assert red_sea['total'] == 212

    # The counts describe what the governorate holds, before the filters narrow
    # it, so they still carry both layers.
    assert red_sea['counts']['layers'] == {'places': 183, 'natural': 212}

    # What the natural layer itself holds in the Red Sea.
    primary = {}

    for place in main.places_index()['places']:

        if place['governorate'] == 'EG-BA' and place['layer'] == 'natural':

            primary[place['type']] = primary.get(place['type'], 0) + 1

    assert primary == {'nature': 162, 'beach': 46, 'protected': 4}
    assert sum(primary.values()) == 212

    # The counts carry both layers and every type a place holds, so a places row
    # whose name says "beach" is in there too. The natural numbers are the floor.
    types = red_sea['counts']['types']

    for key, count in primary.items():
        assert types[key] >= count, (key, types[key], count)

    assert types['protected'] == 4

    for place in red_sea['places'][:20]:
        assert place['layer'] == 'natural'
        assert place['type_source'] in ('natural', 'offshore')
        assert place['source'] == 'OpenStreetMap'


def test_the_layer_filter_narrows_and_the_two_layers_add_up(client):
    whole = listing(client, governorate='EG-JS')
    places = listing(client, governorate='EG-JS', layer='places')
    natural = listing(client, governorate='EG-JS', layer='natural')
    both = listing(client, governorate='EG-JS', layer='places,natural')

    assert whole['total'] == 336
    assert places['total'] == 172
    assert natural['total'] == 164
    assert both['total'] == 336
    assert places['total'] + natural['total'] == whole['total']

    for place in places['places']:
        assert place['layer'] == 'places'

    unknown = client.get('/api/places?governorate=EG-JS&layer=sea')

    assert unknown.status_code == 400
    assert unknown.get_json()['field'] == 'layer'


def test_a_hot_spring_row_is_never_served_as_a_tourist_site():
    index = main.places_index()

    # Every one of the 31 hot_spring rows in the natural table is a house, a
    # flat block or a restaurant, not a spring. None of them is in the index.
    assert [place for place in index['places'] if place['category'] == 'hot_spring'] == []
    assert index['counts']['natural_skipped'] == {'hot_spring': 31}
    assert 'hot_spring' not in index['categories']


def test_an_offshore_row_becomes_a_dive_site_and_says_why():
    index = main.places_index()
    offshore = [place for place in index['places'] if place.get('offshore')]

    assert len(offshore) == 70

    for place in offshore:
        assert place['governorate'] in ('EG-BA', 'EG-JS')
        assert place['nearest_governorate'] == place['governorate']
        assert place['boundary_attached'] is True
        assert 0 < place['boundary_km'] <= 15
        assert place['type'] == 'diving'
        assert place['type_source'] == 'offshore'
        assert 'diving' not in place['also_types']

    # The rule is about the water, not about the boundary: no row that sits
    # inside a polygon is relabelled.
    inside = [place for place in offshore if not place.get('boundary_attached')]
    assert inside == []


def test_the_offshore_rows_keep_the_type_they_already_had(client):
    index = main.places_index()
    diving = [place for place in index['places'] if place['type'] == 'diving']

    assert len(diving) == 75
    assert sum(1 for place in diving if place['type_source'] == 'offshore') == 70
    assert sum(1 for place in diving if place['type_source'] == 'name') == 5

    red_sea = listing(client, governorate='EG-BA', type='diving', per_page=200)

    assert red_sea['total'] == 38
    assert all('diving' in ([p['type']] + p['also_types']) for p in red_sea['places'])


def test_the_counter_matches_the_listing_it_counts(client):
    """A governorate page can never serve more places than its counter claims."""

    body = governorates(client)

    for row in body['governorates']:

        if row['outside']:

            continue

        listed = listing(client, governorate=row['key'])

        assert listed['total'] == row['total'], row['key']

    assert body['total_places'] == sum(row['total'] for row in body['governorates'])


def test_the_index_counts_are_derived_never_typed():
    """Every count comes from the rows, so the next data change cannot drift."""

    index = main.places_index()

    governorates = index['governorates']

    assert index['counts']['places'] == sum(row['total'] for row in governorates)
    assert index['counts']['layer_places'] == sum(row['places'] for row in governorates)
    assert index['counts']['layer_natural'] == sum(row['natural'] for row in governorates)
    assert index['counts']['governorates'] == len(governorates)
    assert index['counts']['boundary_attached'] == sum(row['attached'] for row in governorates)
    assert index['counts']['offshore'] == sum(
        1 for place in index['places'] if place.get('offshore')
    )
