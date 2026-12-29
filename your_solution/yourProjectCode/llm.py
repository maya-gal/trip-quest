"""Gemini client: standard library only, no installs."""
import http.client, json, os, re, ssl, sys, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = os.environ.get('GEMINI_BASE_URL', 'https://generativelanguage.googleapis.com/v1beta')


def load_env():
    f = HERE / '.env'
    if f.exists():
        for line in f.read_text(encoding='utf-8').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))
    if not os.environ.get('GEMINI_API_KEY'):
        sys.exit('Missing GEMINI_API_KEY. Copy .env.example to .env and put your key there.')


def _models():
    first = os.environ.get('GEMINI_MODEL') or 'gemini-3.5-flash-lite'
    spare = os.environ.get('GEMINI_FALLBACKS', 'gemini-3.1-flash-lite,gemini-3.8-flash')
    return [first] + [m.strip() for m in spare.split(',') if m.strip() and m.strip() != first]


_active = 0  # position in _models(); moves on when a model is overloaded


def model_name():
    return _models()[_active]


def _post(body):
    """Two tries per model, then on to the next one. After the last model, wait and start over once."""
    global _active
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and os.path.exists('/etc/ssl/cert.pem'):  # python.org builds on Mac
        ctx.load_verify_locations('/etc/ssl/cert.pem')
    pause, last = float(os.environ.get('RETRY_SECONDS', 10)), ''
    for attempt in range(4 * len(_models())):
        req = urllib.request.Request(
            f'{API}/models/{model_name()}:generateContent', data=json.dumps(body).encode(),
            headers={'Content-Type': 'application/json', 'x-goog-api-key': os.environ['GEMINI_API_KEY']})
        try:
            with urllib.request.urlopen(req, timeout=float(os.environ.get('TIMEOUT_SECONDS', 90)), context=ctx) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = f'{e.code}: ' + e.read().decode('utf-8', 'replace')[:600]
            if e.code not in (404, 429, 500, 503):
                raise RuntimeError(f'Gemini error {last}')
            if e.code != 404 and attempt % 2 == 0:
                print(f'    {model_name()} is busy (HTTP {e.code}), retrying in {pause:.0f}s')
                time.sleep(pause)
                continue
        except (OSError, http.client.HTTPException, ValueError) as e:  # timeouts, dropped connections, cut-off answers
            last = f'connection problem: {type(e).__name__}: {e}'
            if attempt % 2 == 0:
                print(f'    {model_name()} did not answer ({type(e).__name__}), trying again')
                time.sleep(pause)
                continue
        _active = (_active + 1) % len(_models())
        print(f'    Switching to {model_name()}')
        if _active == 0:
            time.sleep(3 * pause)
    raise RuntimeError(f'All models are unavailable right now. Last answer: {last}')


TEXT_KEYS = ('reason', 'issue', 'decision', 'problem', 'must_satisfy', 'question_for_human')


def language_problems(value, key=None):
    """Noa reads Hebrew. Finds English sentences, stray foreign letters, and stairs called 'paces'."""
    if isinstance(value, dict):
        return [p for k, x in value.items() for p in language_problems(x, k)]
    if isinstance(value, list):
        return [p for x in value for p in language_problems(x, key)]
    if not isinstance(value, str) or key not in TEXT_KEYS:
        return []
    out = []
    if re.search(r'[a-z]{3,}', value) or not re.search('[א-ת]', value):
        out.append(f'לא כתוב כולו בעברית: "{value[:80]}"')
    if re.search(r'[\u0400-\u04FF\u0600-\u06FF]', value):
        out.append(f'יש אותיות משפה אחרת: "{value[:80]}"')
    if re.search(r'צעדים|הצעידה', value):
        out.append(f'steps הן מדרגות, לא צעדים: "{value[:80]}"')
    return out


def ask(agent, payload, required):
    """Run one agent: its prompt + a JSON payload in, a JSON object with the required keys out."""
    system = (HERE / 'prompts' / f'{agent}.txt').read_text(encoding='utf-8')
    problem, usable = '', None
    for _ in range(3):  # retries for malformed output or wrong language
        res = _post({
            'systemInstruction': {'parts': [{'text': system}]},
            'contents': [{'role': 'user', 'parts': [{'text': json.dumps(payload, ensure_ascii=False) + problem}]}],
            'generationConfig': {'responseMimeType': 'application/json'}})
        cand = (res.get('candidates') or [{}])[0]
        text = ''.join(p.get('text', '') for p in cand.get('content', {}).get('parts', []) if not p.get('thought'))
        try:
            out = json.loads(text)
            missing = [k for k in required if k not in out]
            if not missing:
                usable = out
                wrong = language_problems(out)
                if not wrong:
                    return out
                problem = '\n\nתקן רק את הניסוח בתשובה הקודמת והחזר את כל ה-JSON. ' + '; '.join(wrong[:5]) + '\nהתשובה הקודמת: ' + text
                continue
            problem = f'\n\nהתשובה הקודמת לא תקינה: חסרים השדות {missing}. החזר JSON מלא.'
        except (json.JSONDecodeError, TypeError) as e:
            problem = f'\n\nהתשובה הקודמת לא הייתה JSON תקין ({e}). החזר אובייקט JSON אחד בלבד.'
    if usable is not None:
        return usable  # wording is worth a retry, not worth losing a good proposal
    raise RuntimeError(f'{agent}: no valid JSON after 3 attempts')
