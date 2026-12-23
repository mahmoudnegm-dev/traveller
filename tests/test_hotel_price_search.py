"""A price question is searched where a price lives, and never answered empty."""
import pytest

from conftest import main

RATES = {'USD': 1.0, 'EGP': 50.0}

PRICED = {
    'title': 'Sunrise Hurghada - nightly rate',
    'link': 'https://www.booking.com/hotel/eg/sunrise.html',
    'snippet': 'From 120 USD per night for a double room.',
}

UNPRICED = {
    'title': 'Sunrise Hurghada review',
    'link': 'https://www.booking.com/hotel/eg/sunrise-reviews.html',
    'snippet': 'A large resort on the beach.',
}

HAJJ = {
    'title': 'Hajj packages 2027',
    'link': 'https://hajj.gov.eg/packages',
    'snippet': 'Prices for the pilgrimage season.',
}


def test_an_amount_is_recognised_in_either_currency_form():
    assert main.text_has_price('الليلة 367 درهم في الفندق')
    assert main.text_has_price('From $120 a night')
    assert main.text_has_price('1,500 جنيه')
    assert not main.text_has_price('فندق على البحر بدون أسعار')


def test_only_a_stay_price_question_is_treated_as_one():
    assert main.asks_hotel_price('ايه سعر الليلة في فندق في الغردقة؟')
    assert main.asks_hotel_price('hotel price in Hurghada')
    assert not main.asks_hotel_price('مواعيد متحف الأقصر')
    assert not main.asks_hotel_price('أفضل فندق في الغردقة')


def test_a_government_portal_is_never_a_hotel_price_source():
    kept = main.price_worthy([HAJJ, UNPRICED])
    assert [row['link'] for row in kept] == [UNPRICED['link']]


def test_the_result_that_states_a_price_comes_first():
    kept = main.price_worthy([UNPRICED, PRICED])
    assert kept[0]['link'] == PRICED['link']


def test_the_booking_platforms_are_asked_when_the_first_search_has_no_price(monkeypatch):
    asked = []

    def search(query, results=None, hint=None):
        asked.append(query)
        if query.startswith('site:agoda.com'):
            return [PRICED]
        return [UNPRICED]

    monkeypatch.setattr(main, 'serper_search', search)

    rows, priced = main.price_search('سعر الليلة في فندق في الغردقة')

    assert priced is True
    assert asked[0] == 'سعر الليلة في فندق في الغردقة'
    assert asked[1].startswith('site:booking.com ')
    assert any(query.startswith('site:agoda.com') for query in asked)
    assert rows[0]['link'] == PRICED['link']


def test_nothing_is_asked_of_the_platforms_when_the_first_search_has_a_price(monkeypatch):
    asked = []

    def search(query, results=None, hint=None):
        asked.append(query)
        return [PRICED]

    monkeypatch.setattr(main, 'serper_search', search)

    rows, priced = main.price_search('hotel price in Hurghada')

    assert priced is True and len(asked) == 1


class Upstream:
    def __init__(self, content):
        self.sent = None
        self.status_code = 200
        self._payload = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}

    def json(self):
        return self._payload


@pytest.fixture()
def upstream(monkeypatch):
    fake = Upstream('فندق Sunrise في الغردقة على البحر، وفيه مسبح.')
    main.AI_RATE_BUCKETS.clear()
    monkeypatch.setattr(main, 'fx_rate_table', lambda: dict(RATES))

    def post(url, json=None, headers=None, timeout=None):
        fake.sent = {"url": url, "body": json}
        return fake

    monkeypatch.setattr(main.requests, 'post', post)
    return fake


def ask(client):
    return client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content': 'ايه سعر الليلة في فندق في الغردقة؟'}],
        'currency': 'EGP'
    })


def test_a_price_question_with_no_price_asks_for_the_hotel(client, upstream, monkeypatch):
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [HAJJ])

    body = ask(client).get_json()
    content = body['choices'][0]['message']['content']

    assert 'اسم الفندق' in content
    assert body['price_asked_for_hotel'] is True


