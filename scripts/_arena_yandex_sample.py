#!/usr/bin/env python3
"""Temporary manual one-row Yandex read-only check; never saves or sends data."""
import os
import sys
from urllib.parse import parse_qs, urlsplit

import yandex_queries
from webmaster_readonly import YANDEX_API, request_json

BRANCH = 'refs/heads/arena/7898143a-panibratsky-dmitry'
REPOSITORY_ID = '1102759388'


def sample(env, *, request=request_json):
    if (env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or env.get('GITHUB_REF') != BRANCH
            or env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_RUN_ATTEMPT') != '1'
            or env.get('SCM_ARENA_YANDEX_SAMPLE') != 'true'):
        raise ValueError('blocked')

    def bounded_request(url, token, scheme, body=None):
        parsed = urlsplit(url)
        if parsed.path.endswith('/search-queries/popular'):
            params = parse_qs(parsed.query, keep_blank_values=True)
            if (params.get('order_by') != ['TOTAL_SHOWS']
                    or params.get('query_indicator') != ['TOTAL_SHOWS']
                    or params.get('limit') != ['1'] or params.get('offset') != ['0']):
                raise ValueError('unexpected query')
        elif url != YANDEX_API + '/user' and not parsed.path.endswith('/hosts'):
            raise ValueError('unexpected endpoint')
        return request(url, token, scheme, body)

    old_limit = yandex_queries.ROW_LIMIT
    try:
        yandex_queries.ROW_LIMIT = 1
        rows, _ = yandex_queries.fetch(env.get('SCM_WM_YANDEX_ACCESS_TOKEN', ''), request=bounded_request)
        return 'positive_row' if rows else 'empty_or_no_positive_rows'
    finally:
        yandex_queries.ROW_LIMIT = old_limit


def main(env=None, *, request=request_json):
    try:
        state = sample(os.environ if env is None else env, request=request)
    except Exception:
        # Never print exception details, queries, provider values or credentials.
        print('::error title=Yandex query sample::unconfirmed', file=sys.stderr)
        return 1
    print('::notice title=Yandex query sample::' + state)
    return 0


if __name__ == '__main__':
    sys.exit(main())
