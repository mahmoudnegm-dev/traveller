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

TYPED = {
    'habu': 'heritage',
    'carterhouse': 'museum',
    'em_tahrir': 'museum',
    'rifai': 'religious',
    'manial': 'museum',
    'coptic': 'museum',
    'philae': 'heritage',
    # typed from our own reviewed description entry for the same price record
    'karnak': 'heritage',
    'vok': 'heritage',
    'mumm': 'museum',
    'rams': 'heritage',
}


def _rows():
    data = json.load(open(os.path.join(HERE, 'data', 'priced_sites.json'), encoding='utf-8'))
    return data if isinstance(data, list) else (data.get('places') or data.get('sites') or [])


def test_the_rows_that_carry_a_type_carry_the_right_one():
    by_key = {row.get('key'): row for row in _rows()}

    for key, expected in TYPED.items():
        assert by_key[key].get('type') == expected, (key, by_key[key].get('type'))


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
