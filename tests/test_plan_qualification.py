"""A stop has to carry itself.

The plan used to fill a day with any index row, which is how a Luxor card came
to read "TT137 / Ancient Egyptian tomb." - a code and a category. A row now
becomes a stop only if it has a photograph or a description of its own. The
rows that cannot carry themselves stay in the index for lookup and search.

The second test is the guard the rule needs: filtering thin rows must not empty
the plan. Luxor, Cairo and Aswan all still fill their days.
"""
import sys
import os
import re

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


@pytest.fixture(scope='module')
def client():
    main.app.config['TESTING'] = True
    return main.app.test_client()


def _plan(client, governorate, days=3, per_day=6):
    resp = client.post('/api/plan', json={
        'governorate': governorate, 'days': days, 'places_per_day': per_day,
        'currency': 'EGP'})
    assert resp.status_code == 200, resp.data[:400]
    return [stop for day in resp.get_json()['plan'] for stop in day.get('stops') or []]


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_no_stop_is_a_thin_index_row(client, governorate):
    for stop in _plan(client, governorate):
        if not stop.get('from_index'):
            continue
        carries = bool(stop.get('photo')) or main.plan_description_carries_itself(
            stop.get('detail_en')) or main.plan_description_carries_itself(stop.get('detail_ar'))
        assert carries, (governorate, stop.get('name_en'), stop.get('detail_en'))


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_the_rule_does_not_empty_the_plan(client, governorate):
    """A plan that asks for six stops a day shows six stops a day.

    The separation rule skips a candidate within 100 m of one already in the
    plan and the next candidate takes its place, so the day fills anyway.
    Measured after the backfill: 3x6 fills 18 in Luxor, Cairo and Aswan, 4x8
    fills 32 and 5x6 fills 30. The candidate list went from four times the plan
    to eight because at four the pool ran out before the day did.
    """
    stops = _plan(client, governorate, days=3, per_day=6)

    assert len(stops) == 18, (governorate, len(stops))


def test_the_famous_priced_sites_are_not_filtered_out(client):
    names = {str(stop.get('name_en') or '') for stop in _plan(client, 'EG-LX')}

    assert 'Karnak' in names or 'Karnak Temple' in names, sorted(names)


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-AST', 'EG-C', 'EG-ASN'])
def test_no_stop_stands_on_a_shared_placeholder_point(client, governorate):
    """238 Theban tomb rows came in on one coordinate between Qurna and Deir el-Medina.

    That point is where the source put them when it had none, so a plan that
    used them put several stops on one spot on the map. A row standing on a
    coordinate that five or more rows share does not become a stop.

    The cost was measured before the rule went in: Luxor's reachable pool drops
    from 417 rows to 179, which is still ten times an 18-stop plan, so the days
    still fill. Aswan and Cairo have no shared points and are untouched.
    """
    shared = main.plan_placeholder_points()

    for stop in _plan(client, governorate):
        if not stop.get('from_index'):
            continue
        point = (round(float(stop['lat']), 5), round(float(stop['lon']), 5))
        assert point not in shared, (governorate, stop.get('name_en'), point)


def test_the_placeholder_detector_finds_the_theban_cluster():
    shared = main.plan_placeholder_points()

    assert (25.7333, 32.6) in shared


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_a_rendered_card_carries_no_category_label_and_no_bare_distance(client, governorate):
    """The card is what a traveller reads, so the card is what is tested.

    The qualification rule passed a row while the card printed "Ancient Egyptian
    tomb." and "A heritage site about 0 km from Esna.", because the rule judged
    one field and the card printed another. This test reads the string the card
    actually shows.
    """
    for stop in _plan(client, governorate):
        line = str(stop.get('summary_en') or '')

        if not line:
            continue

        assert main.plan_description_carries_itself(line), (governorate, stop.get('name_en'), line)
        assert 'about 0 km' not in line.lower(), (governorate, stop.get('name_en'), line)


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_a_rendered_card_carries_no_label_in_arabic_either(client, governorate):
    """The page is read in Arabic too, so the rule is tested in Arabic too.

    The English-only shape rule shipped once and the Arabic template printed on
    13 of 18 Luxor cards exactly as before, because the test only read the
    English string. Both languages are read here.
    """
    for stop in _plan(client, governorate):
        line = str(stop.get('summary_ar') or '')

        if not line:
            continue

        assert main.plan_description_carries_itself(line), (governorate, stop.get('name_en'), line)
        assert 'على بعد نحو 0 كم' not in line, (governorate, stop.get('name_en'), line)


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_no_two_stops_are_within_a_hundred_metres(client, governorate):
    """A plan that sends a traveller 25 m between two stops is one visit, not two."""
    stops = _plan(client, governorate, days=3, per_day=6)

    for index, first in enumerate(stops):
        for second in stops[index + 1:]:
            apart = main.place_distance_km(first, second)
            assert apart is None or apart >= main.PLAN_MIN_STOP_GAP_KM, (
                governorate, first.get('name_en'), second.get('name_en'), apart)


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_no_leg_prints_as_zero_kilometres(client, governorate):
    for stop in _plan(client, governorate, days=3, per_day=6):
        assert stop.get('km_from_prev') != 0, (governorate, stop.get('name_en'))


