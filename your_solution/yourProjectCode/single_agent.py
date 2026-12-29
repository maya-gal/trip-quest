#!/usr/bin/env python3
"""Stage 1: one agent, one model call per run, no tools and no correction loop.

    python3 your_solution/yourProjectCode/single_agent.py            # s2 and s3
    python3 your_solution/yourProjectCode/single_agent.py --runs 2   # twice each
    python3 your_solution/yourProjectCode/single_agent.py --list-models

Raw model output is saved unedited, so the failure log can quote it.
"""
import argparse, json, os, ssl, sys, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GIVEN = REPO / 'instructions_and_data'
OUT = REPO / 'your_solution' / 'stage1-single-agent' / 'runs'
API = os.environ.get('GEMINI_BASE_URL', 'https://generativelanguage.googleapis.com/v1beta')

sys.path.insert(0, str(GIVEN / 'selfValidationTool'))
import validate  # the quest's own checker, used only AFTER the agent has answered


def read(path):
    return Path(path).read_text(encoding='utf-8')


def load_env():
    f = HERE / '.env'
    if f.exists():
        for line in read(f).splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))
    if not os.environ.get('GEMINI_API_KEY'):
        sys.exit('Missing GEMINI_API_KEY. Copy .env.example to .env and put your key there.')


def request(path, body=None, tries=5):
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and os.path.exists('/etc/ssl/cert.pem'):  # python.org builds on Mac
        ctx.load_verify_locations('/etc/ssl/cert.pem')
    for n in range(tries):
        req = urllib.request.Request(
            f'{API}/{path}', data=json.dumps(body).encode() if body else None,
            headers={'Content-Type': 'application/json', 'x-goog-api-key': os.environ['GEMINI_API_KEY']})
        try:
            with urllib.request.urlopen(req, timeout=300, context=ctx) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            msg = e.read().decode('utf-8', 'replace')[:600]
            if e.code in (429, 500, 503) and n < tries - 1:
                wait = 15 * (n + 1)
                print(f'  HTTP {e.code}, retrying in {wait}s')
                time.sleep(wait)
                continue
            hint = '\nTry --list-models and set GEMINI_MODEL in .env.' if e.code == 404 else ''
            sys.exit(f'Gemini error {e.code}: {msg}{hint}')
        except urllib.error.URLError as e:
            sys.exit(f'Connection failed: {e.reason}')


def build_input(sid):
    parts = [('SCENARIO', GIVEN / 'scenarios' / f'{sid}.json')]
    parts += [(n.upper(), GIVEN / 'data' / f'{n}.json') for n in ('rules', 'transport', 'hotels', 'activities')]
    parts += [('OUTPUT SCHEMA', GIVEN / 'output-format' / 'trip_plan.schema.json'),
              ('OUTPUT EXAMPLE (a different scenario)', GIVEN / 'output-format' / 'example_trip_plan.json')]
    return '\n\n'.join(f'## {name}\n{read(p)}' for name, p in parts)


def run(sid, model, n):
    print(f'\n=== {sid}, run {n} ({model}) ===')
    res = request(f'models/{model}:generateContent', {
        'systemInstruction': {'parts': [{'text': read(HERE / 'prompts' / 'single_agent.txt')}]},
        'contents': [{'role': 'user', 'parts': [{'text': build_input(sid)}]}],
        'generationConfig': {'responseMimeType': 'application/json'}})
    cand = (res.get('candidates') or [{}])[0]
    text = ''.join(p.get('text', '') for p in cand.get('content', {}).get('parts', []) if not p.get('thought'))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{sid}_run{n}_raw.txt').write_text(text, encoding='utf-8')
    status, computed, claimed = None, None, None
    try:
        plan = json.loads(text)
        status, claimed = plan.get('status'), (plan.get('budget') or {}).get('total')
        scn = validate.load(GIVEN / 'scenarios' / f'{sid}.json')
        fails, warns = validate.check_trip_plan(validate.World(str(GIVEN / 'data')), scn, plan)
        computed = plan.get('_computed')
    except Exception as e:  # malformed output is itself a finding
        fails, warns = [f'output could not be checked: {type(e).__name__}: {e} (finish: {cand.get("finishReason")})'], []
    report = dict(scenario=sid, run=n, model=model, status=status, claimed_total=claimed,
                  computed=computed, fails=fails, warnings=warns)
    (OUT / f'{sid}_run{n}_check.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'  status: {status} | claimed total: {claimed} | real total: {computed and computed["total"]}')
    for x in fails:
        print('  ✗', x)
    for x in warns:
        print('  !', x)
    if not fails:
        print('  ✓ no hard failure in this run')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenarios', nargs='*', default=['s2', 's3'])
    ap.add_argument('--runs', type=int, default=1)
    ap.add_argument('--list-models', action='store_true')
    a = ap.parse_args()
    load_env()
    if a.list_models:
        for m in request('models?pageSize=200').get('models', []):
            if 'generateContent' in m.get('supportedGenerationMethods', []):
                print(m['name'].split('/')[-1])
        return
    model = os.environ.get('GEMINI_MODEL') or 'gemini-3.5-flash-lite'
    for sid in a.scenarios:
        done = len(list(OUT.glob(f'{sid}_run*_raw.txt')))  # never overwrite evidence
        for n in range(done + 1, done + a.runs + 1):
            run(sid, model, n)
    print(f'\nSaved in {OUT.relative_to(REPO)}')


if __name__ == '__main__':
    main()
