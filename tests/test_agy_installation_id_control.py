"""Synthetic rule construction tests; no real agy or user files."""
from pathlib import Path
import sys
import os
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from agy_installation_id_control import literal_rule, validate_metadata

class InstallationIdRuleTests(unittest.TestCase):
    def test_only_literal_read_is_granted(self):
        self.assertEqual(literal_rule(Path('/fixture/home')),
            '(allow file-read* (literal "/fixture/home/.gemini/antigravity-cli/installation_id"))\n')
        with self.assertRaises(ValueError):literal_rule(Path('/'))
        with self.assertRaises(ValueError):literal_rule(Path('relative'))

    def test_metadata_validation_rejects_links_wrong_owner_and_special_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve();directory=home/'.gemini/antigravity-cli';directory.mkdir(parents=True)
            target=directory/'installation_id';target.write_bytes(b'synthetic-private')
            with patch('builtins.open',side_effect=AssertionError('must not read file contents')):
                validate_metadata(home)
            with patch('agy_installation_id_control.os.geteuid',return_value=os.geteuid()+10000):
                with self.assertRaises(ValueError):validate_metadata(home)
            target.unlink();sibling=directory/'sibling';sibling.write_bytes(b'fixture');target.symlink_to(sibling)
            with self.assertRaises(ValueError):validate_metadata(home)
            target.unlink();os.link(sibling,target)
            with self.assertRaises(ValueError):validate_metadata(home)
            target.unlink();sibling.unlink();os.mkfifo(target)
            with self.assertRaises(ValueError):validate_metadata(home)
            target.unlink();directory.rmdir();directory.symlink_to(home)
            with self.assertRaises((OSError,ValueError)):validate_metadata(home)

if __name__=='__main__':unittest.main()
