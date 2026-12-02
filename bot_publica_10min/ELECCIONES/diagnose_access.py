"""Read-only account diagnostics and session renewal; never print credentials."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import http.cookiejar
import requests
from bs4 import BeautifulSoup
from ELECCIONES.common import ROOT
from ELECCIONES.publishing import SITE

settings=json.loads((ROOT.parent.parent/'bot_control_panel/private/settings.json').read_text())
a=settings.get('moderation',{})
s=requests.Session()
s.headers.update({'Origin':SITE,'Referer':SITE+'/auth/login'})
r=s.get(SITE+'/auth/login',timeout=30)
p=BeautifulSoup(r.text,'html.parser')
f=p.select_one('input[name=password]')
if f and a.get('password') and a.get('email'):
 data={i['name']:i.get('value','') for i in f.find_parent('form').select('input[type=hidden][name]')}
 data.update(email=a['email'],password=a['password'])
 r=s.post(SITE+'/auth/login',data=data,timeout=30)
 r=s.get(SITE+'/admin/users',timeout=30,allow_redirects=False)
 print('Administrator session:',r.status_code)
 if r.status_code==200:
  jar=http.cookiejar.MozillaCookieJar(str(ROOT.parent/'.private/renewed.cookies'))
  for cookie in s.cookies: jar.set_cookie(cookie)
  jar.save(ignore_discard=True,ignore_expires=True)
  print('Session saved privately')
  p=BeautifulSoup(r.text,'html.parser')
  for card in p.select('.user-card'):
   a=card.select_one('a[href*="/posts"]')
   print('Account',a.get('href') if a else None, 'role',card.select_one('.user-role').get_text(' ',strip=True) if card.select_one('.user-role') else None)
  (ROOT.parent/'.private/admin-check.html').write_text(r.text)
for path in sorted((ROOT/'.private').glob('token-*.json'))[:1]:
 saved=json.loads(path.read_text())
 r=requests.get(SITE+'/api/v1/admin/posts',headers={'Authorization':'Bearer '+saved['token']},params={'limit':100},timeout=30)
 print('API administration listing:',r.status_code)
 if r.status_code==200:
  data=r.json()
  print('Listing keys:',list(data))
  (ROOT/'.private/recovery-posts.json').write_text(json.dumps(data))
