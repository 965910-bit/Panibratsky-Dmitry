"""Classify one project-number relationship without outputting either value."""
from pathlib import Path
import hmac
import os
import re


def classify(source: str, client_id: str) -> str:
    block = re.search(r'\b(?:const|let|var)\s+firebaseConfig\s*=\s*\{([\s\S]*?)\}', source)
    if not block:
        return 'firebase_config_unconfirmed'
    data = block.group(1)
    def field(name):
        matches = re.findall(r'\b' + re.escape(name) + r'\s*:\s*["\']([^"\']+)["\']', data)
        return matches[0] if len(matches) == 1 else ''
    project = field('projectId')
    auth_domain = field('authDomain')
    sender = field('messagingSenderId')
    app_id = field('appId')
    app_match = re.fullmatch(r'1:(\d{6,20}):web:[A-Za-z0-9]+', app_id)
    if (project != 'my-portfolio-analytics-d36ff'
            or auth_domain != project + '.firebaseapp.com'
            or not re.fullmatch(r'\d{6,20}', sender)
            or not app_match or not hmac.compare_digest(sender, app_match.group(1))):
        return 'firebase_config_unconfirmed'
    if not client_id:
        return 'oauth_client_unavailable'
    match = re.fullmatch(r'(\d{6,20})-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com', client_id)
    if not match:
        return 'oauth_client_format_unconfirmed'
    return 'project_number_matches' if hmac.compare_digest(sender, match.group(1)) else 'project_number_differs'


def main():
    # Values remain in runner memory; neither identifier nor credential is printed or written.
    try:
        source = Path('login.html').read_text(encoding='utf-8')
        client = os.environ.pop('SCM_EXISTING_GOOGLE_CLIENT_ID', '')
        state = classify(source, client)
    except Exception:
        state = 'comparison_unconfirmed'
    print('::notice title=Project relationship::' + state + '; fixed categories only; no Google requests; no configuration changes')
    return 0 if state in {'project_number_matches', 'project_number_differs'} else 1


if __name__ == '__main__':
    raise SystemExit(main())
