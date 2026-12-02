import io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
import news_images as images
import bot_image_guard as guard
URL='https://source.example/article'
PHOTO='https://cdn.example/hero.jpg'
def jpeg():
 out=io.BytesIO();Image.new('RGB',(640,480),'red').save(out,format='JPEG');return out.getvalue()
class SourcePhotoTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.cache=Path(self.tmp.name);p=patch.object(images,'CACHE_DIR',self.cache);p.start();self.addCleanup(p.stop)
 def test_source_photo_cached_with_provenance(self):
  with patch.object(images,'prepare_image',return_value=jpeg()) as download:
   ref=images.resolve_article_image([PHOTO],URL,'Story')
   self.assertEqual(images.resolve_article_image([],URL,'Story'),ref)
   download.assert_called_once_with(PHOTO)
  data,meta=images.cached_image(ref);self.assertEqual(meta['origin'],'article');self.assertEqual(meta['url'],PHOTO)
  self.assertIn(URL,images.image_credit(meta))
 def test_old_generated_cache_is_replaced_with_source_photo(self):
  key=images.hashlib.sha256(URL.encode()).hexdigest();(self.cache/(key+'.json')).write_text(json.dumps({'origin':'generated'}))
  (self.cache/(key+'.jpg')).write_bytes(jpeg())
  with patch.object(images,'prepare_image',return_value=jpeg()):ref=images.resolve_article_image([PHOTO],URL,'Story')
  self.assertEqual(images.cached_image(ref)[1]['origin'],'article')
 def test_unavailable_source_does_not_create_a_substitute(self):
  with patch.object(images,'prepare_image',side_effect=images.ImageRejected('403')):
   with self.assertRaises(images.ImageRejected):images.resolve_article_image([PHOTO],URL,'Story')
  self.assertFalse(list(self.cache.glob('*.jpg')))
 def test_metadata_hero_precedes_inline_images(self):
  doc='<meta property="og:image" content="/hero.jpg"><script type="application/ld+json">{"image":{"url":"/schema.jpg"}}</script><article><img src="/inline.jpg"></article>'
  self.assertEqual(images.page_candidates(doc),['/hero.jpg','/schema.jpg','/inline.jpg'])
 def test_bounded_deduplicated_downloads(self):
  with patch.object(images,'prepare_image',side_effect=images.ImageRejected('404')) as download:
   with self.assertRaises(images.ImageRejected):images.resolve_article_image([PHOTO]*50+[PHOTO+str(i) for i in range(50)],URL,'Story')
   self.assertEqual(download.call_count,12)
 def test_upload_preserves_pixels_instead_of_generic_graphic(self):
  from AUDITORIA import editorial
  response=Mock(status_code=201);response.json.return_value={'data':{'url':'/static/photo.jpg'}}
  session=Mock();session.post.return_value=response;session.hooks={'response':[]}
  with patch.object(editorial,'register_image'),patch.object(editorial,'graphic',side_effect=AssertionError('generic graphic used')):
   guard.upload_image(session,'https://fayettevillethepeoplevoice.com',jpeg())
  uploaded=session.post.call_args.kwargs['files']['image'][1]
  with Image.open(io.BytesIO(uploaded)) as im:
   self.assertEqual(im.size,(640,480));self.assertGreater(im.getpixel((200,200))[0],240)
 def test_generated_cache_rejected_and_missing_photo_pending(self):
  key='a'*64;(self.cache/(key+'.json')).write_text(json.dumps({'origin':'generated'}))
  with self.assertRaises(images.ImageRejected):images.cached_image('news-image:'+key)
  with self.assertRaises(guard.ImageRejected):guard.original_image()
