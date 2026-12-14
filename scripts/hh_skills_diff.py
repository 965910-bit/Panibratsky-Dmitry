#!/usr/bin/env python3
"""What changed in HH skills between two snapshots — plain-text Telegram report.

Compares the freshly collected snapshot with the previously committed one
(research/hh_skills_snapshot.json) using the same weighted ranking and duty
theme functions as the snapshot report itself, so numbers stay comparable.
Read-only: reads two JSON files and the resume profile, writes one text file.
No network, no credentials.

Usage: hh_skills_diff.py OLD.json NEW.json OUT.txt
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('hh_skills_snapshot', ROOT / 'scripts' / 'hh_skills_snapshot.py')
snap = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(snap)

TOP = 20        # headline ranking size for in/out movement
WATCH = 60      # resume skills are expected to stay within this rank
PP = 0.05       # share delta (5 p.p.) worth reporting


def _ranking(snapshot):
    ranked, total = snap.weighted_ranking(snapshot.get('records') or [], snap.DEFAULT_WEIGHTS)
    out = {}
    for i, (name, share, count) in enumerate(ranked, 1):
        out[snap.norm_skill(name)] = {'name': name, 'share': share, 'count': count, 'rank': i}
    return out, total


def _fmt_pp(delta):
    return f"{delta * 100:+.0f} п.п."


def build_diff(old, new, profile):
    old_rank, old_total = _ranking(old)
    new_rank, new_total = _ranking(new)
    lines = []
    old_date = str(old.get('generated_at') or '?')[:10]
    new_date = str(new.get('generated_at') or '?')[:10]
    lines.append(f"HH-навыки руководителей логистики: что изменилось ({old_date} → {new_date})")

    def cards(s):
        g = s.get('groups') or {}
        return sum(v.get('cards', 0) for v in g.values()), sum(v.get('with_key_skills', 0) for v in g.values())
    oc, osk = cards(old)
    nc, nsk = cards(new)
    lines.append(f"Открыто карточек: {nc} (было {oc}, {nc - oc:+d}); с ключевыми навыками: {nsk} (было {osk}).")
    lines.append('')
    changed = False

    # resume position
    current = [snap.norm_skill(s) for s in (profile.get('current_skills') or [])]
    can_claim = {snap.norm_skill(s) for s in (profile.get('can_claim') or [])}
    never_claim = {snap.norm_skill(s) for s in (profile.get('never_claim') or [])}
    if current:
        def inside(rank):
            return sum(1 for s in current if rank.get(s, {}).get('rank', 10 ** 9) <= WATCH)
        lines.append(f"Резюме: из {len(current)} навыков в топ-{WATCH} рынка — {inside(new_rank)} (было {inside(old_rank)}).")
        fell = [(old_rank[s]['name'], old_rank[s]['rank'], new_rank.get(s, {}).get('rank')) for s in current
                if old_rank.get(s, {}).get('rank', 10 ** 9) <= WATCH < new_rank.get(s, {}).get('rank', 10 ** 9)]
        for name, was, now in fell:
            changed = True
            lines.append(f"  ↓ выпал из топ-{WATCH}: {name} (был #{was}" + (f", стал #{now})" if now else ", вне рейтинга)"))
        rose = [(new_rank[s]['name'], new_rank[s]['rank']) for s in current
                if old_rank.get(s, {}).get('rank', 10 ** 9) > WATCH >= new_rank.get(s, {}).get('rank', 10 ** 9)]
        for name, now in rose:
            changed = True
            lines.append(f"  ↑ вошёл в топ-{WATCH}: {name} (#{now})")
        lines.append('')

    # headline ranking movement
    entered = [new_rank[k] for k in new_rank if new_rank[k]['rank'] <= TOP < old_rank.get(k, {'rank': 10 ** 9})['rank']]
    left = [old_rank[k] for k in old_rank if old_rank[k]['rank'] <= TOP < new_rank.get(k, {'rank': 10 ** 9})['rank']]
    if entered:
        lines.append(f"Новые в топ-{TOP}: " + '; '.join(f"{e['name']} (#{e['rank']}, {e['share']:.0%})" for e in sorted(entered, key=lambda x: x['rank'])))
    if left:
        lines.append(f"Выпали из топ-{TOP}: " + '; '.join(f"{e['name']} (был #{e['rank']})" for e in sorted(left, key=lambda x: x['rank'])))
    deltas = []
    for k in new_rank:
        if k in old_rank and new_rank[k]['rank'] <= TOP:
            d = new_rank[k]['share'] - old_rank[k]['share']
            if abs(d) >= PP:
                deltas.append((d, new_rank[k]['name']))
    for d, name in sorted(deltas, reverse=True):
        lines.append(f"  {'↑' if d > 0 else '↓'} {name}: {_fmt_pp(d)}")
    if entered or left or deltas:
        changed = True
        lines.append('')

    # resume action hints
    add = [new_rank[k]['name'] for k in can_claim
           if new_rank.get(k, {}).get('rank', 10 ** 9) <= 40 and k not in current]
    if add:
        lines.append("Можно добавить в резюме (подтверждено опытом, топ-40): " + '; '.join(sorted(add)) + '.')
    hot_never = [new_rank[k]['name'] for k in never_claim if new_rank.get(k, {}).get('rank', 10 ** 9) <= 40]
    if hot_never:
        lines.append("Рынок требует, но не заявляем (нет опыта): " + '; '.join(sorted(hot_never)) + '.')
    if add or hot_never:
        changed = True
        lines.append('')

    # duty themes
    old_themes = snap.duty_theme_shares(old.get('records') or [], snap.DEFAULT_WEIGHTS)
    new_themes = snap.duty_theme_shares(new.get('records') or [], snap.DEFAULT_WEIGHTS)
    theme_lines = []
    for label in new_themes:
        d = new_themes[label] - old_themes.get(label, 0)
        if abs(d) >= PP:
            theme_lines.append((d, label))
    if theme_lines:
        changed = True
        lines.append("Задачи (обязанности), заметные сдвиги:")
        for d, label in sorted(theme_lines, reverse=True):
            lines.append(f"  {'↑' if d > 0 else '↓'} {label}: {_fmt_pp(d)}")
        lines.append('')

    # salaries
    sal = []
    for g, meta in (new.get('groups') or {}).items():
        o = ((old.get('groups') or {}).get(g) or {}).get('salary_net_month') or {}
        n = meta.get('salary_net_month') or {}
        if o.get('from_median') and n.get('from_median'):
            df = n['from_median'] - o['from_median']
            dt = (n.get('to_median') or 0) - (o.get('to_median') or 0)
            if abs(df) >= 5000 or abs(dt) >= 5000:
                fmt = lambda v: f"{v:,}".replace(',', ' ') if isinstance(v, int) else '—'
                sgn = lambda v: ('+' if v > 0 else '') + fmt(v)
                sal.append(f"  {meta.get('label', g)}: от {fmt(o['from_median'])} → {fmt(n['from_median'])} ₽ ({sgn(df)}); "
                           f"до {fmt(o.get('to_median'))} → {fmt(n.get('to_median'))} ₽ ({sgn(dt)})")
    if sal:
        changed = True
        lines.append("Зарплатные медианы (нетто, ₽/мес):")
        lines.extend(sal)
        lines.append('')

    if not changed:
        lines.append("Существенных изменений за период нет: топ навыков, задачи и зарплаты стабильны.")
    lines.append("Полный отчёт — в сводке запуска HH skills snapshot и артефакте hh-skills-snapshot.")
    return '\n'.join(lines).strip() + '\n'


def main(argv):
    if len(argv) != 3:
        print('usage: hh_skills_diff.py OLD.json NEW.json OUT.txt', file=sys.stderr)
        return 2
    old = json.loads(Path(argv[0]).read_text(encoding='utf-8'))
    new = json.loads(Path(argv[1]).read_text(encoding='utf-8'))
    profile = snap.load_profile()
    text = build_diff(old, new, profile)
    Path(argv[2]).write_text(text, encoding='utf-8')
    print(f'Saved {argv[2]} ({len(text)} chars)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
