"""A place in the index has a name, and the name is not an identifier.

Wikidata items without an English or Arabic label came through the extraction
with their Q-id where the name goes, so a Cairo plan showed a card called
"Q1741853". A Q-id is not a name and an empty string is not a name: both are
refused here, over the whole index rather than a list of the ids we happened to
notice.
"""
import json
import os
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(HERE, 'data', 'places_index.json')

PLACEHOLDER = re.compile(r'^Q[0-9]+$')


def _places():
    with open(INDEX, encoding='utf-8') as handle:
        return json.load(handle)['places']


def test_no_place_is_named_by_a_q_number():
    offenders = [place for place in _places()
                 if PLACEHOLDER.match(str(place.get('name') or '').strip())]

    assert offenders == [], [
        (place['id'], place['name'], place['governorate']) for place in offenders]


def test_no_place_has_an_empty_name():
    offenders = [place for place in _places()
                 if not str(place.get('name') or '').strip()]

    assert offenders == [], [place['id'] for place in offenders]


def test_a_q_number_is_never_the_name_even_with_spaces():
    """The id must not sneak in as "Q 1741853" or " Q1741853 " either."""
    offenders = [place for place in _places()
                 if re.match(r'^\s*Q\s*[0-9]+\s*$', str(place.get('name') or ''))]

    assert offenders == [], [place['name'] for place in offenders]


def test_a_bare_designation_is_written_as_what_it_is():
    """TT137 is a designation, not a name a traveller can read.

    TT, KV, QV, WV and TA are the standard tomb numberings (Theban Tomb, Valley
    of the Kings, Valley of the Queens, West Valley, Tell el-Amarna), so the
    word in front of the number is a fact about the row, not a guess at what an
    abbreviation means. Anything less certain is left alone.
    """
    bare = re.compile(r'^(TT|KV|QV|WV|TA)\s?[0-9]+[A-Za-z]?$')
    offenders = [place for place in _places() if bare.match(str(place.get('name') or '').strip())]

    assert offenders == [], [place['name'] for place in offenders][:20]
