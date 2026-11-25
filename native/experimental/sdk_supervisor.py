"""Opt-in SDK bridge supervisor. Not integrated or suitable for production.

The caller supplies a credential on fd 3 and JSON lines on stdin. The supervisor
never reads the credential. Its process-group and filesystem controls are not a
network boundary and cannot guarantee cleanup of escaped descendants.
"""
import argparse
import errno
import fcntl
import json
import os
from pathlib import Path
import selectors
import resource
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from runtime import sandbox_profile, session_root

BRIDGE = Path(__file__).resolve().parent / 'sdk_bridge' / 'bridge.mjs'
GROUP = Path(__file__).resolve().parent / 'sdk_group.py'
MAX_PENDING = 256 * 1024


def _inside(root, item):
    return item == root or root in item.parents


def _sdk_paths(directory):
    root = Path(directory).resolve(strict=True)
    modules = (root / 'node_modules').resolve(strict=True)
    sdk = (modules / '@microsoft/copilot-sdk').resolve(strict=True)
    package = (modules / '@microsoft/copilot-sdk-darwin-arm64').resolve(strict=True)
    runtime = (package / 'prebuilds/darwin-arm64/copilot-runtime').resolve(strict=True)
    if not all((_inside(root, modules), _inside(modules, sdk), _inside(modules, package),
                _inside(package, runtime), runtime.is_file(), os.access(runtime, os.X_OK))):
        raise ValueError('Invalid SDK installation.')
    info = json.loads((sdk / 'package.json').read_text())
    platform = json.loads((package / 'package.json').read_text())
    if (not isinstance(info, dict) or not isinstance(platform, dict)
            or not isinstance(info.get('copilotRuntime'), dict)
            or info.get('version') != '2.0.1'
            or info['copilotRuntime'].get('version') != '1.0.114'
            or platform.get('version') != '2.0.1'):
        raise ValueError('Unsupported SDK installation.')
    return modules, package, runtime


