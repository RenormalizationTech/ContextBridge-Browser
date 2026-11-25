"""Historical Copilot SDK adapter used by the SDK fixtures."""
import os
from pathlib import Path
import queue
import re
import resource
import subprocess
import sys
import threading
import time

from common import SessionError

sys.path.insert(0, str(Path(__file__).resolve().parent / 'experimental'))
from copilot_native import create_session
from sdk_supervisor import _sdk_paths


class CredentialUnavailable(SessionError):
    pass


class CredentialDeadline(SessionError):
    pass


def valid_configuration(sdk, node, gh):
    if sys.platform != 'darwin' or os.uname().machine != 'arm64':
        return False
    try:
        if not all(Path(p).is_absolute() for p in (sdk, node, gh)):
            return False
        _sdk_paths(sdk)
        if not all(Path(p).is_file() and os.access(p, os.X_OK) for p in (node, gh)):
            return False
        version = subprocess.run([node, '--version'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=5,
                                 env={'PATH':'/usr/bin:/bin', 'LANG':'C'})
        match = re.fullmatch(rb'v(\d+)\.(\d+)\.\d+\s*', version.stdout)
        return version.returncode == 0 and match is not None and (int(match[1]), int(match[2])) >= (22, 12)
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        return False


def credential_pipe(gh, disconnected, timeout=20):
    """Transfer gh stdout directly into an anonymous pipe; never read it here."""
    read_fd, write_fd = os.pipe()
    proc = None
    try:
        if disconnected.is_set():
            raise SessionError('Copilot connection closed.')
        env = {'HOME': str(Path.home()), 'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
               'GH_PROMPT_DISABLED': '1'}
        proc = subprocess.Popen([gh, 'auth', 'token', '--hostname', 'github.com', '--no-refresh'],
                                stdin=subprocess.DEVNULL, stdout=write_fd, stderr=subprocess.DEVNULL,
                                env=env, close_fds=True)
        os.close(write_fd); write_fd = -1
        deadline = time.monotonic() + timeout
        while True:
            if disconnected.is_set() or time.monotonic() >= deadline:
                proc.kill(); proc.wait(timeout=3)
                raise CredentialDeadline()
            try:
                code = proc.wait(timeout=min(.1, max(.001, deadline-time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                continue
        if code != 0 or disconnected.is_set():
            raise CredentialUnavailable()
        return read_fd
    except BaseException:
        os.close(read_fd)
        if proc is not None and proc.returncode is None:
            proc.kill(); proc.wait(timeout=3)
        raise
    finally:
        if write_fd >= 0: os.close(write_fd)


def run(first, read, send, sdk, node, gh, *, output_fd=None):
    """Use bounded pipe output for the real native host; tests may inject a sender."""
    disconnected = threading.Event()
    try:
        if output_fd is not None:
            from copilot_output import BrowserOutput
            send = BrowserOutput(output_fd, disconnected)
        _run(first, read, send, sdk, node, gh, disconnected)
    except OSError:
        # A failed native frame is terminal; never attempt another frame.
        disconnected.set()
    finally:
        disconnected.set()


def _run(first, read, send, sdk, node, gh, disconnected):
    """Serve exactly one selected connection; EOF always means disconnect."""
    if (first != {'type':'select_provider', 'provider':'copilot'} or
            not valid_configuration(sdk, node, gh)):
        send(type='error', message='Copilot is unavailable in this helper.')
        return
    send(type='provider_selected', provider='copilot', attachment='utf8-text-v1', consent='gh-token-v1')
    try:
        consent = read()
    except (ValueError, SessionError):
        consent = None
    if consent != {'type':'consent', 'provider':'copilot', 'grant':True}:
        if consent is not None:
            send(type='error', message='Copilot consent is required.')
        return
    incoming = queue.Queue(maxsize=128)
    def pump():
        try:
            while True:
                message = read()
                if message is None: break
                try: incoming.put(message, timeout=.1)
                except queue.Full: break
        except (OSError, ValueError, SessionError):
            pass
        finally:
            disconnected.set()
    threading.Thread(target=pump, daemon=True).start()
    fd = None
    session = None
    worker = None
    worker_started = False
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        fd = credential_pipe(gh, disconnected)
        if disconnected.is_set(): return
        session = create_session(sdk, node, fd, send)
        fd = None
        send(type='consent', provider='copilot', granted=True)
        worker = threading.Thread(target=session.run, daemon=True)
        worker.start()
        worker_started = True
        while not disconnected.is_set() and worker.is_alive():
            try: message = incoming.get(timeout=.1)
            except queue.Empty: continue
            if not session.post(message): break
        session.disconnect()
        worker.join(timeout=6)
        if worker.is_alive():
            print('Copilot helper cleanup could not be verified.', file=sys.stderr)
            if not disconnected.is_set():
                send(type='error', message='The Copilot helper did not stop. Restart the helper.')
        elif session.cleanup_ok is False:
            print('Copilot cleanup incomplete; inspect retained state: '+str(session.supervisor.base), file=sys.stderr)
    except CredentialUnavailable:
        if not disconnected.is_set(): send(type='error', message='Copilot sign-in is unavailable. Check your gh login.', diagnostic='sign_in_unavailable')
    except CredentialDeadline:
        if not disconnected.is_set(): send(type='error', message='Copilot sign-in timed out. Check your gh login and try again.', diagnostic='sign_in_timeout')
    except (OSError, ValueError, RuntimeError, SessionError, subprocess.TimeoutExpired):
        if not disconnected.is_set(): send(type='error', message='The Copilot helper could not start.')
    finally:
        if fd is not None: os.close(fd)
        if session is not None and not worker_started:
            try:
                if not session.supervisor.close():
                    print('Copilot cleanup incomplete; inspect retained state: '+str(session.supervisor.base), file=sys.stderr)
            except (OSError, RuntimeError):
                print('Copilot cleanup could not be verified.', file=sys.stderr)
