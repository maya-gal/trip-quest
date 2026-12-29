"""Deterministic tools. Facts, sums and rule checks live here, never in a model's head.

Hard rules reuse the quest's own checker (validate.compute), so the team and the
checker cannot disagree. Added here: destination screening, a check for activities
with one fixed departure, and routing of each violation to the agent that owns it.
"""
import datetime as dt, re, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GIVEN = REPO / 'instructions_and_data'
sys.path.insert(0, str(GIVEN / 'selfValidationTool'))
import validate as v
from llm import language_problems

WORLD = v.World(str(GIVEN / 'data'))


def scenario(sid):
    return v.load(GIVEN / 'scenarios' / f'{sid}.json')


def dates(scn):
    a, b = v.d_of(scn['trip']['start_date']), v.d_of(scn['trip']['end_date'])
    return [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]


def transport_options(scn, dest):
    ds = dates(scn)
    day = {'outbound': v.dow(ds[0]), 'return': v.dow(ds[-1])}
    return [t for t in WORLD.transport.values() if t['city'] == dest and day[t['direction']] in t['days']]


def documents(dest, ids):
    return [{'doc_id': d, 'traveler_ids': list(ids)} for d in WORLD.rules['destinations'][dest]['documents']]


def _room_splits(ids):
    if not ids:
        yield []
        return
    first, rest = ids[0], ids[1:]
    for s in _room_splits(rest):
        yield [[first]] + s
    for other in rest:
        for s in _room_splits([x for x in rest if x != other]):
            yield [[first, other]] + s


def screen(scn, dest, ids=None):
    """Can this destination work at all? Exact cheapest transport + lodging + fixed costs, no activities."""
    ids = ids or [t['id'] for t in scn['travelers']]
    people = {t['id']: t for t in scn['travelers']}
    info, ds = WORLD.rules['destinations'][dest], dates(scn)
    blocked = []
    if scn.get('abroad_only') and not info['abroad']:
        blocked.append({'constraint': 'abroad_only', 'reason': f'{info["name"]} אינה בחו"ל, והתרחיש דורש יעד בחו"ל'})
    rule = info.get('passport')
    for i in ids:
        exp = v.d_of(people[i]['passport_expires'])
        if rule and rule['type'] == 'schengen':
            need = v.add_months(ds[-1], rule['min_validity_months_after_departure'])
        elif rule:
            need = ds[-1]
        else:
            continue
        if exp < need:
            blocked.append({'constraint': 'passport', 'reason': f'הדרכון של {people[i]["name"]} תקף עד {exp}, וב{info["name"]} נדרש תוקף עד {need}'})
    opts = transport_options(scn, dest)
    fares = [min((t['price_pp'] for t in opts if t['direction'] == d), default=None) for d in ('outbound', 'return')]
    if None in fares:
        blocked.append({'constraint': 'transport', 'reason': 'אין תחבורה בתאריכי הטיול'})
        return {'destination': dest, 'possible': False, 'blocked_by': blocked}
    fixed = sum(fares) + info['local_transport_pp_per_day'] * len(ds) \
        + sum(WORLD.rules['documents'][d]['fee_pp_ils'] for d in info['documents'])
    hotels, nights, best = [h for h in WORLD.hotels.values() if h['city'] == dest], len(ds) - 1, None
    for split in _room_splits(ids):
        cost = {i: fixed for i in ids}
        for room in split:
            limit = min((people[i]['max_steps'] for i in room if people[i]['max_steps'] is not None), default=10 ** 6)
            prices = [h['room_price_per_night']['double' if len(room) == 2 else 'single'] for h in hotels if h['steps'] <= limit]
            if not prices:
                break
            for i in room:
                cost[i] += min(prices) * nights / len(room)
        else:
            over = [i for i in ids if people[i]['personal_budget_ils'] is not None and cost[i] > people[i]['personal_budget_ils']]
            key = (len(over), sum(cost.values()))
            if best is None or key < best[0]:
                best = (key, cost, over)
    if best is None:
        blocked.append({'constraint': 'steps', 'reason': 'אין מלון נגיש לכל המטיילים'})
        return {'destination': dest, 'possible': False, 'blocked_by': blocked}
    total, cost, over = best[0][1], best[1], best[2]
    if total > scn['group_budget_ils']:
        blocked.append({'constraint': 'budget', 'reason': f'העלות המינימלית {round(total)} ₪ חורגת מתקציב הקבוצה {scn["group_budget_ils"]} ₪'})
    for i in over:
        blocked.append({'constraint': 'budget', 'reason': f'העלות המינימלית של {people[i]["name"]} {round(cost[i])} ₪ חורגת מהתקרה האישית {people[i]["personal_budget_ils"]} ₪'})
    return {'destination': dest, 'name': info['name'], 'possible': not blocked, 'blocked_by': blocked,
            'min_total_before_activities': round(total),
            'min_personal_cost': {i: round(cost[i]) for i in ids if people[i]['personal_budget_ils'] is not None}}


