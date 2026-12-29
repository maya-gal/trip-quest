"""The three specialist agents. Each one sees only the data its role allows."""
import tools
from llm import ask


def _people(scn, *keys):
    return [{k: t[k] for k in ('id', 'name') + keys} for t in scn['travelers']]


def logistics(scn, dest, lodging_transport_cap=None, previous=None, fixes=None):
    ds = tools.dates(scn)
    return ask('logistics', {
        'destination': dest, 'start_date': ds[0].isoformat(), 'end_date': ds[-1].isoformat(), 'nights': len(ds) - 1,
        'group_budget_ils': scn['group_budget_ils'],
        'max_transport_plus_lodging_ils': lodging_transport_cap,
        'travelers': _people(scn, 'max_steps', 'personal_budget_ils', 'wishes'),
        'transport_options': tools.transport_options(scn, dest),
        'hotel_options': [h for h in tools.WORLD.hotels.values() if h['city'] == dest],
        'previous_proposal': previous, 'fixes_required': fixes}, ['transport', 'lodging', 'reason'])


def itinerary(scn, dest, base, previous=None, fixes=None):
    """base: an approved transport + lodging proposal."""
    ids = [t['id'] for t in scn['travelers']]
    money = tools.check(scn, {'destination': dest, 'transport': base['transport'], 'lodging': base['lodging'],
                              'documents': tools.documents(dest, ids), 'days': []})['cost']
    left = scn['group_budget_ils'] - money['total']
    limits = tools.windows(scn, dest, base['transport'])
    return ask('itinerary', {
        'destination': dest,
        'activities_budget_group_ils': left,
        'average_per_traveler_ils': left // len(ids),
        'activities_budget_personal_ils': {t['id']: t['personal_budget_ils'] - money['per_traveler'][t['id']]
                                           for t in scn['travelers'] if t['personal_budget_ils'] is not None},
        'travelers': _people(scn, 'max_steps', 'dietary', 'wishes'),
        'time_limits': limits,
        'calendar': tools.calendar(scn, dest, limits),
        'previous_proposal': previous, 'fixes_required': fixes}, ['days', 'tradeoffs', 'reason'])


def reviewer_screen(scn):
    """Screens every allowed destination. Pure code: there is nothing here to interpret."""
    return [tools.screen(scn, d) for d in scn['destinations_allowed']]


def reviewer(scn, plan, cap=None, last_round=False):
    """Code decides approve or veto. The model only turns violations into fix instructions.

    Hard rules always veto. Quality problems (an empty day, the same activity over and over) are
    worth a correction round, but in the last round they do not block a legal plan: they become notes.
    cap: the travel agent's ceiling for the cost before activities (logistics proposals only).
    """
    found = tools.check(scn, plan)
    hard, quality, money = found['violations'], [], found['cost']
    if not hard and cap is not None and money['total'] > cap:
        hard = [{'rule': 'envelope', 'owner': 'logistics',
                 'detail': f'envelope: העלות לפני פעילויות {money["total"]} ₪, והמסגרת שקבע סוכן הנסיעות {cap} ₪'}]
    if money:
        try:
            quality = tools.missed_quiet(scn, plan, cap) if not plan.get('days') else tools.empty_days(scn, plan, money) + tools.repeats(scn, plan) + tools.missed_wishes(scn, plan, money) + tools.loud_evenings(scn, plan) + tools.weak_tradeoffs(plan.get('tradeoffs', []))
        except (KeyError, TypeError, AttributeError):
            pass  # a malformed plan already has hard violations
    bad = hard + ([] if last_round else quality)
    result = {'verdict': 'veto' if bad else 'approve', 'legal': not hard, 'violations': bad, 'cost': money,
              'overspend': tools.overspend(scn, plan, money) if plan.get('days') and any(x['rule'] == 'budget' for x in bad) else None,
              'wish_notes': tools.wish_notes(scn, plan) + [q['detail'] for q in quality] if not bad else [], 'fixes': []}
    if bad:
        out = ask('reviewer', {'violations': bad, 'plan': plan,
                               'travelers': _people(scn, 'max_steps', 'dietary', 'personal_budget_ils'),
                               'group_budget_ils': scn['group_budget_ils']}, ['fixes'])
        result['fixes'] = out['fixes']
    return result


def travel_agent(task, data, required):
    """The travel agent's own judgment calls. Order, rounds and stopping are in travel_agent.py."""
    return ask('travel_agent', dict(data, task=task), required)
