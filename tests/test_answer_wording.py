"""The assistant leads with what it found, and prints money in one currency."""
from conftest import main

LEADING_LIMIT = ('المنصة لا تحتوي على بيانات مفصلة أو أسعار محددة. '
                 'أقرب فندق هو Sunrise Hurghada، سعر الليلة 367 دولار. '
                 'المنصة لا تحتفظ بأرقام هواتف رسمية.')

FOREIGN_AMOUNT = 'سعر الليلة AED 367 أي حوالي 100 دولار في فندق Sunrise.'


def test_a_limitation_is_never_the_opening():
    out = main.demote_limitation(LEADING_LIMIT)
    assert out.index('Sunrise') < out.index('لا تحتوي')


def test_another_currency_is_not_printed():
    out, removed = main.strip_foreign_amounts(FOREIGN_AMOUNT, 'USD')
    assert removed >= 1
    assert 'AED' not in out and '367' not in out
    assert '100 دولار' in out


def test_the_readers_own_currency_is_kept():
    out, removed = main.strip_foreign_amounts('الليلة 100 دولار في Sunrise.', 'USD')
    assert removed == 0 and '100 دولار' in out


def test_a_removed_amount_leaves_no_hole():
    out, removed = main.strip_foreign_amounts('يبلغ حوالي AED 367 في الليلة', 'USD')
    assert removed == 1
    assert 'حوالي' not in out and 'AED' not in out
    assert out.strip() == 'يبلغ في الليلة'


def test_a_qualifier_before_a_real_amount_stays():
    out, removed = main.strip_foreign_amounts('الليلة حوالي 100 دولار', 'USD')
    assert removed == 0 and 'حوالي 100 دولار' in out


def test_empty_brackets_do_not_survive():
    out, removed = main.strip_foreign_amounts('تبدأ من [AED 367] في الليلة', 'USD')
    assert removed == 1 and '[' not in out and ']' not in out
    assert out.strip() == 'تبدأ من في الليلة'


def test_an_empty_pair_is_cleaned_even_without_a_removal():
    out, removed = main.strip_foreign_amounts('تبدأ من [ ] في الليلة', 'USD')
    assert removed == 0 and '[' not in out
    assert '100 دولار' in main.strip_foreign_amounts('الليلة 100 دولار [تقييم 9.9]', 'USD')[0]
