"""Keeps every run. Results are appended, never overwritten, so earlier failures stay visible."""
import datetime as dt
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / 'run-history.md'


def record(title, passed, lines):
    """Append one run to run-history.md, with its failures exactly as printed."""
    if not LOG.exists():
        LOG.write_text('# היסטוריית הרצות\n\nהקובץ נכתב אוטומטית. כל הרצה מתווספת בסוף, ושום הרצה לא נמחקת.\n', encoding='utf-8')
    with LOG.open('a', encoding='utf-8') as f:
        f.write(f'\n## {"✅" if passed else "❌"} {title} ({dt.datetime.now():%d.%m.%Y %H:%M})\n')
        f.writelines(f'- {x}\n' for x in lines or ['בלי בעיות'])


def keep(path):
    """Move an existing result into a history folder before a new one is written."""
    if path.exists():
        d = path.parent / 'history'
        d.mkdir(exist_ok=True)
        n = len(list(d.glob(f'{path.stem}_*{path.suffix}'))) + 1
        path.rename(d / f'{path.stem}_{n}{path.suffix}')
