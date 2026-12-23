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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


ANSWER = ('Sofitel Winter Palace, Luxor: about USD 50 a night '
          '(https://www.nusatrip.com/en/hotel/eg/sofitel-winter-palace).')


def _fetch_with(page):
    calls = []

    def fetch(url):
        calls.append(url)
        return page

    fetch.calls = calls
    return fetch


def test_a_price_the_page_states_stays():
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


def test_thousands_written_with_commas_still_match():
    answer = 'A double room is 4,200 EGP a night (https://www.booking.com/hotel/eg/sofitel.html).'
    page = '<html><body>4200 EGP per night</body></html>'
    kept, dropped = main.hotel_price_gate(answer, fetch=_fetch_with(page))

    assert dropped is False
    assert kept == answer


def test_only_the_first_cited_link_is_opened():
    """Six seconds is the budget, not eighteen: one page, then answer."""
    two = ('Sofitel Winter Palace: about USD 50 a night '
           '(https://www.nusatrip.com/en/hotel/eg/sofitel-winter-palace) '
           '(https://www.booking.com/hotel/eg/sofitel.html).')
    fetch = _fetch_with(None)

    main.hotel_price_gate(two, fetch=fetch)

    assert len(fetch.calls) == 1, fetch.calls
