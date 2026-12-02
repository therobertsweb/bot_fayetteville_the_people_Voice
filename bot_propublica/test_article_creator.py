import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import article_creator as bot


URL = 'https://www.propublica.org/article/example-investigation'


class ProPublicaTests(unittest.TestCase):
    def test_feed_reads_article_and_authors_without_accepting_other_sites(self):
        xml = '''<rss xmlns:dc="http://purl.org/dc/elements/1.1/"
                    xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
          <item><title>Investigation</title><link>''' + URL + '''</link>
          <dc:creator>Reporter One</dc:creator><dc:creator>Reporter Two</dc:creator>
          <content:encoded><![CDATA[<p>''' + 'A documented finding. ' * 20 + '''</p>]]></content:encoded>
          <category>Regulation</category></item>
          <item><title>External</title><link>https://example.com/article/x</link></item>
        </channel></rss>'''
        stories = bot.parse_feed(xml)
        self.assertEqual(len(stories), 1)
        self.assertEqual(stories[0]['authors'], ['Reporter One', 'Reporter Two'])
        self.assertIn('documented finding', stories[0]['source_text'].lower())
        self.assertRaises(ValueError, bot.propublica_url, 'https://propublica.org.evil.test/article/x')

    def test_reference_is_always_the_article_url(self):
        draft = {'content_html': '<p>ProPublica reports the finding.</p>'}
        result = bot.with_reference(draft, URL)
        self.assertIn('<a href="' + URL + '"', result['content_html'])
        self.assertEqual(result['content_html'].count('<strong>Original source:</strong>'), 1)
        self.assertNotIn('Fuente original', result['content_html'])

    def test_original_article_is_generated_and_sent_to_draft(self):
        import news_collector
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(send_drafts=True, daily_limit=2, category='news',
                                      limit=1, feed_url=bot.FEED_URL, min_score=0,
                                      state=root / 'state.json', output=root / 'drafts',
                                      base_url='https://fayettevillethepeoplevoice.com',
                                      publisher_account=root / 'account.txt', image_url=bot.DEFAULT_IMAGE_URL)
            story = {'title': 'Investigation', 'url': URL, 'description': 'Regulation',
                     'categories': ['Regulation'], 'source_text': 'A finding. ' * 30,
                     'authors': ['Reporter'], 'published_at': ''}
            draft = dict(title='New investigation', title_2='New investigation', subtitle='Findings',
                         tag_1='#News', tag_2='#Investigation', fact_check_notes='',
                         content_html='<p>ProPublica reports documented findings.</p>')
            state = {'articles': {}}
            with patch.object(bot, 'fetch_stories', return_value=[story]), \
                 patch.object(bot.requests, 'get', side_effect=bot.requests.Timeout()), \
                 patch.object(bot, 'resolve_article_image', return_value='news-image:test') as image, \
                 patch.object(bot, 'make_draft', return_value=bot.with_reference(draft, URL)) as generate, \
                 patch.object(news_collector, 'DraftClient') as client:
                client.return_value.send.return_value = dict(id=123, published=False)
                self.assertEqual(bot.run_cycle(args, state), 1)
                generate.assert_called_once()
                image.assert_called_once_with([], URL, story['title'])
                self.assertEqual(client.return_value.send.call_args.args[2], URL)
            self.assertEqual(state['articles'][URL]['status'], 'queued')
            self.assertEqual(state['articles'][URL]['article_id'], 123)
            self.assertEqual(state['queued'], 1)


if __name__ == '__main__':
    unittest.main()
