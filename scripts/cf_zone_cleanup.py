#!/usr/bin/env python3
"""Turn off Cloudflare zone features that rewrite or slow pages.

Rocket Loader, Email Obfuscation, Mirage and Polish inject or transform
HTML/JS on the fly: the served page then differs from the deployed source
and cabinets built on strict script order can stall. Idempotent: only
features that are currently on are patched; every state is annotated.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pv_counter_provision as pv  # noqa: E402

# Zone features that touch content or add render work. Nothing here is
# required for the site to work; all are off after this run.
HTML_TOUCHERS = (
    ('rocket_loader', 'off'),
    ('email_obfuscation', 'off'),
    ('mirage', 'off'),
    ('polish', 'off'),
    ('amp', 'off'),
    ('auto_minify', 'off'),
    ('unicode_conversion', 'off'),
    ('minification', 'off'),
)


def main(argv=None, env=None):
    env = os.environ if env is None else env
    account = env.get('CLOUDFLARE_ACCOUNT_ID', '')
    token = env.get('CLOUDFLARE_API_TOKEN', '')
    email = env.get('CLOUDFLARE_API_EMAIL', '')
    global_key = env.get('CLOUDFLARE_API_KEY', '')
    if not pv.ACCOUNT_RE.fullmatch(account or ''):
        print('::error title=CF cleanup::missing_account; nothing_written', file=sys.stderr)
        return 1
    pv._LEGACY = (email, global_key) if email and global_key else None
    if not (token or pv._LEGACY):
        print('::error title=CF cleanup::missing_credentials; nothing_written', file=sys.stderr)
        return 1
    try:
        zone = pv.ensure_zone(token)
    except pv.PvError as exc:
        print(f'::error title=CF cleanup::zone_failed:{exc}', file=sys.stderr)
        return 1
    changed = []
    for name, target in HTML_TOUCHERS:
        path = f'/zones/{zone}/settings/{name}'
        try:
            current = pv.api(token, path)
        except pv.PvError as exc:
            print(f'::notice title=CF cleanup::{name}=unavailable ({str(exc)[:60]})')
            continue
        value = current.get('value') if isinstance(current, dict) else None
        editable = current.get('editable', True) if isinstance(current, dict) else True
        if value == target:
            print(f'::notice title=CF cleanup::{name}={target} (already)')
            continue
        if not editable:
            print(f'::notice title=CF cleanup::{name}={value} (not_editable)')
            continue
        try:
            pv.api(token, path, 'PATCH', {'value': target})
        except pv.PvError as exc:
            print(f'::error title=CF cleanup::{name}_patch_failed:{str(exc)[:120]}')
            return 1
        changed.append(f'{name}:{value}->{target}')
        print(f'::notice title=CF cleanup::{name}={value}->{target}')
    print(f'::notice title=CF cleanup::zone={zone}; changed={len(changed)}; '
          f'{";".join(changed) if changed else "nothing_to_change"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
