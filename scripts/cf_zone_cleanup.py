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
            changed.append(f'{name}=unavailable')
            continue
        value = current.get('value') if isinstance(current, dict) else None
        editable = current.get('editable', True) if isinstance(current, dict) else True
        if value == target:
            continue  # already correct: stay silent, GitHub caps annotations
        if not editable:
            changed.append(f'{name}=not_editable')
            continue
        try:
            pv.api(token, path, 'PATCH', {'value': target})
        except pv.PvError as exc:
            print(f'::error title=CF cleanup::{name}_patch_failed:{str(exc)[:120]}')
            return 1
        changed.append(f'{name}:{value}->{target}')
        print(f'::notice title=CF cleanup::{name}={value}->{target}')
    # Cloudflare Web Analytics auto-install injects beacon.min.js into every
    # HTML page (+367 bytes = the live/source divergence). Correct endpoints:
    # GET /rum/site_info/list, PUT /rum/site_info/{id} {auto_install:false}.
    print('::notice title=CF cleanup::rum_section=start')
    try:
        listing = pv.api(token, f'/accounts/{account}/rum/site_info/list')
    except pv.PvError as exc:
        print(f'::notice title=CF cleanup::rum_list=unavailable ({str(exc)[:80]})')
        listing = None
    except Exception as exc:  # noqa: BLE001 - annotated, never fatal
        import traceback
        print(f'::error title=CF cleanup::rum_list_exception:'
              f'{type(exc).__name__}:{exc}; '
              f'{traceback.format_exc()[-400:]}')
        listing = None
    # pv.api unwraps "result": the list endpoint yields a bare JSON array.
    if isinstance(listing, list):
        sites = listing
    elif isinstance(listing, dict):
        sites = listing.get('result') or []
        if isinstance(sites, dict):
            sites = [sites]
    else:
        sites = []
    print(f'::notice title=CF cleanup::rum_list=ok; sites={len(sites)}')
    try:
        _rum_sites(token, account, zone, sites, changed)
    except Exception as exc:  # noqa: BLE001 - annotated, never fatal
        import traceback
        print(f'::error title=CF cleanup::rum_loop_exception:'
              f'{type(exc).__name__}:{exc}; '
              f'{traceback.format_exc()[-400:]}')


def _rum_sites(token, account, zone, sites, changed):
    for site in sites:
            if not isinstance(site, dict):
                print(f'::notice title=CF cleanup::rum_skip=not_dict '
                      f'({type(site).__name__})')
                continue
            ruleset = site.get('ruleset') or {}
            host = site.get('host') or (ruleset.get('zone_name')
                                        if isinstance(ruleset, dict) else '') or ''
            zone_tag = site.get('zone_tag') or (ruleset.get('zone_tag')
                                                if isinstance(ruleset, dict) else '') or ''
            site_id = site.get('id') or site.get('site_tag')
            print(f'::notice title=CF cleanup::rum_shape keys='
                  f'{sorted(site.keys())} host={host!r} zone_tag={zone_tag!r} '
                  f'site_id={site_id!r} zone={zone!r}')
            if host and host != 'scm-news.ru' and zone_tag != zone:
                print(f'::notice title=CF cleanup::rum_skip=host_zone_mismatch')
                continue
            if not site_id:
                print(f'::notice title=CF cleanup::rum_skip=no_id')
                continue
            auto = site.get('auto_install')
            enabled = site.get('enabled')
            print(f'::notice title=CF cleanup::rum_site id={site_id[:12]}... '
                  f'host={host or "-"} auto_install={auto} enabled={enabled}')
            if auto is False and enabled is False:
                print('::notice title=CF cleanup::rum=already_disabled')
                continue
            body = {'auto_install': False, 'enabled': False,
                    'host': host or 'scm-news.ru'}
            if zone_tag:
                body['zone_tag'] = zone_tag
            try:
                pv.api(token, f'/accounts/{account}/rum/site_info/{site_id}',
                       'PUT', body)
                changed.append(f'rum_auto_install:{auto}->False')
                print(f'::notice title=CF cleanup::rum_auto_install={auto}->False')
            except pv.PvError as exc:
                print(f'::error title=CF cleanup::rum_put_failed:{str(exc)[:140]}')
            except Exception as exc:  # noqa: BLE001 - annotated, never fatal
                import traceback
                print(f'::error title=CF cleanup::rum_put_exception:'
                      f'{type(exc).__name__}:{exc}; '
                      f'{traceback.format_exc()[-400:]}')
    print(f'::notice title=CF cleanup::zone={zone}; changed={len(changed)}; '
          f'{";".join(changed) if changed else "nothing_to_change"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
