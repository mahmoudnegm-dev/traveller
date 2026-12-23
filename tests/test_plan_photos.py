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
    # picture is worse than no picture.
    assert main.plan_stop_photo({'name_en': 'Karnak Temple Complex'}) is None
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
