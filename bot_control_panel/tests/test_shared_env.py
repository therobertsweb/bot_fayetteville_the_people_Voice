import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from shared_env import load_shared_env


class SharedEnvTests(unittest.TestCase):
    def test_common_and_bot_specific_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text('DEEPSEEK_API_KEY="shared-key"\n'
                            'OPENAI_API_KEY="common-openai"\n'
                            'BOT__bot_people__OPENAI_API_KEY="people-openai"\n'
                            'BOT__comment_V004__SITE_BASE_URL="https://example.org"\n')
            with patch.dict(os.environ, {}, clear=True):
                load_shared_env('bot_people', path)
                self.assertEqual(os.environ['DEEPSEEK_API_KEY'], 'shared-key')
                self.assertEqual(os.environ['OPENAI_API_KEY'], 'people-openai')
                self.assertNotIn('SITE_BASE_URL', os.environ)

    def test_exported_variable_keeps_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text('OPENAI_API_KEY="common"\nBOT__bot_people__OPENAI_API_KEY="scoped"\n')
            with patch.dict(os.environ, {'OPENAI_API_KEY': 'exported'}, clear=True):
                load_shared_env('bot_people', path)
                self.assertEqual(os.environ['OPENAI_API_KEY'], 'exported')
