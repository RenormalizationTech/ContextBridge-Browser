"""Disposable SDK supervisor fixtures; never use credentials or model calls."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import errno

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'native' / 'experimental'))
from sdk_supervisor import Supervisor, _sdk_paths
from sdk_group import move_to_fd3


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sdk-supervisor-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        sdk = self.root / 'node_modules/@microsoft/copilot-sdk'
        package = self.root / 'node_modules/@microsoft/copilot-sdk-darwin-arm64'
        sdk.mkdir(parents=True)
        (package / 'prebuilds/darwin-arm64').mkdir(parents=True)
        (sdk / 'package.json').write_text(json.dumps({'version':'2.0.1','copilotRuntime':{'version':'1.0.114'}}))
        (package / 'package.json').write_text(json.dumps({'version':'2.0.1'}))
        self.runtime = package / 'prebuilds/darwin-arm64/copilot-runtime'
        shutil.copyfile('/bin/cat', self.runtime)
        self.runtime.chmod(0o700)

    def launch(self):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, b'fixture-credential')
        os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        source = "import os,time; v=os.read(3,128); print('ready' if v==b'fixture-credential' else 'bad',flush=True); time.sleep(30)"
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', source]):
            process = supervisor.start()
        self.addCleanup(supervisor.close)
        self.assertTrue(select.select([process.stdout], [], [], 3)[0])
        self.assertEqual(process.stdout.readline(), b'ready\n')
        return supervisor

    def test_fail_closed_missing_version_and_credential_pipe(self):
        sdk = self.root / 'node_modules/@microsoft/copilot-sdk/package.json'
        sdk.write_text(json.dumps({'version':'other'}))
        with self.assertRaises(ValueError): _sdk_paths(self.root)
        with self.assertRaises((OSError, ValueError)): _sdk_paths(self.root / 'missing')
        sdk.write_text(json.dumps({'version':'2.0.1','copilotRuntime':{'version':'1.0.114'}}))
        with tempfile.TemporaryFile() as regular:
            with self.assertRaises(ValueError): Supervisor(self.root, sys.executable, credential_fd=regular.fileno())

    def test_close_before_start_closes_owned_credential_pipe(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        self.assertTrue(supervisor.close())
        with self.assertRaises(OSError): os.fstat(read_fd)
        self.assertTrue(supervisor.close())

    def test_concurrent_close_during_start_does_not_own_launch(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        self.addCleanup(supervisor.close)
        spawned, resume = threading.Event(), threading.Event()
        real_popen = subprocess.Popen
        errors = []
        def delayed_popen(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            spawned.set()
            if not resume.wait(5):
                os.killpg(process.pid, 9); process.wait(timeout=3)
                raise RuntimeError('fixture launch timeout')
            return process
        def start():
            try:
                supervisor.start()
            except (OSError, RuntimeError) as error:
                errors.append(type(error))
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', 'import time; time.sleep(30)']), \
             patch('sdk_supervisor.subprocess.Popen', side_effect=delayed_popen):
            worker = threading.Thread(target=start)
            worker.start()
            try:
                self.assertTrue(spawned.wait(3))
                self.assertFalse(supervisor.close())
                self.assertTrue(supervisor.base.exists())
            finally:
                resume.set(); worker.join(timeout=4)
            self.assertFalse(worker.is_alive())
        try:
            self.assertEqual(errors, [OSError])
            self.assertIsNotNone(supervisor.process)
            os.killpg(supervisor.process.pid, 0)
        finally:
            self.assertTrue(supervisor.close())

    def test_disconnect_and_timeout_kill_group_and_remove_scratch(self):
        for disconnect in (True, False):
            with self.subTest(disconnect=disconnect):
                sup = self.launch()
                base, process = sup.base, sup.process
                input_r, input_w = os.pipe()
                output_r, output_w = os.pipe()
                try:
                    if disconnect:
                        os.close(input_w); input_w = -1
                    self.assertFalse(sup.relay(input_r, output_w, seconds=0.1))
                    self.assertTrue(sup.close())
                    self.assertIsNotNone(process.returncode)
                    self.assertFalse(base.exists())
                finally:
                    os.close(input_r)
                    if input_w != -1: os.close(input_w)
                    os.close(output_r); os.close(output_w)

    def test_owned_group_cleanup_closes_descendant_pipe(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        source = "import os,time; pid=os.fork(); print('ready',flush=True) if pid else None; time.sleep(30)"
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', source]):
            process = supervisor.start()
        self.addCleanup(supervisor.close)
        self.assertEqual(process.stdout.readline(), b'ready\n')
        held = os.dup(process.stdout.fileno())
        try:
            self.assertTrue(supervisor.close())
            self.assertTrue(select.select([held], [], [], 3)[0])
            self.assertEqual(os.read(held, 1), b'')
        finally:
            os.close(held)

    def test_bridge_failure_is_not_reported_as_success(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', "import sys; print('error',flush=True); sys.exit(3)"]):
            supervisor.start()
        self.addCleanup(supervisor.close)
        input_r, input_w = os.pipe(); output_r, output_w = os.pipe()
        try:
            self.assertTrue(supervisor.relay(input_r, output_w, seconds=3))
            self.assertTrue(select.select([output_r], [], [], 3)[0])
            self.assertEqual(os.read(output_r, 100), b'error\n')
            self.assertFalse(supervisor.exited_successfully())
            self.assertTrue(supervisor.close())
        finally:
            for fd in (input_r,input_w,output_r,output_w): os.close(fd)

    def test_relay_forwards_without_reading_credential_or_losing_last_output(self):
        read_fd, write_fd = os.pipe(); os.write(write_fd, b'fixture-credential'); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        source = "import os,sys; assert os.read(3,128)==b'fixture-credential'; assert sys.stdin.readline()=='question\\n'; print('answer',flush=True)"
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', source]):
            supervisor.start()
        self.addCleanup(supervisor.close)
        input_r, input_w = os.pipe(); output_r, output_w = os.pipe()
        try:
            os.write(input_w, b'question\n')
            self.assertTrue(supervisor.relay(input_r, output_w, seconds=3))
            self.assertTrue(select.select([output_r], [], [], 3)[0])
            self.assertEqual(os.read(output_r, 100), b'answer\n')
            self.assertTrue(supervisor.exited_successfully())
            self.assertEqual(os.getpgid(supervisor.process.pid), supervisor.process.pid)
            self.assertTrue(supervisor.close())
        finally:
            for fd in (input_r,input_w,output_r,output_w): os.close(fd)

    def test_relay_retries_transient_nonblocking_read_and_write(self):
        read_fd, write_fd = os.pipe(); os.write(write_fd, b'fixture-credential'); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        source = "import os,sys; os.read(3,128); sys.stdin.readline(); print('answer',flush=True)"
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', source]): supervisor.start()
        self.addCleanup(supervisor.close)
        input_r, input_w = os.pipe(); output_r, output_w = os.pipe()
        real_read, real_write = os.read, os.write
        attempts = {'input':0,'bridge':0,'send':0,'output':0}
        def flaky_read(fd, count):
            key = 'input' if fd == input_r else 'bridge' if fd == supervisor.process.stdout.fileno() else None
            if key and not attempts[key]:
                attempts[key] += 1; raise BlockingIOError(errno.EAGAIN, 'fixture')
            return real_read(fd, count)
        def flaky_write(fd, data):
            key = 'output' if fd == output_w else 'send' if fd == supervisor.process.stdin.fileno() else None
            if key and not attempts[key]:
                attempts[key] += 1; raise BlockingIOError(errno.EAGAIN, 'fixture')
            return real_write(fd, data)
        try:
            os.write(input_w, b'question\n')
            with patch('sdk_supervisor.os.read', side_effect=flaky_read), patch('sdk_supervisor.os.write', side_effect=flaky_write):
                self.assertTrue(supervisor.relay(input_r, output_w, seconds=3))
            self.assertTrue(select.select([output_r], [], [], 3)[0])
            self.assertEqual(os.read(output_r, 100), b'answer\n')
            self.assertEqual(attempts, {'input':1,'bridge':1,'send':1,'output':1})
            self.assertTrue(supervisor.exited_successfully()); self.assertTrue(supervisor.close())
        finally:
            for fd in (input_r,input_w,output_r,output_w): os.close(fd)

    def test_relay_backpressure_passes_frame_larger_than_its_buffer(self):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        supervisor = Supervisor(self.root, sys.executable, credential_fd=read_fd)
        source = "import sys; data=sys.stdin.buffer.readline(); print('ok' if len(data)==700001 else 'bad',flush=True)"
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', source]): supervisor.start()
        self.addCleanup(supervisor.close)
        input_r, input_w = os.pipe(); output_r, output_w = os.pipe()
        errors=[]
        def produce():
            try:
                data=b'x'*700000+b'\n'; offset=0
                while offset < len(data): offset += os.write(input_w, data[offset:])
            except OSError as error: errors.append(error)
        producer=threading.Thread(target=produce,daemon=True); producer.start()
        try:
            self.assertTrue(supervisor.relay(input_r, output_w, seconds=8))
            producer.join(timeout=3); self.assertFalse(producer.is_alive()); self.assertFalse(errors)
            self.assertTrue(select.select([output_r], [], [], 3)[0]); self.assertEqual(os.read(output_r,100),b'ok\n')
            self.assertTrue(supervisor.exited_successfully()); self.assertTrue(supervisor.close())
        finally:
            for fd in (input_r,input_w,output_r,output_w): os.close(fd)
            producer.join(timeout=3)

    def test_remapped_credential_closes_original_descriptor(self):
        r, w = os.pipe(); report_r, report_w = os.pipe()
        if r == 3:
            duplicate = os.dup(r); os.close(r); r = duplicate
        pid = os.fork()
        if pid == 0:
            try:
                move_to_fd3(r)
                try: os.fstat(r); result=b'leaked'
                except OSError: result=b'closed'
                os.write(report_w, result)
            finally: os._exit(0)
        try:
            self.assertEqual(os.read(report_r, 32), b'closed')
            self.assertEqual(os.waitpid(pid, 0)[1], 0)
        finally:
            for fd in (r,w,report_r,report_w): os.close(fd)

    def test_wait_timeout_closes_pipes_and_retains_state(self):
        supervisor = self.launch(); process, base = supervisor.process, supervisor.base
        with patch.object(process, 'wait', side_effect=subprocess.TimeoutExpired('fixture', 3)):
            self.assertFalse(supervisor.close())
        self.assertTrue(process.stdin.closed); self.assertTrue(process.stdout.closed); self.assertTrue(process.stderr.closed)
        self.assertTrue(base.exists()); self.assertIs(supervisor.process, process)
        # The synthetic group's SIGKILL was sent; reap our own fixture directly.
        process.wait(timeout=3); supervisor.process = None; shutil.rmtree(base)

    def test_group_signal_permission_error_is_not_ignored(self):
        supervisor = self.launch(); process, base = supervisor.process, supervisor.base
        with patch('sdk_supervisor.os.killpg', side_effect=PermissionError(errno.EPERM, 'fixture')), \
             patch.object(process, 'wait', side_effect=subprocess.TimeoutExpired('fixture', 3)):
            self.assertFalse(supervisor.close())
        self.assertTrue(base.exists()); self.assertIs(supervisor.process, process)
        self.assertTrue(process.stdin.closed); self.assertTrue(process.stdout.closed); self.assertTrue(process.stderr.closed)
        self.assertIn('group signal EPERM', supervisor.cleanup_errors)
        self.assertIn('cleanup timeout', supervisor.cleanup_errors)
        # Clean up only our still-owned synthetic group, signalling before reaping.
        os.killpg(process.pid, 9); process.wait(timeout=3); supervisor.process = None; shutil.rmtree(base)

    def test_removal_failure_retains_state_after_reaping(self):
        supervisor = self.launch(); base = supervisor.base
        with patch('sdk_supervisor.shutil.rmtree', side_effect=PermissionError('fixture')):
            self.assertFalse(supervisor.close())
        self.assertIsNone(supervisor.process); self.assertTrue(base.exists()); self.assertTrue(supervisor.group_stopped)
        self.assertTrue(supervisor.close()); self.assertFalse(base.exists())

    def test_signal_failure_never_allows_later_scratch_deletion(self):
        supervisor = self.launch(); process, base = supervisor.process, supervisor.base
        os.killpg(process.pid, 9)
        with patch('sdk_supervisor.os.killpg', side_effect=PermissionError(errno.EPERM, 'fixture')):
            self.assertFalse(supervisor.close())
        self.assertIsNone(supervisor.process); self.assertFalse(supervisor.group_stopped)
        self.assertFalse(supervisor.close()); self.assertTrue(base.exists())
        shutil.rmtree(base)  # The fixture group was explicitly killed above.

    @unittest.skipUnless(sys.platform == 'darwin' and os.environ.get('CONTEXTBRIDGE_SUPERVISOR_SANDBOX_TEST') == '1', 'opt-in macOS sandbox fixture')
    def test_generated_profile_denies_outside_read(self):
        sup = self.launch()
        scratch = sup.base / 'scratch'
        inside = scratch / 'inside.txt'; inside.write_text('inside')
        outside = self.root / 'outside.txt'; outside.write_text('outside')
        # Reuse the generated policy, replacing only its executable literal with
        # the signed system cat; copying that binary invalidates its signature.
        profile = sup.base / 'cat.sb'
        profile.write_text((sup.base / 'sandbox.sb').read_text().replace(json.dumps(str(self.runtime)), json.dumps('/bin/cat')))
        command = ['/usr/bin/sandbox-exec','-f',str(profile),'/bin/cat']
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
        allowed = subprocess.run(command + [str(inside)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, env=env)
        if allowed.returncode == 71 and b'sandbox_apply: Operation not permitted' in allowed.stderr:
            self.fail('sandbox-exec could not apply the fixture profile; the parent sandbox may prohibit nested sandboxing')
        self.assertEqual(allowed.returncode, 0, f'allowed fixture read failed with exit status {allowed.returncode}')
        self.assertEqual(allowed.stdout, b'inside')
        denied = subprocess.run(command + [str(outside)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, env=env)
        self.assertEqual(denied.returncode, 1, f'outside fixture read failed unexpectedly with exit status {denied.returncode}')
        self.assertEqual(denied.stdout, b'')
        self.assertTrue(b'Operation not permitted' in denied.stderr or b'Permission denied' in denied.stderr,
                        'outside fixture read failed without a permission-denial diagnostic')


if __name__ == '__main__':
    unittest.main()
