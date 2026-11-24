"""Synthetic watchdog around the actual SDK Supervisor; never runs SDK or credentials."""
import errno
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'native' / 'experimental'))
from sdk_supervisor import Supervisor
from watchdog_fixture import report, watch


def main(root, control, gate, pause, fail_signal):
    # Force every supervisor scratch directory under the disposable test root.
    tempfile.tempdir = root
    read_fd, write_fd = os.pipe()
    os.close(write_fd)  # An empty synthetic pipe, not a credential.
    supervisor = None
    os.set_blocking(1, False)
    try:
        supervisor = Supervisor(root, sys.executable, credential_fd=read_fd)
        read_fd = -1
        report('constructed')
        if pause == 'before' and watch(control, gate) != 'gate': return
        if watch(control, timeout=0) != 'timeout': return
        source = '''import json,os,sys,time
assert os.read(3,1)==b''
pid=os.fork()
if pid: print(json.dumps({'type':'ready'}),flush=True)
time.sleep(60)
'''
        # Override only the fixture bridge command; use actual Supervisor.start,
        # group leader, generated profile and cleanup code.
        with patch.object(supervisor, '_command', return_value=[sys.executable, '-u', '-c', source]):
            process = supervisor.start()
        report('spawned', group=process.pid, scratch=str(supervisor.base))
        if pause == 'after' and watch(control, gate) != 'gate': return
        ready, _, _ = select.select([control, process.stdout], [], [], 3)
        if control in ready or process.stdout not in ready: return
        if process.stdout.readline() != b'{"type": "ready"}\n': return
        if watch(control, timeout=0) != 'timeout': return
        report('owned', group=process.pid)
        watch(control, timeout=5)
    except (OSError, ValueError, RuntimeError, TimeoutError):
        pass
    finally:
        if read_fd >= 0: os.close(read_fd)
        okay = True
        if supervisor is not None:
            if fail_signal and supervisor.process is not None:
                with patch('sdk_supervisor.os.killpg', side_effect=PermissionError(errno.EPERM, 'fixture')), \
                     patch.object(supervisor.process, 'wait', side_effect=subprocess.TimeoutExpired('fixture', 3)):
                    okay = supervisor.close()
            else:
                okay = supervisor.close()
        try: report('cleaned' if okay else 'retained', scratch=str(supervisor.base) if supervisor and supervisor.base else None)
        except (OSError, TimeoutError): pass


def parent(root):
    control_r, control_w = os.pipe()
    subprocess.Popen([sys.executable, '-u', '-B', __file__, root, str(control_r), '-1', 'none', '0'],
                     pass_fds=(control_r,), stdin=subprocess.DEVNULL,
                     stdout=sys.stdout, stderr=subprocess.DEVNULL, close_fds=True)
    os.close(control_r)
    sys.stdin.buffer.read(1)
    os._exit(0)


if __name__ == '__main__':
    if sys.argv[1] == 'parent': parent(sys.argv[2])
    else: main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5] == '1')
