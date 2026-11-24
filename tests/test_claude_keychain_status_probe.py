"""Synthetic-only tests; never invoke Claude or inspect user files."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_keychain_status_probe as probe


class PreparedProbeTests(unittest.TestCase):
    def test_refuses_before_scratch_or_launch_without_every_opt_in(self):
        variants = ([], ['--run-status'], ['--allow-keychain-db-read'],
                    ['--run-status','--allow-keychain-db-read'],
                    ['--general-mach-lookup'],
                    ['--run-status','--allow-keychain-db-read','--claude','relative'])
        for arguments in variants:
            with self.subTest(arguments=arguments), patch.object(probe.subprocess, 'Popen') as launch, \
                 patch.object(probe.tempfile, 'mkdtemp') as scratch, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit): probe.main(arguments)
                launch.assert_not_called(); scratch.assert_not_called()

    def test_profile_has_only_requested_fixture_allowances(self):
        home = Path('/fixture/home'); scratch = Path('/fixture/scratch')
        profile = probe.profile_for(scratch, Path('/fixture/claude'), home,
                                    [Path('/fixture/bin/sh'),Path('/fixture/bin/security')])
        self.assertIn('(allow file-read* (literal "/fixture/home/Library/Keychains/login.keychain-db"))', profile)
        self.assertIn('(deny file-read* (subpath "/fixture/home/Documents/ContextBridge"))', profile)
        self.assertIn('(deny network*)', profile)
        self.assertIn('(deny file-write*)', profile)
        self.assertIn('(deny process-exec)', profile)
        self.assertIn('(allow process-fork)', profile)
        self.assertNotIn('(allow file-read* (subpath "/fixture/home"))', profile)
        self.assertNotIn('(allow file-read* (subpath "/fixture/home/Library/Keychains"))', profile)

    def test_general_mach_changes_only_lookup_rules(self):
        args=(Path('/fixture/scratch'),Path('/fixture/claude'),Path('/fixture/home'),
              [Path('/fixture/bin/sh'),Path('/fixture/bin/security')])
        selected=probe.profile_for(*args)
        general=probe.profile_for(*args,general_mach=True)
        rules='(deny mach-lookup)\n(allow mach-lookup (global-name "com.apple.securityd.xpc") (global-name "com.apple.cfprefsd.daemon"))\n'
        self.assertEqual(selected.replace(rules,''),general)
        self.assertEqual(probe.parser().parse_args([]).general_mach_lookup,False)
        self.assertTrue(probe.parser().parse_args(['--general-mach-lookup']).general_mach_lookup)

    def test_classifier_returns_only_allowlisted_categories(self):
        self.assertEqual(probe.classify(b'{"loggedIn":true,"secret":"synthetic-secret"}'), 'logged_in')
        self.assertEqual(probe.classify(b'{"loggedIn":false,"secret":"synthetic-secret"}'), 'not_logged_in')
        self.assertEqual(probe.classify(b'{"loggedIn":"synthetic-secret"}'), 'unknown')
        self.assertEqual(probe.classify(b'x' * (probe.MAX_OUTPUT + 1)), 'output_limit')
        self.assertEqual(probe.classify(b'{invalid synthetic-secret'), 'unknown')

    def test_details_classifier_discards_unrecognized_and_private_fields(self):
        self.assertEqual(probe.classify_details(b'{"loggedIn":true,"authMethod":"claude.ai",'
            b'"apiProvider":"firstParty","subscriptionType":"pro","email":"synthetic-secret"}'),
            ('logged_in','claude.ai','firstParty','pro'))
        self.assertEqual(probe.classify_details(b'{"loggedIn":false,"authMethod":"synthetic-secret",'
            b'"apiProvider":[],"subscriptionType":"synthetic-secret"}'),
            ('not_logged_in','unknown','unknown','unknown'))
        self.assertEqual(probe.classify_details(b'bad secret'),('unknown','unknown','unknown','unknown'))

    def test_cleanup_never_prints_exception_and_retains_on_unverified_group(self):
        output = io.StringIO()
        with patch.object(probe.os, 'killpg', side_effect=PermissionError('synthetic-secret')), \
             patch.object(probe.shutil, 'rmtree') as remove, contextlib.redirect_stdout(output):
            process = type('FakeProcess', (), {'pid': 123, 'stdout': None})()
            probe.cleanup(Path('/fixture/scratch'), process)
        remove.assert_not_called()
        self.assertIn('/fixture/scratch', output.getvalue())
        self.assertNotIn('synthetic-secret', output.getvalue())


if __name__ == '__main__': unittest.main()
