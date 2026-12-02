"""Restore verified source lead photos, preserving article ownership and status."""
import argparse,hashlib,json,sqlite3,sys,uuid,fcntl,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'bot_publica_10min'))
from reviewed_adapter import Client,PRIVATE
from AUDITORIA import editorial
from ELECCIONES.refresh_photographs import verify_update
from ELECCIONES.common import atomic_write,now
from bot_image_guard import upload_image,ImageRateLimited
from news_images import image_credit
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parent/'private/source-photo-repair'

def clean_credits(content):
    soup=BeautifulSoup(content,'html.parser')
    for p in list(soup.select('p')):
        text=p.get_text(' ',strip=True)
        if ('editorial-photo-credit' in p.get('class',[]) or text.startswith(('Image: original editorial illustration.',
                'Image: AI-generated editorial illustration;', 'Related illustrative image:'))):
            p.decompose()
    return str(soup)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--ids',nargs='*',type=int);args=parser.parse_args()
    wait_file=ROOT/'retry-after.json'
    if wait_file.exists() and json.loads(wait_file.read_text())['until']>time.time():
        print('Respecting the server Retry-After interval; cover repair remains pending',flush=True)
        return
    admin=Client();admin.login();results={}
    with (PRIVATE/'reviewed-publication.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for photo in sorted((ROOT/'ready').glob('*.jpg'),key=lambda p:int(p.stem),reverse=True):
            identifier=int(photo.stem)
            if args.ids and identifier not in args.ids:continue
            before_file=ROOT/f'{identifier}-before.json';pending_file=ROOT/f'{identifier}-pending.json';after_file=ROOT/f'{identifier}-after.json'
            if after_file.exists():continue
            try:
                clean=photo.read_bytes();metadata=json.loads(photo.with_suffix('.json').read_text())
                if metadata['origin']!='article' or hashlib.sha256(clean).hexdigest()!=metadata['sha256']:
                    raise ValueError('Source photograph checksum or origin mismatch')
                post=next(p for p in admin.api('GET',f'/admin/posts?cursor={identifier-1}&limit=1')['data'] if p['id']==identifier)
                if pending_file.exists():
                    pending=json.loads(pending_file.read_text());before=json.loads(before_file.read_text());payload=pending['payload']
                    if post['photo_link']!=payload['photo_link']:
                        raise RuntimeError('Previous update not confirmed; review before another write')
                else:
                    # Cover repair also applies to held articles; retain their existing hold.
                    with editorial.database() as ledger:
                        saved = ledger.execute('SELECT * FROM articles WHERE id=?', (identifier,)).fetchone()
                    if not saved or post.get('author', {}).get('id') != saved['author'] or any(
                            post.get(field) != saved[key] for field,key in
                            (('url','slug'),('title','title'),('categories','category'),('photo_link','photo_link'),('content','content'))):
                        raise RuntimeError('Article changed since its saved record; review before cover repair')
                    before=post;atomic_write(before_file,json.dumps(before,indent=2))
                    path=upload_image(admin.session,editorial.SITE,clean)
                    editorial.register_image(path,clean,metadata)
                    keys=('title','title_2','title_3','subtitle','subtitle_2','content','photo_link','categories','info','tag_1','tag_2')
                    payload={k:post[k] for k in keys if k in post}
                    payload.update(photo_link=path,content=clean_credits(post['content'])+'\n'+image_credit(metadata))
                    wire={k:(v if v is not None else '') for k,v in payload.items()}
                    wire.update(action='update',version=post['version'],operation_id=str(uuid.uuid5(uuid.NAMESPACE_URL,f"source-cover:{identifier}:{metadata['sha256']}")))
                    atomic_write(pending_file,json.dumps(dict(payload=payload,wire=wire),indent=2))
                    response=admin.session.post(editorial.SITE+f'/api/v1/admin/posts/{identifier}',json=wire,timeout=(10,40),allow_redirects=False)
                    if response.status_code!=200:raise RuntimeError(f'Cover update HTTP {response.status_code}; verify before retry')
                    post=next(p for p in admin.api('GET',f'/admin/posts?cursor={identifier-1}&limit=1')['data'] if p['id']==identifier)
                verify_update(before,post,payload)
                with editorial.database() as db:
                    db.execute('UPDATE articles SET content=?,photo_link=?,published=? WHERE id=?',(post['content'],post['photo_link'],int(post['published']),identifier))
                    db.execute('DELETE FROM blocked WHERE id=? AND reason=?',(identifier,'Source lead photograph unavailable; cover repair pending'))
                with sqlite3.connect(PRIVATE.parent/'ELECCIONES/.private/elecciones.sqlite3') as db:
                    for key,value in db.execute('SELECT key,article FROM deliveries WHERE remote_id=?',(identifier,)):
                        article=json.loads(value);article['payload'].update(content=post['content'],photo_link=post['photo_link'])
                        article.update(image_origin='source-article-photograph',image_sha256=metadata['sha256'],image_metadata=metadata,image_reference=metadata['reference'])
                        db.execute('UPDATE deliveries SET article=? WHERE key=?',(json.dumps(article),key))
                atomic_write(after_file,json.dumps(post,indent=2));print('RESTORED',identifier,'published='+str(post['published']),flush=True)
                results[str(identifier)]='restored'
            except ImageRateLimited as exc:
                atomic_write(wait_file,json.dumps(dict(until=time.time()+exc.retry_after)))
                print('RATE LIMIT: wait',exc.retry_after,'seconds; remaining covers saved',flush=True)
                break
            except Exception as exc:
                results[str(identifier)]=type(exc).__name__+': '+str(exc)[:200]
                print('PENDING',identifier,results[str(identifier)],flush=True)
        atomic_write(ROOT/'last-application.json',json.dumps(results,indent=2))
if __name__=='__main__':main()
