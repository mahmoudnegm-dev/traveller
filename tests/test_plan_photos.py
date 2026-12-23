"""A stop's picture is the reviewed photograph of that exact place, or nothing."""
from conftest import main


def test_the_reviewed_photo_is_used_for_the_place_it_shows():
    photo = main.plan_stop_photo({'name_en': 'Karnak', 'name_ar': 'الكرنك'})

    assert photo is not None
    assert photo['card'].endswith('-480.webp')
    assert photo['page'].endswith('-1400.webp')
    assert photo['commons_page'].startswith('https://commons.wikimedia.org/')


def test_a_place_with_no_reviewed_photo_gets_none():
    assert main.plan_stop_photo({'name_en': 'Ramesseum', 'name_ar': 'الرامسيوم'}) is None


def test_a_similar_name_is_not_a_match():
    # A name that is not the exact reviewed name resolves to nothing: a wrong
    # picture is worse than no picture. "Karnak Temple Complex" is no longer the
    # example - it is its own index place since the duplicates were merged, and a
    # place may carry its own Wikidata image.
    assert main.plan_stop_photo({'name_en': 'Karnak Temple Complexes'}) is None
    assert main.plan_stop_photo({'name_en': 'Temple'}) is None


def test_every_photo_a_plan_carries_is_a_reviewed_one(client):
    body = client.post('/api/plan', json={
        'governorate': 'EG-LX', 'days': 1, 'places_per_day': 3, 'currency': 'EGP'
    }).get_json()

    reviewed = {
        row['card'] for row in main.place_extras()['photos'].values()
    }

    for day in body['plan']:
        for stop in day['stops']:
            photo = stop.get('photo')
            if photo:
                assert photo['card'] in reviewed
                assert photo['page'] in {row['page'] for row in main.place_extras()['photos'].values()}


def test_the_description_is_the_platforms_own_never_a_lookup(client):
    body = client.post('/api/plan', json={
        'governorate': 'EG-BA', 'days': 1, 'places_per_day': 3, 'currency': 'EGP'
    }).get_json()

    for day in body['plan']:
        for stop in day['stops']:
            text = (stop.get('detail_en') or '') + ' ' + (stop.get('detail_ar') or '')
            # the Sardinian Olbia text is what a name-only lookup produced
            assert 'Sardinia' not in text
            assert 'comune' not in text
            assert 'Talmud' not in text


def test_every_p18_photo_carries_its_credit():
    """A P18 row is somebody's photograph: the credit line names author and licence."""
    credits = main.place_image_credits()
    images = main.place_images()

    free = {'cc0', 'public domain', 'pd', 'cc-zero', 'no restrictions', 'copyrighted free use'}

    for place_id, file_name in images.items():
        credit = credits.get(place_id) or {}
        author = (credit.get('author') or '').strip()
        license_name = (credit.get('license') or '').strip()

        assert license_name, place_id
        assert author or license_name.lower() in free, (place_id, file_name, license_name)

    # and the photo the plan carries says it out loud
    photo = main.plan_stop_photo({'id': 'wd-Q733090', 'name_en': 'TT2'})
    assert photo is not None
    assert photo['license'] == 'CC0'
    assert 'via Wikimedia Commons' in photo['attribution']
    assert 'commons.wikimedia.org/wiki/File:' in photo['attribution']
