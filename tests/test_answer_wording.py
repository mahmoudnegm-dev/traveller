"""The assistant leads with what it found, and prints money in one currency."""
import pytest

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


# --- the reader's money is converted, not deleted -------------------------
#
# The rate is the site's own: units per one US dollar, the same figure the
# converter and the PDF read. A price in another currency is rewritten into the
# reader's currency and marked indicative, so a price question keeps its price.

RATES = {'USD': 1.0, 'EGP': 50.0, 'AED': 3.6725, 'GBP': 0.79}


def test_a_foreign_amount_becomes_the_readers_money():
    out, converted, removed = main.localise_amounts(
        'سعر الليلة 367 درهم في فندق Sunrise.', 'EGP', RATES
    )
    assert converted == 1 and removed == 0
    assert 'درهم' not in out
    assert '4,997 جنيه (تقديري)' in out
    assert 'Sunrise' in out


def test_a_symbol_amount_is_converted_too():
    out, converted, removed = main.localise_amounts('الليلة $120 في الغردقة.', 'EGP', RATES)
    assert converted == 1 and removed == 0
    assert '$' not in out and '6,000 جنيه (تقديري)' in out


def test_the_longest_currency_word_wins():
    out, converted, removed = main.localise_amounts(
        'الليلة 100 جنيه إسترليني في لندن.', 'EGP', RATES
    )
    assert converted == 1 and removed == 0
    assert 'إسترليني' not in out
    assert '6,329 جنيه (تقديري)' in out


def test_the_readers_own_amount_is_left_alone():
    out, converted, removed = main.localise_amounts('الليلة 1,500 جنيه في الغردقة.', 'EGP', RATES)
    assert converted == 0 and removed == 0 and '1,500 جنيه' in out


def test_an_amount_with_no_rate_is_removed_not_invented():
    out, converted, removed = main.localise_amounts('الليلة 20 دينار كويتي في الفندق.', 'EGP', RATES)
    assert converted == 0 and removed == 1
    assert 'دينار' not in out and 'الفندق' in out


def test_no_rate_at_all_means_the_old_strip():
    out, removed = main.strip_foreign_amounts('الليلة AED 367 في الفندق.', 'EGP')
    assert removed == 1 and '367' not in out


def test_a_converted_amount_keeps_its_qualifier():
    out, converted, removed = main.localise_amounts('يبلغ حوالي 367 درهم في الليلة', 'EGP', RATES)
    assert converted == 1
    assert 'حوالي 4,997 جنيه (تقديري)' in out


def test_a_bracket_holding_only_the_old_amount_is_dropped():
    out, converted, removed = main.localise_amounts('تبدأ من [367 درهم] في الليلة', 'EGP', RATES)
    assert converted == 1 and '[' not in out and ']' not in out
    assert 'تبدأ من 4,997 جنيه (تقديري) في الليلة' in out


def test_the_mark_is_not_written_twice():
    out, converted, removed = main.localise_amounts(
        'الليلة 367 درهم (تقديري).', 'EGP', RATES
    )
    assert out.count('تقديري') == 1


def test_an_english_answer_gets_an_english_mark():
    out, converted, removed = main.localise_amounts(
        'A night costs AED 367 at this hotel.', 'EGP', RATES
    )
    assert converted == 1 and 'EGP (indicative)' in out


# --- the refusal only fires outside Egypt ---------------------------------

def test_a_hotel_inside_egypt_is_in_scope():
    assert main.egypt_scope('ايه سعر الليلة في فندق في الغردقة؟') == 'inside'
    assert main.egypt_scope('hotel price in Hurghada') == 'inside'
    assert main.egypt_scope('أسعار الفنادق في شرم الشيخ') == 'inside'
    assert main.egypt_scope('فندق في القاهرة') == 'inside'


def test_a_destination_outside_egypt_is_outside():
    assert main.egypt_scope('أسعار الفنادق في دبي') == 'outside'
    assert main.egypt_scope('hotel price in Dubai') == 'outside'
    assert main.egypt_scope('هل تغطون السفر خارج مصر؟') == 'outside'


def test_a_wrong_refusal_comes_out_of_an_egypt_answer():
    answer = ('أسئلة السفر خارج مصر خارج نطاق خدمتي. '
              'في الغردقة أقدر أساعدك في الفنادق والأنشطة.')
    out, dropped = main.drop_wrong_scope_refusal(answer, 'inside')
    assert dropped == 1
    assert 'خارج نطاق خدمتي' not in out
    assert 'الغردقة' in out


def test_a_right_refusal_stays_when_the_question_is_outside():
    answer = 'أسئلة السفر خارج مصر خارج نطاق خدمتي. عندنا بيانات عن مصر.'
    out, dropped = main.drop_wrong_scope_refusal(answer, 'outside')
    assert dropped == 0 and out == answer


def test_an_answer_that_is_only_the_wrong_refusal_is_emptied():
    out, dropped = main.drop_wrong_scope_refusal('أسئلة السفر خارج مصر خارج نطاق خدمتي.', 'inside')
    assert dropped == 1 and out == ''


# --- the route wires all of it -------------------------------------------

class WordingUpstream:
    def __init__(self, content):
        self.sent = None
        self.status_code = 200
        self._payload = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}

    def json(self):
        return self._payload


@pytest.fixture()
def upstream(monkeypatch):
    fake = WordingUpstream('سعر الليلة 367 درهم في فندق Sunrise في الغردقة.')
    main.AI_RATE_BUCKETS.clear()
    monkeypatch.setattr(main, 'fx_rate_table', lambda: dict(RATES))

    def post(url, json=None, headers=None, timeout=None):
        fake.sent = {"url": url, "body": json}
        return fake

    monkeypatch.setattr(main.requests, 'post', post)
    return fake


def test_the_answer_comes_back_in_the_readers_currency(client, upstream):
    response = client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content': 'ايه سعر الليلة في فندق في الغردقة؟'}],
        'currency': 'EGP'
    })
    assert response.status_code == 200
    body = response.get_json()
    content = body['choices'][0]['message']['content']
    assert 'درهم' not in content
    assert '4,997 جنيه (تقديري)' in content
    assert body['amounts_converted'] == 1


def test_the_model_is_told_the_question_is_inside_egypt(client, upstream):
    client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content': 'ايه سعر الليلة في فندق في الغردقة؟'}],
        'currency': 'EGP'
    })
    system = upstream.sent['body']['messages'][0]['content']
    assert 'inside Egypt' in system
    assert 'Never name another currency' not in system


def test_a_wrong_refusal_is_asked_again_not_shipped(client, upstream):
    upstream._payload['choices'][0]['message']['content'] = (
        'أسئلة السفر خارج مصر خارج نطاق خدمتي.'
    )
    calls = {'n': 0}
    real = upstream.json

    def post(url, json=None, headers=None, timeout=None):
        calls['n'] += 1
        if calls['n'] > 1:
            upstream._payload['choices'][0]['message']['content'] = (
                'في الغردقة الليلة 367 درهم في فندق Sunrise.'
            )
        upstream.sent = {"url": url, "body": json}
        return upstream

    main.requests.post = post
    response = client.post('/api/ai/chat', json={
        'messages': [{'role': 'user', 'content': 'ايه سعر الليلة في فندق في الغردقة؟'}],
        'currency': 'EGP'
    })
    body = response.get_json()
    assert calls['n'] == 2
    assert 'خارج نطاق' not in body['choices'][0]['message']['content']
    assert '4,997 جنيه (تقديري)' in body['choices'][0]['message']['content']
