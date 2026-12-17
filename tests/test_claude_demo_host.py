"""Actual native-host framing against fake CLI; no real login or network."""
import json
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
from host import read_message


class ClaudeHostTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='claude-native-host-');self.addCleanup(self.tmp.cleanup)
        self.p=subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/claude_demo_fake_bootstrap.py')],
            cwd=self.tmp.name,env={'HOME':self.tmp.name,'TMPDIR':self.tmp.name,'PATH':'/usr/bin:/bin','LANG':'C'},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        self.addCleanup(self.stop)
    def stop(self):
        if not self.p.stdin.closed:self.p.stdin.close()
        try:self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:self.p.kill();self.p.wait(timeout=2);self.fail('host did not stop')
        self.p.stdout.close()
    def send(self,m):
        data = json.dumps(m, ensure_ascii=False).encode()
        self.p.stdin.write(struct.pack('=I', len(data)) + data)
    def receive(self):
        self.assertTrue(select.select([self.p.stdout],[],[],5)[0]);return read_message(self.p.stdout)
    def select(self):
        self.send({'type':'select_provider','provider':'claude'})
        selected = self.receive()
        self.assertEqual(selected['consent'], 'claude-cli-v2')
        self.assertIs(selected['overleafLarge'], True)
        self.assertIs(selected['overleafReference'], True)
        self.send({'type':'consent','provider':'claude','grant':True});self.assertTrue(self.receive()['granted'])
    def ask(self,q):
        self.send({'type':'ask','question':q,'page':{'source':'page','text':'synthetic','title':'fixture','origin':'https://example.invalid'},
                   'attachment':{'name':'fixture.txt','text':'synthetic'}})

    def test_overleaf_encoded_limit_preserves_session(self):
        self.select()
        # Fits the browser frame but expands past the provider limit after JSON escaping.
        page = dict(source='field', origin='https://overleaf.com', overleaf=True,
                    title='main.tex', text='é' * 100000)
        self.send(dict(type='ask', question='overflow', page=page))
        failure = self.receive()
        self.assertEqual(failure['status'], 'failed')
        self.assertIn('limit', failure['message'])
        page['text'] = 'x' * 120000
        self.send(dict(type='ask', question='first', page=page))
        self.assertEqual(self.receive()['text'], 'first')
        self.assertEqual(self.receive()['status'], 'completed')

    def test_catalog_auth_failure(self):
        self.send({'type':'models','provider':'claude'})
        event = self.receive()
        self.assertEqual((event['type'], event['diagnostic']), ('error', 'login_failed'))
        self.assertNotIn('synthetic-private', repr(event))

    def test_pre_init_auth_stderr(self):
        self.select()
        self.ask('stderr auth fixture')
        event = self.receive()
        self.assertEqual((event['type'], event['diagnostic']), ('error', 'login_failed'))

    def test_error_result_on_followup(self):
        self.select()
        self.ask('first')
        self.assertEqual(self.receive()['type'], 'delta')
        self.assertEqual(self.receive()['type'], 'done')
        self.ask('auth fixture')
        event = self.receive()
        self.assertEqual((event['type'], event['diagnostic']), ('error', 'login_failed'))

    def test_ambiguous_error_result(self):
        self.select()
        self.ask('ambiguous fixture')
        event = self.receive()
        self.assertEqual((event['type'], event['diagnostic']), ('error', 'result_error'))

    def test_stream_followup_and_cancel(self):
        self.select();self.ask('first');self.assertEqual(self.receive()['text'],'first');self.assertEqual(self.receive()['status'],'completed')
        self.ask('second');self.assertEqual(self.receive()['text'],'followup');self.assertEqual(self.receive()['status'],'completed')
        self.ask('cancel fixture');self.assertEqual(self.receive()['type'],'delta');self.send({'type':'cancel'})
        self.assertEqual(self.receive()['status'],'interrupted')
    def test_metadata_after_answer_keeps_completed_chat_available(self):
        self.select()
        self.ask('metadata fixture')
        self.assertEqual(self.receive(), {'type':'delta','text':'first'})
        self.assertEqual(self.receive(), {'type':'done','status':'completed'})
        self.ask('second')
        self.assertEqual(self.receive(), {'type':'delta','text':'followup'})
        self.assertEqual(self.receive(), {'type':'done','status':'completed'})
    def test_denied_consent_never_accepts_context(self):
        self.send({'type':'select_provider','provider':'claude'});self.receive()
        self.assertFalse((Path(self.tmp.name)/'fixture-launch-marker').exists())
        self.ask('private fixture');self.assertEqual(self.receive()['type'],'error')
        self.assertFalse((Path(self.tmp.name)/'fixture-launch-marker').exists())
    def test_disconnect_during_stream(self):
        self.select();self.ask('cancel fixture');self.assertEqual(self.receive()['type'],'delta')
        self.p.stdin.close();self.assertEqual(self.p.wait(timeout=5),0)
    def test_read_tool_stream_is_rejected_without_forwarding_tool_result(self):
        self.select();self.ask('read fixture')
        event=self.receive();self.assertEqual(event['type'],'error');self.assertNotIn('synthetic-private',repr(event))
    def test_tool_event_fails_without_forwarding_details(self):
        self.select();self.ask('tool fixture');event=self.receive()
        if event['type']=='delta':event=self.receive()
        self.assertEqual(event['type'],'error')
        self.assertEqual(event['diagnostic'],'unsupported_content')
        self.assertNotIn('synthetic-secret',repr(event))
    def test_stderr_permission_hint_is_sanitized(self):
        self.select();self.ask('permission fixture');event=self.receive()
        self.assertEqual(event['type'],'error');self.assertEqual(event['diagnostic'],'stderr_permission_hint')
        self.assertNotIn('synthetic-private',repr(event))


if __name__=='__main__':unittest.main()
