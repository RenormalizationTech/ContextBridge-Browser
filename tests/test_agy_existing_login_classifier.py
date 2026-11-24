"""Synthetic-only checks; never run agy or inspect credentials."""
from pathlib import Path
import contextlib
import io
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agy_existing_login_probe import argument_parser, classify, classify_config_hint, classify_installation_location, classify_error_data, classify_output, classify_auth_output, exchange, read_fixture_log, remove_path_overrides, report_cleanup, report_permission
import tempfile

SETTINGS='/synthetic/home/.gemini/antigravity-cli/settings.json'
SCRATCH='/synthetic/scratch'


class ClassificationTests(unittest.TestCase):
    def test_installation_location_is_exact_lexical_and_fixed(self):
        home=Path('/synthetic/home');root='/synthetic/home/.gemini/antigravity-cli'
        cases=[('open '+root+'/installation_id: denied','direct_cli_config'),
               ('open '+root+'/nested/installation_id: denied','nested_cli_config'),
               ('open /synthetic/other/installation_id: denied','other_location'),
               ('open '+root+'/../installation_id: denied','unknown'),
               ('open '+root+'/installation_id.bak: denied','unknown'),
               ('open '+root+'/installation_id: denied; open '+root+'/sub/installation_id: denied','mixed')]
        with patch('agy_existing_login_probe.os.stat',side_effect=AssertionError('filesystem access')):
            for message,expected in cases:
                with self.subTest(expected=expected):
                    result=classify_installation_location(message,home=home)
                    self.assertEqual(result,expected);self.assertNotIn('/synthetic',result)

    def test_config_hint_matches_only_documented_paths_and_fixed_operations(self):
        home=Path('/synthetic/home')
        cases=[('open /synthetic/home/.gemini/antigravity-cli/settings.json: permission denied',('settings','open')),
               ('read /synthetic/home/.gemini/antigravity-cli/keybindings.json: denied',('keybindings','read')),
               ('mkdir /synthetic/home/.gemini: operation not permitted',('gemini_directory','mkdir')),
               ('mkdir /synthetic/home/.gemini/config: denied',('config_directory','mkdir')),
               ('open /synthetic/home/.gemini/antigravity-cli/installation_id: denied',('installation_id_static_candidate','open')),
               ('open /synthetic/home/.gemini/antigravity-cli/antigravity_ide_installation_id: denied',('ide_installation_id_static_candidate','open')),
               ('open /synthetic/home/.gemini/antigravity-cli/log/acp-fixture.log: denied',('acp_log','open')),
               ('mkdir /synthetic/home/.gemini/antigravity-cli/updater: denied',('updater_directory','mkdir')),
               ('open /synthetic/home/.gemini/antigravity-cli/updater/update.lock: denied',('updater_lock','open')),
               ('open /synthetic/home/.gemini/antigravity-cli/installation-id: denied',('other_path','open')),
               ('open /synthetic/home/.gemini/../secret: denied',('unknown','unknown')),
               ('private-secret',('unknown','unknown'))]
        with patch('agy_existing_login_probe.os.stat',side_effect=AssertionError('filesystem access')):
            for message,expected in cases:
                with self.subTest(expected=expected):
                    result=classify_config_hint(message,home=home)
                    self.assertEqual(result,expected);self.assertNotIn('/synthetic',repr(result))

    def test_path_comparison_removes_only_selected_pairs(self):
        original=['sandbox','-p','same-profile','agy','--app-data-dir','app','--gemini-dir','/fixture/gemini','--log-file','/fixture/log']
        self.assertEqual(remove_path_overrides(original,default_app=True,default_gemini=False),
                         ['sandbox','-p','same-profile','agy','--gemini-dir','/fixture/gemini','--log-file','/fixture/log'])
        self.assertEqual(remove_path_overrides(original,default_app=True,default_gemini=True),
                         ['sandbox','-p','same-profile','agy','--log-file','/fixture/log'])
        with self.assertRaises(ValueError):remove_path_overrides(['agy'],default_app=True,default_gemini=False)

    def test_nested_data_reports_only_fixed_structure_and_hints(self):
        data={'data':{'message':'synthetic-private-token', 'cause':{'code':'EACCES',
              'message':'open /synthetic/secret: permission denied'},'untrusted-secret':'value'}}
        result=classify_error_data(data)
        self.assertEqual(result,('object','message+cause+code','permission_denied'))
        self.assertNotIn('secret',repr(result));self.assertNotIn('/synthetic',repr(result))
        self.assertEqual(classify_error_data({}),('absent','none','none'))
        self.assertEqual(classify_error_data({'data':None}),('null','none','none'))
        self.assertEqual(classify_error_data({'data':[{'error':'authentication required'},{'code':'ENOENT'}]}),
                         ('array','error+code','authentication_required+missing_path'))
        self.assertEqual(classify_error_data({'data':{'code':-32000}}),('object','code','authentication_required'))
        self.assertEqual(classify_error_data({'data':{'other':'permission denied'}}),('object','none','none'))
        self.assertTrue(classify_error_data({'data':['private']*40})[2].endswith('+truncated'))
        self.assertEqual(classify_error_data({'data':'x'*8193}),('string','none','none+truncated'))

    def test_auth_hints_require_line_local_explicit_outcomes(self):
        cases=[(b'cached login missing','cached_login_missing'),(b'cached credentials expired','cached_login_expired'),
               (b'error: failed to retrieve token: secret keyring is locked','keyring_failure'),
               (b'token refresh failed','refresh_failure'),(b'authentication failed','auth_failure'),
               (b'authentication succeeded','auth_success'),(b'authentication module started','unknown'),
               (b'credential cache loaded\nrequest failed','unknown'),(b'login not failed','unknown'),
               (b'credential synthetic-private-token','unknown')]
        for raw,expected in cases:
            with self.subTest(expected=expected):self.assertEqual(classify_auth_output(raw),expected)
        self.assertEqual(classify_auth_output(b'login succeeded\nkeyring access denied'), 'keyring_failure+auth_success')
        self.assertEqual(classify_auth_output(b'x'*65536+b'authentication failed'),'unknown')

    def test_process_output_categories_are_fixed_and_bounded(self):
        self.assertEqual(classify_output(b'fork/exec /synthetic/secret: operation not permitted'),
                         'process_launch+permission_hint')
        self.assertEqual(classify_output(b'open /synthetic/secret: permission denied; config error'),
                         'permission_hint+file_access_hint+configuration')
        self.assertEqual(classify_output(b'credential missing; command not found'),
                         'missing_runtime+authentication')
        self.assertEqual(classify_output(b'synthetic-private-token'), 'other')
        self.assertEqual(classify_output(b''), 'empty')
        self.assertEqual(classify_output(b'x'*65536+b'authentication'), 'other')

    def test_fixture_log_refuses_symlinks_and_hardlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);log=root/'acp.log';log.write_bytes(b'permission denied synthetic-private-token')
            self.assertEqual(read_fixture_log(root),'permission_hint')
            other=root/'other';log.rename(other);log.symlink_to(other)
            self.assertEqual(read_fixture_log(root),'unavailable')
            log.unlink();os.link(other,log)
            self.assertEqual(read_fixture_log(root),'unavailable')
    def check(self, message, category, operation):
        result=classify({'code':-32603,'message':message},SETTINGS,SCRATCH)
        self.assertEqual(result,(category,-32603,operation))
        self.assertNotIn('synthetic-private-token',repr(result))

    def test_permission_operation_hints(self):
        cases=[('fork/exec /synthetic/bin/agy: operation not permitted','fork_exec_candidate'),
               ('open "'+SETTINGS+'": permission denied','settings_path_candidate'),
               ('read /synthetic/home/other.txt: permission denied','outside_path_candidate'),
               ("write '"+SCRATCH+"/local file': permission denied",'scratch_path_candidate'),
               ('permission denied by unspecified service','other_operation'),
               ('spawn failed; open "'+SETTINGS+'": permission denied','ambiguous')]
        for message,operation in cases:
            with self.subTest(operation=operation):self.check(message,'permission_denied',operation)

    def test_unknown_path_forms_fail_to_other_without_exposing_details(self):
        for message in ('open relative/secret: permission denied',
                        'open /synthetic/scratch/../secret: permission denied',
                        'permission denied: synthetic-private-token',
                        'read "/synthetic/home/../private": operation not permitted'):
            with self.subTest():self.check(message,'permission_denied','other_operation')

    def test_other_errors_keep_previous_priority_and_ignore_nested_data(self):
        self.check('authentication required; permission denied','authentication_required','not_applicable')
        self.check('network unavailable; permission denied','network_unavailable','not_applicable')
        self.check('synthetic-private-token','other_error','not_applicable')
        result=classify({'code':True,'message':'unknown','data':{'message':'fork: permission denied'}},SETTINGS,SCRATCH)
        self.assertEqual(result,('other_error',None,'not_applicable'))
        self.assertEqual(classify(None,SETTINGS,SCRATCH),('invalid_error',None,'not_applicable'))

    def test_oversized_message_and_path_prefix_are_not_trusted(self):
        self.assertEqual(classify({'code':-1,'message':'permission denied '+('x'*8192)},SETTINGS,SCRATCH),
                         ('other_error',-1,'not_applicable'))
        self.check('open /synthetic/scratch-other/file: permission denied',
                   'permission_denied','outside_path_candidate')

    def test_path_classification_does_not_query_filesystem(self):
        with patch('agy_existing_login_probe.os.stat',side_effect=AssertionError('filesystem access')), \
             patch('agy_existing_login_probe.os.open',side_effect=AssertionError('filesystem access')):
            self.check('open /synthetic/home/other.txt: permission denied',
                       'permission_denied','outside_path_candidate')

    def test_fixed_failure_families_and_documented_auth_code(self):
        cases=[('Authentication required','authentication_required'),
               ('executable file not found: /synthetic/secret','missing_executable'),
               ('configuration file not found: /synthetic/secret','missing_config'),
               ('unknown option --synthetic-secret','unsupported_option'),
               ('DNS lookup failed for synthetic-secret','network_unavailable'),
               ('Agent execution terminated due to error. synthetic-private-token','agent_error'),
               ('failed to create session: synthetic-private-token','session_error'),
               ('ENOENT /synthetic/secret','other_error')]
        for message,category in cases:
            with self.subTest(category=category):self.check(message,category,'not_applicable')
        self.assertEqual(classify({'code':-32000,'message':'synthetic-secret'},SETTINGS,SCRATCH),
                         ('authentication_required',-32000,'not_applicable'))
        self.assertEqual(classify({'code':-32603,'message':'unrelated','data':{'message':'unknown option'}},SETTINGS,SCRATCH),
                         ('other_error',-32603,'not_applicable'))


