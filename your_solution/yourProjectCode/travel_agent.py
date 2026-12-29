#!/usr/bin/env python3
"""Stage 4: the travel agent (orchestrator). Runs the whole team with no manual steps.

    python3 your_solution/yourProjectCode/travel_agent.py s2     # one scenario
    python3 your_solution/yourProjectCode/travel_agent.py        # all four

Every message between agents passes through here and is written to the trace.
"""
import copy, json, math, sys
import agents, history, tools
from llm import load_env, model_name

MAX_ROUNDS = 3
OUT = tools.REPO / 'your_solution' / 'outputs'
NAMES = {k: d['name'] for k, d in tools.WORLD.rules['destinations'].items()}


class Stuck(Exception):
    """The agents still disagree after MAX_ROUNDS. The team stops and asks Noa instead of arguing on."""
    def __init__(self, label, problems):
        super().__init__(label)
        self.label = label
        self.problems = [p.split(': ', 1)[-1] for p in problems]


class Trace(list):
    def log(self, agent, action, summary, round_=1):
        self.append({'step': len(self) + 1, 'agent': agent, 'action': action, 'summary': summary, 'round': round_})
        print(f'  [{round_}] {agent:<12} {action:<8} {summary}')


def ceiling(scn, screening):
    """Budget first: how much may be spent before activities, so that 30% of the slack is left for them."""
    low = screening['min_total_before_activities']
    return round(low + 0.7 * (scn['group_budget_ils'] - low))


def negotiate(scn, trace, label, agent, propose, build, cap=None):
    """Propose -> review -> back for a fix, at most MAX_ROUNDS. Returns (proposal, review), or raises Stuck."""
    previous = fixes = legal = None
    for n in range(1, MAX_ROUNDS + 1):
        proposal = propose(previous, fixes)
        trace.log(agent, 'propose' if n == 1 else 'revise', f'{label}: {proposal["reason"]}', n)
        review = agents.reviewer(scn, build(proposal), cap, last_round=n == MAX_ROUNDS)
        if review['verdict'] == 'approve':
            trace.log('reviewer', 'approve', f'{label}: כל האילוצים מתקיימים, עלות עד כה {review["cost"]["total"]} ₪'
                      + (f'. הערות: {"; ".join(review["wish_notes"])}' if n == MAX_ROUNDS and review['wish_notes'] else ''), n)
            return proposal, review
        trace.log('reviewer', 'veto', f'{label}: ' + '; '.join(x['detail'] for x in review['violations']), n)
        if review['legal']:
            legal = (n, proposal)
        if n < MAX_ROUNDS:
            trace.log('travel_agent', 'revise', f'{label}: מחזיר לתיקון אל {agent}', n + 1)
        previous = {k: x for k, x in proposal.items() if k != 'reason'}
        # the code's own violations travel with the model's wording, so nothing can be dropped on the way
        fixes = {'violations': [x['detail'] for x in review['violations']], 'instructions': review['fixes'], 'overspend': review['overspend']}
    if legal:  # a later fix broke a rule: go back to the last proposal that met every hard rule
        n, proposal = legal
        trace.log('travel_agent', 'approve', f'{label}: חוזר להצעה מסבב {n}, שעמדה בכל האילוצים הקשיחים. מה שנשאר חלש ייכתב בוויתורים', MAX_ROUNDS)
        return proposal, agents.reviewer(scn, build(proposal), cap, last_round=True)
    raise Stuck(label, [x['detail'] for x in review['violations']])


