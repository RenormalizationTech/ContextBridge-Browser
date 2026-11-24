"""Synthetic candidate profile checks; no real CLI, home or credentials."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from claude_sandbox import candidate_profile


class CandidateProfileTests(unittest.TestCase):
    def setUp(self):
        self.args=(Path('/fixture/scratch'),Path('/fixture/cli'),Path('/fixture/home'),
                   Path('/fixture/sh'),Path('/fixture/security'))

    def test_network_is_the_only_rule_difference(self):
        offline=candidate_profile(*self.args,network=False)
        online=candidate_profile(*self.args,network=True)
        self.assertEqual(offline.replace('(deny network*)\n',''),online)
        self.assertIn('(deny file-write*)',online)
        self.assertIn('(allow file-read*)',online)
        self.assertIn('(deny process-exec)',online)
        self.assertIn('(allow process-fork)',online)
        self.assertIn('(allow process-exec (literal "/bin/bash"))',online)
        self.assertIn('(allow file-read* (literal "/bin/bash"))',online)
        self.assertNotIn('(allow process-exec (subpath "/bin"))',online)
        self.assertIn('(allow file-read* (literal "/fixture/home/Library/Keychains/login.keychain-db"))',online)
        self.assertIn('(deny file-read* (subpath "/fixture/home/Documents/ContextBridge"))',online)
        self.assertIn('(deny file-write* (subpath "/fixture/home/Documents/ContextBridge"))',online)
        self.assertNotIn('(allow file-read* (subpath "/fixture/home"))',online)

    def test_rejects_unsafe_or_ambiguous_arguments(self):
        invalid=[(Path('/fixture/home/scratch'),*self.args[1:]),
                 (Path('/'),*self.args[1:]),
                 (self.args[0],Path('/fixture/home/Documents/ContextBridge/tool'),*self.args[2:]),
                 (Path('relative'),*self.args[1:])]
        for args in invalid:
            with self.subTest(args=args),self.assertRaises(ValueError): candidate_profile(*args,network=False)
        with self.assertRaises(ValueError): candidate_profile(*self.args,network=1)


if __name__=='__main__':unittest.main()
