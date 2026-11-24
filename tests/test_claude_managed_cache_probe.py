"""Fixture-only checks of the diagnostic cache rule."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from claude_managed_cache_probe import literal_cache_rule

class CacheRuleTests(unittest.TestCase):
    def test_read_is_literal_and_does_not_grant_writes(self):
        self.assertEqual(literal_cache_rule(Path('/fixture/home')),
            '(allow file-read* (literal "/fixture/home/.claude/remote-settings.json"))\n')

if __name__=='__main__':unittest.main()