def test_a_settlement_row_does_not_take_an_entry_about_a_monument():
    """Karnak is a town; the temple beside it is another thing.

    The row's own description said "town in Egypt" and the entry attached to it
    was a ministry register line about the archaeological site, so the card
    quoted a page about the temple under the town's name.
    """
    row = {'name': 'Karnak', 'description': 'town in Egypt', 'category': 'archaeological_site'}
    entry = 'Karnak: archaeological site in Luxor Governorate. Listed in the official register.'

    assert main.plan_description_subject_matches(row, entry) is False


def test_a_village_that_is_also_a_site_takes_either_entry():
    row = {'name': 'Beni Hasan', 'description': 'village and archaeological site in Middle Egypt',
           'category': 'archaeological_site'}

    assert main.plan_description_subject_matches(row, 'An archaeological site with rock-cut tombs.') is True
    assert main.plan_description_subject_matches(row, 'A village on the east bank.') is True


def test_a_monument_row_does_not_take_an_entry_about_a_settlement():
    row = {'name': 'Temple of Derr', 'description': '', 'category': 'archaeological_site'}
    entry = 'A town on the west bank of the Nile.'

    assert main.plan_description_subject_matches(row, entry) is False


def test_a_museum_row_keeps_its_own_entry():
    row = {'name': 'Mukhtar Museum', 'category': 'museum', 'type': 'museum'}
    entry = 'A museum in Cairo holding the sculptures of Mahmoud Mokhtar.'

    assert main.plan_description_subject_matches(row, entry) is True


def test_a_reviewed_description_reaches_the_stop():
    """A line written from a source must show, not be replaced by a generated one.

    The plan serves the curated Luxor stops under their own ids (karnak_price_fx),
    and place_descriptions.json is keyed by place id. Reading the reviewed file
    from a different function than the one that fills the card left five written
    Luxor lines invisible.
    """
    # the shape the plan actually serves for a priced stop: the reviewed id is
    # on price_record, and key is the bare name
    row = {'key': 'karnak', 'price_record': 'karnak_price_fx', 'name': 'الكرنك',
           'name_en': 'Karnak', 'type': 'archaeological_site'}
    summary_en, summary_ar = main.plan_stop_summary(row, 'Luxor')

    assert 'Karnak temple complex' in summary_en, summary_en
    assert 'الكرنك' in summary_ar, summary_ar


def test_a_stop_with_no_reviewed_line_still_gets_its_index_sentence():
    """The reviewed file is read first, not instead: a stop it does not hold
    keeps the sentence the index supports."""
    row = {'id': 'wd-Q999999999', 'name': 'A place with no reviewed line',
           'name_en': 'A place with no reviewed line', 'type': 'museum',
           'description': 'A museum of the Ptolemaic period in Luxor.'}
    summary_en, _summary_ar = main.plan_stop_summary(row, 'Luxor')

    assert 'Ptolemaic' in summary_en, summary_en


@pytest.mark.parametrize('governorate', ['EG-LX', 'EG-C', 'EG-ASN'])
def test_an_arabic_line_is_arabic_or_absent(client, governorate):
    """A card in the Arabic interface shows Arabic prose or no prose.

    Shatt ar-Rigal has no Arabic line, and the Arabic card fell back to the
    English one: "Wadi in Upper Egypt." under an Arabic title. The same rule as
    the names, one layer down.
    """
    for stop in _plan(client, governorate, days=3, per_day=6):
        line = str(stop.get('summary_ar') or '')

        if line:

            assert re.search(r'[\u0600-\u06FF]', line), (governorate, stop.get('name_en'), line)
