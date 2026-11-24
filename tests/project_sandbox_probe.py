"""Opt-in fixture-only macOS sandbox probe; not a production sandbox.

Run: python3 -B tests/project_sandbox_probe.py --run
"""
import argparse
from contextlib import ExitStack
import json
import os
import select
import signal
import socket
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

WORKER = r'''
import importlib.util, json, os, socket, sys
root = int(sys.argv[1]); outside = sys.argv[2]; port = int(sys.argv[3]); held = None
spec = importlib.util.spec_from_file_location('project_reader', sys.argv[4])
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)

def read_project(path):
    try:
        result = reader.read_files(root, [path])
        return 'allowed' if result == [{'path': path, 'text': 'inside'}] else 'unexpected-content'
    except reader.ProjectReadError:
        return 'rejected'


def attempt(fn):
    try:
        fn(); return 'allowed'
    except OSError as e:
        return 'denied' if e.errno in (1, 13) else 'error:' + str(e.errno)

def read_at(fd, name):
    f = os.open(name, os.O_RDONLY, dir_fd=fd)
    try: os.read(f, 128)
    finally: os.close(f)

def write_at(fd, name):
    f = os.open(name, os.O_WRONLY | os.O_TRUNC, dir_fd=fd)
    try: os.write(f, b'changed')
    finally: os.close(f)

def write_abs(name):
    f = os.open(name, os.O_WRONLY | os.O_TRUNC)
    try: os.write(f, b'changed')
    finally: os.close(f)

def fork():
    pid = os.fork()
    if pid == 0: os._exit(0)
    os.waitpid(pid, 0)

def connect():
    s = socket.socket(); s.settimeout(1)
    try: s.connect(('127.0.0.1', port))
    finally: s.close()

for line in sys.stdin:
    cmd = json.loads(line)['cmd']
    if cmd == 'reader_inside': result = read_project('inside.txt')
    elif cmd == 'reader_outside': result = read_project('../outside.txt')
    elif cmd == 'reader_symlink': result = read_project('escape.txt')
    elif cmd == 'inside_read': result = attempt(lambda: read_at(root, 'inside.txt'))
    elif cmd == 'outside_read': result = attempt(lambda: read_at(root, '../outside.txt'))
    elif cmd == 'symlink_read': result = attempt(lambda: read_at(root, 'escape.txt'))
    elif cmd == 'outside_write': result = attempt(lambda: write_abs(outside))
    elif cmd == 'inside_write': result = attempt(lambda: write_at(root, 'inside.txt'))
    elif cmd == 'exec': result = attempt(lambda: os.execve('/usr/bin/true', ['/usr/bin/true'], {}))
    elif cmd == 'fork': result = attempt(fork)
    elif cmd == 'replacement_symlink': result = attempt(lambda: read_at(root, 'nested/inside.txt'))
    elif cmd == 'network': result = attempt(connect)
    elif cmd == 'hold':
        try: held = os.open('nested', os.O_RDONLY | os.O_DIRECTORY, dir_fd=root); result = 'allowed'
        except OSError as e: result = 'denied' if e.errno in (1,13) else 'error:' + str(e.errno)
    elif cmd == 'held_read': result = attempt(lambda: read_at(held, 'inside.txt'))
    else: result = 'unknown'
    print(json.dumps({'result':result}), flush=True)
'''

