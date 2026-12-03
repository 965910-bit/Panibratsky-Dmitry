import json, os, urllib.parse, urllib.request, sys
sys.path.insert(0,'scripts')
from webmaster_actions import YANDEX_API, SITE
tok=os.environ['T']; 
def call(url, method='GET', body=None):
    d=json.dumps(body).encode() if body else None
    h={'Authorization':'OAuth '+tok,'Accept':'application/json'}
    if d: h['Content-Type']='application/json'
    r=urllib.request.Request(url,data=d,headers=h,method=method)
    try:
        with urllib.request.urlopen(r,timeout=30) as resp:
            return resp.status, resp.read(4000).decode('utf-8','replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read(4000).decode('utf-8','replace')
def j(url,**k):
    s,b=call(url,**k)
    try: return s, json.loads(b) if b else {}
    except ValueError: return s, b[:200]
s,d=j(YANDEX_API+'/user'); uid=d['user_id']
s,d=j(YANDEX_API+f'/user/{uid}/hosts'); hid=[h['host_id'] for h in d['hosts'] if h.get('verified')][0]
base=YANDEX_API+f'/user/{uid}/hosts/'+urllib.parse.quote(hid,safe='')
st,q=j(base+'/recrawl/queue'); print('::notice title=SCHEDULED::'+str(st)+' '+json.dumps(q,ensure_ascii=False)[:500])
print()
st,b=j(base+'/recrawl/queue',method='POST',body={'url':'https://scm-news.ru/'})
print('::notice title=POST root::'+str(st)+' '+json.dumps(b,ensure_ascii=False)[:400])
for u in ['https://scm-news.ru/about.html','https://scm-news.ru/blog.html']:
    st,b=j(base+'/recrawl/queue',method='POST',body={'url':u})
    print('::warning title=POST '+u+'::'+str(st)+' '+json.dumps(b,ensure_ascii=False)[:400])
