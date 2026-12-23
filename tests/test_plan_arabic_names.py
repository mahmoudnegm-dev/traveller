"""A card in the Arabic interface shows the Arabic name, not the Latin one.

The index holds both names, but the fill candidates carry the Arabic one on the
name field and leave name_ar empty, and plan_stop read name_ar first. So eleven
Luxor stops served as "Esna", "Thebes", "MMA 59" in Arabic while their Arabic
names sat in the same row. The reader got a Latin name and an Arabic sentence
under it.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


def test_the_arabic_name_reaches_the_card():
    row = {'key': 'wd-Q626031', 'name': 'إسنا', 'name_en': 'Esna', 'type': 'heritage'}
    stop = main.plan_stop(row, 'Luxor')

    assert stop['name'] == 'إسنا', stop['name']
    assert stop['name_en'] == 'Esna'


def test_a_row_that_only_has_a_latin_name_still_serves_it():
    row = {'key': 'x', 'name': 'Esna', 'name_en': 'Esna', 'type': 'heritage'}
    stop = main.plan_stop(row, 'Luxor')

    assert stop['name'] == 'Esna'


def test_a_row_with_an_explicit_arabic_field_still_wins():
    row = {'key': 'y', 'name': 'Esna', 'name_ar': 'إسنا', 'name_en': 'Esna', 'type': 'heritage'}
    stop = main.plan_stop(row, 'Luxor')

    assert stop['name'] == 'إسنا'