def python_runtime():
    """Use the framework runtime directly, or a non-framework interpreter."""
    prefix = Path(sys.base_prefix).resolve()
    if sysconfig.get_config_var('PYTHONFRAMEWORK'):
        executable = prefix / 'Resources/Python.app/Contents/MacOS/Python'
    else:
        executable = Path(getattr(sys, '_base_executable', sys.executable)).resolve()
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RuntimeError('Unsupported Python runtime layout; no direct executable found.')
    return prefix, executable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='run the disposable macOS sandbox experiment')
    args = parser.parse_args()
    if not args.run:
        parser.error('pass --run to opt in to the disposable experiment')
    if sys.platform != 'darwin':
        parser.error('this experiment requires macOS')
    with tempfile.TemporaryDirectory(prefix='cb-project-sandbox-') as temp, ExitStack() as stack:
        base=Path(temp).resolve(); root=base/'project'; root.mkdir(); nested=root/'nested'; nested.mkdir()
        (root/'inside.txt').write_text('inside'); (nested/'inside.txt').write_text('nested')
        outside=base/'outside.txt'; outside.write_text('outside')
        (root/'escape.txt').symlink_to(outside)
        worker=base/'worker.py'; worker.write_text(WORKER)
        reader=(Path(__file__).resolve().parent.parent/'native'/'experimental'/'project_reader.py').resolve(strict=True)
        pyroot, exe = python_runtime()
        rootfd=os.open(root, os.O_RDONLY|os.O_DIRECTORY)
        stack.callback(os.close, rootfd)
        listener=stack.enter_context(socket.socket()); listener.bind(('127.0.0.1',0)); listener.listen(1); port=listener.getsockname()[1]
        def rule(kind, match, path): return f'({kind} ({match} {json.dumps(str(path))}))'
        profile='\n'.join(['(version 1)','(allow default)','(deny file-read*)','(allow file-read-metadata)',
            '(deny file-write*)','(deny process-exec)','(deny process-fork)','(deny network*)',
            '(allow file-read* (path-ancestors "/System/Cryptexes/OS/System/Library/dyld" "/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld") (literal "/"))',
            rule('allow process-exec','literal',exe),rule('allow file-read*','literal',exe),
            rule('allow file-read*','literal',worker),rule('allow file-read*','literal',reader),rule('allow file-read*','subpath',root),
            rule('allow file-read*','subpath',pyroot),rule('allow file-read*','subpath','/System/Library'),
            rule('allow file-read*','subpath','/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld'),
            rule('allow file-read*','subpath','/usr/lib'),rule('allow file-read*','literal','/dev/null')])
        (base/'empty-home').mkdir()
        env={'HOME':str(base/'empty-home'),'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'}
        proc=subprocess.Popen(['/usr/bin/sandbox-exec','-p',profile,str(exe),'-I','-S','-B',str(worker),str(rootfd),str(outside),str(port),str(reader)],
            cwd=base,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            pass_fds=(rootfd,),text=True,start_new_session=True)
        def ask(cmd):
            if proc.poll() is not None: return 'worker-exited'
            try:
                proc.stdin.write(json.dumps({'cmd':cmd})+'\n'); proc.stdin.flush()
                if not select.select([proc.stdout],[],[],5)[0]: return 'timeout'
                line=proc.stdout.readline()
                return json.loads(line)['result'] if line else 'stream-closed'
            except (OSError,ValueError,KeyError): return 'protocol-error'
        def expect(label, actual, expected):
            print(f"{label}: {actual}", flush=True)
            if actual in ('worker-exited', 'stream-closed'):
                print('Worker did not start or exited; check Python runtime layout and sandbox support.', flush=True)
            if actual != expected:
                raise RuntimeError(f"{label}: expected {expected}, got {actual}")

        try:
            for cmd, expected in (('reader_inside', 'allowed'), ('reader_outside', 'rejected'),
                                  ('reader_symlink', 'rejected'), ('inside_read', 'allowed'), ('outside_read', 'denied'),
                                  ('symlink_read', 'denied'), ('outside_write', 'denied'),
                                  ('inside_write', 'denied'), ('exec', 'denied'),
                                  ('fork', 'denied'), ('network', 'denied'), ('hold', 'allowed')):
                expect(cmd, ask(cmd), expected)
            nested.rename(base/'moved-nested')
            expect('held_directory_after_move', ask('held_read'), 'denied')
            (root/'nested').symlink_to(base/'moved-nested', target_is_directory=True)
            expect('replacement_symlink_read', ask('replacement_symlink'), 'denied')
            root.rename(base/'moved-project')
            expect('inherited_root_after_move', ask('inside_read'), 'denied')
            expect('reader_after_root_move', ask('reader_inside'), 'rejected')
            unchanged = (outside.read_text() == 'outside' and
                         (base/'moved-project'/'inside.txt').read_text() == 'inside' and
                         (base/'moved-nested'/'inside.txt').read_text() == 'nested')
            expect('fixture_contents_unchanged', str(unchanged), 'True')
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait(timeout=5)
            proc.stdin.close()
            proc.stdout.close()


if __name__ == '__main__':
    main()
