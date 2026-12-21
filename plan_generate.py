"""A generated day that still only prices what the site can price.

The priced engine (main.build_priced_plan) walks the official ticket rows and
splits them over the days. This module keeps that as the backbone and adds what
makes a day a day: somewhere to stay, the stops, and somewhere to be at night.

Two rules hold whatever the model says:

* A price comes from a priced row or not at all. A stop the model adds that the
  priced list does not carry goes out with price_egp None and the words
  "السعر عند الحجز" - never a number the model made up.
* The response is the same stop shape the map, the PDF and the budget already
  read, so nothing downstream needs to know a model was involved.

When the provider fails, times out or answers something unusable, the caller
gets the plain priced plan back. A generated plan is an improvement, never a
requirement.

Wire it from main.py with one line, on its own branch:

    from plan_generate import register as register_plan_generate
    register_plan_generate(app, build_plan=build_priced_plan,
                           priced_rows=lambda: PRICED_SITES_CACHE.get('rows') or [],
                           ai_call=ai_chat)
"""
from __future__ import annotations

import json
import re

NO_PRICE_NOTE_AR = 'السعر عند الحجز'
NO_PRICE_NOTE_EN = 'Price on booking'


def _stop(row, note=None, kind='sight'):
    """One stop, in the shape result.js and the PDF already understand."""
    stop = {
        'key': row.get('key'),
        'name': row.get('name_ar') or row.get('name_en'),
        'name_en': row.get('name_en'),
        'id': row.get('price_record') or row.get('key'),
        'price_egp': row.get('price_egp'),
        'price_egyptian_egp': row.get('price_egyptian_adult'),
        'price_foreigner_student_egp': row.get('price_foreigner_student'),
        'price_egyptian_student_egp': row.get('price_egyptian_student'),
        'free_entry': bool(row.get('free_entry_stated')),
        'source': row.get('source'),
        'read_on': row.get('snapshot_at'),
        'lat': row.get('lat'),
        'lon': row.get('lon'),
        'kind': kind,
        'note': note or '',
    }
    if stop['price_egp'] is None and stop['price_egyptian_egp'] is None:
        stop['price_note_ar'] = NO_PRICE_NOTE_AR
        stop['price_note_en'] = NO_PRICE_NOTE_EN
    return stop