def test_a_price_question_that_found_a_price_keeps_it(client, upstream, monkeypatch):
    upstream._payload['choices'][0]['message']['content'] = (
        'فندق Sunrise في الغردقة، سعر الليلة $120 حسب booking.com '
        'https://www.booking.com/hotel/eg/sunrise.html'
    )
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    # The page the answer cites states the figure, so the price stays: the gate
    # reads the page, it does not trust the snippet. This case only applies when
    # the switch allows a verified price to be shown at all.
    monkeypatch.setattr(main, 'SHOW_VERIFIED_HOTEL_PRICE', True)
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: 'US$ 120 per night')

    body = ask(client).get_json()
    content = body['choices'][0]['message']['content']

    assert '6,000 جنيه (تقديري)' in content
    assert 'اسم الفندق' not in content
    assert not body.get('price_asked_for_hotel')
    assert not body.get('price_unverified')


def test_a_price_the_cited_page_does_not_state_is_refused(client, upstream, monkeypatch):
    upstream._payload['choices'][0]['message']['content'] = (
        'فندق Sunrise في الغردقة، سعر الليلة $120 حسب booking.com '
        'https://www.booking.com/hotel/eg/sunrise.html'
    )
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text',
                        lambda url, timeout=6: 'Rates appear when you pick your dates.')

    body = ask(client).get_json()
    content = body['choices'][0]['message']['content']

    assert '6,000' not in content
    assert body.get('price_unverified') is True
    assert 'booking.com/hotel/eg/sunrise.html' in content


def test_the_model_is_told_where_a_hotel_price_may_come_from(client, upstream, monkeypatch):
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])

    ask(client)

    system = upstream.sent['body']['messages'][0]['content']
    assert 'booking platform' in system
    assert 'government portal is not' in system


def test_a_search_engine_redirect_becomes_the_page_it_points_at():
    wrapped = ('https://www.google.com/goto?url=https%3A%2F%2Fwww.booking.com'
               '%2Fhotel%2Feg%2Fsunrise.html&sa=D&ust=1')
    assert main.unwrap_source_link(wrapped) == (
        'https://www.booking.com/hotel/eg/sunrise.html'
    )
    assert main.unwrap_source_link(
        'https://www.google.com/url?q=https://www.agoda.com/hotel/x&sa=U'
    ) == 'https://www.agoda.com/hotel/x'
    direct = 'https://www.booking.com/hotel/eg/sunrise.html'
    assert main.unwrap_source_link(direct) == direct


def test_a_redirect_with_a_token_is_followed_to_its_page(monkeypatch):
    class Landed:
        url = 'https://www.booking.com/hotel/eg/sunrise.html'

    monkeypatch.setattr(main.requests, 'get', lambda *a, **k: Landed())
    wrapped = 'https://www.google.com/goto?url=ENCRYPTED-TOKEN&sa=D'
    assert main.is_search_redirect(wrapped)
    assert main.resolve_redirect(wrapped) == Landed.url


def test_a_redirect_that_leads_nowhere_is_dropped_with_its_result(monkeypatch):
    class StillGoogle:
        url = 'https://www.google.com/goto?url=ENCRYPTED-TOKEN'

    monkeypatch.setattr(main.requests, 'get', lambda *a, **k: StillGoogle())

    def search(url, json=None, headers=None, timeout=None):
        class Answer:
            status_code = 200
            def json(self):
                return {'organic': [
                    {'title': 'wrapped', 'link': 'https://www.google.com/goto?url=TOKEN',
                     'snippet': 'From 120 USD per night'},
                    {'title': 'direct', 'link': PRICED['link'],
                     'snippet': PRICED['snippet']},
                ]}
        return Answer()

    monkeypatch.setenv('SERPER_API_KEY', 'test-key')
    monkeypatch.setattr(main.requests, 'post', search)

    rows = main.serper_search('hotel price in Hurghada')

    assert [row['link'] for row in rows] == [PRICED['link']]