class Supervisor:
    def __init__(self, sdk_dir, node, credential_fd=3):
        self.process = None
        self.base = None
        self.group_stopped = False
        self.cleanup_errors = []
        self.credential_fd = credential_fd
        self.modules, self.package, self.runtime = _sdk_paths(sdk_dir)
        self.node = Path(node).resolve(strict=True)
        if not self.node.is_file() or not os.access(self.node, os.X_OK):
            raise ValueError('Node executable unavailable.')
        if not stat.S_ISFIFO(os.fstat(credential_fd).st_mode) or fcntl.fcntl(credential_fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY:
            raise ValueError('Credential must be supplied through a pipe.')

    def _command(self, code):
        return [str(self.node), str(code / 'bridge.mjs')]

    def start(self):
        if self.base is not None:
            raise RuntimeError('Supervisor already started.')
        self.base = Path(tempfile.mkdtemp(prefix='contextbridge-sdk-supervisor-', dir=session_root())).resolve()
        try:
            os.chmod(self.base, 0o700)
            scratch, code = self.base / 'scratch', self.base / 'code'
            scratch.mkdir(mode=0o700)
            code.mkdir(mode=0o700)
            shutil.copyfile(BRIDGE, code / 'bridge.mjs')
            (code / 'node_modules').symlink_to(self.modules, target_is_directory=True)
            profile = self.base / 'sandbox.sb'
            profile.write_text(sandbox_profile(scratch, self.runtime) + '\n(allow file-read* (subpath ' + json.dumps(str(self.package)) + '))\n', encoding='utf-8')
            os.chmod(profile, 0o600)
            env = {'HOME': str(self.base), 'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
                   'CONTEXTBRIDGE_SDK_SCRATCH': str(scratch), 'CONTEXTBRIDGE_SDK_PROFILE': str(profile)}
            fd = self.credential_fd
            self.process = subprocess.Popen([sys.executable, '-B', str(GROUP), str(fd), *self._command(code)], cwd=code, env=env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, pass_fds=(fd,),
                                            start_new_session=True, bufsize=0)
        except BaseException:
            shutil.rmtree(self.base, ignore_errors=True)
            self.base = None
            raise
        finally:
            os.close(self.credential_fd)
            self.credential_fd = -1
        return self.process

    def relay(self, input_fd, output_fd, seconds=300):
        """Bounded duplex relay. EOF, timeout, overflow or pipe failure stops it."""
        if not self.process or seconds <= 0:
            raise ValueError('Bridge unavailable.')
        deadline = time.monotonic() + seconds
        incoming, outgoing = bytearray(), bytearray()
        bridge_eof = False
        pin, pout = self.process.stdin.fileno(), self.process.stdout.fileno()
        fds = (input_fd, output_fd, pin, pout)
        prior = {fd: os.get_blocking(fd) for fd in fds}
        try:
            for fd in fds:
                os.set_blocking(fd, False)
            with selectors.DefaultSelector() as selector:
                while True:
                    if bridge_eof and not outgoing:
                        return True
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return False
                    for key in list(selector.get_map().values()):
                        selector.unregister(key.fileobj)
                    if not bridge_eof:
                        if len(incoming) < MAX_PENDING:
                            selector.register(input_fd, selectors.EVENT_READ, 'input')
                        if len(outgoing) < MAX_PENDING:
                            selector.register(pout, selectors.EVENT_READ, 'bridge')
                    if incoming and not bridge_eof:
                        selector.register(pin, selectors.EVENT_WRITE, 'send')
                    if outgoing:
                        selector.register(output_fd, selectors.EVENT_WRITE, 'receive')
                    events = selector.select(left)
                    if not events:
                        return False
                    for key, _ in events:
                        if key.data in ('input', 'bridge'):
                            buffer = incoming if key.data == 'input' else outgoing
                            try:
                                data = os.read(key.fd, min(65536, MAX_PENDING - len(buffer)))
                            except BlockingIOError:
                                continue
                            if not data:
                                if key.data == 'input':
                                    return False
                                bridge_eof = True
                                continue
                            buffer.extend(data)
                            if len(buffer) > MAX_PENDING:
                                return False
                        else:
                            buffer = incoming if key.data == 'send' else outgoing
                            try:
                                count = os.write(key.fd, buffer)
                            except BlockingIOError:
                                continue
                            del buffer[:count]
        except (OSError, ValueError):
            return False
        finally:
            for fd, state in prior.items():
                try:
                    os.set_blocking(fd, state)
                except OSError:
                    pass

    def close(self):
        """Kill the owned process group before reaping its leader; retain state on failure."""
        if self.credential_fd >= 0:
            try:
                os.close(self.credential_fd)
            except OSError as error:
                self.cleanup_errors.append('credential pipe ' + errno.errorcode.get(error.errno, 'unknown'))
                return False
            finally:
                self.credential_fd = -1
        if self.process is None:
            if self.base is None:
                return True
            if not self.group_stopped:
                return False
            try:
                shutil.rmtree(self.base)
            except OSError as error:
                self.cleanup_errors.append('cleanup ' + errno.errorcode.get(error.errno, 'unknown'))
                return False
            self.base = None
            return True
        process = self.process
        group_stopped = True
        try:
            # start_new_session creates a group owned by this supervisor. No claim
            # is made about descendants that leave it or where sandbox-exec appears.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as error:
                self.cleanup_errors.append('group signal ' + errno.errorcode.get(error.errno, 'unknown'))
                group_stopped = False
            process.wait(timeout=3)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
            self.process = None
            if not group_stopped:
                return False
            self.group_stopped = True
            shutil.rmtree(self.base)
        except (OSError, subprocess.TimeoutExpired) as error:
            self.cleanup_errors.append('cleanup ' + ('timeout' if isinstance(error, subprocess.TimeoutExpired) else errno.errorcode.get(error.errno, 'unknown')))
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    stream.close()
                except OSError:
                    pass
            return False
        self.base = None
        return True

    def exited_successfully(self, seconds=2):
        """Read the bridge status from the still-live owned group leader."""
        try:
            if not select.select([self.process.stderr], [], [], seconds)[0]:
                return False
            return os.read(self.process.stderr.fileno(), 1) == b'0'
        except (OSError, ValueError):
            return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='explicitly start the quarantined supervisor')
    parser.add_argument('--sdk-dir', required=True, help='trusted pinned SDK installation root')
    parser.add_argument('--node', required=True, help='absolute Node executable path')
    args = parser.parse_args()
    if (not args.run or sys.platform != 'darwin' or os.uname().machine != 'arm64'
            or not Path(args.node).is_absolute() or not Path(args.sdk_dir).is_absolute()):
        parser.error('requires --run, macOS arm64, and absolute SDK and Node paths')
    supervisor = None
    def stop_signal(_signum, _frame):
        raise InterruptedError('Supervisor interrupted.')
    previous_sigterm = signal.signal(signal.SIGTERM, stop_signal)
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        supervisor = Supervisor(args.sdk_dir, args.node)
        supervisor.start()
        okay = supervisor.relay(sys.stdin.fileno(), sys.stdout.fileno())
        if okay:
            okay = supervisor.exited_successfully()
    except (OSError, ValueError, RuntimeError):
        okay = False
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if supervisor and not supervisor.close():
            if supervisor.base:
                detail = ', '.join(supervisor.cleanup_errors) or 'unverified'
                print(f'Cleanup incomplete ({detail}); inspect owned processes and {supervisor.base}.', file=sys.stderr)
            okay = False
        signal.signal(signal.SIGTERM, previous_sigterm)
    return 0 if okay else 1


if __name__ == '__main__':
    sys.exit(main())
