"""A curated priced row carries its own type, not a lookup by name.

The priced rows are places whose ticket price was read from an official page.
They used to take their type from the index by matching the name, so "Medinet
Habu Temple" found nothing under "Medinet Habu" and the chip on the card
rendered blank. The same kind of lookup is how the Karnak town once took the
temple's register line, so the type lives in the row itself.

Seven rows carry a type today. The rest are the next data pass: they are listed
in the patch message, and this test grows with them rather than pretending the
whole file is done.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Typed from a record we already hold rather than from a fetched source: the
# reviewed description entry for the same price record, or the curated row's own
# identity (Medinet Habu is the mortuary temple complex of Ramesses III).
TYPED_FROM_REVIEWED = (
    'karnak', 'vok', 'mumm', 'rams',
    'habu', 'carterhouse', 'em_tahrir', 'rifai', 'manial', 'coptic', 'philae',
)

# Plan-eligible rows that still have no type. The list is the debt: a row that
# leaves it must gain a type, and a new plan-eligible row without one fails here
# rather than rendering a blank chip for a traveller.
STILL_UNTYPED = {
    # the Wikidata item for the Sohag site (Q755742) carries no location claim,
    # so it cannot be told apart from the Lower Egypt city; the row stays untyped
    # rather than taking a type from the wrong place.
    'elsheikhhamad',
}


def _rows():
    data = json.load(open(os.path.join(HERE, 'data', 'priced_sites.json'), encoding='utf-8'))
    return data if isinstance(data, list) else (data.get('places') or data.get('sites') or [])


def test_every_typed_row_says_where_its_type_came_from():
    """A type without a source is a guess with a name attached."""
    missing = [row.get('key') for row in _rows()
               if str(row.get('type') or '').strip()
               and not str(row.get('type_source') or '').strip()
               and row.get('key') not in TYPED_FROM_REVIEWED]

    assert missing == [], missing


def test_a_plan_eligible_row_is_not_left_without_a_type():
    untyped = {row.get('key') for row in _rows()
               if row.get('plan_eligible') and not str(row.get('type') or '').strip()}

    assert untyped == STILL_UNTYPED, untyped ^ STILL_UNTYPED


def test_no_priced_row_carries_a_type_the_index_does_not_know():
    known = {row['key'] for row in json.load(
        open(os.path.join(HERE, 'data', 'places_index.json'), encoding='utf-8'))['types']}

    unknown = [(row.get('key'), row.get('type')) for row in _rows()
               if str(row.get('type') or '').strip() and str(row.get('type')) not in known]

    assert unknown == [], unknown


def test_a_priced_row_serves_its_own_type_on_the_card():
    row = {'key': 'habu', 'name_en': 'Medinet Habu Temple', 'name_ar': 'معبد مدينة هابو',
           'type': 'heritage'}
    stop = main.plan_stop(row, 'Luxor')

    assert stop['type'] == 'heritage', stop['type']