def ask_en(client):
    return client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content':
                      'what is the nightly price of the hotel Sunrise in Hurghada?'}],
        'currency': 'EGP'
    })


EN_ANSWER = ('Hotel Sunrise in Hurghada: $120 a night, per booking.com '
             'https://www.booking.com/hotel/eg/sunrise.html')


def test_an_english_price_question_keeps_a_price_its_page_states(client, upstream, monkeypatch):
    """The same rule in English: a page that states the figure keeps it."""
    upstream._payload['choices'][0]['message']['content'] = EN_ANSWER
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'SHOW_VERIFIED_HOTEL_PRICE', True)
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: 'US$ 120 per night')

    body = ask_en(client).get_json()
    content = body['choices'][0]['message']['content']

    assert '6,000' in content, content
    assert 'booking.com/hotel/eg/sunrise.html' in content
    assert not body.get('price_unverified')


def test_an_english_price_question_refuses_when_no_page_states_it(client, upstream, monkeypatch):
    upstream._payload['choices'][0]['message']['content'] = EN_ANSWER
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text',
                        lambda url, timeout=6: 'Rates appear when you pick your dates.')

    body = ask_en(client).get_json()
    content = body['choices'][0]['message']['content']

    assert body.get('price_unverified') is True
    assert '6,000' not in content
    assert main.PRICE_GATE_LINE_EN in content
    assert 'booking.com/hotel/eg/sunrise.html' in content


# ---- the four price cases the consolidated pass found, in both languages ----

CITY_ANSWER = {
    'en': 'Hotel prices in Luxor start from US$ 25 a night, per Expedia '
          'https://www.expedia.com/Luxor.d6056495.Hotel-Information',
    'ar': 'أسعار الفنادق في الأقصر تبدأ من 25 US$ في الليلة، حسب Expedia '
          'https://www.expedia.com/Luxor.d6056495.Hotel-Information',
}

DATE_ANSWER = {
    'en': 'The Sofitel Winter Palace is US$ 120 a night for 9-10 January, per booking.com '
          'https://www.booking.com/hotel/eg/sofitel-winter-palace.html',
    'ar': 'سوفيتيل وينتر بالاس بـ 120 US$ في الليلة من 9-10 يناير، حسب booking.com '
          'https://www.booking.com/hotel/eg/sofitel-winter-palace.html',
}

CURRENCY_ANSWER = {
    'en': 'The Hilton is CA$ 213 a night, per booking.com '
          'https://www.booking.com/hotel/eg/hilton-luxor.html',
    'ar': 'الهيلتون بـ 213 CA$ في الليلة، حسب booking.com '
          'https://www.booking.com/hotel/eg/hilton-luxor.html',
}


