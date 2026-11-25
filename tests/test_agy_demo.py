"""Synthetic profile, bounded write and cleanup checks; no agy or credentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
import agy_demo
from common import SessionError
from runtime import scratch_sandbox_profile


class AgyDemoTests(unittest.TestCase):
    def test_profile_keeps_fork_and_outside_file_restrictions(self):
        profile=scratch_sandbox_profile(Path('/fixture/scratch'),Path('/fixture/agy'))
        for rule in ('(deny file-read*)','(deny file-write*)','(deny process-fork)','(deny process-exec)',
                     '(allow file-read* (subpath "/fixture/scratch"))','(deny mach-lookup)'):
            self.assertIn(rule,profile)
        self.assertNotIn('(allow file-read* (subpath "/fixture/home"))',profile)
        self.assertNotIn('(allow file-read*)',profile)

    def test_private_state_and_agent_working_directory(self):
        with tempfile.TemporaryDirectory(prefix='agy-launch-') as temp:
            scratch=Path(temp).resolve()
            with patch.object(agy_demo.subprocess,'Popen',return_value=object()) as popen:
                agy_demo.launch(Path(sys.executable),scratch)
            args=popen.call_args.args[0];kwargs=popen.call_args.kwargs
            self.assertEqual(args[4],str(Path(sys.executable).resolve()))
            self.assertEqual(kwargs['cwd'],scratch)
            self.assertEqual(kwargs['env']['HOME'],str(Path.home()))
            self.assertEqual(kwargs['env']['TMPDIR'],str(scratch))
            self.assertNotIn('--app-data-dir',args);self.assertNotIn('--gemini-dir',args)
            self.assertEqual(args[args.index('--agent')+1],agy_demo.ASK_AGENT)
            agent=(scratch/'.agents/agents'/f'{agy_demo.ASK_AGENT}.md').read_text()
            self.assertIn('tools: [view_file, grep_search, find_by_name, list_dir]',agent)
            self.assertIn('inheritMcp: false',agent)
            self.assertNotIn('run_command',agent)

    def test_ask_accepts_arbitrary_cli_releases_and_checks_agent_fallback(self):
        class Pipe:
            def readline(self,*args):return b''
        process=type('Fake',(),{'stdout':Pipe()})()
        for version in ('99.7.42',None):
            client=agy_demo.BufferedClient(process,lambda _:None);client.pending=(1,'initialize')
            result={'protocolVersion':1}
            if version:result['agentInfo']={'version':version}
            self.assertEqual(client._handle({'id':1,'result':result}),('initialize',None))
            client.stopping.set()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);log=root/'acp.log'
            with self.assertRaises(SessionError):agy_demo.check_agent_log(root)
            log.write_text('Agent "fixture" not found, falling back to default')
            with self.assertRaises(SessionError):agy_demo.check_agent_log(root)
            log.write_text('synthetic startup');agy_demo.check_agent_log(root)

    def test_unexpected_tool_kind_during_prompt_fails_closed(self):
        class Pipe:
            def readline(self,*args):return b''
        process=type('Fake',(),{'stdout':Pipe()})()
        for kind in ('execute','edit','delete','other',None):
            client=agy_demo.BufferedClient(process,lambda _:None)
            client.session_id='fixture';client.pending=(2,'session/prompt')
            event={'method':'session/update','params':{'sessionId':'fixture',
                'update':{'sessionUpdate':'tool_call','kind':kind}}}
            with self.assertRaises(agy_demo.ACPError):client._handle(event)
            client.stopping.set()

    def test_blocked_input_does_not_block_cancellation(self):
        with tempfile.TemporaryDirectory(prefix='agy-blocked-input-') as temp:
            process=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],cwd=temp,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,bufsize=0)
            os.set_blocking(process.stdin.fileno(),False)
            client=agy_demo.BufferedClient(process,agy_demo.stop_group)
            try:
                client.session_id='synthetic';client.prompt('x'*200000)
                for _ in range(100):client.flush()
                self.assertTrue(client.outgoing)
                start=time.monotonic();client.cancel()
                self.assertLess(time.monotonic()-start,1)
                self.assertTrue(client.cancelled)
                self.assertIn(b'session/cancel',client.outgoing)
            finally:client.close()
            self.assertIsNotNone(process.returncode)

    def test_group_signal_failure_does_not_reap(self):
        fake=type('Fake',(),{'pid':123})()
        with patch.object(agy_demo.os,'killpg',side_effect=PermissionError()):
            with self.assertRaises(SessionError):agy_demo.stop_group(fake)

    def test_repeated_cancellation_does_not_extend_deadline(self):
        class FakeClient:
            cancelled=False
            def cancel(self):self.cancelled=True
        client=FakeClient();deadline=agy_demo.request_cancel(client,180,10)
        self.assertEqual(deadline,15)
        self.assertEqual(agy_demo.request_cancel(client,deadline,14),15)


if __name__=='__main__':unittest.main()
