"""Synthetic Antigravity ACP fixture; no real CLI, login, or model traffic."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native/experimental'))
from copilot_acp import ACPError, Client


class AgyACPFixtureTests(unittest.TestCase):
    def launch(self, mode):
        temp=tempfile.TemporaryDirectory(prefix='agy-acp-fixture-')
        self.addCleanup(temp.cleanup)
        env={'HOME':temp.name,'TMPDIR':temp.name,'XDG_CONFIG_HOME':temp.name,
             'XDG_DATA_HOME':temp.name,'XDG_CACHE_HOME':temp.name,'PATH':'/usr/bin:/bin','LANG':'C'}
        process=subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/agy_fake_acp.py'),mode,temp.name],
                                 cwd=temp.name,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL,bufsize=0)
        client=Client(process)
        self.addCleanup(client.close)
        return client,temp.name

    def test_initialization_stream_rejection_followup_and_cancellation(self):
        client,cwd=self.launch('normal')
        client.initialize();self.assertEqual(client.receive(3),('initialize',None))
        client.new_session(cwd);self.assertEqual(client.receive(3),('session/new',None))
        client.prompt('synthetic page question')
        self.assertIsNone(client.receive(3))  # permission rejected
        self.assertIsNone(client.receive(3))  # unsupported filesystem RPC denied
        self.assertIsNone(client.receive(3))  # update for another session ignored
        self.assertEqual(client.receive(3),('delta','synthetic α'))
        self.assertEqual(client.receive(3),('done','end_turn'))
        client.prompt('synthetic follow-up');client.cancel()
        self.assertIsNone(client.receive(3))  # pending permission cancelled
        self.assertIsNone(client.receive(3))  # late delta ignored
        self.assertEqual(client.receive(3),('done','cancelled'))
        self.assertEqual(client.process.wait(timeout=3),0)

    def test_bad_truncated_oversized_and_wrong_envelope_fail(self):
        for mode in ('bad-json','truncated','oversized','wrong-envelope'):
            with self.subTest(mode=mode):
                client,_=self.launch(mode)
                with self.assertRaises(ACPError):client.receive(3)

    def test_timeout_and_close_stop_owned_fake_process(self):
        client,_=self.launch('wait')
        with self.assertRaisesRegex(ACPError,'timed out'):client.receive(.05)
        client.close();self.assertIsNotNone(client.process.returncode)

    def test_session_start_failure_is_sanitized_and_cannot_prompt(self):
        for mode in ('invalid-session','server-error'):
            with self.subTest(mode=mode):
                client,cwd=self.launch(mode)
                client.initialize();self.assertEqual(client.receive(3),('initialize',None))
                client.new_session(cwd)
                with self.assertRaises(ACPError) as failure:client.receive(3)
                self.assertNotIn('synthetic-private-detail',str(failure.exception))
                with self.assertRaises(ACPError):client.prompt('synthetic')


if __name__=='__main__':unittest.main()
