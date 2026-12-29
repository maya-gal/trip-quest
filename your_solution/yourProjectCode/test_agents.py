#!/usr/bin/env python3
"""Stage 3: run each specialist agent alone on a fixed input (3 model calls).

    python3 your_solution/yourProjectCode/test_agents.py              # all three
    python3 your_solution/yourProjectCode/test_agents.py itinerary    # just one
"""
import json, sys
import agents, history, tools
from llm import load_env, model_name

OUT = tools.REPO / 'your_solution' / 'stage3-agents'
ALL = ['noa', 'dana', 'itai', 'ran', 'yael']
BASE = {'transport': [{'transport_id': 'T-ETH-B1', 'date': '2027-03-11', 'traveler_ids': ALL},
                      {'transport_id': 'T-ETH-R1', 'date': '2027-03-15', 'traveler_ids': ALL}],
        'lodging': [{'hotel_id': 'H-ETH-1', 'check_in': '2027-03-11', 'check_out': '2027-03-15', 'rooms': [
            {'room_type': 'double', 'traveler_ids': ['noa', 'dana']},
            {'room_type': 'double', 'traveler_ids': ['itai', 'ran']},
            {'room_type': 'single', 'traveler_ids': ['yael']}]}]}
item = lambda a, s, e, who: {'activity_id': a, 'start': s, 'end': e, 'traveler_ids': who}
# A plan with 5 planted mistakes: steps, meat for a vegetarian, closed on Shabbat, fixed departure, invented id
BAD = dict(BASE, destination='ETH', documents=[], days=[
    {'date': '2027-03-12', 'items': [item('A-ETH-03', '09:00', '11:00', ['noa', 'dana']),
                                     item('A-ETH-09', '18:00', '19:30', ['itai', 'yael'])]},
    {'date': '2027-03-13', 'items': [item('A-ETH-06', '12:00', '13:30', ALL)]},
    {'date': '2027-03-14', 'items': [item('A-ETH-02', '10:00', '15:00', ['ran']),
                                     item('A-ETH-77', '16:00', '17:00', ['noa'])]}])
PLANTED = ['A-ETH-03', 'A-ETH-09', 'A-ETH-06', 'A-ETH-02', 'A-ETH-77']


def save(agent, given, output, problems):
    d = OUT / agent
    d.mkdir(parents=True, exist_ok=True)
    for name, data in (('test_input', given), ('test_output', output)):
        history.keep(d / f'{name}.json')
        (d / f'{name}.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'  {"✗ found problems" if problems else "✓ passed"}')
    for p in problems:
        print('    ✗', p)
    history.record(f'בדיקת סוכן: {agent}, {model_name()}', not problems, problems)


def test_logistics():
    s = tools.scenario('s2')
    out = agents.logistics(s, 'ETH')
    r = tools.check(s, dict(out, destination='ETH', documents=[], days=[]))
    if r['cost']:
        print(f'  cost before activities: {r["cost"]["total"]} of {s["group_budget_ils"]}')
    save('logistics', {'scenario_id': 's2', 'destination': 'ETH'}, out, [x['detail'] for x in r['violations']])


def test_itinerary():
    s = tools.scenario('s2')
    out = agents.itinerary(s, 'ETH', BASE)
    plan = dict(BASE, destination='ETH', documents=[], days=out['days'])
    r = tools.check(s, plan)
    if r['cost']:
        print(f'  total cost: {r["cost"]["total"]} of {s["group_budget_ils"]}')
    if not r['violations']:
        for n in tools.wish_notes(s, plan):
            print('    !', n)
    save('itinerary', {'scenario_id': 's2', 'destination': 'ETH', 'approved_logistics': BASE}, out,
         [x['detail'] for x in r['violations']])


def test_reviewer():
    s2, s3 = tools.scenario('s2'), tools.scenario('s3')
    screening = agents.reviewer_screen(s3)
    for d in screening:
        print(f'  s3 {d["destination"]}: {"possible" if d["possible"] else "blocked: " + "; ".join(b["reason"] for b in d["blocked_by"])}')
    review = agents.reviewer(s2, BAD)
    text = json.dumps(review['fixes'], ensure_ascii=False)
    problems = [] if review['verdict'] == 'veto' else ['the bad plan was approved']
    problems += [f'no fix instruction mentions {a}' for a in PLANTED if a not in text]
    problems += [f'unknown owner in fixes: {f.get("owner")}' for f in review['fixes'] if f.get('owner') not in ('itinerary', 'logistics', 'travel_agent')]
    print(f'  verdict on the bad plan: {review["verdict"]}, {len(review["violations"])} violations found')
    save('reviewer', {'screen_scenario': 's3', 'review_scenario': 's2', 'plan_with_planted_mistakes': BAD},
         {'screening': screening, 'review': review}, problems)


if __name__ == '__main__':
    load_env()
    tests = {'logistics': test_logistics, 'itinerary': test_itinerary, 'reviewer': test_reviewer}
    chosen = sys.argv[1:] or list(tests)
    if set(chosen) - set(tests):
        sys.exit(f'Choose from: {", ".join(tests)}')
    for name in chosen:
        print(f'\n=== {name} ({model_name()}) ===')
        try:
            tests[name]()
        except RuntimeError as e:
            print('  ✗', e)
            history.record(f'בדיקת סוכן: {name}, {model_name()}', False, [str(e)])
    print(f'\nSaved in {OUT.relative_to(tools.REPO)}')
