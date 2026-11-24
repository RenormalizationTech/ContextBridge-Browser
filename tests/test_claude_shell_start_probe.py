"""Synthetic-only fixed-output classifier checks."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from claude_shell_start_probe import classify

class ShellClassificationTests(unittest.TestCase):
    def test_sanitizes_paths_and_unknown_data(self):
        self.assertEqual(classify(b'sh: /tmp/synthetic-secret: Permission denied'),('permission','temp+shell'))
        self.assertEqual(classify(b'private synthetic-secret'),('other','no_known_path_hint'))
        self.assertEqual(classify(b''),('empty','no_known_path_hint'))
        self.assertEqual(classify(b'getcwd: Operation not permitted'),('permission','cwd'))

if __name__=='__main__':unittest.main()
