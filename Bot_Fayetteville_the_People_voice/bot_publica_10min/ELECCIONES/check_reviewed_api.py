import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from reviewed_adapter import Client,PRIVATE
client=Client()
for endpoint in ('/admin/posts?limit=100','/posts/675'):
 try:
  data=client.api('GET',endpoint)
  print(endpoint, 'keys:',list(data))
  if isinstance(data.get('data'),list):
   print('Count:',len(data['data']),'first IDs:',[r.get('id') for r in data['data'][:5]],'item keys:',list(data['data'][0]) if data['data'] else [])
  else: print('Article:',data.get('data',{}).get('id'),'published:',data.get('data',{}).get('published'))
  (PRIVATE/('admin-posts-inspection.json' if endpoint.startswith('/admin') else 'old-attempt-inspection.json')).write_text(json.dumps(data))
 except Exception as exc: print(type(exc).__name__,str(exc))