def make_plan(scn, dest, trace, label):
    """Logistics first, because the itinerary depends on arrival times and on the money left."""
    ids = [t['id'] for t in scn['travelers']]
    screening = tools.screen(scn, dest)
    cap = ceiling(scn, screening)
    money = tools.WORLD.rules['destinations'][dest]
    fixed = len(ids) * (money['local_transport_pp_per_day'] * len(tools.dates(scn))
                        + sum(tools.WORLD.rules['documents'][d]['fee_pp_ils'] for d in money['documents']))
    trace.log('travel_agent', 'propose', f'{label}: מסגרת של {cap} ₪ לפני פעילויות, מתוך {scn["group_budget_ils"]} ₪')
    frame = {'destination': dest, 'traveler_ids': ids, 'documents': tools.documents(dest, ids)}
    got = negotiate(scn, trace, f'{label}, תחבורה ולינה', 'logistics',
                    lambda prev, fix: agents.logistics(scn, dest, cap - fixed, prev, fix),
                    lambda p: dict(frame, transport=p['transport'], lodging=p['lodging'], days=[]), cap)
    base = {'transport': got[0]['transport'], 'lodging': got[0]['lodging']}
    logistics_reason = got[0]['reason']
    got = negotiate(scn, trace, f'{label}, מסלול', 'itinerary',
                    lambda prev, fix: agents.itinerary(scn, dest, base, prev, fix),
                    lambda p: dict(frame, **base, days=p['days'], tradeoffs=p['tradeoffs']))
    proposal, review = got
    plan = dict(frame, **base, days=proposal['days'],
                budget={'total': review['cost']['total'], 'by_category': review['cost']['by_category']},
                tradeoffs=proposal['tradeoffs'])
    if review['wish_notes']:
        plan['tradeoffs'] = agents.travel_agent('explain_tradeoffs', {
            'notes': review['wish_notes'], 'itinerary_tradeoffs': proposal['tradeoffs'], 'logistics_reason': logistics_reason,
            'days': plan['days'], 'activities_done': sorted({tools.WORLD.acts[i['activity_id']]['name'] for d in plan['days'] for i in d['items']}),
            'hotels': [tools.WORLD.hotels[x['hotel_id']] for x in base['lodging']],
            'travelers': [{k: t[k] for k in ('id', 'name', 'wishes')} for t in scn['travelers']]}, ['tradeoffs'])['tradeoffs']
    return plan


def relaxations(scn, screenings):
    """For each blocked destination: the smallest change that would make it possible. All by code."""
    options = []
    for s in screenings:
        dest, new, relaxes, what = s['destination'], copy.deepcopy(scn), [], []
        kinds = {b['constraint'] for b in s['blocked_by']}
        if kinds - {'abroad_only', 'passport', 'budget'}:
            continue
        if 'abroad_only' in kinds:
            new['abroad_only'] = False
            relaxes.append('abroad_only')
            what.append('היעד אינו בחו"ל')
        if 'passport' in kinds:  # never "ignore the passport": that traveler would be refused at the border
            out = [t for t in new['travelers'] if any(b['constraint'] == 'passport' for b in tools.screen(scn, dest, [t['id']])['blocked_by'])]
            new['travelers'] = [t for t in new['travelers'] if t not in out]
            relaxes.append('everyone_travels')
            what.append('נוסעים בלי ' + ' ו'.join(t['name'] for t in out))
        if not new['travelers']:
            continue
        again = tools.screen(new, dest)
        if any(b['constraint'] == 'budget' for b in again['blocked_by']):
            need = math.ceil(again['min_total_before_activities'] * 1.1 / 500) * 500
            new['group_budget_ils'] = max(need, new['group_budget_ils'])
            for t in new['travelers']:
                low = again['min_personal_cost'].get(t['id'])
                if low and low > t['personal_budget_ils']:
                    t['personal_budget_ils'] = math.ceil(low * 1.1 / 100) * 100
            relaxes.append('budget')
            what.append('חורגים מהתקציב')
        if tools.screen(new, dest)['possible']:
            options.append({'destination': dest, 'scenario': new, 'relaxes': relaxes, 'what': ', '.join(what)})
    return sorted(options, key=lambda o: len(o['relaxes']))


def vetoes(trace):
    return [f'סבב {e["round"]}, פסילה: {e["summary"]}' for e in trace if e['action'] == 'veto']


