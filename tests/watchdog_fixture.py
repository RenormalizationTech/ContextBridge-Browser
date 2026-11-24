"""Synthetic single-owner watchdog experiment. Never launches a provider or reads credentials."""
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time


def report(kind, **values):
    data = (json.dumps({'event': kind, **values}) + '\n').encode()
    deadline = time.monotonic() + 0.25
    while data:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([], [1], [], remaining)[1]:
            raise TimeoutError('status channel blocked')
        try:
            count = os.write(1, data)
        except BlockingIOError:
            continue
        if count <= 0:
            raise OSError('status channel closed')
        data = data[count:]


def watch(control, gate=None, timeout=3):
    """Return control closure or gate readiness; malformed control also stops."""
    ready, _, _ = select.select([control] + ([] if gate is None else [gate]), [], [], timeout)
    if control in ready:
        os.read(control, 1)
        return 'stop'
    if gate is not None and gate in ready:
        return 'gate' if os.read(gate, 1) == b'G' else 'stop'
    return 'timeout'


def accept_owned(message, connected):
    """Fixture host decision; caller serializes this with its disconnect state."""
    return connected and message.get('event') == 'owned'


def owner(root, control, gate, pause, fail_signal, leak_control=False):
    # In this fixture, only this process creates, signals and reaps the group.
    base = Path(tempfile.mkdtemp(prefix='watchdog-', dir=root))
    process = None
    os.set_blocking(1, False)
    try:
        report('prepared', scratch=str(base))
        if pause == 'before':
            if watch(control, gate) != 'gate': return
        if watch(control, timeout=0) != 'timeout': return
        identity = os.fstat(control)
        source = '''import os,resource,sys,time
dev,ino=map(int,sys.argv[1:])
pid=os.fork()
found=False
for fd in range(min(4096,resource.getrlimit(resource.RLIMIT_NOFILE)[0])):
 try:
  s=os.fstat(fd)
  found |= (s.st_dev,s.st_ino)==(dev,ino)
 except OSError: pass
os.write(1, (('leaked' if found else 'absent')+'\\n').encode())
time.sleep(60)
'''
        process = subprocess.Popen(
            [sys.executable, '-u', '-c', source, str(identity.st_dev), str(identity.st_ino)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            close_fds=True, pass_fds=(control,) if leak_control else (), start_new_session=True, bufsize=0)
        report('spawned', group=process.pid)
        if pause == 'after':
            if watch(control, gate) != 'gate': return
        # Both descriptors are checked, with control taking priority if simultaneous.
        observed = []
        while len(observed) < 2:
            ready, _, _ = select.select([control, process.stdout], [], [], 3)
            if control in ready or not ready: return
            if process.stdout in ready:
                line = process.stdout.readline()
                if line not in (b'absent\n', b'leaked\n'): return
                observed.append(line.decode().strip())
        if watch(control, timeout=0) != 'timeout': return
        if pause == 'ack':
            # Force the stale-ack race after the last liveness check.
            report('before_ack')
            if not select.select([gate], [], [], 3)[0] or os.read(gate, 1) != b'G': return
        report('owned', group=process.pid, descriptors=observed)
        watch(control, timeout=5)
    except (OSError, TimeoutError):
        # A broken or full status pipe stops the fixture and still runs cleanup.
        pass
    finally:
        stopped = process is None
        if process is not None:
            if not fail_signal:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=3)
                    stopped = True
                except (OSError, subprocess.TimeoutExpired):
                    stopped = False
            process.stdout.close()
        if stopped:
            try:
                shutil.rmtree(base)
            except OSError:
                stopped = False
        try:
            report('cleaned' if stopped else 'retained', scratch=str(base))
        except (OSError, TimeoutError):
            pass


def parent(root):
    control_r, control_w = os.pipe()
    # The owned parent deliberately exits without a shutdown message. The
    # supervisor receives EOF because no writer is inherited by descendants.
    subprocess.Popen([sys.executable, '-B', __file__, 'owner', root, str(control_r), '-1', 'none', '0'],
                     pass_fds=(control_r,), stdin=subprocess.DEVNULL,
                     stdout=sys.stdout, stderr=subprocess.DEVNULL, close_fds=True)
    os.close(control_r)
    # Wait until the test signals that it has observed ownership, then die.
    sys.stdin.buffer.read(1)
    os._exit(0)


if __name__ == '__main__':
    if sys.argv[1] == 'parent': parent(sys.argv[2])
    else: owner(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5], sys.argv[6] == '1', len(sys.argv)>7 and sys.argv[7]=='1')
