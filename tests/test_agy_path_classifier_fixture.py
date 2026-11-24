"""Only synthetic strings; never launch a CLI or inspect the filesystem."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agy_path_classifier_fixture import classify_permission_hint

ROOTS = dict(installation='/fixture/install', config='/fixture/home/.agy', scratch='/fixture/scratch')


class PathHintTests(unittest.TestCase):
    def check(self, message, expected):
        with patch('os.stat', side_effect=AssertionError('filesystem access')), patch('os.open', side_effect=AssertionError('filesystem access')):
            result = classify_permission_hint(message, **ROOTS)
        self.assertEqual(result, expected)
        self.assertNotIn('secret', result)

    def test_path_families(self):
        for message, expected in (
            ('open /usr/lib/secret: permission denied', 'system_runtime'),
            ('read /fixture/install/bin/secret: permission denied', 'executable_installation'),
            ('open "/fixture/home/.agy/secret file": permission denied', 'agy_config'),
            ("write '/fixture/scratch/secret file': permission denied", 'scratch'),
            ('read /fixture/home/private/secret: permission denied', 'other_path'),
            ('read /fixture/scratch-other/secret: permission denied', 'other_path'),
        ):
            with self.subTest(expected=expected):
                self.check(message, expected)

    def test_ambiguous_or_unrecognized(self):
        self.check('open /usr/lib/secret and read /fixture/scratch/secret: permission denied', 'ambiguous')
        self.check('spawn failed; read /fixture/scratch/secret: permission denied', 'ambiguous')
        self.check('open /fixture/scratch/../secret: permission denied', 'other_operation')
        self.check('open relative/secret: permission denied', 'other_operation')
        self.check('permission denied ' + 'x' * 8192, 'other_operation')
        self.check('fork: permission denied', 'fork_exec_candidate')

    def test_overlapping_roots_fail_to_ambiguous(self):
        self.assertEqual(classify_permission_hint('open /usr/local/agy/secret', installation='/usr/local/agy', config='/fixture/config', scratch='/fixture/scratch'), 'ambiguous')

    def test_invalid_root_rejected_without_echo(self):
        with self.assertRaisesRegex(ValueError, '^invalid classification roots$'):
            classify_permission_hint('permission denied', installation='secret', config='/fixture/config', scratch='/fixture/scratch')


if __name__ == '__main__':
    unittest.main()
