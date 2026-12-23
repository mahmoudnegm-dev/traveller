"""A price about money may not be printed beside a source that does not state it.

The test that found this asked for Sofitel Winter Palace in Luxor, 10-13 January
2027, two adults. The answer gave USD 50 a night for the annexe next door, with a
link whose page carried no price at all and whose URL carried no dates. So the
gate reads the page: a figure stays only when the page it cites states it, and
when no page can be read the answer says it cannot verify a price and hands over
the link it already had.
"""
import sys
import os

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


@pytest.fixture()
def price_shown(monkeypatch):
    """The switch that allows a verified price to be shown. Off by default."""
    monkeypatch.setattr(main, 'SHOW_VERIFIED_HOTEL_PRICE', True)


ANSWER = ('Sofitel Winter Palace, Luxor: about USD 50 a night '
          '(https://www.nusatrip.com/en/hotel/eg/sofitel-winter-palace).')


def _fetch_with(page):
    calls = []

    def fetch(url):
        calls.append(url)
        return page

    fetch.calls = calls
    return fetch


def test_a_price_the_page_states_stays(price_shown):
    page = '<html><body><span class="price">US$ 50</span> per night</body></html>'
    answer, dropped = main.hotel_price_gate(ANSWER, fetch=_fetch_with(page))

    assert dropped is False
    assert answer == ANSWER


def test_a_price_the_page_does_not_state_is_removed():
    page = '<html><body>Rates are shown when you pick your dates.</body></html>'
    answer, dropped = main.hotel_price_gate(ANSWER, fetch=_fetch_with(page))

    assert dropped is True
    assert '50' not in answer
    assert main.PRICE_GATE_LINE_EN in answer


def test_the_refusal_keeps_the_link_it_already_had():
    page = None
    answer, dropped = main.hotel_price_gate(ANSWER, fetch=_fetch_with(page))

    assert dropped is True
    assert 'https://www.nusatrip.com/en/hotel/eg/sofitel-winter-palace' in answer


def test_the_refusal_invents_no_link():
    bare = 'Sofitel Winter Palace, Luxor: about USD 50 a night.'
    answer, dropped = main.hotel_price_gate(bare, fetch=_fetch_with(None))

    assert dropped is True
    assert 'http' not in answer
    assert '50' not in answer


def test_an_unreadable_page_is_not_a_supported_price():
    def fetch(url):
        raise RuntimeError('blocked')

    answer, dropped = main.hotel_price_gate(ANSWER, fetch=fetch)

    assert dropped is True
    assert '50' not in answer


def test_the_refusal_speaks_the_reader_language():
    answer, dropped = main.hotel_price_gate(ANSWER, fetch=_fetch_with(None), arabic=True)

    assert dropped is True
    assert main.PRICE_GATE_LINE_AR in answer
    assert main.PRICE_GATE_LINE_EN not in answer


def test_an_answer_with_no_amount_is_left_alone():
    text = 'Sofitel Winter Palace is on the Corniche in Luxor.'
    answer, dropped = main.hotel_price_gate(text, fetch=_fetch_with(None))

    assert dropped is False
    assert answer == text


def test_thousands_written_with_commas_still_match(price_shown):
    answer = 'A double room is 4,200 EGP a night (https://www.booking.com/hotel/eg/sofitel.html).'
    page = '<html><body>4200 EGP per night</body></html>'
    kept, dropped = main.hotel_price_gate(answer, fetch=_fetch_with(page))

    assert dropped is False
    assert kept == answer


def test_only_the_first_cited_link_is_opened(price_shown):
    """Six seconds is the budget, not eighteen: one page, then answer."""
    two = ('Sofitel Winter Palace: about USD 50 a night '
           '(https://www.nusatrip.com/en/hotel/eg/sofitel-winter-palace) '
           '(https://www.booking.com/hotel/eg/sofitel.html).')
    fetch = _fetch_with(None)

    main.hotel_price_gate(two, fetch=fetch)

    assert len(fetch.calls) == 1, fetch.calls


AR_ANSWER = ('تبدأ الأسعار من 85 US$ في الليلة '
             '(https://www.trivago.com/x).')


@pytest.mark.parametrize('answer', [ANSWER, AR_ANSWER])
def test_the_same_answer_is_gated_in_both_scripts(answer):
    """One rule, two scripts: a price with no page behind it goes, in either."""
    page = '<html><body>Rates appear when you pick your dates.</body></html>'
    kept, dropped = main.hotel_price_gate(answer, fetch=_fetch_with(page))

    assert dropped is True, answer
    assert '85' not in kept and '50' not in kept, kept


@pytest.mark.parametrize('answer', [ANSWER, AR_ANSWER])
def test_a_supported_price_survives_in_both_scripts(answer, price_shown):
    page = '<html><body>US$ 50 and US$ 85 per night</body></html>'
    kept, dropped = main.hotel_price_gate(answer, fetch=_fetch_with(page))

    assert dropped is False, answer
    assert kept == answer


@pytest.mark.parametrize('answer,arabic', [(ANSWER, False), (AR_ANSWER, True)])
def test_the_refusal_speaks_the_readers_script(answer, arabic):
    kept, dropped = main.hotel_price_gate(answer, fetch=_fetch_with(None), arabic=arabic)

    assert dropped is True
    assert (main.PRICE_GATE_LINE_AR in kept) is arabic


def test_the_property_page_is_preferred_over_the_city_page():
    """The refusal must hand over the property, not the city it searched."""
    answer = ('Sofitel Winter Palace: about USD 50 a night '
              '(https://www.booking.com/city/eg/luxor.html) '
              '(https://www.booking.com/hotel/eg/sofitel-winter-palace.html).')
    kept, dropped = main.hotel_price_gate(
        answer, fetch=_fetch_with(None), asked='price of Sofitel Winter Palace in Luxor')

    assert dropped is True
    assert 'sofitel-winter-palace.html' in kept
    assert '/city/' not in kept


def test_a_city_page_is_still_better_than_no_link():
    answer = ('Sofitel Winter Palace: about USD 50 a night '
              '(https://www.booking.com/city/eg/luxor.html).')
    kept, dropped = main.hotel_price_gate(answer, fetch=_fetch_with(None), asked='Sofitel price')

    assert dropped is True
    assert 'booking.com/city/eg/luxor.html' in kept


def test_with_the_switch_off_no_price_is_shown_even_when_the_page_states_it():
    """The default: no figure, whatever the page says.

    A price from parsing prose has not survived a single round of testing, so a
    verified figure is only shown when the switch is deliberately turned on.
    """
    page = '<html><body>US$ 50 per night</body></html>'
    kept, dropped = main.hotel_price_gate(ANSWER, fetch=_fetch_with(page))

    assert main.SHOW_VERIFIED_HOTEL_PRICE is False
    assert dropped is True
    assert '50' not in kept
    assert main.PRICE_GATE_LINE_EN in kept
