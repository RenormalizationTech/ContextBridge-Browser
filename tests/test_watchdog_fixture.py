"""Local synthetic watchdog proof of concept; no product or credential access."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import unittest
from watchdog_fixture import accept_owned

SCRIPT = Path(__file__).with_name('watchdog_fixture.py')


class WatchdogFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='watchdog-test-')
        self.addCleanup(self.tmp.cleanup)

    def receive(self, stream):
        self.assertTrue(select.select([stream], [], [], 5)[0], 'fixture event timeout')
        line = stream.readline()
        self.assertTrue(line, 'fixture exited without event')
        return json.loads(line)

    def launch(self, pause='none', fail=False, leak=False):
        control_r, control_w = os.pipe(); gate_r, gate_w = os.pipe()
        try:
            proc = subprocess.Popen([sys.executable, '-u', '-B', str(SCRIPT), 'owner', self.tmp.name,
                                     str(control_r), str(gate_r), pause, str(int(fail)), str(int(leak))],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    pass_fds=(control_r, gate_r), close_fds=True, bufsize=0)
        finally:
            os.close(control_r); os.close(gate_r)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: proc.kill() if proc.poll() is None else None)
        return proc, control_w, gate_w

    def test_disconnect_before_launch_never_creates_group(self):
        p, control, gate = self.launch('before')
        try:
            prepared = self.receive(p.stdout); self.assertEqual(prepared['event'], 'prepared')
            os.close(control); control = -1
            self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
        finally:
            if control != -1: os.close(control)
            os.close(gate)

    def test_disconnect_after_launch_before_ack_kills_owned_group(self):
        p, control, gate = self.launch('after')
        try:
            prepared = self.receive(p.stdout); spawned = self.receive(p.stdout)
            self.assertEqual(spawned['event'], 'spawned'); os.killpg(spawned['group'], 0)
            os.close(control); control = -1
            self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
            with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)
        finally:
            if control != -1: os.close(control)
            os.close(gate)

    def test_parent_death_after_ack_causes_cleanup(self):
        p = subprocess.Popen([sys.executable, '-u', '-B', str(SCRIPT), 'parent', self.tmp.name],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.addCleanup(p.stdout.close); self.addCleanup(p.stdin.close)
        self.addCleanup(lambda: p.kill() if p.poll() is None else None)
        prepared = self.receive(p.stdout); spawned = self.receive(p.stdout); owned = self.receive(p.stdout)
        self.assertEqual(owned['event'], 'owned'); self.assertEqual(owned['group'], spawned['group'])
        p.stdin.write(b'X'); p.stdin.flush(); self.assertEqual(p.wait(timeout=5), 0)
        self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
        self.assertFalse(Path(prepared['scratch']).exists())
        with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)

    def test_shutdown_after_ack_is_independent_of_other_work(self):
        p, control, gate = self.launch('after')
        try:
            prepared = self.receive(p.stdout); spawned = self.receive(p.stdout)
            os.write(gate, b'G')
            self.assertEqual(self.receive(p.stdout), {'event':'owned', 'group':spawned['group'], 'descriptors':['absent','absent']})
            # The controller can close this channel without waiting for a worker.
            os.close(control); control = -1
            self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
            with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)
        finally:
            if control != -1: os.close(control)
            os.close(gate)

    def test_descriptor_probe_positive_control_detects_inheritance(self):
        p, control, gate = self.launch('after', leak=True)
        try:
            self.receive(p.stdout); spawned = self.receive(p.stdout)
            os.write(gate, b'G')
            owned = self.receive(p.stdout)
            self.assertEqual(owned['descriptors'], ['leaked','leaked'])
            self.assertEqual(owned['group'], spawned['group'])
            os.close(control); control = -1
            self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
            self.assertEqual(p.wait(timeout=5), 0)
        finally:
            if control != -1: os.close(control)
            os.close(gate)

    def test_ready_gate_and_disconnect_simultaneous_disconnect_wins(self):
        p, control, gate = self.launch('after')
        try:
            prepared = self.receive(p.stdout); spawned = self.receive(p.stdout)
            os.kill(p.pid, signal.SIGSTOP)
            self.assertTrue(os.WIFSTOPPED(os.waitpid(p.pid, os.WUNTRACED)[1]))
            os.write(gate, b'G'); os.close(control); control = -1
            os.kill(p.pid, signal.SIGCONT)
            self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
            with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)
        finally:
            if control != -1: os.close(control)
            os.close(gate)
            if p.poll() is None: os.kill(p.pid, signal.SIGCONT)

    def test_disconnect_after_last_check_rejects_late_ack(self):
        p, control, gate = self.launch('ack')
        try:
            prepared = self.receive(p.stdout); spawned = self.receive(p.stdout)
            self.assertEqual(self.receive(p.stdout)['event'], 'before_ack')
            connected = False
            os.close(control); control = -1
            os.write(gate, b'G')
            late = self.receive(p.stdout)
            self.assertEqual(late['event'], 'owned')
            self.assertFalse(accept_owned(late, connected))
            self.assertTrue(accept_owned(late, True))  # positive control
            self.assertEqual(self.receive(p.stdout)['event'], 'cleaned')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
            with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)
        finally:
            if control != -1: os.close(control)
            os.close(gate)

    def test_broken_status_after_launch_still_cleans(self):
        p, control, gate = self.launch('after')
        try:
            prepared = self.receive(p.stdout); spawned = self.receive(p.stdout)
            p.stdout.close()
            os.write(gate, b'G')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
            with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)
        finally:
            os.close(control); os.close(gate)

    def test_full_status_after_launch_has_bounded_cleanup(self):
        control_r, control_w = os.pipe(); gate_r, gate_w = os.pipe(); status_r, status_w = os.pipe()
        p = subprocess.Popen([sys.executable, '-u', '-B', str(SCRIPT), 'owner', self.tmp.name,
                              str(control_r), str(gate_r), 'after', '0'], stdout=status_w,
                             stderr=subprocess.DEVNULL, pass_fds=(control_r,gate_r), close_fds=True)
        os.close(control_r); os.close(gate_r)
        reader = os.fdopen(status_r, 'rb', buffering=0)
        try:
            prepared = self.receive(reader); spawned = self.receive(reader)
            os.set_blocking(status_w, False)
            while True:
                try: os.write(status_w, b'x' * 4096)
                except BlockingIOError: break
            while True:
                try: os.write(status_w, b'x')
                except BlockingIOError: break
            os.write(gate_w, b'G')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertFalse(Path(prepared['scratch']).exists())
            with self.assertRaises(ProcessLookupError): os.killpg(spawned['group'], 0)
        finally:
            os.close(control_w); os.close(gate_w); os.close(status_w); reader.close()
            if p.poll() is None: p.kill(); p.wait(timeout=3)

    def test_signal_failure_retains_scratch(self):
        p, control, gate = self.launch('after', fail=True)
        group = None
        try:
            prepared = self.receive(p.stdout); spawned = self.receive(p.stdout); group = spawned['group']
            os.close(control); control = -1
            self.assertEqual(self.receive(p.stdout)['event'], 'retained')
            self.assertEqual(p.wait(timeout=5), 0)
            self.assertTrue(Path(prepared['scratch']).exists())
        finally:
            if control != -1: os.close(control)
            os.close(gate)
            if group is not None:
                try: os.killpg(group, signal.SIGKILL)
                except ProcessLookupError: pass


if __name__ == '__main__': unittest.main()
