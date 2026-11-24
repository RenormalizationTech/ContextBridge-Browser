"""Disposable no-credential tests of the actual supervisor under a fixture owner."""
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('sdk_watchdog_fixture.py')


class SDKWatchdogFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='sdk-watchdog-fixture-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        sdk = self.root/'node_modules/@microsoft/copilot-sdk'
        platform = self.root/'node_modules/@microsoft/copilot-sdk-darwin-arm64'
        sdk.mkdir(parents=True); (platform/'prebuilds/darwin-arm64').mkdir(parents=True)
        (sdk/'package.json').write_text(json.dumps({'version':'2.0.1','copilotRuntime':{'version':'1.0.114'}}))
        (platform/'package.json').write_text(json.dumps({'version':'2.0.1'}))
        runtime = platform/'prebuilds/darwin-arm64/copilot-runtime'
        shutil.copyfile('/bin/cat',runtime); runtime.chmod(0o700)

    def launch(self, pause='none', fail=False):
        cr,cw=os.pipe(); gr,gw=os.pipe()
        try:
            p=subprocess.Popen([sys.executable,'-u','-B',str(SCRIPT),str(self.root),str(cr),str(gr),pause,str(int(fail))],
                               stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,pass_fds=(cr,gr),bufsize=0)
        finally: os.close(cr);os.close(gr)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.kill() if p.poll() is None else None)
        return p,cw,gw

    def recv(self,p):
        self.assertTrue(select.select([p.stdout],[],[],5)[0], 'fixture status timed out')
        return json.loads(p.stdout.readline())

    def test_disconnect_before_start(self):
        p,c,g=self.launch('before')
        try:
            self.assertEqual(self.recv(p)['event'],'constructed')
            os.close(c);c=-1
            self.assertEqual(self.recv(p)['event'],'cleaned')
            self.assertEqual(p.wait(timeout=5),0)
            self.assertFalse(list(self.root.glob('contextbridge-sdk-supervisor-*')))
        finally:
            if c>=0:os.close(c)
            os.close(g)

    def test_disconnect_after_launch_before_ack(self):
        p,c,g=self.launch('after')
        try:
            self.recv(p); spawned=self.recv(p)
            self.assertEqual(spawned['event'],'spawned'); os.killpg(spawned['group'],0)
            os.close(c);c=-1
            self.assertEqual(self.recv(p)['event'],'cleaned');self.assertEqual(p.wait(timeout=5),0)
            self.assertFalse(Path(spawned['scratch']).exists())
            with self.assertRaises(ProcessLookupError):os.killpg(spawned['group'],0)
        finally:
            if c>=0:os.close(c)
            os.close(g)

    def test_ready_disconnect_kills_group_and_removes_scratch(self):
        p,c,g=self.launch('after')
        try:
            self.recv(p);spawned=self.recv(p);os.write(g,b'G')
            owned=self.recv(p);self.assertEqual(owned,{'event':'owned','group':spawned['group']})
            os.close(c);c=-1
            self.assertEqual(self.recv(p)['event'],'cleaned');self.assertEqual(p.wait(timeout=5),0)
            self.assertFalse(Path(spawned['scratch']).exists())
            with self.assertRaises(ProcessLookupError):os.killpg(spawned['group'],0)
        finally:
            if c>=0:os.close(c)
            os.close(g)

    def test_parent_death_cleans_actual_supervisor_group(self):
        p=subprocess.Popen([sys.executable,'-u','-B',str(SCRIPT),'parent',str(self.root)],
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        self.addCleanup(p.stdout.close);self.addCleanup(p.stdin.close)
        self.addCleanup(lambda: p.kill() if p.poll() is None else None)
        self.assertEqual(self.recv(p)['event'],'constructed');spawned=self.recv(p)
        self.assertEqual(self.recv(p),{'event':'owned','group':spawned['group']})
        p.stdin.write(b'X');p.stdin.flush();self.assertEqual(p.wait(timeout=5),0)
        self.assertEqual(self.recv(p)['event'],'cleaned')
        self.assertFalse(Path(spawned['scratch']).exists())
        with self.assertRaises(ProcessLookupError):os.killpg(spawned['group'],0)

    def test_broken_status_channel_cleans_actual_supervisor_group(self):
        p,c,g=self.launch('after')
        try:
            self.recv(p);spawned=self.recv(p);p.stdout.close();os.write(g,b'G')
            self.assertEqual(p.wait(timeout=5),0)
            self.assertFalse(Path(spawned['scratch']).exists())
            with self.assertRaises(ProcessLookupError):os.killpg(spawned['group'],0)
        finally:os.close(c);os.close(g)

    def test_failed_group_signal_retains_supervisor_scratch(self):
        p,c,g=self.launch('after',fail=True); group=None
        try:
            self.recv(p);spawned=self.recv(p);group=spawned['group']
            os.close(c);c=-1
            result=self.recv(p);self.assertEqual(result['event'],'retained')
            self.assertEqual(result['scratch'],spawned['scratch']);self.assertTrue(Path(spawned['scratch']).exists())
            self.assertEqual(p.wait(timeout=5),0)
        finally:
            if c>=0:os.close(c)
            os.close(g)
            if group is not None:
                try:os.killpg(group,signal.SIGKILL)
                except ProcessLookupError:pass


if __name__=='__main__':unittest.main()
