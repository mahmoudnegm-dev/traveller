from conftest import main

SEARCH = [
    {'title': 'Sohag Egypt Tourism Spots', 'link': 'https://instagram.com/popular/x', 'snippet': 'Sohag'},
    {'title': 'Red Monastery in Sohag', 'link': 'https://www.atlasobscura.com/places/red-monastery', 'snippet': 'Sohag Governorate'},
]
AI_ANSWER = '{"places":[{"name":"Red Monastery","url":"https://www.atlasobscura.com/places/red-monastery"}]}'


def test_model_curates_and_code_verifies(monkeypatch):
    monkeypatch.setattr(main, 'serper_search', lambda *a, **k: SEARCH)
    monkeypatch.setattr(main, 'community_ai_text', lambda *a, **k: (AI_ANSWER, 'm'))
    row = main.plan_governorate_row('Sohag')
    out = main.plan_live_places(row, 4, exclude=set())
    print([(p['name'], p['name_en'], p['source_url'], p['lat'], p['lon'], p['governorate']) for p in out])
    for p in out:
        assert p['lat'] is not None and p['governorate'] == 'EG-SHG'
        assert 'instagram' not in (p['source_url'] or '')


def test_model_assertion_alone_is_not_enough(monkeypatch):
    # the model names a place the index does not hold: it must be dropped
    monkeypatch.setattr(main, 'serper_search', lambda *a, **k: SEARCH)
    monkeypatch.setattr(main, 'community_ai_text',
                        lambda *a, **k: ('{"places":[{"name":"Imaginary Temple of Sohag","url":"https://example.org/x"}]}', 'm'))
    row = main.plan_governorate_row('Sohag')
    out = main.plan_live_places(row, 4, exclude=set())
    print('accepted:', out)
    assert out == []
