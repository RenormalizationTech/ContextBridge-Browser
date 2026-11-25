"""Fake gh and native connection tests for opt-in Copilot."""
import os
import json
from pathlib import Path
import queue
import select
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
import copilot_demo
from host import read_message


def legacy_fixture_command(sdk, node, gh):
    # Exercise the retired SDK adapter directly with a synthetic credential.
    bootstrap = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); "
        "import host, copilot_demo; "
        "reader = lambda: host.read_message(sys.stdin.buffer.raw); "
        "copilot_demo.run(reader(), reader, host.send_browser, *sys.argv[1:], "
        "output_fd=sys.stdout.fileno())"
    )
    return [sys.executable, '-B', '-c', bootstrap, str(ROOT/'native'), str(sdk), str(node), str(gh)]


class DemoTests(unittest.TestCase):
    def test_node_version_gate_rejects_unsupported_before_consent(self):
        with patch.object(copilot_demo.sys,'platform','darwin'), \
             patch.object(copilot_demo.os,'uname',return_value=Mock(machine='arm64')), \
             patch.object(copilot_demo,'_sdk_paths'), patch.object(copilot_demo.Path,'is_file',return_value=True), \
             patch.object(copilot_demo.os,'access',return_value=True), \
             patch.object(copilot_demo.subprocess,'run') as invoke:
            for version,want in ((b'v22.11.0\n',False),(b'v22.12.0\n',True),
                                 (b'v24.16.0\n',True),(b'invalid\n',False)):
                invoke.return_value=Mock(returncode=0,stdout=version)
                self.assertEqual(copilot_demo.valid_configuration('/sdk','/node','/gh'),want)

    def test_selection_and_consent_fail_closed_before_gh(self):
        for first,consent in [({'type':'select_provider','provider':'other'},None),
                              ({'type':'select_provider','provider':'copilot'},{'type':'ask','page':{'text':'private'}}),
                              ({'type':'select_provider','provider':'copilot'},{'type':'consent','provider':'copilot','grant':False}),
                              ({'type':'select_provider','provider':'copilot'},None)]:
            with self.subTest(first=first,consent=consent):
                events=[]
                with patch.object(copilot_demo,'valid_configuration',return_value=True), \
                     patch.object(copilot_demo,'credential_pipe') as credential:
                    copilot_demo.run(first,lambda:consent,lambda **e:events.append(e),'sdk','node','gh')
                credential.assert_not_called()
                self.assertNotIn('private',repr(events))

    def test_only_known_credential_failures_are_reported(self):
        cases=[(copilot_demo.CredentialUnavailable(), 'Copilot sign-in is unavailable. Check your gh login.', 'sign_in_unavailable'),
               (copilot_demo.CredentialDeadline(), 'Copilot sign-in timed out. Check your gh login and try again.', 'sign_in_timeout'),
               (copilot_demo.SessionError('synthetic-private-error'), 'The Copilot helper could not start.', None)]
        for failure,expected,diagnostic in cases:
            with self.subTest(failure=type(failure).__name__):
                messages=queue.Queue();events=[]
                messages.put({'type':'consent','provider':'copilot','grant':True})
                with patch.object(copilot_demo,'valid_configuration',return_value=True), \
                     patch.object(copilot_demo,'credential_pipe',side_effect=failure):
                    copilot_demo.run({'type':'select_provider','provider':'copilot'},lambda:messages.get(timeout=3),
                                     lambda **event:events.append(event),'sdk','node','gh')
                messages.put(None)
                self.assertEqual([event['type'] for event in events], ['provider_selected','error'])
                self.assertEqual(events[-1]['message'],expected)
                self.assertEqual(events[-1].get('diagnostic'),diagnostic)
                self.assertNotIn('synthetic-private-error',repr(events))

    def test_fake_gh_is_piped_without_logging(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh=Path(tmp)/'gh';gh.write_text('#!/usr/bin/python3\nimport sys\nsys.stdout.write("fixture-token")\n');gh.chmod(0o700)
            with patch.object(copilot_demo.Path,'home',return_value=Path(tmp)):
                fd=copilot_demo.credential_pipe(str(gh),threading.Event())
            try:self.assertEqual(os.read(fd,100),b'fixture-token')
            finally:os.close(fd)

    def test_gh_timeout_and_disconnect_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh=Path(tmp)/'gh';gh.write_text('#!/usr/bin/python3\nimport time\ntime.sleep(30)\n');gh.chmod(0o700)
            with patch.object(copilot_demo.Path,'home',return_value=Path(tmp)):
                with self.assertRaises(copilot_demo.SessionError):copilot_demo.credential_pipe(str(gh),threading.Event(),timeout=.1)
                stopped=threading.Event();stopped.set()
                with patch.object(copilot_demo.subprocess,'Popen') as spawn:
                    with self.assertRaises(copilot_demo.SessionError):copilot_demo.credential_pipe(str(gh),stopped,timeout=.1)
                    spawn.assert_not_called()

    def test_disconnect_during_gh_stops_credential_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            gh=Path(tmp)/'gh';gh.write_text('#!/usr/bin/python3\nimport time\ntime.sleep(30)\n');gh.chmod(0o700)
            stopped=threading.Event();errors=[]
            def get():
                try:copilot_demo.credential_pipe(str(gh),stopped,timeout=5)
                except copilot_demo.SessionError:errors.append(True)
            worker=threading.Thread(target=get);worker.start();time.sleep(.1);stopped.set();worker.join(timeout=2)
            self.assertFalse(worker.is_alive());self.assertEqual(errors,[True])

    def test_accepted_connection_routes_only_after_consent_and_closes(self):
        messages=queue.Queue();events=queue.Queue();posted=queue.Queue();stop=threading.Event()
        messages.put({'type':'consent','provider':'copilot','grant':True})
        class Session:
            cleanup_ok=True
            def run(self):stop.wait(3)
            def post(self,message):posted.put(message);return True
            def disconnect(self):stop.set()
        read_fd,write_fd=os.pipe();os.close(write_fd)
        def get():return messages.get(timeout=3)
        def send(**event):events.put(event)
        with patch.object(copilot_demo,'valid_configuration',return_value=True), \
             patch.object(copilot_demo,'credential_pipe',return_value=read_fd) as cred, \
             patch.object(copilot_demo,'create_session',return_value=Session()) as factory:
            worker=threading.Thread(target=copilot_demo.run,args=({'type':'select_provider','provider':'copilot'},get,send,'sdk','node','gh'))
            worker.start()
            self.assertEqual(events.get(timeout=2)['type'],'provider_selected')
            self.assertEqual(events.get(timeout=2)['type'],'consent')
            messages.put({'type':'ask','question':'synthetic'})
            self.assertEqual(posted.get(timeout=2)['type'],'ask')
            messages.put(None);worker.join(timeout=3)
            self.assertFalse(worker.is_alive());self.assertTrue(stop.is_set());cred.assert_called_once();factory.assert_called_once()
        os.close(read_fd)

    @unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64', 'macOS arm64 fixture')
    def test_native_host_roundtrip_with_fake_gh_and_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sdk=root/'node_modules/@microsoft/copilot-sdk';platform=root/'node_modules/@microsoft/copilot-sdk-darwin-arm64'
            sdk.mkdir(parents=True);(platform/'prebuilds/darwin-arm64').mkdir(parents=True)
            (sdk/'package.json').write_text(json.dumps({'version':'2.0.1','copilotRuntime':{'version':'1.0.114'}}))
            (platform/'package.json').write_text(json.dumps({'version':'2.0.1'}))
            runtime=platform/'prebuilds/darwin-arm64/copilot-runtime';shutil.copyfile('/bin/cat',runtime);runtime.chmod(0o700)
            marker=root/'gh-called';gh=root/'gh';gh.write_text('#!/usr/bin/python3\nfrom pathlib import Path\nimport sys\nPath('+repr(str(marker))+').write_text("called")\nsys.stdout.write("fixture-token")\n');gh.chmod(0o700)
            node=root/'node';node.write_text('''#!/usr/bin/python3
import os,json,sys
if '--version' in sys.argv: print('v24.16.0');sys.exit(0)
assert os.read(3,100)==b'fixture-token'
assert json.loads(sys.stdin.readline())=={'type':'start'}
print(json.dumps({'type':'ready'}),flush=True)
m=json.loads(sys.stdin.readline());assert m['type']=='ask' and 'synthetic page' in m['text']
print(json.dumps({'type':'delta','text':'fixture answer'}),flush=True)
print(json.dumps({'type':'delta','text':' continued'}),flush=True)
print(json.dumps({'type':'done','status':'completed'}),flush=True)
for line in sys.stdin: pass
''');node.chmod(0o700)
            command=legacy_fixture_command(root, node, gh)
            env={'HOME':tmp,'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'}
            with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,bufsize=0) as process:
                def send(value):
                    data=json.dumps(value).encode();process.stdin.write(struct.pack('=I',len(data))+data);process.stdin.flush()
                def receive():
                    self.assertTrue(select.select([process.stdout],[],[],5)[0]);return read_message(process.stdout)
                send({'type':'select_provider','provider':'copilot'})
                self.assertEqual(receive()['type'],'provider_selected');self.assertFalse(marker.exists())
                send({'type':'consent','provider':'copilot','grant':True});self.assertEqual(receive()['type'],'consent')
                send({'type':'ask','question':'question','page':{'source':'page','text':'synthetic page','title':'fixture','origin':'https://example.invalid'}})
                self.assertEqual(receive(),{'type':'delta','text':'fixture answer'})
                self.assertEqual(receive(),{'type':'delta','text':' continued'})
                self.assertEqual(receive(),{'type':'done','status':'completed'})
                self.assertTrue(marker.exists());process.stdin.close();self.assertEqual(process.wait(timeout=5),0)

    @unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64', 'macOS arm64 fixture')
    def test_native_host_backpressure_timeout_and_disconnect_clean_up(self):
        for disconnect in (False, True):
            with self.subTest(disconnect=disconnect), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);sdk=root/'node_modules/@microsoft/copilot-sdk';platform=root/'node_modules/@microsoft/copilot-sdk-darwin-arm64'
                sdk.mkdir(parents=True);(platform/'prebuilds/darwin-arm64').mkdir(parents=True)
                (sdk/'package.json').write_text(json.dumps({'version':'2.0.1','copilotRuntime':{'version':'1.0.114'}}))
                (platform/'package.json').write_text(json.dumps({'version':'2.0.1'}))
                runtime=platform/'prebuilds/darwin-arm64/copilot-runtime';shutil.copyfile('/bin/cat',runtime);runtime.chmod(0o700)
                marker=root/'gh-called';groupfile=root/'group';emitted=root/'emitted'
                gh=root/'gh';gh.write_text('#!/usr/bin/python3\nfrom pathlib import Path\nimport sys\nPath('+repr(str(marker))+').write_text("called")\nsys.stdout.write("synthetic-only")\n');gh.chmod(0o700)
                node=root/'node';node.write_text('''#!/usr/bin/python3
import json,os,sys,time
from pathlib import Path
if '--version' in sys.argv: print('v24.16.0');sys.exit(0)
assert os.read(3,100)==b'synthetic-only'
Path(GROUP).write_text(str(os.getpgrp()))
assert json.loads(sys.stdin.readline())=={'type':'start'}
print(json.dumps({'type':'ready'}),flush=True)
assert json.loads(sys.stdin.readline())['type']=='ask'
print(json.dumps({'type':'delta','text':'x'*2000}),flush=True)
Path(EMITTED).write_text('sent')
time.sleep(30)
'''.replace('GROUP',repr(str(groupfile))).replace('EMITTED',repr(str(emitted))));node.chmod(0o700)
                cmd=legacy_fixture_command(root, node, gh)
                browser_r,browser_w=os.pipe();os.set_blocking(browser_w,False)
                env={'HOME':tmp,'TMPDIR':tmp,'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'}
                process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=browser_w,stderr=subprocess.PIPE,env=env,bufsize=0)
                browser=os.fdopen(browser_r,'rb',buffering=0)
                group=None
                try:
                    def send(value):
                        data=json.dumps(value).encode();process.stdin.write(struct.pack('=I',len(data))+data);process.stdin.flush()
                    def receive():
                        self.assertTrue(select.select([browser],[],[],5)[0]);return read_message(browser)
                    send({'type':'select_provider','provider':'copilot'})
                    self.assertEqual(receive()['type'],'provider_selected');self.assertFalse(marker.exists())
                    send({'type':'consent','provider':'copilot','grant':True})
                    self.assertEqual(receive()['type'],'consent')
                    # Fill the exact browser output pipe. No further frame is read;
                    # filler is synthetic and deliberately invalidates the stream.
                    while True:
                        try:os.write(browser_w,b'x'*4096)
                        except BlockingIOError:break
                    while True:
                        try:os.write(browser_w,b'x')
                        except BlockingIOError:break
                    send({'type':'ask','question':'question','page':{'source':'page','text':'synthetic page','title':'fixture','origin':'https://example.invalid'}})
                    deadline=time.monotonic()+5
                    while not emitted.exists() and time.monotonic()<deadline:time.sleep(.01)
                    self.assertTrue(emitted.exists(),'fake provider did not emit')
                    self.assertTrue(marker.exists());group=int(groupfile.read_text())
                    if disconnect:
                        # Leave time for the session to encounter the full pipe;
                        # the provider marker alone cannot prove the exact write point.
                        time.sleep(.15)
                        self.assertIsNone(process.poll())
                        process.stdin.close()
                    # With stdin open, exit demonstrates output timeout; with EOF,
                    # disconnect must release the writer and start group cleanup.
                    self.assertEqual(process.wait(timeout=5),0)
                    self.assertNotIn(b'cleanup',process.stderr.read().lower())
                    self.assertFalse(list((root / '.ContextBridge').glob('contextbridge-sdk-supervisor-*')))
                    with self.assertRaises(ProcessLookupError):os.killpg(group,0)
                finally:
                    if process.poll() is None:
                        if group is not None:
                            try:os.killpg(group,9)
                            except ProcessLookupError:pass
                        process.kill();process.wait(timeout=3)
                    if not process.stdin.closed:process.stdin.close()
                    process.stderr.close();browser.close();os.close(browser_w)


if __name__=='__main__':unittest.main()
