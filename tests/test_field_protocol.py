"""Field-only context travels through the same validator as ordinary Ask."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'native'))
from common import SessionError, question_input


class FieldProtocolTests(unittest.TestCase):
    def test_exact_context_including_empty_and_whitespace_only_fields(self):
        for text in ('', ' \t\n ', '123\n  💫\n'):
            page = {'source': 'field', 'title': 'Text field', 'text': text, 'origin': 'https://fixture.test'}
            payload = json.loads(question_input({'question': 'fixture', 'page': page}))
            self.assertEqual(payload, {'question': 'fixture', 'page': page})

    def test_field_bound_and_ordinary_page_validation(self):
        for source, text in [('field', 'x' * 24001), ('page', ''), ('selection', '\t'), ('unknown', 'x')]:
            request = {'question': 'fixture', 'page': {
                'source': source, 'title': 'Fixture', 'text': text, 'origin': 'https://fixture.test',
            }}
            with self.subTest(source=source), self.assertRaises(SessionError):
                question_input(request)


if __name__ == '__main__':
    unittest.main()