def _norm(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().lower()


def _index(rows):
    """Name -> priced row, so a name the model returns cannot invent a price."""
    out = {}
    for row in rows:
        for field in ('name_ar', 'name_en', 'key'):
            name = _norm(row.get(field))
            if name:
                out[name] = row
    return out


def _slots(count):
    if count <= 0:
        return []
    if count == 1:
        return ['morning']
    if count == 2:
        return ['morning', 'evening']
    return ['morning'] + ['afternoon'] * (count - 2) + ['evening']


def _prompt(city, days, travellers, budget_egp, preferences, rows):
    names = ', '.join((r.get('name_en') or r.get('name_ar') or '') for r in rows[:40])
    return (
        'You are planning a trip in Egypt. Reply with JSON only.\n'
        'City: %s\nDays: %s\nTravellers: %s\nBudget (EGP, tickets only): %s\n'
        'Preferences: %s\nThe site can only price these places: %s\n\n'
        'Return {"days":[{"day":1,"stay":{"name":"..."},'
        '"stops":[{"name":"...","note":"3-4 lines"}],'
        '"night":{"name":"...","note":"..."}}],"summary":"..."}.\n'
        'Use only places from the list for the priced stops. The stay and the '
        'night place may be anywhere real in the city, but never state a price '
        'for them. Never write a ticket price.'
        % (city, days, travellers, budget_egp or 'not set',
           json.dumps(preferences or {}, ensure_ascii=False), names)
    )


def _parse(answer):
    if isinstance(answer, dict):
        return answer
    text = str(answer or '')
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except Exception:
        return None


def build_generated_plan(city_value, days, travellers, budget_egp, preferences,
                         priced_rows, ai_call, fallback_plan, timeout=12):
    """The generated day, with the priced plan behind it."""
    rows = [r for r in priced_rows
            if r.get('plan_eligible', True)
            and (r.get('price_egp') or r.get('price_egyptian_adult'))]
    if not rows:
        return fallback_plan()

    index = _index(rows)
    try:
        answer = ai_call(_prompt(city_value, days, travellers, budget_egp,
                                 preferences, rows), timeout=timeout)
    except Exception:
        return fallback_plan()

    data = _parse(answer)
    if not data or not isinstance(data.get('days'), list) or not data['days']:
        return fallback_plan()

    used = set()
    out_days = []
    for number, raw_day in enumerate(data['days'][:max(1, int(days or 1))], start=1):
        stops = []
        for item in (raw_day.get('stops') or []):
            name = _norm(item.get('name'))
            row = index.get(name)
            if row is None:
                row = {'key': re.sub(r'[^a-z0-9]+', '_', name)[:40] or 'stop_%s' % len(stops),
                       'name_ar': item.get('name'), 'name_en': item.get('name')}
            if row.get('key') in used:
                continue
            used.add(row.get('key'))
            stops.append(_stop(row, note=item.get('note')))

        night = raw_day.get('night') or {}
        if night.get('name'):
            stops.append(_stop({'key': 'night_%s' % number,
                                'name_ar': night.get('name'),
                                'name_en': night.get('name')},
                               note=night.get('note'), kind='night'))

        stay = raw_day.get('stay') or {}
        if not stops and not stay.get('name'):
            continue
        out_days.append({
            'day': number,
            'stay': ({'name': stay.get('name'), 'note': stay.get('note', '')}
                     if stay.get('name') else None),
            'slots': _slots(len(stops)),
            'stops': stops,
        })

    if not out_days:
        return fallback_plan()

    total = 0
    for day in out_days:
        for stop in day['stops']:
            price = stop.get('price_egp')
            if isinstance(price, (int, float)):
                total += price * max(1, int(travellers or 1))

    return {
        'mode': 'plan_generated',
        'city': city_value,
        'days': out_days,
        'summary': data.get('summary') or '',
        'tickets_total_egp': total,
        'generated': True,
        'note_ar': 'الأسعار من الفهرس الرسمي فقط؛ أي مكان من غير سعر مكتوب '
                   'جنبه «%s»' % NO_PRICE_NOTE_AR,
        'note_en': 'Prices come from the official index only; anything without '
                   'a price says "%s"' % NO_PRICE_NOTE_EN,
    }


def register(app, build_plan, priced_rows, ai_call):
    """POST /api/plan/generate - the generated day, priced plan behind it."""
    from fastapi import Body

    @app.post('/api/plan/generate')
    def plan_generate(payload: dict = Body(default={})):  # noqa: B008
        city = payload.get('city')
        days = payload.get('days') or 1
        travellers = payload.get('travellers') or payload.get('guests') or 1
        budget = payload.get('budget_egp') or 0
        prefs = payload.get('preferences') or {}

        def fallback():
            plan, why = build_plan(city, days, travellers, budget, prefs)
            if plan is None:
                return {'mode': 'plan_refuse', 'why': why, 'city': city}
            return plan

        return build_generated_plan(city, days, travellers, budget, prefs,
                                    priced_rows=priced_rows(), ai_call=ai_call,
                                    fallback_plan=fallback)
ck_plan()

    used = set()
    out_days = []
    for number, raw_day in enumerate(data['days'][:max(1, int(days or 1))], start=1):
        stops = []
        for item in (raw_day.get('stops') or []):
            name = _norm(item.get('name'))
            row = index.get(name)
            if row is None:
                row = {'key': re.sub(r'[^a-z0-9]+', '_', name)[:40] or 'stop_%s' % len(stops),
                       'name_ar': item.get('name'), 'name_en': item.get('name')}
            if row.get('key') in used:
                continue
            used.add(row.get('key'))
            stops.append(_stop(row, note=item.get('note')))

        night = raw_day.get('night') or {}
        if night.get('name'):
            stops.append(_stop({'key': 'night_%s' % number,
                                'name_ar': night.get('name'),
                                'name_en': night.get('name')},
                               note=night.get('note'), kind='night'))

        stay = raw_day.get('stay') or {}
        if not stops and not stay.get('name'):
            continue
        out_days.append({
            'day': number,
            'stay': ({'name': stay.get('name'), 'note': stay.get('note', '')}
                     if stay.get('name') else None),
            'slots': _slots(len(stops)),
            'stops': stops,
        })

    if not out_days:
        return fallback_plan()

    total = 0
    for day in out_days:
        for stop in day['stops']:
            price = stop.get('price_egp')
            if isinstance(price, (int, float)):
                total += price * max(1, int(travellers or 1))

    return {
        'mode': 'plan_generated',
        'city': city_value,
        'days': out_days,
        'summary': data.get('summary') or '',
        'tickets_total_egp': total,
        'generated': True,
        'note_ar': 'الأسعار من الفهرس الرسمي فقط؛ أي مكان من غير سعر مكتوب '
                   'جنبه «%s»' % NO_PRICE_NOTE_AR,
        'note_en': 'Prices come from the official index only; anything without '
                   'a price says "%s"' % NO_PRICE_NOTE_EN,
    }


def register(app, build_plan, priced_rows, ai_call):
    """POST /api/plan/generate - the generated day, priced plan behind it."""
    from fastapi import Body

    @app.post('/api/plan/generate')
    def plan_generate(payload: dict = Body(default={})):  # noqa: B008
        city = payload.get('city')
        days = payload.get('days') or 1
        travellers = payload.get('travellers') or payload.get('guests') or 1
        budget = payload.get('budget_egp') or 0
        prefs = payload.get('preferences') or {}

        def fallback():
            plan, why = build_plan(city, days, travellers, budget, prefs)
            if plan is None:
                return {'mode': 'plan_refuse', 'why': why, 'city': city}
            return plan

        return build_generated_plan(city, days, travellers, budget, prefs,
                                    priced_rows=priced_rows(), ai_call=ai_call,
                                    fallback_plan=fallback)
