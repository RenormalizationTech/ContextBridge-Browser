"""Fake-supervisor tests for the quarantined native Copilot adapter."""
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
sys.path.insert(0, str(ROOT / 'native' / 'experimental'))
from copilot_native import Session, create_session, make_prompt
from copilot_output import BrowserOutput


class FakeSupervisor:
    def __init__(self, source, credential_fd, cleanup_ok=True):
        self.source = source
        self.credential_fd = credential_fd
        self.cleanup_ok = cleanup_ok
        self.process = None
        self.closed = 0

    def start(self):
        try:
            self.process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'native/experimental/sdk_group.py'),
                                             str(self.credential_fd), sys.executable, '-u', '-c', self.source, '3'],
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, pass_fds=(self.credential_fd,),
                                            start_new_session=True, bufsize=0)
            return self.process
        finally:
            os.close(self.credential_fd)
            self.credential_fd = -1

    def close(self):
        self.closed += 1
        if self.credential_fd >= 0:
            os.close(self.credential_fd)
            self.credential_fd = -1
        if self.process is not None:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.process.wait(timeout=3)
            self.process.stdin.close(); self.process.stdout.close()
        return self.cleanup_ok


SERVER = r'''
import json, os, sys
read=lambda:json.loads(sys.stdin.readline())
def emit(message): print(json.dumps(message), flush=True)
assert os.read(int(sys.argv[1]),100)==b'fixture-token'
assert read()=={'type':'start'}
emit({'type':'ready'})
first=read(); assert first['type']=='ask'
assert 'first question' in first['text'] and 'page content' in first['text']
assert 'file content' in first['text'] and 'untrusted data' in first['text']
emit({'type':'delta','text':'answer one'})
emit({'type':'done','status':'completed'})
second=read(); assert second['type']=='ask' and 'second question' in second['text']
emit({'type':'delta','text':'before cancel'})
assert read()=={'type':'cancel'}
emit({'type':'delta','text':'late suppressed'})
emit({'type':'done','status':'cancelled'})
for line in sys.stdin: pass
'''


def request(question='first question', **extra):
    return {'type':'ask', 'question':question,
            'page':{'source':'page','text':'page content','title':'Title','origin':'https://example.invalid'},
            **extra}


