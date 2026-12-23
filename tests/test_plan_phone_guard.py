"""An assistant answer never carries a phone number that came from nowhere
checkable: without an official link the number is removed in code."""
from conftest import main

WITH_SOCIAL_NUMBERS = 'أقرب فندق هو Sunrise، تقدر تحجز على 01114555211 أو 01015633937.'
WITH_OFFICIAL_LINK = 'احجز من الموقع الرسمي: https://egymonuments.gov.eg/booking — التليفون 01114555211.'


def test_numbers_without_a_source_are_removed():
    cleaned, removed = main.strip_unsourced_phones(WITH_SOCIAL_NUMBERS)
    assert removed == 2
    assert '01114555211' not in cleaned and '01015633937' not in cleaned
    assert 'مصدر رسمي' in cleaned


def test_numbers_with_an_official_link_stay():
    cleaned, removed = main.strip_unsourced_phones(WITH_OFFICIAL_LINK)
    assert removed == 0 and '01114555211' in cleaned


def test_social_media_results_never_reach_the_model():
    assert main.is_social_link('https://www.facebook.com/groups/x/posts/1')
    assert main.is_social_link('https://www.instagram.com/p/x')
    assert main.is_social_link('https://x.com/someone/status/1')
    assert not main.is_social_link('https://www.egymonuments.gov.eg/en/museums')
