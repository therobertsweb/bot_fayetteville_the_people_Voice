"""Inspect created election drafts using the renewed administrator session."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json, http.cookiejar, re, sqlite3
from bs4 import BeautifulSoup
import requests
from ELECCIONES.common import ROOT, digest
from ELECCIONES.publishing import Client,SITE
from ELECCIONES.accounts import read_accounts
accounts={a.email:a for a in read_accounts(ROOT/'users.txt')}
jar=http.cookiejar.MozillaCookieJar(str(ROOT.parent/'.private/renewed.cookies'));jar.load(ignore_discard=True,ignore_expires=True)
s=requests.Session();s.cookies.update(jar)
c=sqlite3.connect(ROOT/'.private/elecciones.sqlite3');c.row_factory=sqlite3.Row
for row in c.execute("select * from deliveries where remote_id is null"):
 a=json.loads(row['article']); client=Client(accounts[row['email']],ROOT/'.private');client.login()
 r=s.get(SITE+f'/admin/users/{client.user_id}/posts',timeout=30)
 soup=BeautifulSoup(r.text,'html.parser')
 for card in soup.select('.manager-post-card'):
  if not card.select_one('a[href="/blog/'+a['payload']['url']+'"]'):continue
  f=card.select_one('form[action*="toggle_publish"]')
  identifier=int(f['action'].split('/')[3]);post=client.request('GET',f'/posts/{identifier}')['data']
  print('Draft',identifier,'author',post.get('author'),'slug match',post['url']==a['payload']['url'],'published',post['published'])
  for field in ('title','content'):
   if post[field]!=a['payload'][field]:
    print(field,'EXPECTED',a['payload'][field][:4000]); print(field,'ACTUAL',post[field][:4000])
  if post['url']==a['payload']['url'] and post.get('author',{}).get('id')==client.user_id:
   c.execute('update deliveries set remote_id=? where key=?',(identifier,row['key']));c.commit()
 client.close()
c.close()
