"""A day says how many stops it was asked for and how many it could fill.

Aswan cannot fill twelve a day from what the index holds. Before this, the page
had no way to know: it showed a three-day plan and said nothing about the day
that came back with ten stops instead of twelve.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402


def _plan(client, governorate, days, per_day):
    body = client.post('/api/plan', json={
        'governorate': governorate, 'days': days,
        'places_per_day': per_day, 'currency': 'EGP',
    }).get_json()
    return body


def test_every_day_states_asked_and_delivered(client):
    body = _plan(client, 'EG-ASN', 3, 12)

    for day in body['plan']:
        assert 'asked' in day, day.keys()
        assert 'delivered' in day, day.keys()
        assert day['delivered'] == len(day['stops']), (day['day'], day['delivered'])


def test_a_short_day_is_counted_honestly(client):
    body = _plan(client, 'EG-ASN', 3, 12)

    asked = {day['asked'] for day in body['plan']}
    assert asked == {12}, asked
    delivered = [day['delivered'] for day in body['plan']]
    assert sum(delivered) == len([s for day in body['plan'] for s in day['stops']])
    assert all(value <= 12 for value in delivered), delivered


def test_the_city_itself_is_not_a_stop(client):
    """A plan is a list of places to visit, not of the city it is in.

    Aswan was served as a stop because the official row for the city is named
    Aswan, and once typed it read as a monument with a register line.
    """
    body = _plan(client, 'EG-ASN', 3, 12)
    names = [str(stop.get('name_en') or '') for day in body['plan'] for stop in day['stops']]

    assert 'Aswan' not in names, names
