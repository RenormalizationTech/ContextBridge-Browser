"""Synthetic-only sanitizer checks."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from agy_empty_diagnostic import sanitize, path_hint

class SanitizerTests(unittest.TestCase):
    def test_redacts_identifiers_and_preserves_error_context(self):
        text='open /private/tmp/fixture/private: Permission denied; https://example.invalid/x id 1234567890abcdef account@example.invalid'
        result=sanitize(text)
        for secret in ('/private/tmp','example.invalid','1234567890abcdef','account@'):self.assertNotIn(secret,result)
        self.assertIn('Permission denied',result)
    def test_rejects_oversize(self):self.assertEqual(sanitize('x'*8193),'unavailable')
    def test_hint_identifies_only_fixture_families(self):
        kw=dict(scratch=Path('/fixture/scratch'),home=Path('/fixture/scratch/home'),app=Path('/fixture/scratch/app'),
                gemini=Path('/fixture/scratch/gemini'),executable=Path('/fixture/bin/agy'))
        self.assertEqual(path_hint('must not be absolute: /fixture/scratch/gemini/file',**kw),'gemini')
        self.assertEqual(path_hint('must not be absolute: /system/private',**kw),'other')
        self.assertEqual(path_hint('no path here',**kw),'unknown')

if __name__=='__main__':unittest.main()