def _owner(msg, over_before_activities):
    if msg.startswith(('activity', 'grounding', 'dietary', 'timing', 'overlap', 'days')):
        return 'itinerary'
    if msg.startswith(('transport', 'lodging')):
        return 'logistics'
    if msg.startswith('steps'):
        return 'itinerary' if 'A-' in msg else 'logistics'
    if msg.startswith('budget'):
        return 'logistics' if over_before_activities else 'itinerary'
    return 'travel_agent'


def _compute(scn, plan):
    """validate.compute with the total filled in by code, so no model ever does the sum."""
    p = dict(plan, budget={'total': 0})
    fails = []
    try:
        v.compute(WORLD, scn, p, fails)
    except Exception as e:
        return [f'schema: ההצעה לא במבנה הנדרש ({type(e).__name__}: {e})'], None
    return [f for f in fails if 'budget.total' not in f], p.get('_computed')


def check(scn, plan):
    """All hard violations of a (full or partial) plan, each with the agent that must fix it."""
    fails, money = _compute(scn, plan)
    base, _ = _compute(scn, dict(plan, days=[]))
    over = any(f.startswith('budget') for f in base)
    try:
        for day in plan.get('days', []):
            for it in day.get('items', []):
                a = WORLD.acts.get(it.get('activity_id'), {})
                fixed = _fixed_departure(a)
                if fixed and it.get('start') != fixed:
                    fails.append(f'activity: {a["id"]} יוצאת פעם אחת ביום, ב-{fixed}, והתוכנית מתחילה ב-{it.get("start")}')
    except (AttributeError, TypeError):
        pass  # already reported as a schema violation
    return {'violations': [{'rule': f.split(':')[0], 'detail': f, 'owner': _owner(f, over)} for f in dict.fromkeys(fails)],
            'cost': money}


def windows(scn, dest, transport):
    """Earliest start on the first day and latest end on the last day, per traveler."""
    info, t = WORLD.rules['destinations'][dest], WORLD.rules['timing']
    out = {}
    for tr in transport:
        x = WORLD.transport[tr['transport_id']]
        for i in tr['traveler_ids']:
            w = out.setdefault(i, {})
            if x['direction'] == 'outbound':
                w['first_day_earliest_start'] = _hhmm(v.tmin(x['arrive']) + info['transfer_min'])
            else:
                buf = t['flight_checkin_buffer_min'] if x['mode'] == 'flight' else t['bus_buffer_min']
                w['last_day_latest_end'] = _hhmm(max(0, v.tmin(x['depart']) - buf - info['transfer_min']))
    return out


EARLIEST_START = 8 * 60  # a park that opens at 06:00 is not a reason to start a group day at 06:00
MAX_REPEATS = 2         # the same activity for the same traveler


def _fixed_departure(act):
    m = re.search(r'יציאה אחת ביום, (\d\d:\d\d)', act.get('notes', ''))
    return m.group(1) if m else None


def _hhmm(m):
    return f'{m // 60:02d}:{m % 60:02d}'


def suitable(t, act):
    """Stairs and diet: may this traveler take part?"""
    return (t['max_steps'] is None or act['steps'] <= t['max_steps']) \
        and not (t['dietary'] == 'vegetarian' and act['category'] == 'food' and not act['vegetarian_ok'])


