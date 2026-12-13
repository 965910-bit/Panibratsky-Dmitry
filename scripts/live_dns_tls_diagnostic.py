#!/usr/bin/env python3
"""Classify DNS and TLS for the fixed apex/www names; never mutate configuration."""
import ipaddress
import json
import re
import socket
import ssl
import subprocess

APEX = 'scm-news.ru'
WWW = 'www.scm-news.ru'
PAGES4 = frozenset('185.199.%s.153' % n for n in (108, 109, 110, 111))
PAGES6 = frozenset(str(ipaddress.ip_address('2606:50c0:%x::153' % n)) for n in (0x8000, 0x8001, 0x8002, 0x8003))


def dig(host, kind):
    if host not in (APEX, WWW) or kind not in ('A', 'AAAA', 'CNAME', 'CAA'):
        raise ValueError('fixed host and type required')
    result = subprocess.run(['dig', '+time=3', '+tries=1', '+short', kind, host],
                            capture_output=True, text=True, timeout=6, check=True)
    return [line.strip().lower().rstrip('.') for line in result.stdout.splitlines() if line.strip()]


def dns_probe(query=dig):
    result = {}
    for host, label in ((APEX, 'apex'), (WWW, 'www')):
        rows = {}
        for kind in ('A', 'AAAA', 'CNAME', 'CAA'):
            try:
                rows[kind] = query(host, kind)
            except (OSError, subprocess.SubprocessError, ValueError):
                rows[kind] = None
        v4 = rows['A']
        v6 = rows['AAAA']
        if isinstance(v4, list):
            v4 = [x for x in v4 if re.fullmatch(r'\d+\.\d+\.\d+\.\d+', x)]
        if isinstance(v6, list):
            v6 = [str(ipaddress.ip_address(x)) for x in v6 if ':' in x]
        cnames = rows['CNAME']
        caa = rows['CAA']
        result[label] = {
            'a_present': bool(v4) if v4 is not None else None,
            'a_only_github_pages': set(v4).issubset(PAGES4) if v4 else None,
            'aaaa_present': bool(v6) if v6 is not None else None,
            'aaaa_only_github_pages': set(v6).issubset(PAGES6) if v6 else None,
            'cname': ('owner_github_io' if cnames == ['965910-bit.github.io'] else
                      'apex' if cnames == [APEX] else 'none' if cnames == [] else
                      'other' if cnames is not None else 'unknown'),
            'caa_present': bool(caa) if caa is not None else None,
            'caa_mentions_letsencrypt': any('letsencrypt.org' in x for x in caa) if caa is not None else None,
        }
    return result


def tls_probe(host=WWW):
    if host not in (APEX, WWW): raise ValueError('fixed host required')
    validated = False
    try:
        with socket.create_connection((host, 443), timeout=8) as raw:
            with ssl.create_default_context().wrap_socket(raw, server_hostname=host):
                validated = True
    except (OSError, ssl.SSLError):
        pass
    try:
        run = subprocess.run(['openssl', 's_client', '-connect', host + ':443', '-servername', host],
                             input='', capture_output=True, text=True, timeout=12, check=False)
        match = re.search(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', run.stdout, re.S)
        if not match: return {'valid': validated, 'san_apex': None, 'san_www': None}
        cert = subprocess.run(['openssl', 'x509', '-noout', '-ext', 'subjectAltName'],
                              input=match.group(), capture_output=True, text=True, timeout=6, check=True)
        names = {x.lower().rstrip('.') for x in re.findall(r'DNS:([^,\s]+)', cert.stdout)}
        return {'valid': validated, 'san_apex': APEX in names, 'san_www': WWW in names}
    except (OSError, subprocess.SubprocessError):
        return {'valid': validated, 'san_apex': None, 'san_www': None}


def main():
    try:
        result = {'dns': dns_probe(), 'tls_apex': tls_probe(APEX), 'tls_www': tls_probe(WWW)}
        print('::notice title=DNS and TLS classification::' + json.dumps(result, separators=(',', ':')))
        return 0
    except Exception:
        print('::warning title=DNS and TLS classification::inconclusive')
        return 1


if __name__ == '__main__': raise SystemExit(main())
