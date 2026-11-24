"""Request boundary checks using fabricated input and a fake executable only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
sys.path.insert(0, str(ROOT / 'native/experimental'))
from common import SessionError
from claude_request_fixture import MAX_REQUEST, PAGE_INSTRUCTIONS, request

SESSION = '220e8400-e29b-41d4-a716-446655440000'


def message():
    return {'type': 'ask', 'question': 'synthetic question',
            'page': {'source': 'page', 'text': 'synthetic page', 'title': 'title',
                     'origin': 'https://example.invalid'},
            'attachment': {'name': 'sample.txt', 'text': '\ufeffsynthetic attachment'}}


class RequestTests(unittest.TestCase):
    def test_fake_cli_receives_one_frame_and_followup_resume(self):
        fake = ROOT / 'tests/claude_request_fake.py'
        with tempfile.TemporaryDirectory(prefix='claude-request-fixture-') as tmp:
            for session in (None, SESSION):
                flags, wire = request(message(), session)
                completed = subprocess.run([sys.executable, '-B', str(fake), *flags], input=wire,
                    cwd=tmp, env={'HOME': tmp, 'PATH': '/usr/bin:/bin', 'LANG': 'C'},
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3)
                self.assertEqual(completed.returncode, 0)
                self.assertEqual(completed.stdout, b'fixture-ok\n')
                self.assertEqual('--resume' in flags, session is not None)
                self.assertEqual(json.loads(json.loads(wire)['message']['content']),
                                 {key: message()[key] for key in ('question', 'page', 'attachment')})
                self.assertIn(PAGE_INSTRUCTIONS, flags)

    def test_full_valid_payload_fits_without_truncation(self):
        value = message(); value['question'] = '\U0001f642' * 4000
        value['page'].update(text='\U0001f642' * 24000, title='x' * 300, origin='y' * 2048)
        value['attachment']['text'] = '\ufeff' + 'x' * (16384 - 3)
        _, wire = request(value)
        self.assertLessEqual(len(wire), MAX_REQUEST)
        self.assertEqual(json.loads(json.loads(wire)['message']['content'])['page']['text'], value['page']['text'])
        self.assertEqual(json.loads(json.loads(wire)['message']['content'])['attachment']['text'], value['attachment']['text'])

    def test_invalid_context_and_preferences_rejected(self):
        for change in ({'page': None}, {'question': ' '}, {'model': 'unverified'}, {'effort': 'high'}, {'type': 'cancel'}):
            with self.subTest(field=next(iter(change))):
                value = message(); value.update(change)
                with self.assertRaises(SessionError): request(value)
        with self.assertRaises(SessionError): request(message(), 'not-a-session')
        value = message(); value['attachment']['text'] = 'x' * 16385
        with self.assertRaises(SessionError): request(value)


if __name__ == '__main__': unittest.main()
