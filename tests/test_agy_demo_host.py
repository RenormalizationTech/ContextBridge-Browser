"""Native host and opt-in ACP adapter against a fake peer only."""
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


class AgyHostTests(unittest.TestCase):
    provider = 'agy'
    consent_key = 'agy-cli-v1'

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='agy-native-host-');self.addCleanup(self.tmp.cleanup)
        self.p=subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/agy_demo_fake_bootstrap.py'),self.provider],cwd=self.tmp.name,
            env={'HOME':self.tmp.name,'TMPDIR':self.tmp.name,'PATH':'/usr/bin:/bin','LANG':'C'},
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
        self.send({'type':'select_provider','provider':self.provider})
        selected = self.receive()
        self.assertEqual(selected['consent'], self.consent_key)
        self.assertIs(selected['overleafLarge'], True)
        self.assertIs(selected['overleafReference'], True)
        self.send({'type':'consent','provider':self.provider,'grant':True});self.assertTrue(self.receive()['granted'])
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
        self.assertEqual(self.receive()['text'], 'synthetic first')
        self.assertEqual(self.receive()['status'], 'completed')

    def test_session_start_auth_required(self):
        (Path(self.tmp.name) / 'fixture-auth-required').touch()
        self.send({'type':'models','provider':self.provider})
        event = self.receive()
        self.assertEqual((event['type'], event['diagnostic']), ('error', 'login_failed'))
        self.assertNotIn('synthetic-private', repr(event))

    def test_prompt_auth_failure(self):
        self.select()
        self.ask('auth fixture')
        event = self.receive()
        self.assertEqual((event['type'], event['diagnostic']), ('error', 'login_failed'))
        self.assertNotIn('synthetic-private', repr(event))

    def test_expired_token(self):
        self.select()
        self.ask('expired fixture')
        self.assertEqual(self.receive()['diagnostic'], 'login_failed')

    def test_ambiguous_prompt_failure(self):
        self.select()
        self.ask('ambiguous fixture')
        event = self.receive()
        self.assertEqual(event['type'], 'error')
        self.assertNotIn('diagnostic', event)

    def test_stream_followup_deny_tool_requests_and_cancel(self):
        self.select();self.ask('first');self.assertEqual(self.receive()['text'],'synthetic first');self.assertEqual(self.receive()['status'],'completed')
        self.ask('second');self.assertEqual(self.receive()['text'],'synthetic follow-up');self.assertEqual(self.receive()['status'],'completed')
        self.ask('cancel fixture');self.assertEqual(self.receive()['type'],'delta');self.send({'type':'cancel'})
        self.assertEqual(self.receive()['status'],'interrupted')
    def test_context_without_consent_does_not_launch(self):
        self.send({'type':'select_provider','provider':self.provider});self.receive()
        self.ask('private fixture');self.assertEqual(self.receive()['type'],'error')
        self.assertFalse((Path(self.tmp.name)/'fixture-agy-started').exists())
    def test_disconnect_during_stream(self):
        self.select();self.ask('cancel fixture');self.assertEqual(self.receive()['type'],'delta')
        self.p.stdin.close();self.assertEqual(self.p.wait(timeout=5),0)
    def test_cancel_racing_end_turn_reports_interrupted(self):
        self.select();self.ask('cancel complete fixture');self.assertEqual(self.receive()['type'],'delta')
        self.send({'type':'cancel'});self.assertEqual(self.receive()['status'],'interrupted')


class CopilotHostTests(AgyHostTests):
    provider = 'copilot'
    consent_key = 'copilot-cli-v2'


if __name__=='__main__':unittest.main()
