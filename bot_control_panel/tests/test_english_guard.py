from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from english_guard import validate_english_draft


class EnglishGuardTests(unittest.TestCase):
    def test_english_article_and_proper_names_are_allowed(self):
        validate_english_draft({'title': 'Local residents prepare for the election', 'tag_1': 'Arkansas',
            'content': '<p>José García said that residents should check the official website for election dates.</p>'})

    def test_spanish_body_is_blocked_despite_english_title(self):
        with self.assertRaises(ValueError):
            validate_english_draft({'title': 'Local election coverage',
                'content': '<p>Los residentes de la ciudad pueden consultar los resultados de las elecciones.</p>'})

    def test_spanish_title_and_short_tags_are_blocked(self):
        for field, value in (('title', 'Las elecciones de la ciudad comienzan esta semana'), ('tag_1', 'Noticias'),
                             ('subtitle', 'Información sobre la comunidad')):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_english_draft({field: value})

    def test_spanish_sentence_inside_english_article_is_blocked(self):
        with self.assertRaises(ValueError):
            validate_english_draft({'content': 'The city will hold a public meeting on Friday. '
                'Residents should check the official schedule before attending. '
                'Los vecinos pueden participar en las actividades durante toda la tarde.'})

    def test_html_attributes_and_source_urls_are_not_article_language(self):
        validate_english_draft({'content': '<p>The city will hold a public meeting on Friday. '
            '<a href="https://example.test/noticias">Read the source report</a>.</p>'})

    def test_photographer_names_do_not_block_an_english_credit(self):
        validate_english_draft({'content': 'The city will hold a public meeting on Friday. '
            'Arkansas State Capitol in Little Rock (archive photograph, 2009-06-03). '
            'Photo: Daniel Schwen / Wikimedia Commons. CC BY-SA 4.0. '
            'Image resized and re-encoded for the website.'})