def calendar(scn, dest, limits):
    """For every trip date, only activities that really fit: open that day, and possible
    between arrival and departure. Each comes with its earliest and latest start time."""
    ds, out = dates(scn), []
    first = min((v.tmin(w['first_day_earliest_start']) for w in limits.values()), default=0)
    last = max((v.tmin(w['last_day_latest_end']) for w in limits.values()), default=24 * 60)
    for d in ds:
        day, acts = v.dow(d), []
        for a in WORLD.acts.values():
            if a['city'] != dest or day not in a['days']:
                continue
            o, c = map(v.tmin, v.hours_for(a, day))
            early = max(o, first if d == ds[0] else 0, EARLIEST_START)
            late = (min(c, last) if d == ds[-1] else c) - a['duration_min']
            fixed = _fixed_departure(a)
            if fixed:
                if not early <= v.tmin(fixed) <= late:
                    continue
                early = late = v.tmin(fixed)
            if early > late:
                continue
            acts.append({'activity_id': a['id'], 'name': a['name'], 'category': a['category'], 'price_pp': a['price_pp'],
                         'earliest_start': _hhmm(early), 'latest_start': _hhmm(late), 'duration_min': a['duration_min'],
                         'suitable_for': [t['id'] for t in scn['travelers'] if suitable(t, a)],
                         'steps': a['steps'], 'quiet': a['quiet'], 'vegetarian_ok': a['vegetarian_ok'], 'notes': a['notes']})
        out.append({'date': d.isoformat(), 'weekday': WORLD.rules['days'][day], 'open_activities': acts})
    return out


def _too_loud(t, act):
    """A night out is not a suggestion for someone who asked for quiet."""
    return 'שקט' in t['wishes'] and 'חיי לילה' not in t['wishes'] and act['category'] == 'nightlife'


def loud_evenings(scn, plan):
    """Someone asked for quiet and was sent to a bar with everyone else."""
    out = []
    for day in plan['days']:
        for it in day.get('items', []):
            a = WORLD.acts.get(it.get('activity_id'))
            who = [t['name'] for t in scn['travelers'] if a and t['id'] in it['traveler_ids'] and _too_loud(t, a)]
            if who:
                out.append({'rule': 'quiet', 'owner': 'itinerary',
                            'detail': f'quiet: {", ".join(who)} ביקש/ה שקט ושובץ/ה לחיי לילה ({a["id"]}) ב-{day["date"]}'})
    return out


def empty_days(scn, plan, money):
    """Full days on which a traveler has nothing to do although something suitable and affordable is open."""
    left = scn['group_budget_ils'] - money['total']
    planned = {(day['date'], i) for day in plan['days'] for it in day.get('items', []) for i in it['traveler_ids']}
    out = []
    for d in calendar(scn, plan['destination'], windows(scn, plan['destination'], plan['transport']))[1:-1]:
        idle = []
        for t in scn['travelers']:
            if (d['date'], t['id']) in planned:
                continue
            own = left if t['personal_budget_ils'] is None else min(left, t['personal_budget_ils'] - money['per_traveler'][t['id']])
            if any(a['price_pp'] <= own and suitable(t, a) and not _too_loud(t, a) for a in d['open_activities']):
                idle.append(t['name'])
        if idle:
            out.append({'rule': 'empty_day', 'owner': 'itinerary',
                        'detail': f'empty_day: ב-{d["date"]} אין פעילות ל{", ל".join(idle)}, אף שפתוחה פעילות שמתאימה לתקציב ולמגבלות'})
    return out


def repeats(scn, plan):
    """The same activity again and again is legal, but it is not a good trip."""
    names, count = {t['id']: t['name'] for t in scn['travelers']}, {}
    for day in plan['days']:
        for it in day.get('items', []):
            for i in it['traveler_ids']:
                count.setdefault(it['activity_id'], {}).setdefault(i, []).append(day['date'])
    out = []
    for a, who in count.items():
        many = [names.get(i, i) for i, when in who.items() if len(when) > MAX_REPEATS]
        if many:
            out.append({'rule': 'repeat', 'owner': 'itinerary',
                        'detail': f'repeat: {a} מופיעה יותר מ-{MAX_REPEATS} פעמים אצל {", ".join(many)}'})
    return out


WISHES = {'טבע': 'nature', 'חיי לילה': 'nightlife'}