def ask_noa(scn, trace, stuck, other=()):
    """After 3 rounds without agreement: one question to Noa, saved next to the plans. Not "infeasible"."""
    options = ['לנסות שוב מההתחלה'] + [f'לעבור ל{NAMES[d]}' for d in other] + ['לשנות את אחד האילוצים']
    question = (f'{stuck.label}: אחרי {MAX_ROUNDS} סבבים הצוות לא הגיע לתוכנית תקינה. '
                f'מה שעוד לא הסתדר: {"; ".join(stuck.problems)}. האם {", ".join(options[:-1])} או {options[-1]}?')
    trace.log('travel_agent', 'escalate', f'עוצרים ושואלים את נועה: {question}', MAX_ROUNDS)
    return {'scenario_id': scn['scenario_id'], 'status': 'needs_human', 'unresolved': stuck.problems,
            'question_for_human': question, 'trace': list(trace)}


def run(sid, trace):
    scn = tools.scenario(sid)
    print(f'\n=== {scn["title"]} ({sid}, {model_name()}) ===')
    trace.log('travel_agent', 'propose', f'פותח משימה: {len(scn["travelers"])} מטיילים, תקציב {scn["group_budget_ils"]} ₪. קודם בודקים את כל היעדים')
    screenings = agents.reviewer_screen(scn)
    for s in screenings:
        if s['possible']:
            trace.log('reviewer', 'approve', f'{s["name"]} אפשרית: מינימום {s["min_total_before_activities"]} ₪ לפני פעילויות')
        else:
            trace.log('reviewer', 'veto', f'{NAMES[s["destination"]]} נפסלת: ' + '; '.join(b['reason'] for b in s['blocked_by']))
    possible = [s for s in screenings if s['possible']]
    result = feasible(scn, trace, possible) if possible else infeasible(scn, trace, screenings)
    OUT.mkdir(parents=True, exist_ok=True)
    question_file = OUT / f'needs_human_{sid}.json'
    history.keep(question_file)  # an older question is answered or replaced by this run
    if result['status'] == 'needs_human':
        # Not the same as "impossible", so it is never written as infeasible, and an earlier valid plan stays.
        question_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'  ? The team stopped and has a question for Noa: {question_file.name}')
        history.record(f'כל הצוות: {sid}, {model_name()}', False, vetoes(trace) + [f'נעצר ופנה לנועה: {result["question_for_human"]}'])
        return False
    for name, data in ((f'trip_plan_{sid}', result), (f'trace_{sid}', list(trace))):
        history.keep(OUT / f'{name}.json')
        (OUT / f'{name}.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    fails, warns = tools.v.check_trip_plan(tools.WORLD, scn, copy.deepcopy(result))
    more = tools.v.check_trace(trace, scn, result['status'])
    print(f'  RESULT {sid}: {result["status"]}, ' + (f'{NAMES[result["destination"]]}, {result["budget"]["total"]} ₪' if possible else f'{len(result["alternatives"])} alternatives'))
    for x in fails + more[0]:
        print('  ✗', x)
    for x in warns + more[1]:
        print('  !', x)
    print('  ✓ passes the quest checker' if not fails + more[0] else '  ✗ does not pass the quest checker')
    history.record(f'כל הצוות: {sid}, {result["status"]}, {model_name()}', not fails + more[0], vetoes(trace) + fails + more[0])
    return not fails + more[0]


def feasible(scn, trace, possible):
    order = [s['destination'] for s in possible]
    if len(order) > 1:
        pick = agents.travel_agent('choose_destination', {
            'possible_destinations': [dict(s, meets_all_constraints=True, activities=[{k: a[k] for k in ('name', 'category', 'price_pp', 'steps', 'quiet', 'vegetarian_ok')}
                                                          for a in tools.WORLD.acts.values() if a['city'] == s['destination']],
                                           hotels=[h for h in tools.WORLD.hotels.values() if h['city'] == s['destination']]) for s in possible],
            'group_budget_ils': scn['group_budget_ils'],
            'travelers': scn['travelers']}, ['destination', 'reason'])
        if pick['destination'] in order:
            order.sort(key=lambda d: d != pick['destination'])
            trace.log('travel_agent', 'propose', f'בוחר ב{NAMES[order[0]]}: {pick["reason"]}')
    else:
        trace.log('travel_agent', 'propose', f'{NAMES[order[0]]} היא היעד היחיד שעומד בכל האילוצים')
    dest = order[0]
    try:
        plan = make_plan(scn, dest, trace, NAMES[dest])
    except Stuck as stuck:  # changing destination is Noa's decision, not the team's
        return ask_noa(scn, trace, stuck, order[1:])
    trace.log('travel_agent', 'approve', f'התוכנית מוכנה: {NAMES[dest]}, {plan["budget"]["total"]} ₪ מתוך {scn["group_budget_ils"]} ₪')
    return dict({'scenario_id': scn['scenario_id'], 'status': 'feasible'}, **plan)


def infeasible(scn, trace, screenings):
    violated = [f'{NAMES[s["destination"]]}: ' + '; '.join(b['reason'] for b in s['blocked_by']) for s in screenings]
    alts, brief, failed = [], [], None
    for o in relaxations(scn, screenings):
        name = NAMES[o['destination']]
        trace.log('travel_agent', 'propose', f'חלופה: {name}, {o["what"]}')
        try:
            plan = make_plan(o['scenario'], o['destination'], trace, f'חלופה {name}')
        except Stuck as stuck:  # this option is dropped; the others can still go to Noa
            failed = stuck
            trace.log('travel_agent', 'escalate', f'{stuck.label}: אין הסכמה אחרי {MAX_ROUNDS} סבבים, והחלופה לא תוצג. מה שעוד לא הסתדר: {"; ".join(stuck.problems)}', MAX_ROUNDS)
            continue
        alts.append(dict({'relaxes': o['relaxes']}, **plan))
        brief.append({'destination': name, 'gives_up': o['what'], 'total_ils': plan['budget']['total'],
                      'over_group_budget_ils': max(0, plan['budget']['total'] - scn['group_budget_ils'])})
    if len(alts) < 2:
        return ask_noa(scn, trace, failed or Stuck('חלופות', ['נמצאו פחות משתי חלופות אפשריות']))
    question = agents.travel_agent('ask_human', {'violated_constraints': violated, 'alternatives': brief,
                                                 'group_budget_ils': scn['group_budget_ils']}, ['question_for_human'])['question_for_human']
    trace.log('travel_agent', 'escalate', f'אי אפשר לעמוד בכל האילוצים. שואל את נועה: {question}')
    return {'scenario_id': scn['scenario_id'], 'status': 'infeasible', 'violated_constraints': violated,
            'question_for_human': question, 'alternatives': alts}


if __name__ == '__main__':
    load_env()
    print('Trip Quest team, version 9')
    ids = sys.argv[1:] or ['s1', 's2', 's3', 's4']
    if set(ids) - {'s1', 's2', 's3', 's4'}:
        sys.exit('Choose from: s1 s2 s3 s4')
    good = 0
    for sid in ids:
        for attempt in (1, 2):  # one fresh start, only after a technical failure
            crashed = False
            trace = Trace()
            try:
                ok = run(sid, trace)
            except (RuntimeError, KeyError, TypeError) as e:
                ok, crashed = False, True
                print(f'  ✗ {sid} stopped: {type(e).__name__}: {e}. No plan was saved.')
                history.record(f'כל הצוות: {sid}, {model_name()}', False, vetoes(trace) + [f'{type(e).__name__}: {e}'])
            if ok:
                good += 1
            if not crashed:  # a plan, or a question for Noa: either way the team is done
                break
            if attempt == 1:
                print(f'  Starting {sid} again from the beginning')
    print(f'\n{good} of {len(ids)} passed.')
