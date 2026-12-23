"""A bare name resolves to the verified place it means, or to nothing.

Every surface that used to ask Wikipedia for a bare name now asks the platform
index. A name is not an identity: it can match nothing, or more than one place.
Both answer found: false, because a wrong place is worse than no place.
"""
import json

from conftest import main


def test_a_known_name_returns_the_index_place(client):
    resp = client.get('/api/places/lookup?name=Karnak')
    body = resp.get_json()

    assert resp.status_code == 200
    assert body['found'] is True

    place = body['place']

    assert place['id'] == 'wd-Q189392'
    assert place['name'] == 'Karnak'
    assert place['governorate'] == 'EG-LX'
    assert isinstance(place['lat'], float) and isinstance(place['lon'], float)
    assert place['source'], 'the answer must say where the place came from'


def test_the_answer_is_never_built_by_asking_an_encyclopaedia(client):
    raw = client.get('/api/places/lookup?name=Karnak').get_data(as_text=True).lower()

    for outside in ('wikipedia', 'wikidata.org', 'dbpedia'):
        assert outside not in raw


def test_an_unknown_name_returns_nothing(client):
    body = client.get('/api/places/lookup?name=Nowhere At All').get_json()

    assert body == {'found': False, 'reason': 'unknown', 'matches': 0}


def test_a_name_that_matches_more_than_one_place_is_refused(client):
    body = client.get('/api/places/lookup?name=ruins').get_json()

    assert body['found'] is False
    assert body['reason'] == 'ambiguous'
    assert body['matches'] > 1


def test_a_governorate_settles_a_name_that_is_ambiguous_elsewhere(client):
    body = client.get('/api/places/lookup?name=ruins&governorate=Giza').get_json()

    assert body['found'] is True
    assert body['place']['governorate'] == 'EG-GZ'


def test_an_empty_name_is_a_bad_request(client):
    resp = client.get('/api/places/lookup?name=')

    assert resp.status_code == 400
    assert resp.get_json()['found'] is False


def test_the_identity_helper_agrees_with_the_route(client):
    place = main.ai_places_identity('Karnak')
    route = client.get('/api/places/lookup?name=Karnak').get_json()['place']

    assert place['id'] == route['id']
    assert main.ai_places_identity('Nowhere At All') is None
    assert main.ai_places_identity('ruins') is None


def test_an_ai_place_card_is_rewritten_from_the_index():
    content = json.dumps({
        'found': True,
        'name_en': 'Karnak',
        'city': 'A city the model made up',
        'summary': 'prose written by the model',
    })

    with main.app.test_request_context('/api/ai/places'):
        resp = main.ai_places_verified(main.jsonify({'choices': [{'message': {'content': content}}]}))

    card = json.loads(resp.get_json()['choices'][0]['message']['content'])

    assert card['verified'] is True
    assert card['place_id'] == 'wd-Q189392'
    assert card['governorate'] == 'EG-LX'
    assert card['lat'] == 25.718372
    assert card['summary'] == 'prose written by the model', 'the model keeps its prose'


def test_an_ai_place_that_resolves_to_nothing_shows_nothing():
    content = json.dumps({'found': True, 'name_en': 'Nowhere At All'})

    with main.app.test_request_context('/api/ai/places'):
        resp = main.ai_places_verified(main.jsonify({'choices': [{'message': {'content': content}}]}))

    card = json.loads(resp.get_json()['choices'][0]['message']['content'])

    assert card['found'] is False
    assert card['reason'] == 'unknown_place'


def test_an_ai_answer_that_is_not_a_card_is_left_alone():
    content = 'I could not find that place.'

    with main.app.test_request_context('/api/ai/places'):
        resp = main.ai_places_verified(main.jsonify({'choices': [{'message': {'content': content}}]}))

    assert resp.get_json()['choices'][0]['message']['content'] == content


def test_transliterations_of_one_name_resolve_to_one_place(client):
    """Wadi El Hitan / Wadi Al-Hitan / وادي الحيتان / Valley of the Whales."""
    ids = set()

    for name in ('Wadi El Hitan', 'Wadi Al-Hitan', 'Wadi Al Hitan', 'وادي الحيتان',
                 'Wadi El-Hitan', 'Valley of the Whales'):
        body = client.get('/api/places/lookup?name=' + name).get_json()
        assert body['found'] is True, name
        ids.add(body['place']['governorate'])

    assert ids == {'EG-GZ'}, ids


def test_a_name_we_do_not_hold_is_never_invented(client):
    body = client.get('/api/places/lookup?name=Nowhere At All').get_json()

    assert body['found'] is False
    assert 'place' not in body


def test_a_generic_word_stays_ambiguous_across_governorates(client):
    body = client.get('/api/places/lookup?name=ruins').get_json()

    assert body['found'] is False
    assert body['reason'] == 'ambiguous'


def test_a_description_reads_as_a_sentence(client):
    body = client.get('/api/places/lookup?name=Karnak').get_json()
    text = body['place']['description_en']

    if text:
        assert text[0].isupper(), text
        assert text.endswith('.'), text
