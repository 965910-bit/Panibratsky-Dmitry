#!/usr/bin/env python3
"""List only GA4 export table metadata, without queries or data access."""
import json, os, re, sys, urllib.parse, urllib.request, urllib.error
from datetime import datetime
from analytics_ga4_diagnostic import inventory, pages, PROPERTY
from analytics_ga4_products_inventory import get
from webmaster_readonly import NoRedirect
from webmaster_after_deploy import refresh_google


def inspect(config, bq, *, identify=inventory, list_pages=pages, fetch=get, refresh=refresh_google, opener=None):
    if not all(bq): return 'not_configured', None
    info=identify(*config,include_private=True); prop=info.get('property','')
    if not info.get('domain_matches') or not isinstance(prop,str) or not PROPERTY.fullmatch(prop): raise ValueError('identity')
    links=list_pages('v1alpha/'+prop+'/bigQueryLinks','bigqueryLinks',info['token'],fetch=fetch)
    if len(links)!=1: return 'no_unique_link', None
    project=links[0].get('project','')
    if not isinstance(project,str) or not re.fullmatch(r'projects/[1-9][0-9]{0,19}',project): raise ValueError('project')
    dataset='analytics_'+prop.split('/')[1]; token=refresh(*bq)
    if not isinstance(token,str) or not token or '\n' in token or '\r' in token: raise ValueError('token')
    base='https://bigquery.googleapis.com/bigquery/v2/'+project+'/datasets/'+dataset+'/tables'
    op=opener or urllib.request.build_opener(NoRedirect).open
    daily=0; intraday=0; latest=None; next_page=''; seen=set()
    for _ in range(20):
        params={'maxResults':100}
        if next_page: params['pageToken']=next_page
        req=urllib.request.Request(base+'?'+urllib.parse.urlencode(params),headers={'Authorization':'Bearer '+token,'Accept':'application/json'},method='GET')
        try:
            with op(req,timeout=20) as resp: raw=resp.read(1048577)
            if len(raw)>1048576: raise ValueError('size')
            data=json.loads(raw)
            if not isinstance(data,dict): raise ValueError('response')
            entries=data.get('tables',[])
            if not isinstance(entries,list) or len(entries)>100: raise ValueError('tables')
            for entry in entries:
                ref=entry.get('tableReference',{}) if isinstance(entry,dict) else {}
                name=ref.get('tableId') if isinstance(ref,dict) else None
                if not isinstance(name,str): raise ValueError('table')
                if re.fullmatch(r'events_[0-9]{8}',name):
                    try: day=datetime.strptime(name[7:], '%Y%m%d').date()
                    except ValueError: continue
                    daily+=1
                    if latest is None or day>latest: latest=day
                elif re.fullmatch(r'events_intraday_[0-9]{8}',name): intraday+=1
            next_page=data.get('nextPageToken','')
            if not isinstance(next_page,str) or len(next_page)>4096: raise ValueError('pagination')
            if not next_page: return 'listed', {'daily_tables':daily,'intraday_tables':intraday,'latest_daily_date':latest.isoformat() if latest else 'none'}
            if next_page in seen: raise ValueError('pagination')
            seen.add(next_page)
        except urllib.error.HTTPError as e:
            return {401:'unauthorized',403:'denied_or_disabled',404:'not_found_or_hidden',429:'rate_limited'}.get(e.code,'http_other'),None
    raise ValueError('too many pages')


def main():
    if os.environ.get('GITHUB_EVENT_NAME')!='workflow_dispatch' or os.environ.get('GITHUB_REPOSITORY_ID')!='1102759388' or not os.environ.get('GITHUB_REF','').startswith('refs/heads/'): return 1
    def creds(prefix): return [os.environ.pop(prefix+x,'') for x in ('CLIENT_ID','CLIENT_SECRET','REFRESH_TOKEN')]
    try:
        status,counts=inspect(creds('SCM_GA4_'),creds('SCM_BQ_READ_'))
        extra='; '+'; '.join(k+'='+str(v) for k,v in counts.items()) if counts else ''
        print('::notice title=BigQuery export tables::status='+status+extra+'; metadata_only; no_sql; content_and_billing_unverified; writes=0')
        return 0 if status in ('listed','not_configured','no_unique_link') else 1
    except Exception:
        print('::error title=BigQuery export tables::identity_or_read_failed; no_sql; writes=0',file=sys.stderr); return 1
if __name__=='__main__': raise SystemExit(main())