class NativeAdapterTests(unittest.TestCase):
    def launch(self, source=SERVER, cleanup_ok=True, **timeouts):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, b'fixture-token'); os.close(write_fd)
        supervisor = FakeSupervisor(source, read_fd, cleanup_ok)
        output = queue.Queue()
        session = Session(supervisor, lambda **event: output.put(event), **timeouts)
        worker = threading.Thread(target=session.run)
        worker.start()
        def cleanup():
            session.disconnect(); worker.join(timeout=4)
            if worker.is_alive(): self.fail('adapter did not stop')
        self.addCleanup(cleanup)
        return session, supervisor, output, worker

    def test_stream_followup_cancel_and_cleanup(self):
        s, supervisor, output, worker = self.launch()
        self.assertTrue(s.post(request(attachment={'name':'a.txt','text':'file content'})))
        self.assertEqual(output.get(timeout=3), {'type':'delta','text':'answer one'})
        self.assertEqual(output.get(timeout=3), {'type':'done','status':'completed'})
        self.assertTrue(s.post(request('second question')))
        self.assertEqual(output.get(timeout=3), {'type':'delta','text':'before cancel'})
        self.assertTrue(s.post({'type':'cancel'}))
        self.assertEqual(output.get(timeout=3), {'type':'done','status':'interrupted'})
        self.assertTrue(output.empty())
        s.disconnect(); worker.join(timeout=3)
        self.assertFalse(worker.is_alive()); self.assertTrue(s.cleanup_ok)
        self.assertEqual(supervisor.closed, 1); self.assertIsNotNone(supervisor.process.returncode)

    def test_attachment_bom_survives_nested_json_framing(self):
        frame = make_prompt(request(attachment={'name':'a.txt','text':'\ufefffile content'}))
        wire = json.loads(frame)
        payload = json.loads(wire['text'].split('\n\n', 1)[1])
        self.assertEqual(payload['attachment']['text'], '\ufefffile content')

    def test_oversize_and_invalid_page_or_attachment_fail_without_sending(self):
        source = r'''
import json,sys
r=lambda:json.loads(sys.stdin.readline())
def send(x): print(json.dumps(x),flush=True)
assert r()['type']=='start';send({'type':'ready'})
q=r();assert q['type']=='ask' and 'valid' in q['text']
send({'type':'done','status':'completed'})
for x in sys.stdin: pass
'''
        s, _, output, _ = self.launch(source)
        oversized=request('oversized');oversized['page']['text']='x'*24001
        self.assertTrue(s.post(oversized))
        self.assertEqual(output.get(timeout=3)['status'], 'failed')
        invalid=request();invalid['page']['text']=''
        self.assertTrue(s.post(invalid));self.assertEqual(output.get(timeout=3)['status'], 'failed')
        self.assertTrue(s.post(request(attachment={'name':'../secret.txt','text':'hello'})))
        self.assertEqual(output.get(timeout=3)['status'], 'failed')
        self.assertTrue(s.post(request(attachment={'name':'big.txt','text':'x'*16385})))
        self.assertEqual(output.get(timeout=3)['status'], 'failed')
        self.assertTrue(s.post(request('valid')))
        self.assertEqual(output.get(timeout=3), {'type':'done','status':'completed'})

    def test_codex_panel_preferences_are_rejected_without_losing_session(self):
        source = r'''
import json,sys
read=lambda:json.loads(sys.stdin.readline())
assert read()['type']=='start';print(json.dumps({'type':'ready'}),flush=True)
q=read();assert q['type']=='ask' and 'valid' in q['text']
print(json.dumps({'type':'done','status':'completed'}),flush=True)
for line in sys.stdin: pass
'''
        s, _, output, _ = self.launch(source)
        for settings in ({'model':'gpt-5.3-codex','effort':'high'}, {'effort':'ultra'}):
            self.assertTrue(s.post(request(**settings)))
            self.assertEqual(output.get(timeout=3), {
                'type':'done', 'status':'failed',
                'message':'Copilot model and effort selection are not supported.'})
        self.assertTrue(s.post(request('valid', model='', effort=None)))
        self.assertEqual(output.get(timeout=3), {'type':'done','status':'completed'})

    def test_cancel_interrupts_backpressured_prompt_write_and_closes_session(self):
        source = r'''
import json,sys,time
assert json.loads(sys.stdin.readline())['type']=='start'
print(json.dumps({'type':'ready'}),flush=True)
time.sleep(30)
'''
        writing = threading.Event()
        sent = bytearray()
        original_write = os.write
        def observe_write(fd, data):
            count = original_write(fd, data)
            if len(data) > 65536:
                sent.extend(data[:count])
                writing.set()
            return count
        with patch('copilot_native.os.write', side_effect=observe_write):
            s, supervisor, output, worker = self.launch(source, write_timeout=5)
            maximal = {'type':'ask','question':'😀'*4000,
                       'page':{'source':'page','text':'😀'*24000,'title':'😀'*300,'origin':'😀'*2048},
                       'attachment':{'name':'a.txt','text':'\\'*16384}}
            self.assertTrue(s.post(maximal))
            self.assertTrue(writing.wait(timeout=3))
            start = time.monotonic()
            self.assertTrue(s.post({'type':'cancel'}))
            self.assertEqual(output.get(timeout=2), {'type':'done','status':'interrupted'})
            worker.join(timeout=3)
            self.assertLess(time.monotonic()-start, 2)
            self.assertFalse(worker.is_alive())
            self.assertTrue(s.cleanup_ok)
            self.assertEqual(supervisor.closed, 1)
            self.assertTrue(make_prompt(maximal).startswith(sent))
            self.assertLess(len(sent), len(make_prompt(maximal)))

    def test_maximum_unicode_and_escaped_attachment_reach_fake_supervisor(self):
        source = r'''
import json,sys
read=lambda:json.loads(sys.stdin.readline())
assert read()['type']=='start';print(json.dumps({'type':'ready'}),flush=True)
wire=read(); prompt=wire['text']; data=json.loads(prompt.split('\n\n',1)[1])
assert len(data['question'])==4000 and len(data['page']['text'])==24000
assert len(data['page']['title'])==300 and len(data['page']['origin'])==2048
assert len(data['attachment']['text'].encode('utf-8'))==16384
assert data['attachment']['text']==chr(92)*16384
print(json.dumps({'type':'done','status':'completed'}),flush=True)
for line in sys.stdin: pass
'''
        s, _, output, _ = self.launch(source)
        maximal = {'type':'ask','question':'😀'*4000,
                   'page':{'source':'page','text':'😀'*24000,'title':'😀'*300,'origin':'😀'*2048},
                   'attachment':{'name':'😀'*196+'.txt','text':'\\'*16384}}
        self.assertLess(len(json.dumps(maximal,ensure_ascii=False).encode('utf-8')),256*1024)
        self.assertGreater(len(make_prompt(maximal)),256*1024)
        self.assertTrue(s.post(maximal))
        self.assertEqual(output.get(timeout=5), {'type':'done','status':'completed'})

    def test_raw_provider_error_is_not_forwarded_or_logged(self):
        source = r'''
import json,os,sys
secret=os.read(int(sys.argv[1]),100).decode()
sys.stdin.readline()
print(json.dumps({'type':'error','message':secret}),flush=True)
'''
        s, supervisor, output, worker = self.launch(source)
        event=output.get(timeout=3);worker.join(timeout=3)
        self.assertEqual(event, {'type':'error','message':'The Copilot helper could not complete this chat.'})
        self.assertNotIn('fixture-token', repr(event)); self.assertEqual(supervisor.closed, 1)

    def test_disconnect_while_waiting_stops_supervisor_without_output(self):
        s, supervisor, output, worker = self.launch('import time; time.sleep(30)')
        s.disconnect();worker.join(timeout=3)
        self.assertFalse(worker.is_alive());self.assertEqual(supervisor.closed,1)
        self.assertTrue(output.empty());self.assertTrue(s.cleanup_ok)

    def test_blocked_browser_send_delays_owned_group_cleanup(self):
        source = '''import json,sys,time
assert json.loads(sys.stdin.readline())['type']=='start'
print(json.dumps({'type':'ready'}),flush=True)
assert json.loads(sys.stdin.readline())['type']=='ask'
print(json.dumps({'type':'delta','text':'fixture'}),flush=True)
time.sleep(30)
'''
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = FakeSupervisor(source, read_fd)
        entered, release = threading.Event(), threading.Event()
        def blocked_send(**event):
            entered.set()
            release.wait(5)
        session = Session(supervisor, blocked_send)
        worker = threading.Thread(target=session.run)
        worker.start()
        try:
            self.assertTrue(session.post(request()))
            self.assertTrue(entered.wait(3))
            session.disconnect(); worker.join(timeout=0.2)
            self.assertTrue(worker.is_alive())
            self.assertEqual(supervisor.closed, 0)
            os.killpg(supervisor.process.pid, 0)  # Owned fixture group is still present.
        finally:
            release.set(); session.disconnect(); worker.join(timeout=4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(supervisor.closed, 1)
        self.assertTrue(session.cleanup_ok)
        self.assertIsNotNone(supervisor.process.returncode)

    def test_full_browser_pipe_does_not_prevent_session_cleanup(self):
        source = '''import json,sys,time
assert json.loads(sys.stdin.readline())['type']=='start'
print(json.dumps({'type':'ready'}),flush=True)
assert json.loads(sys.stdin.readline())['type']=='ask'
print(json.dumps({'type':'delta','text':'fixture'}),flush=True)
time.sleep(30)
'''
        credential, credential_w = os.pipe(); os.close(credential_w)
        browser_r, browser_w = os.pipe()
        supervisor = FakeSupervisor(source, credential)
        session = Session(supervisor, lambda **event: None)
        session.send_browser = BrowserOutput(browser_w, session.disconnected, timeout=.15)
        while True:
            try: os.write(browser_w, b'x' * 4096)
            except BlockingIOError: break
        while True:
            try: os.write(browser_w, b'x')
            except BlockingIOError: break
        worker = threading.Thread(target=session.run)
        worker.start()
        try:
            self.assertTrue(session.post(request()))
            worker.join(timeout=4)
            self.assertFalse(worker.is_alive())
            self.assertTrue(session.disconnected.is_set())
            self.assertTrue(session.cleanup_ok)
            self.assertEqual(supervisor.closed, 1)
            self.assertIsNotNone(supervisor.process.returncode)
        finally:
            session.disconnect(); worker.join(timeout=4)
            os.close(browser_r); os.close(browser_w)

    def test_disconnect_before_run_never_launches_and_closes_pipe(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = FakeSupervisor('raise AssertionError()', read_fd)
        output = queue.Queue(); session = Session(supervisor, lambda **event: output.put(event))
        session.disconnect(); self.assertTrue(session.run())
        self.assertIsNone(supervisor.process); self.assertEqual(supervisor.credential_fd, -1)
        self.assertTrue(output.empty())

    def test_cancel_before_ready_drops_only_pending_turn(self):
        source = r'''
import json,sys,time
read=lambda:json.loads(sys.stdin.readline())
assert read()['type']=='start';time.sleep(.3);print(json.dumps({'type':'ready'}),flush=True)
q=read();assert q['type']=='ask' and 'second' in q['text'] and 'first' not in q['text']
print(json.dumps({'type':'done','status':'completed'}),flush=True)
for line in sys.stdin: pass
'''
        s, _, output, _ = self.launch(source)
        s.post(request('first'));s.post({'type':'cancel'})
        self.assertEqual(output.get(timeout=3), {'type':'done','status':'interrupted'})
        s.post(request('second'))
        self.assertEqual(output.get(timeout=3), {'type':'done','status':'completed'})

    def test_cancel_deadline_fails_closed(self):
        source = r'''
import json,sys,time
assert json.loads(sys.stdin.readline())['type']=='start'
print(json.dumps({'type':'ready'}),flush=True)
assert json.loads(sys.stdin.readline())['type']=='ask'
print(json.dumps({'type':'delta','text':'started'}),flush=True)
assert json.loads(sys.stdin.readline())['type']=='cancel'
time.sleep(30)
'''
        s, supervisor, output, worker = self.launch(source, cancel_timeout=0.15)
        s.post(request()); self.assertEqual(output.get(timeout=3)['type'],'delta')
        s.post({'type':'cancel'}); self.assertEqual(output.get(timeout=3)['type'],'error')
        worker.join(timeout=3); self.assertTrue(s.cleanup_ok); self.assertEqual(supervisor.closed,1)

    def test_prequeue_overflow_fails_closed(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = FakeSupervisor('import time; time.sleep(30)', read_fd)
        output = queue.Queue(); session = Session(supervisor, lambda **event: output.put(event))
        for _ in range(128): self.assertTrue(session.post({'type':'cancel'}))
        self.assertFalse(session.post({'type':'cancel'}))
        worker = threading.Thread(target=session.run); worker.start(); worker.join(timeout=3)
        self.assertFalse(worker.is_alive()); self.assertEqual(output.get(timeout=3)['type'],'error')
        self.assertTrue(session.cleanup_ok)

    def test_large_queued_inputs_have_a_byte_budget(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = FakeSupervisor('import time; time.sleep(30)', read_fd)
        output = queue.Queue(); session = Session(supervisor, lambda **event: output.put(event))
        maximal = {'type':'ask','question':'😀'*4000,
                   'page':{'source':'page','text':'😀'*24000,'title':'😀'*300,'origin':'😀'*2048},
                   'attachment':{'name':'😀'*196+'.txt','text':'\\'*16384}}
        accepted=0
        while accepted < 10 and session.post(maximal): accepted += 1
        self.assertGreaterEqual(accepted,1); self.assertLess(accepted,10)
        worker=threading.Thread(target=session.run); worker.start(); worker.join(timeout=3)
        self.assertFalse(worker.is_alive()); self.assertEqual(output.get(timeout=3)['type'],'error')
        self.assertTrue(session.cleanup_ok)

    def test_start_timeout_and_cleanup_failure_are_reported_without_details(self):
        s, supervisor, output, worker = self.launch('import time; time.sleep(30)', cleanup_ok=False, start_timeout=0.15)
        self.assertEqual(output.get(timeout=3)['type'], 'error')
        self.assertEqual(output.get(timeout=3)['message'], 'The Copilot helper could not be cleaned up.')
        worker.join(timeout=3);self.assertFalse(s.cleanup_ok);self.assertEqual(supervisor.closed,1)

    def test_malformed_or_oversized_bridge_frames_fail_closed(self):
        for raw in ("print('not json',flush=True)", "print('x'*65538,flush=True)"):
            with self.subTest(raw=raw):
                s, supervisor, output, worker = self.launch(raw)
                self.assertEqual(output.get(timeout=3)['type'], 'error')
                worker.join(timeout=3);self.assertTrue(s.cleanup_ok);self.assertEqual(supervisor.closed,1)

    def test_create_session_transfers_only_supplied_descriptor(self):
        with patch('copilot_native.Supervisor') as factory:
            supervisor=factory.return_value
            session=create_session('/fixture/sdk','/fixture/node',17,lambda **event: None)
            factory.assert_called_once_with('/fixture/sdk','/fixture/node',credential_fd=17)
            self.assertIs(session.supervisor, supervisor)


if __name__ == '__main__': unittest.main()