class CleanupReportingTests(unittest.TestCase):
    def test_unverified_cleanup_retains_and_identifies_fixture(self):
        output = io.StringIO()
        with patch('agy_existing_login_probe.shutil.rmtree') as remove, contextlib.redirect_stdout(output):
            self.assertFalse(report_cleanup('/synthetic/local-fixture', False))
        remove.assert_not_called()
        self.assertIn('/synthetic/local-fixture', output.getvalue())

    def test_removal_failure_does_not_expose_exception(self):
        output = io.StringIO()
        with patch('agy_existing_login_probe.shutil.rmtree', side_effect=OSError('synthetic-secret-provider-error')), contextlib.redirect_stdout(output):
            self.assertFalse(report_cleanup('/synthetic/local-fixture', True))
        self.assertIn('/synthetic/local-fixture', output.getvalue())
        self.assertNotIn('synthetic-secret-provider-error', output.getvalue())

    def test_verified_cleanup_reports_success(self):
        output = io.StringIO()
        with patch('agy_existing_login_probe.shutil.rmtree') as remove, contextlib.redirect_stdout(output):
            self.assertTrue(report_cleanup('/synthetic/local-fixture', True))
        remove.assert_called_once_with('/synthetic/local-fixture')
        self.assertIn('owned_group_and_scratch_removed', output.getvalue())


