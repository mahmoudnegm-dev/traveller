"""The places index: every place of the dataset, by governorate.

These tests pin the promise the governorate picker makes now: choose a
governorate and every place recorded there comes back, whatever its type -
not the 56 ticketed monuments the planner used to know. They also pin what the
API must not do: invent a rating, invent an activity, invent a place, or move a
place into a governorate it does not sit in.
"""

from conftest import main

SEVEN = {
    'EG-C': 312,      # Cairo
    'EG-LX': 875,     # Luxor
    'EG-ASN': 197,    # Aswan
    'EG-BA': 156,     # Red Sea
    'EG-JS': 138,     # South Sinai
    'EG-ALX': 111,    # Alexandria
    'EG-MT': 102,     # Matrouh
}

PLACE_FIELDS = {
    'id', 'name', 'name_ar', 'category', 'type', 'also_types', 'type_source',
    'governorate', 'lat', 'lon', 'nearest_city', 'nearest_city_ar',
    'nearest_city_km', 'boundary_km', 'source', 'source_id', 'license',
    'verification', 'description', 'price',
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

    assert body['total_places'] == 3317
    assert body['count'] == 28                      # 27 governorates + outside

    places = sum(row['places'] for row in body['governorates'])
    assert places == 3317

    outside = [row for row in body['governorates'] if row['outside']]
    assert len(outside) == 1
    assert outside[0]['key'] == 'outside'
    assert outside[0]['places'] == 104


def test_the_seven_governorates_hold_the_numbers_the_dataset_holds(client):
    body = governorates(client)
    by_key = {row['key']: row['places'] for row in body['governorates']}

    for key, expected in SEVEN.items():
        assert by_key[key] == expected, (key, by_key[key], expected)

    assert sum(SEVEN.values()) == 1891


def test_a_governorate_comes_back_by_key_by_english_name_and_by_arabic_name(client):
    by_key = listing(client, governorate='EG-JS')
    by_english = listing(client, governorate='South Sinai')
    by_arabic = listing(client, governorate='جنوب سيناء')

    assert by_key['total'] == by_english['total'] == by_arabic['total'] == 138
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

    assert body['total'] == 875
    assert body['counts']['in_governorate'] == 875

    types = body['counts']['types']
    assert types['heritage'] == 800
    assert types['attraction'] == 63
    assert types['museum'] == 11
    assert types['religious'] == 7
    assert types['camping'] == 1
    assert types['beach'] == 1


def test_the_category_counts_of_a_governorate_add_up_to_its_total(client):
    body = listing(client, governorate='EG-C')

    assert body['total'] == 312
    assert sum(body['counts']['categories'].values()) == 312
    assert body['counts']['categories']['attraction'] == 86
    assert body['counts']['categories']['museum'] == 69


def test_a_type_filter_returns_only_places_of_that_type(client):
    body = listing(client, governorate='EG-C', type='religious')

    assert body['total'] == 30
    assert body['total'] == body['counts']['types']['religious']

    for place in body['places']:
        assert 'religious' in [place['type']] + place['also_types']


def test_two_types_can_be_asked_for_at_once(client):
    body = listing(client, governorate='EG-JS', type='beach,diving')

    assert body['total'] == 8
    assert body['counts']['types']['beach'] == 8
    assert 'diving' not in body['counts']['types']
    for place in body['places']:
        assert set([place['type']] + place['also_types']) & {'beach', 'diving'}

    red_sea = listing(client, governorate='EG-BA', type='beach,diving')

    assert red_sea['total'] == 4


def test_an_unknown_type_is_refused_with_the_field_that_is_wrong(client):
    answer = client.get('/api/places?governorate=EG-C&type=pharaonic')

    assert answer.status_code == 400
    assert answer.get_json()['field'] == 'type'


def test_the_original_category_can_be_filtered_too(client):
    body = listing(client, governorate='EG-JS', category='camp_site')

    assert body['total'] == 16
    for place in body['places']:
        assert place['category'] == 'camp_site'


def test_the_nearest_city_is_a_filter_and_a_shown_distance(client):
    body = listing(client, governorate='EG-JS', city='Sharm el-Sheikh')

    assert body['total'] == 116
    assert body['counts']['cities'][0] == {'name': 'Sharm el-Sheikh', 'places': 116}

    for place in body['places']:
        assert place['nearest_city'] == 'Sharm el-Sheikh'
        assert isinstance(place['nearest_city_km'], float)


def test_search_runs_inside_the_governorate_and_folds_the_arabic(client):
    karnak = listing(client, governorate='EG-LX', q='كرنك')
    karnak_english = listing(client, governorate='EG-LX', q='Karnak')
    with_alef = listing(client, governorate='EG-LX', q='الاقصر')
    with_hamza = listing(client, governorate='EG-LX', q='الأقصر')

    assert karnak['total'] == 5
    assert karnak_english['total'] == 8
    assert with_alef['total'] == with_hamza['total'] == 840

    for place in karnak['places']:
        assert 'كرنك' in (place['name_ar'] or '') or 'كرنك' in place['description']


def test_paging_walks_the_whole_governorate_without_hiding_anyone(client):
    first = listing(client, governorate='EG-C', per_page=10)

    assert first['total'] == 312
    assert first['pages'] == 32
    assert len(first['places']) == 10

    last = listing(client, governorate='EG-C', per_page=10, page=32)

    assert len(last['places']) == 2
    assert last['total'] == 312

    beyond = listing(client, governorate='EG-C', per_page=10, page=99)

    assert beyond['places'] == []
    assert beyond['total'] == 312


def test_a_huge_page_size_is_capped_and_says_so(client):
    body = listing(client, governorate='EG-C', per_page=5000)

    assert body['per_page'] == 200
    assert body['per_page_capped'] is True
    assert len(body['places']) == 200
    assert body['total'] == 312


def test_a_page_number_below_one_is_refused(client):
    answer = client.get('/api/places?governorate=EG-C&page=0')

    assert answer.status_code == 400
    assert answer.get_json()['field'] == 'page'


def test_the_outside_group_is_its_own_group_with_its_distance(client):
    body = listing(client, governorate='outside', per_page=5)

    assert body['total'] == 104
    assert body['governorate']['outside'] is True

    place = body['places'][0]
    assert place['governorate'] == 'outside'
    assert isinstance(place['boundary_km'], float)


def test_no_rating_and_no_activities_are_invented(client):
    place = listing(client, governorate='EG-C', per_page=1)['places'][0]

    assert set(place) == PLACE_FIELDS
    assert 'rating' not in place
    assert 'activities' not in place
    assert 'stars' not in place


def test_a_place_without_an_arabic_name_keeps_the_english_one_and_an_empty_field(client):
    body = listing(client, governorate='outside', per_page=200)

    without = [place for place in body['places'] if place['name_ar'] == '']
    assert without, 'the dataset has places with no Arabic name'
    assert all(place['name'] for place in without)


def test_every_place_carries_its_source_and_its_licence(client):
    body = listing(client, governorate='EG-LX', per_page=200)

    for place in body['places']:
        assert place['source'] in ('OpenStreetMap', 'Wikidata')
        assert place['source_id']
        assert place['license']
        assert place['verification'] == 'unverified'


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
    assert body['count'] == 11

    by_key = {row['key']: row for row in body['types']}
    assert by_key['heritage']['from'] == 'category'
    assert by_key['religious']['from'] == 'name'
    assert by_key['heritage']['places'] == 1959
    assert by_key['camping']['places'] == 261
    assert by_key['museum']['places'] == 233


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
    assert len(ids) == len(set(ids)) == 3317

    known = {row['key'] for row in index['governorates']} | {'outside'}
    for place in index['places']:
        assert place['governorate'] in known
        assert place['type'] in {row['key'] for row in index['types']}
