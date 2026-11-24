"""Synthetic ACP peer over native framing; no real agy or login."""
import json
import os
from pathlib import Path
import select
import shlex
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
from host import read_message


class NativeAgyFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='agy-native-fixture-');self.addCleanup(self.tmp.cleanup)
        launcher=Path(self.tmp.name,'fixture-host')
        launcher.write_text('#!/bin/sh\nexec '+shlex.quote(sys.executable)+' -B '+shlex.quote(str(ROOT/'tests/agy_fake_native_host.py'))+' "$@"\n')
        launcher.chmod(0o700)
        manifest={'name':'com.contextbridge.agyfixture','path':str(launcher),'type':'stdio','allowed_origins':['chrome-extension://fixture/']}
        Path(self.tmp.name,'manifest.json').write_text(json.dumps(manifest))
        self.process=subprocess.Popen([manifest['path']],cwd=self.tmp.name,env={'HOME':self.tmp.name,'TMPDIR':self.tmp.name,'PATH':'/usr/bin:/bin','LANG':'C'},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        self.addCleanup(self.stop)

    def stop(self):
        if not self.process.stdin.closed:self.process.stdin.close()
        try:self.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.process.kill();self.process.wait(timeout=2);self.fail('fixture did not stop')
        self.process.stdout.close()

    def send(self,message):
        data=json.dumps(message,ensure_ascii=False).encode();self.process.stdin.write(struct.pack('=I',len(data))+data)

    def receive(self):
        self.assertTrue(select.select([self.process.stdout],[],[],4)[0],'fixture timed out')
        return read_message(self.process.stdout)

    def ask(self,question):
        self.send({'type':'ask','question':question,'page':{'source':'page','title':'fixture','text':'synthetic page','origin':'https://example.invalid'},
                   'attachment':{'name':'fixture.txt','text':'synthetic attachment'}})

    def test_stream_followup_permission_denial_and_cancel(self):
        self.send({'type':'select_provider','provider':'agy'})
        self.assertEqual(self.receive()['protocol'],'agy-page-acp-v1')
        self.ask('first');self.assertEqual(self.receive(),{'type':'delta','text':'synthetic first'});self.assertEqual(self.receive()['status'],'completed')
        self.ask('followup');self.assertEqual(self.receive(),{'type':'delta','text':'synthetic follow-up'});self.assertEqual(self.receive()['status'],'completed')
        self.ask('cancel fixture');self.assertEqual(self.receive()['type'],'delta');self.send({'type':'cancel'})
        self.assertEqual(self.receive()['status'],'interrupted')

    def test_context_before_selection_is_rejected(self):
        self.ask('first');self.assertEqual(self.receive()['type'],'error')

    def test_invalid_context_and_oversized_acp_frame_fail_closed(self):
        self.send({'type':'select_provider','provider':'agy'});self.receive()
        self.send({'type':'ask','question':'missing page'})
        self.assertEqual(self.receive()['status'],'failed')
        self.send({'type':'ask','question':'x'*4000,'page':{'source':'page','title':'x'*300,
            'text':'\U0001f642'*24000,'origin':'https://example.invalid'}})
        self.assertEqual(self.receive()['status'],'failed')
        self.ask('first');self.assertEqual(self.receive()['type'],'delta')
        self.assertEqual(self.receive()['status'],'completed')

    def test_disconnect_stops_active_fake(self):
        self.send({'type':'select_provider','provider':'agy'});self.receive()
        self.ask('cancel fixture');self.assertEqual(self.receive()['type'],'delta')
        self.process.stdin.close();self.assertEqual(self.process.wait(timeout=4),0)


if __name__=='__main__':unittest.main()