class OptionalPathFamilyTests(unittest.TestCase):
    def test_option_is_explicit(self):
        parser = argument_parser()
        self.assertFalse(parser.parse_args([]).classify_path_families)
        self.assertTrue(parser.parse_args(['--classify-path-families']).classify_path_families)
        self.assertFalse(parser.parse_args([]).adapter_scratch_options)
        self.assertTrue(parser.parse_args(['--adapter-scratch-options']).adapter_scratch_options)

    def receive(self, error, families=None):
        process = SimpleNamespace(stdin=io.BytesIO())
        frame = json.dumps({'jsonrpc':'2.0', 'id':2, 'error':error}).encode() + b'\n'
        return exchange(process, bytearray(frame), 2, 'session/new', {}, SETTINGS, SCRATCH,
                        path_families=families)

    def test_default_and_opt_in_report_only_fixed_categories(self):
        error = {'code':-32603, 'message':'open /synthetic/home/.gemini/antigravity-cli/secret: permission denied'}
        families = dict(installation='/synthetic/install', config='/synthetic/home/.gemini/antigravity-cli', scratch=SCRATCH)
        default = self.receive(error)
        enabled = self.receive(error, families)
        self.assertEqual(default, ('permission_denied', -32603, 'outside_path_candidate', None))
        self.assertEqual(enabled, ('permission_denied', -32603, 'outside_path_candidate', 'agy_config'))
        for result, expected in ((default, 'session-operation: outside_path_candidate\n'),
                                 (enabled, 'session-operation: outside_path_candidate\nsession-path-family: agy_config\n')):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                report_permission('session', result[2], result[3])
            self.assertEqual(output.getvalue(), expected)
            self.assertNotIn('secret', output.getvalue())
            self.assertNotIn('/synthetic', output.getvalue())

    def test_nonpermission_never_gets_family(self):
        families = dict(installation='/synthetic/install', config='/synthetic/config', scratch=SCRATCH)
        self.assertEqual(self.receive({'code':-32603, 'message':'authentication required; open /synthetic/config/secret: permission denied'}, families),
                         ('authentication_required', -32603, 'not_applicable', None))


if __name__=='__main__':unittest.main()
