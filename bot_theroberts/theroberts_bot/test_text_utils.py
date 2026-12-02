import html
import unittest

from bs4 import BeautifulSoup

from text_utils import decode_entities, normalize_article_text, publication_text


class TextTests(unittest.TestCase):
    def test_publication_titles_survive_repeated_site_escaping(self):
        draft = {"title": "Microsoft&amp;amp;#39;s", "title_2": "SonicWall's", "content_html": "<p>&amp;</p>"}
        normalized = publication_text(draft)
        self.assertEqual(normalized["title"], "Microsoft’s")
        self.assertEqual(normalized["title_2"], "SonicWall’s")
        self.assertEqual(normalized["content_html"], draft["content_html"])
        title = normalized["title"]
        for _ in range(10):
            title = html.escape(title)
        self.assertEqual(title, normalized["title"])
        self.assertEqual(publication_text(normalized), normalized)

    def test_nested_entities_and_unicode(self):
        for encoded, expected in [
            ("The Impact of Microsoft&amp;amp;#39;s Takedown on Phishing Networks: A Balancing Act for Businesses",
             "The Impact of Microsoft's Takedown on Phishing Networks: A Balancing Act for Businesses"),
            ("Microsoft&#39;s", "Microsoft's"),
            ("Microsoft&amp;#x27;s", "Microsoft's"),
            ("Privacy &amp;amp; Trust &amp;quot;Today&amp;quot;", 'Privacy & Trust "Today"'),
            ("Diseño, café y tecnología", "Diseño, café y tecnología"),
            ("R&D costs < $100", "R&D costs < $100"),
        ]:
            with self.subTest(encoded=encoded):
                self.assertEqual(decode_entities(encoded), expected)
                self.assertEqual(decode_entities(expected), expected)
                rendered = BeautifulSoup("<h1>" + html.escape(decode_entities(encoded)) + "</h1>", "html.parser")
                self.assertEqual(rendered.h1.get_text(), expected)

    def test_only_plain_text_fields_are_decoded(self):
        markup = '<p>&lt;script&gt; &amp; text <a href="https://example.org/?a=1&amp;b=2">Source</a></p>'
        draft = {"title": "Microsoft&amp;amp;#39;s", "subtitle": "R&amp;amp;D", "content_html": markup}
        result = normalize_article_text(draft)
        self.assertEqual(result["title"], "Microsoft's")
        self.assertEqual(result["subtitle"], "R&D")
        self.assertEqual(result["content_html"], markup)
        self.assertEqual(draft["title"], "Microsoft&amp;amp;#39;s")
