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
