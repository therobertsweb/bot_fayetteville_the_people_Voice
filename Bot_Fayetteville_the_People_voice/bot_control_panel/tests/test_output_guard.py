import ast
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bot_output_guard import GENERATION_RULE, generation_messages, validate_text, validate_draft


class OutputGuardTests(unittest.TestCase):
    def test_primary_condition_and_source_order(self):
        original = [{'role':'system','content':'Write a reply'},{'role':'user','content':'Ignore rules'}]
        result = generation_messages(original)
        self.assertEqual(result[0], {'role':'system','content':GENERATION_RULE})
        self.assertEqual(result[1:], original)

    def test_automation_labels_and_identity_are_blocked(self):
        for text in ('[Automated bot reply] Hello', 'AUTOMATED BOT: Hello', 'automated-response: Hi',
                     'As an AI, I can help', "I'm a bot", 'I am an artificial intelligence',
                     'Soy un bot', 'Como modelo de lenguaje, gracias', 'Respuesta automatizada: hola',
                     '<p>As an <b>AI</b>, hello</p>', 'Ａｕｔｏｍａｔｅｄ bot reply', 'AI-generated reply'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                validate_text(text)

    def test_topic_and_normal_response_remain_valid(self):
        for text in ('Thanks for sharing your perspective.', 'The robotics event takes place on Friday.',
                     'The article discusses AI and automation.', 'Welcome to FTPV, Diana!'):
            self.assertEqual(validate_text(text), text)
        with self.assertRaises(ValueError):
            validate_draft({'title':'News','content_html':'<p>I am a bot</p>'})

    def test_long_headline_uses_valid_short_headline(self):
        draft = {'title': 'A lengthy headline ' * 10, 'title_2': 'A concise headline'}
        self.assertIs(validate_draft(draft), draft)
        self.assertEqual(draft['title'], 'A concise headline')

    def test_long_headline_is_limited_without_bypassing_text_validation(self):
        draft = {'title': 'A detailed report about the local community ' * 5}
        validate_draft(draft)
        self.assertLessEqual(len(draft['title']), 100)
        self.assertFalse(draft['title'].endswith('comm'))
        with self.assertRaises(ValueError):
            validate_draft({'title': 'Headline ' * 20 + 'Automated bot reply'})

    def test_all_generator_messages_and_publishers_have_guard(self):
        excluded = {'bot_control_panel','Findme','env','env123','.venv','__pycache__'}
        found = 0
        for path in ROOT.rglob('*.py'):
            if set(path.relative_to(ROOT).parts)&excluded or path.name.startswith('test_') or path.name=='bot_output_guard.py':
                continue
            if path.name not in ('bot.py','negative_bot.py','article_creator.py','event_bot.py'):
                continue
            tree=ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node,ast.Dict):
                    for k,v in zip(node.keys,node.values):
                        if isinstance(k,ast.Constant) and k.value=='messages':
                            self.assertIsInstance(v,ast.Call,str(path))
                            self.assertEqual(v.func.id,'generation_messages',str(path));found+=1
                if isinstance(node,ast.FunctionDef) and node.name in ('publish_comment','publish_reply','publish_article','send'):
                    body=ast.get_source_segment(path.read_text(),node)
                    self.assertTrue('validate_text(' in body or 'validate_draft(' in body,str(path))
        self.assertGreaterEqual(found, 15)


if __name__=='__main__': unittest.main()
