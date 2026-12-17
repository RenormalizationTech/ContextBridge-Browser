"""Field-only context travels through the same validator as ordinary Ask."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'native'))
from common import SessionError, question_input


class FieldProtocolTests(unittest.TestCase):
    def test_overleaf_reference_preserves_selection_and_both_sides(self):
        for before, text, after in [('', 'x', ''), ('💫' * 24000, '💫' * 12000, 'a' * 48000)]:
            page = dict(source='field', origin='https://overleaf.com', title='main.tex',
                        before=before, text=text, after=after)
            request = dict(question='Explain', page=dict(page, overleaf=True))
            self.assertEqual(json.loads(question_input(request))['page'], page)

    def test_invalid_overleaf_reference(self):
        page = dict(source='field', origin='https://www.overleaf.com', title='main.tex',
                    overleaf=True, before='a', text='b', after='c')
        for key in ('before', 'after', 'overleaf'):
            incomplete = page.copy()
            del incomplete[key]
            with self.subTest(missing=key), self.assertRaises(SessionError):
                question_input(dict(question='Explain', page=incomplete))
        for key, value in [('before', None), ('after', 1), ('before', '\ud800'), ('text', ''),
                           ('text', '💫' * 12000 + 'x'), ('after', '💫' * 59999 + 'x'),
                           ('source', 'selection'), ('origin', 'https://fixture.test'), ('overleaf', 1)]:
            with self.subTest(invalid=key), self.assertRaises(SessionError):
                question_input(dict(question='Explain', page={**page, key: value}))

    def test_explicit_overleaf_field_utf16_limit(self):
        page = dict(source='field', title='main.tex', overleaf=True, text='💫' * 60000)
        for origin in ('https://overleaf.com', 'https://www.overleaf.com'):
            page['origin'] = origin
            payload = json.loads(question_input(dict(question='fixture', page=page)))
            self.assertEqual(payload['page']['text'], page['text'])
            self.assertNotIn('overleaf', payload['page'])
        for change in (dict(text=page['text'] + 'a'), dict(text='\ud800'), dict(overleaf=1),
                       dict(source='page'), dict(source='selection'), dict(origin='https://overleaf.com/'),
                       dict(origin='https://overleaf.com.invalid'), dict(origin='http://overleaf.com')):
            with self.subTest(keys=list(change)), self.assertRaises(SessionError):
                question_input(dict(question='fixture', page={**page, **change}))
        del page['overleaf']
        with self.assertRaises(SessionError):
            question_input(dict(question='fixture', page=page))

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
