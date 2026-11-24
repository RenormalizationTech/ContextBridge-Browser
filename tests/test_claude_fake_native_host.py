"""Native-framing tests against an isolated synthetic Claude host and fake CLI."""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'native'))
from host import read_message


class NativeFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='claude-native-registration-')
        self.addCleanup(self.tmp.cleanup)
        # A manifest fixture only: never installed in a browser's registration directory.
        launcher = Path(self.tmp.name, 'fixture-host')
        launcher.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' -B ' +
                            shlex.quote(str(ROOT/'tests/claude_fake_native_host.py')) + ' "$@"\n')
        launcher.chmod(0o700)
        manifest = {'name':'com.contextbridge.fixture', 'path':str(launcher),
                    'type':'stdio', 'allowed_origins':['chrome-extension://fixture/']}
        Path(self.tmp.name, 'manifest.json').write_text(json.dumps(manifest))
        self.process = subprocess.Popen([manifest['path']], cwd=self.tmp.name,
            env={'HOME':self.tmp.name, 'TMPDIR':self.tmp.name, 'PATH':'/usr/bin:/bin', 'LANG':'C'},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.addCleanup(self.stop)

    def stop(self):
        if self.process.stdin and not self.process.stdin.closed: self.process.stdin.close()
        try: self.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.process.kill(); self.process.wait(timeout=2)
            self.fail('fake native host failed to stop')
        self.process.stdout.close()

    def send(self, message):
        data = json.dumps(message).encode(); self.process.stdin.write(struct.pack('=I', len(data)) + data)

    def receive(self):
        self.assertTrue(select.select([self.process.stdout], [], [], 4)[0], 'fixture timed out')
        return read_message(self.process.stdout)

    def ask(self, question='first'):
        self.send({'type':'ask','question':question,'page':{'source':'page','title':'fixture',
                    'text':'synthetic page','origin':'https://example.invalid'},
                   'attachment':{'name':'fixture.txt','text':'synthetic attachment'}})

    def test_selection_stream_followup_and_cancel(self):
        self.send({'type':'select_provider','provider':'claude'})
        self.assertEqual(self.receive()['protocol'], 'claude-ask-v1')
        self.send({'type':'consent','provider':'claude','grant':True});self.assertTrue(self.receive()['granted'])
        self.ask(); self.assertEqual(self.receive(), {'type':'delta','text':'synthetic response'})
        self.assertEqual(self.receive()['status'], 'completed')
        self.ask('followup'); self.assertEqual(self.receive(), {'type':'delta','text':'synthetic follow-up'})
        self.assertEqual(self.receive()['status'], 'completed')
        self.ask('cancel fixture'); self.assertEqual(self.receive()['type'], 'delta')
        self.send({'type':'cancel'}); self.assertEqual(self.receive()['status'], 'interrupted')

    def test_context_rejected_before_selection(self):
        self.ask(); self.assertEqual(self.receive()['type'], 'error')

    def test_tool_event_fails_closed_without_forwarding_details(self):
        self.send({'type':'select_provider','provider':'claude'}); self.receive()
        self.send({'type':'consent','provider':'claude','grant':True});self.receive()
        self.ask('tool fixture'); result = self.receive()
        if result['type'] == 'delta': result = self.receive()
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('synthetic-secret', repr(result))

    def test_disconnect_during_stream_stops_fixture(self):
        self.send({'type':'select_provider','provider':'claude'}); self.receive()
        self.send({'type':'consent','provider':'claude','grant':True});self.receive()
        self.ask('cancel fixture'); self.assertEqual(self.receive()['type'], 'delta')
        self.process.stdin.close()
        self.assertEqual(self.process.wait(timeout=4), 0)


if __name__ == '__main__': unittest.main()
