"""Synthetic-only tests; do not start the live fixture or access credentials."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import claude_live_native_probe as probe


class FakeHost(probe.Host):
    def __init__(self,events):self.events=list(events);self.sent=[]
    def send(self,message):self.sent.append(message)
    def receive(self,deadline):return self.events.pop(0)


class LiveProbeTests(unittest.TestCase):
    def test_default_refuses_before_scratch_or_launch(self):
        for args in ([],['--live-claude'],['--claude','/fixture/claude'],['--live-claude','--claude','relative']):
            with self.subTest(args=args),patch.object(probe.tempfile,'mkdtemp') as scratch, \
                 patch.object(probe.subprocess,'Popen') as launch,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):probe.main(args)
                scratch.assert_not_called();launch.assert_not_called()

    def test_launch_command_uses_real_host_and_ask_profile(self):
        cmd=probe.host_command('/fixture/claude')
        self.assertIn('--claude',cmd);self.assertEqual(cmd[cmd.index('--claude')+1],'/fixture/claude')
        profile=probe.candidate_profile(Path('/fixture/scratch'),Path('/fixture/claude'),Path('/fixture/home'),
                    Path('/fixture/sh'),Path('/fixture/security'),network=True)
        self.assertIn('(deny file-write*)',profile)
        self.assertIn('(deny process-exec)',profile)
        self.assertIn('(allow file-read* (literal "/fixture/home/Library/Keychains/login.keychain-db"))',profile)
        self.assertIn('(allow file-read*)',profile)
        self.assertIn('(deny file-read* (subpath "/fixture/home/Documents/ContextBridge"))',profile)
        self.assertIn('native/host.py',probe.host_command('/fixture/claude')[2])

    def test_handshake_binds_provider_consent(self):
        host=FakeHost([{'type':'provider_selected','provider':'claude','consent':'claude-local-read-v1',
                        'protocol':'claude-ask-v1','attachment':'utf8-text-v1'},
                       {'type':'consent','provider':'claude','granted':True}])
        host.handshake()
        self.assertEqual(host.sent,[{'type':'select_provider','provider':'claude'},
                                   {'type':'consent','provider':'claude','grant':True}])
        wrong=FakeHost([{'type':'provider_selected','provider':'other'}])
        with self.assertRaisesRegex(probe.FixtureFailure,'selection_failed'):wrong.handshake()
        self.assertEqual(len(wrong.sent),1)

    def test_turn_reports_categories_without_model_output(self):
        host=FakeHost([{'type':'delta','text':'synthetic-private '},{'type':'delta','text':'quin'},
                       {'type':'delta','text':'ce'},{'type':'done','status':'completed'}])
        result=host.turn('fixture')
        self.assertEqual(result,'marker_present');self.assertNotIn('synthetic-private',result)
        host=FakeHost([{'type':'delta','text':'synthetic-private'},{'type':'done','status':'interrupted'}])
        self.assertEqual(host.turn('fixture',cancel=True),'cancelled')
        self.assertEqual(host.sent[-1],{'type':'cancel'})
        host=FakeHost([{'type':'error','message':'synthetic-private'}])
        self.assertEqual(host.turn('fixture'),'helper_error')
        host=FakeHost([{'type':'error','message':'synthetic-private','diagnostic':'stderr_permission_hint'}])
        self.assertEqual(host.turn('fixture'),'helper_error_stderr_permission_hint')
        host=FakeHost([{'type':'error','diagnostic':'stderr_other_file_hint',
                        'diagnostic_path':'home_outside_config','diagnostic_operation':'write'}])
        self.assertEqual(host.turn('fixture'),'helper_error_stderr_other_file_hint__home_outside_config__write')
        host=FakeHost([{'type':'error','diagnostic':'stderr_other_file_hint',
                        'diagnostic_path':'synthetic-secret','diagnostic_operation':'write'}])
        self.assertEqual(host.turn('fixture'),'helper_error_stderr_other_file_hint')
        host=FakeHost([{'type':'error','diagnostic':'stderr_other_file_hint',
                        'diagnostic_path':'temp','diagnostic_operation':'access',
                        'diagnostic_temp':'scratch_ancestor_alias','diagnostic_temp_operation':'lstat'}])
        self.assertEqual(host.turn('fixture'),
            'helper_error_stderr_other_file_hint__temp__access__scratch_ancestor_alias__lstat')
        host=FakeHost([{'type':'error','diagnostic_temp':'synthetic-secret','diagnostic_temp_operation':'lstat'}])
        self.assertEqual(host.turn('fixture'),'helper_error')
        host=FakeHost([{'type':'error','diagnostic_temp_prefix':'documented_claude_temp_prefix'}])
        self.assertEqual(host.turn('fixture'),'helper_error__documented_claude_temp_prefix')
        host=FakeHost([{'type':'error','diagnostic_temp_prefix':'synthetic-secret'}])
        self.assertEqual(host.turn('fixture'),'helper_error')
        host=FakeHost([{'type':'error','diagnostic':'system_api_retry'}])
        self.assertEqual(host.turn('fixture'),'helper_error_system_api_retry')
        host=FakeHost([{'type':'error','diagnostic':'missing_session_rate_limit_event'}])
        self.assertEqual(host.turn('fixture'),'helper_error_missing_session_rate_limit_event')
        host=FakeHost([{'type':'error','diagnostic':'missing_session_result',
                        'diagnostic_result_subtype':'error_during_execution','diagnostic_startup_failure':'temp_dir_unusable'}])
        self.assertEqual(host.turn('fixture'),'helper_error_missing_session_result__result_error_during_execution__startup_temp_dir_unusable')
        host=FakeHost([{'type':'error','diagnostic':'missing_session_result',
                        'diagnostic_result_subtype':'synthetic-secret','diagnostic_startup_failure':'synthetic-secret'}])
        self.assertEqual(host.turn('fixture'),'helper_error_missing_session_result')
        host=FakeHost([{'type':'error','diagnostic':'api_http_403'}])
        self.assertEqual(host.turn('fixture'),'helper_error_api_http_403')
        host=FakeHost([{'type':'error','diagnostic':'api_http_401','diagnostic_retry_reason':'authentication_failed'}])
        self.assertEqual(host.turn('fixture'),'helper_error_api_http_401__reason_authentication_failed')
        host=FakeHost([{'type':'error','diagnostic':'api_http_401','diagnostic_retry_reason':'synthetic-secret'}])
        self.assertEqual(host.turn('fixture'),'helper_error_api_http_401')
        host=FakeHost([{'type':'error','diagnostic':'api_authentication_failed'}])
        self.assertEqual(host.turn('fixture'),'helper_error_api_authentication_failed')
        host=FakeHost([{'type':'error','diagnostic':'system_private'}])
        self.assertEqual(host.turn('fixture'),'helper_error')

    def test_attachment_is_sent_only_on_first_turn(self):
        host=FakeHost([{'type':'delta','text':'quince'},{'type':'done','status':'completed'},
                       {'type':'delta','text':'quince'},{'type':'done','status':'completed'}])
        self.assertEqual(host.turn('first',attachment=True),'marker_present')
        self.assertEqual(host.turn('followup'),'marker_present')
        self.assertIn('attachment',host.sent[0]);self.assertNotIn('attachment',host.sent[1])
        host=FakeHost([{'type':'error','diagnostic':'synthetic-private'}])
        self.assertEqual(host.turn('fixture'),'helper_error')

    def test_native_framing_against_fake_cli(self):
        with tempfile.TemporaryDirectory(prefix='claude-live-probe-fake-') as scratch:
            process=subprocess.Popen([sys.executable,'-B',str(probe.ROOT/'tests/claude_demo_fake_bootstrap.py')],
                cwd=scratch,env={'HOME':scratch,'TMPDIR':scratch,'PATH':'/usr/bin:/bin','LANG':'C'},
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
            try:
                os.set_blocking(process.stdin.fileno(),False);os.set_blocking(process.stdout.fileno(),False)
                host=probe.Host(process);host.handshake()
                self.assertEqual(host.turn('first'),'marker_absent')
                self.assertEqual(host.turn('followup'),'marker_absent')
                self.assertEqual(host.turn('cancel fixture',cancel=True),'cancelled')
            finally:
                process.stdin.close()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=2);self.fail('fixture did not stop')
                process.stdout.close()


if __name__=='__main__':unittest.main()
