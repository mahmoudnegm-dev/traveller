from conftest import main

FAKE = [
    # the pages production actually returned for Sohag: they list places, they do
    # not name one, so none of them may become a stop
    {'title': 'THE 5 BEST Things to Do in Sohag (2026)', 'link': 'https://www.tripadvisor.com/Attractions-g1-Sohag.html',
     'snippet': 'Things to do in Sohag, Sohag Governorate.'},
    {'title': 'The BEST Sohag Tours, Excursions and Things to Do in 2026', 'link': 'https://www.getyourguide.com/sohag-l1/',
     'snippet': 'Sohag, Sohag Governorate tours.'},
    {'title': 'Sohag Governorate Travel Guide 2026: Top Cities', 'link': 'https://www.trip.com/travel-guide/sohag',
     'snippet': 'Sohag Governorate guide.'},
    {'title': 'Sharm El-Sheikh Museum - Wikipedia', 'link': 'https://en.wikipedia.org/wiki/Sharm_El_Sheikh_Museum',
     'snippet': 'A museum in Sharm El-Sheikh, South Sinai.'},
    {'title': 'Giftun Island - Red Sea guide', 'link': 'https://example.org/giftun',
     'snippet': 'Giftun Island is a real island in the Red Sea governorate.'},
    {'title': 'No link here', 'link': '', 'snippet': 'Red Sea'},
    {'title': 'Hurghada Marina - Red Sea', 'link': 'https://example.org/marina',
     'snippet': 'The marina in Hurghada, Red Sea.'},
    {'title': 'Mahmya Beach - Red Sea', 'link': 'https://example.org/mahmya',
     'snippet': 'A beach on Giftun Island, Red Sea governorate.'},
]


def test_live_places_are_verified(monkeypatch):
    row = main.plan_governorate_row('Red Sea')
    monkeypatch.setattr(main, 'serper_search', lambda *a, **k: FAKE)
    out = main.plan_live_places(row, 5, exclude=set())
    print([(p['name'], p['source_url'], p['lat']) for p in out])
    # Only a result the verified index holds inside this governorate survives, and it
    # carries that index row's coordinates. A name the index does not hold is dropped.
    assert out, 'the index holds Mahmya in Red Sea'
    assert all(p['governorate'] == 'EG-BA' and p['verified_on'] and p['source_url'] for p in out)
    assert all(p['lat'] is not None and p['lon'] is not None for p in out)
    assert all('Giftun Island' != p['name'] and 'Hurghada Marina' != p['name'] for p in out)


def test_live_fill_enters_plan(monkeypatch):
    # The index is emptied so the live search is the only thing left to fill from.
    monkeypatch.setattr(main, 'serper_search', lambda *a, **k: FAKE)
    monkeypatch.setattr(main, 'plan_index_places', lambda *a, **k: [])
    d, err = main.build_priced_plan('Hurghada', 2, 1, 0, {'places_per_day': 12})
    print('err', err, 'live', d.get('sites_from_live_search'), 'priced', d['sites_in_plan'],
          'unpriced', d['sites_unpriced_in_plan'], 'stops/day', [len(x['stops']) for x in d['plan']])
    assert d['sites_from_live_search'] >= 1
    live = [s for day in d['plan'] for s in day['stops'] if s.get('from_live_search')]
    assert all(s.get('source_url') and s.get('verified_on') for s in live)