def _ask_lang(client, lang, question):
    return client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content': question}],
        'currency': 'EGP'
    })


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_a_city_level_price_is_not_this_hotels_price(client, upstream, monkeypatch, lang):
    """The page states the figure and the figure is still not the answer.

    Expedia's Luxor page says what hotels in the city cost. That is not the
    Sofitel's price, and it reached a traveller before this rule existed.
    """
    upstream._payload['choices'][0]['message']['content'] = CITY_ANSWER[lang]
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: 'From US$ 25 per night')

    question = ('what is the price of the hotel Sofitel Winter Palace in Luxor?' if lang == 'en'
                else 'سعر فندق سوفيتيل وينتر بالاس الأقصر 10-13 يناير')
    body = _ask_lang(client, lang, question).get_json()

    assert body.get('price_unverified') is True
    assert '25' not in body['choices'][0]['message']['content']


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_a_price_for_other_dates_is_not_this_stays_price(client, upstream, monkeypatch, lang):
    """The answer priced 9-10 January for a question about 10-13 January."""
    upstream._payload['choices'][0]['message']['content'] = DATE_ANSWER[lang]
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: 'US$ 120 per night')

    question = ('hotel price Sofitel Winter Palace Luxor 10-13 January' if lang == 'en'
                else 'سعر فندق سوفيتيل وينتر بالاس الأقصر 10-13 يناير')
    body = _ask_lang(client, lang, question).get_json()

    assert body.get('price_unverified') is True
    assert '120' not in body['choices'][0]['message']['content']


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_a_price_in_a_currency_we_cannot_convert_is_not_shown(client, upstream, monkeypatch, lang):
    """Canadian dollars on an Egyptian reader's page: no rate, no headline."""
    upstream._payload['choices'][0]['message']['content'] = CURRENCY_ANSWER[lang]
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: 'CA$ 213 per night')

    body = _ask_lang(client, lang, 'Hilton Luxor hotel price 10-13 January').get_json()

    assert body.get('price_unverified') is True
    assert '213' not in body['choices'][0]['message']['content']


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_the_text_the_reader_gets_is_the_gated_text(client, upstream, monkeypatch, lang):
    """The gate's answer must reach the caller, not just exist inside it.

    The write-back once compared the cleaned text against the text the gate had
    already replaced, saw no change, and returned the model's original answer.
    Every refusal was a no-op on the live site while the gate's own tests passed,
    so this asserts the returned content itself.
    """
    original = DATE_ANSWER[lang]
    upstream._payload['choices'][0]['message']['content'] = original
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text',
                        lambda url, timeout=6: 'Rates appear when you pick your dates.')

    question = ('hotel price Sofitel Winter Palace 10-13 January' if lang == 'en'
                else 'سعر فندق سوفيتيل وينتر بالاس 10-13 يناير')
    body = _ask_lang(client, lang, question).get_json()
    content = body['choices'][0]['message']['content']

    assert content != original
    assert content.startswith(main.PRICE_GATE_LINE_AR if lang == 'ar' else main.PRICE_GATE_LINE_EN), content
    assert 'booking.com/hotel/eg/sofitel-winter-palace.html' in content


@pytest.mark.parametrize('lang', ['en', 'ar'])
def test_a_named_property_is_never_asked_for_again(client, upstream, monkeypatch, lang):
    """The no-price branch used to ask for a hotel the question already named."""
    answer = ('Sofitel Winter Palace, Luxor. I have no verified price for those dates.' if lang == 'en'
              else 'سوفيتيل وينتر بالاس، الأقصر. لا يوجد سعر موثق للتواريخ دي.')
    upstream._payload['choices'][0]['message']['content'] = answer
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: None)

    question = ('hotel price Sofitel Winter Palace Luxor 10-13 January' if lang == 'en'
                else 'سعر فندق سوفيتيل وينتر بالاس الأقصر 10-13 يناير')
    body = _ask_lang(client, lang, question).get_json()
    content = body['choices'][0]['message']['content']

    assert 'Tell me the hotel name' not in content
    assert 'اسم الفندق' not in content
    assert (main.PRICE_GATE_LINE_EN in content) or (main.PRICE_GATE_LINE_AR in content), content
    # The only link in the results was a different hotel, so no link is offered.
    assert 'hilton-luxor' not in content


def test_a_date_in_the_answer_is_not_a_phone_number(client, upstream, monkeypatch):
    """A price answer with a date used to carry 'Phone numbers were removed'."""
    upstream._payload['choices'][0]['message']['content'] = (
        'The Hilton Luxor is 120 USD a night for 2027-01-10 to 2027-01-13, per '
        'booking.com https://www.booking.com/hotel/eg/hilton-luxor.html')
    monkeypatch.setattr(main, 'serper_search', lambda query, results=None, hint=None: [PRICED])
    monkeypatch.setattr(main, 'fetch_page_text', lambda url, timeout=6: 'US$ 120 per night')

    body = _ask_lang(client, 'en', 'hotel price Hilton Luxor 2027-01-10 to 2027-01-13').get_json()
    content = body['choices'][0]['message']['content']

    assert 'Phone numbers were removed' not in content