def missed_quiet(scn, plan, cap):
    """Someone asked for quiet and got a noisy hotel, although the whole group fits in a quiet one."""
    want = [t for t in scn['travelers'] if 'שקט' in t['wishes']]
    noisy = {i for lo in plan['lodging'] if not WORLD.hotels[lo['hotel_id']]['quiet'] for r in lo['rooms'] for i in r['traveler_ids']}
    if not any(t['id'] in noisy for t in want):
        return []
    for h in WORLD.hotels.values():
        if h['city'] == plan['destination'] and h['quiet']:
            other = check(scn, dict(plan, days=[], lodging=[dict(lo, hotel_id=h['id']) for lo in plan['lodging']]))
            if not other['violations'] and (cap is None or other['cost']['total'] <= cap):
                return [{'rule': 'quiet', 'owner': 'logistics',
                         'detail': f'quiet: {t["name"]} ביקש/ה שקט ושובץ/ה במלון לא שקט, אף ש-{h["id"]} שקט ונכנס בתקציב'} for t in want if t['id'] in noisy]
    return []


def missed_wishes(scn, plan, money):
    """A wish with nothing planned for it, although something suitable and affordable is open."""
    done, out = {}, []
    for day in plan['days']:
        for it in day.get('items', []):
            for i in it['traveler_ids']:
                done.setdefault(i, set()).add(WORLD.acts.get(it['activity_id'], {}).get('category'))
    cal = calendar(scn, plan['destination'], windows(scn, plan['destination'], plan['transport']))
    left = scn['group_budget_ils'] - money['total']
    for t in scn['travelers']:
        own = left if t['personal_budget_ils'] is None else min(left, t['personal_budget_ils'] - money['per_traveler'][t['id']])
        for w in t['wishes']:
            fits = {a['activity_id'] for d in cal for a in d['open_activities'] if a['category'] == WISHES.get(w)
                    and a['price_pp'] <= own and (t['max_steps'] is None or a['steps'] <= t['max_steps'])}
            if w in WISHES and WISHES[w] not in done.get(t['id'], set()) and fits:
                out.append({'rule': 'wish', 'owner': 'itinerary',
                            'detail': f'wish: {t["name"]} רוצה {w} ואין לזה פעילות, אף שאפשר לשלב: {", ".join(sorted(fits))}'})
    return out


def weak_tradeoffs(tradeoffs):
    return [{'rule': 'tradeoffs', 'owner': 'itinerary', 'detail': f'tradeoffs: {p}'} for p in language_problems(tradeoffs)]


def overspend(scn, plan, money):
    """Exact sums for a plan that is over budget, so the itinerary agent does not have to add up."""
    each = [{'date': day['date'], 'activity_id': it['activity_id'], 'participants': len(it['traveler_ids']),
             'price_pp': WORLD.acts[it['activity_id']]['price_pp'],
             'total_ils': WORLD.acts[it['activity_id']]['price_pp'] * len(it['traveler_ids'])}
            for day in plan['days'] for it in day.get('items', []) if it.get('activity_id') in WORLD.acts]
    over = []
    for t in scn['travelers']:
        cap, cost = t['personal_budget_ils'], money['per_traveler'][t['id']]
        if cap is not None and cost > cap:
            own = [{'date': day['date'], 'activity_id': it['activity_id'], 'price_pp': WORLD.acts[it['activity_id']]['price_pp'],
                    'keep_for': [i for i in it['traveler_ids'] if i != t['id']]}
                   for day in plan['days'] for it in day.get('items', []) if t['id'] in it['traveler_ids'] and it.get('activity_id') in WORLD.acts]
            spent = sum(x['price_pp'] for x in own)
            over.append({'traveler_id': t['id'], 'must_cut_ils': cost - cap, 'activities_cost_now_ils': spent,
                         'activities_cost_allowed_ils': spent - (cost - cap), 'own_activities': sorted(own, key=lambda x: -x['price_pp'])})
    return {'group_must_cut_ils': max(0, money['total'] - scn['group_budget_ils']), 'travelers_over_budget': over,
            'cost_of_each_activity': sorted(each, key=lambda x: -x['total_ils'])}


def wish_notes(scn, plan):
    """Unmet wishes. Never a veto, but each one must appear in tradeoffs."""
    return v.soft_checks(WORLD, scn, plan)
