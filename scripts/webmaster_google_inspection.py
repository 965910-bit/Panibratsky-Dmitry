#!/usr/bin/env python3
"""Bounded read-only indexed-version inspection; never requests indexing."""
import json
import os
import sys
import urllib.error
import urllib.request
import telegram_report
from webmaster_actions import SITE, DOMAIN_PROPERTY, GOOGLE_API
from webmaster_google_diagnostic import inspect
from webmaster_after_deploy import refresh_google
from webmaster_readonly import NoRedirect

ENDPOINT='https://searchconsole.googleapis.com/v1/urlInspection/index:inspect'
URLS=(SITE, SITE+'wiki.html', SITE+'scm-metrics.html', SITE+'scm-knowledge.html', SITE+'scm-academy.html')
NOT_INDEXED_COVERAGE=frozenset({'URL is unknown to Google','Discovered - currently not indexed','Crawled - currently not indexed'})

class InspectionError(Exception): pass


def request(token,url,property_name):
    if (url not in URLS or property_name not in (SITE,DOMAIN_PROPERTY) or not isinstance(token,str)
        or not token or '\r' in token or '\n' in token):raise InspectionError('invalid request')
    body=json.dumps({'inspectionUrl':url,'siteUrl':property_name,'languageCode':'en-US'}).encode()
    req=urllib.request.Request(ENDPOINT,data=body,method='POST',headers={'Authorization':'Bearer '+token,'Accept':'application/json','Content-Type':'application/json'})
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=20) as response:raw=response.read(1024*1024+1)
        if len(raw)>1024*1024:raise InspectionError('response too large')
        value=json.loads(raw)
        if not isinstance(value,dict):raise InspectionError('invalid response')
        return value
    except (urllib.error.URLError,TimeoutError,OSError,UnicodeError,ValueError):
        raise InspectionError('inspection unavailable') from None


def inspect_pages(creds,*,diagnostic=inspect,refresh=refresh_google,call=request):
    result=diagnostic(*creds)
    if result.get('status')!='connected' or result.get('property_type') not in ('url_prefix','domain'):raise InspectionError('property unavailable')
    prop=SITE if result['property_type']=='url_prefix' else DOMAIN_PROPERTY
    token=refresh(*creds)
    pages=[]
    for url in URLS:
        try:
            data=call(token,url,prop)['inspectionResult']['indexStatusResult']
            if not isinstance(data,dict):raise InspectionError('invalid status')
            verdict=data.get('verdict')
            if verdict not in ('PASS','FAIL','NEUTRAL','PARTIAL','VERDICT_UNSPECIFIED'):verdict='UNKNOWN'
            coverage=data.get('coverageState')
            # No logs of arbitrary provider-supplied strings, links or canonicals.
            if not isinstance(coverage,str) or not 0<len(coverage)<=160 or any(ord(c)<32 or ord(c)>126 for c in coverage):coverage='UNKNOWN'
            pages.append({'url':url,'verdict':verdict,'coverage':coverage})
        except Exception:
            pages.append({'url':url,'verdict':'UNKNOWN','coverage':'UNKNOWN'})
            # Unavailability or quota could affect remaining requests. Stop without retries.
            break
    return pages


def sample_status(pages):
    """Classify the returned sample without treating incomplete results as healthy."""
    if (not isinstance(pages,list) or len(pages)>len(URLS) or
        any(not isinstance(x,dict) or x.get('url')!=URLS[i] for i,x in enumerate(pages))):
        raise InspectionError('invalid sample')
    if any(x.get('verdict')=='FAIL' or x.get('coverage') in NOT_INDEXED_COVERAGE for x in pages):
        return 'attention'
    if len(pages)==len(URLS) and all(x.get('verdict')=='PASS' for x in pages):
        return 'complete'
    return 'unknown'


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch','schedule') or os.environ.get('GITHUB_REF')!='refs/heads/main' or
        os.environ.get('GITHUB_RUN_ATTEMPT')!='1' or os.environ.get('GITHUB_REPOSITORY_ID')!='1102759388' or
        os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED')!='true'):
        print('Inspection blocked.',file=sys.stderr);return 1
    try:
        token,chat=telegram_report.preflight_sensitive()
        creds=[os.environ.pop(k,'') for k in ('SCM_WM_GOOGLE_CLIENT_ID','SCM_WM_GOOGLE_CLIENT_SECRET','SCM_WM_GOOGLE_REFRESH_TOKEN')]
        pages=inspect_pages(creds)
        status=sample_status(pages)
        lines=[f'Google: проверена индексированная версия {len(pages)} из {len(URLS)} контрольных адресов; статус {status}.',
               'Это не live-проверка; непроверенные адреса неизвестны. Запрос индексации не выполнялся.']
        lines.extend(item['url']+'; verdict='+item['verdict']+'; coverage='+item['coverage'] for item in pages)
        telegram_report.send_sensitive_text('\n'.join(lines),token,chat)
        if status!='complete':
            print('::error title=Google URL inspection::private_report_requires_review; indexing_requests=0',file=sys.stderr);return 1
        print('::notice title=Google URL inspection::private_delivery_confirmed; indexing_requests=0')
        return 0
    except Exception:
        print('::error title=Google URL inspection::report_or_delivery_unconfirmed; indexing_requests=0',file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
