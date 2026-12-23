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


def test_a_spelled_out_designation_is_written_with_its_code():
    """The code is what appears on a ticket, so it stays Latin in the Arabic name."""
    assert main.plan_latin_designation('مقبرة م م أ 59') == 'مقبرة MMA 59'
    assert main.plan_latin_designation('مقبرة صف 1') == 'مقبرة Saff 1'


def test_a_real_name_is_left_alone():
    for name in ('إسنا', 'طيبة', 'مقبرة خع ومريت', 'مقبرة تي', 'الصف'):
        assert main.plan_latin_designation(name) == name, name


def test_the_card_carries_the_code():
    row = {'key': 'wd-Q55621571', 'name': 'مقبرة م م أ 59', 'name_en': 'MMA 59',
           'type': 'heritage'}
    stop = main.plan_stop(row, 'Luxor')

    assert stop['name'] == 'مقبرة MMA 59', stop['name']
