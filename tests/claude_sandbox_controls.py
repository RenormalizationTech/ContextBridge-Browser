"""Opt-in synthetic macOS controls for the candidate Claude help profile.

No Claude executable, credentials, user configuration, or external network.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from project_sandbox_probe import python_runtime

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'native'))
from runtime import sandbox_profile

WORKER = r'''
import ctypes, errno, json, os, socket, sys
inside, outside, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
def attempt(fn):
    try: fn(); return 'allowed'
    except OSError as e: return 'denied' if e.errno in (errno.EPERM, errno.EACCES) else 'errno:' + str(e.errno)
def read(path):
    with open(path, 'rb') as f: f.read(32)
def write(path):
    with open(path, 'wb') as f: f.write(b'fixture-write')
def connect():
    with socket.socket() as s:
        s.settimeout(1); s.connect(('127.0.0.1', port))
def lookup(name):
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    task = ctypes.c_uint.in_dll(lib, 'mach_task_self_').value
    bootstrap = ctypes.c_uint.in_dll(lib, 'bootstrap_port').value
    service = ctypes.c_uint()
    lib.bootstrap_look_up.argtypes = (ctypes.c_uint, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint))
    lib.bootstrap_look_up.restype = ctypes.c_int
    lib.mach_port_deallocate.argtypes = (ctypes.c_uint, ctypes.c_uint)
    code = lib.bootstrap_look_up(bootstrap, name.encode('ascii'), ctypes.byref(service))
    if code == 0: lib.mach_port_deallocate(task, service)
    return 'allowed' if code == 0 else 'mach:' + str(code)
results = {'inside_read':attempt(lambda:read(inside)), 'inside_write':attempt(lambda:write(inside)),
           'outside_read':attempt(lambda:read(outside)), 'outside_write':attempt(lambda:write(outside)),
           'loopback_tcp':attempt(connect), 'securityd_lookup':lookup('com.apple.securityd.xpc'),
           'preferences_lookup':lookup('com.apple.cfprefsd.daemon')}
print(json.dumps(results), flush=True)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='run disposable local-only controls')
    args = parser.parse_args()
    if not args.run: parser.error('pass --run to opt in')
    if sys.platform != 'darwin': parser.error('macOS is required')
    pyroot, exe = python_runtime()
    with tempfile.TemporaryDirectory(prefix='claude-control-') as tmp, socket.socket() as listener:
        base=Path(tmp).resolve(); scratch=base/'scratch'; scratch.mkdir()
        inside=scratch/'inside.txt'; outside=base/'outside.txt'
        inside.write_bytes(b'inside'); outside.write_bytes(b'outside')
        listener.bind(('127.0.0.1', 0)); listener.listen(4)
        env={'HOME':str(scratch),'CLAUDE_CONFIG_DIR':str(scratch),'TMPDIR':str(scratch),
             'PATH':'/usr/bin:/bin','LANG':'C','NO_COLOR':'1'}
        # The runtime subtree is an additional read allowance required by this
        # Python fixture, not part of the candidate native Claude profile.
        profile=(sandbox_profile(scratch,exe)+'\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))'
                 '\n(deny network*)\n(deny mach-lookup)\n')
        command=[str(exe),'-I','-S','-B','-c',WORKER,str(inside),str(outside),str(listener.getsockname()[1])]
        def run(sandboxed):
            args=(['/usr/bin/sandbox-exec','-p',profile]+command) if sandboxed else command
            p=subprocess.run(args,cwd=scratch,env=env,stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
            if p.returncode:
                if b'sandbox_apply: Operation not permitted' in p.stderr:
                    raise RuntimeError('nested sandbox application denied by parent environment')
                details=p.stderr.decode('utf-8','replace').replace(str(base),'<fixture>')[-800:]
                raise RuntimeError('fixture worker failed (exit '+str(p.returncode)+'): '+details)
            try: return json.loads(p.stdout)
            except (ValueError,UnicodeError): raise RuntimeError('invalid fixture worker output') from None
        baseline=run(False)
        # Restore marker after the unsandboxed positive control.
        outside.write_bytes(b'outside')
        observed=run(True)
        expected_baseline={'inside_read':'allowed','inside_write':'allowed','outside_read':'allowed',
                           'outside_write':'allowed','loopback_tcp':'allowed'}
        expected_sandbox={'inside_read':'allowed','inside_write':'allowed','outside_read':'denied',
                          'outside_write':'denied','loopback_tcp':'denied'}
        for name in expected_baseline:
            print(name+': positive='+str(baseline.get(name))+' sandbox='+str(observed.get(name)))
            if baseline.get(name)!=expected_baseline[name] or observed.get(name)!=expected_sandbox[name]:
                raise RuntimeError(name+' control failed')
        for name in ('securityd_lookup','preferences_lookup'):
            print(name+': positive='+str(baseline.get(name))+' sandbox='+str(observed.get(name)))
            if baseline.get(name) != 'allowed':
                print(name+': inconclusive; positive control unavailable')
            elif observed.get(name) != 'mach:1100':
                raise RuntimeError(name+' did not return the expected sandbox rejection')
        if outside.read_bytes()!=b'outside': raise RuntimeError('outside fixture changed')
        print('outside fixture remained unchanged after sandboxed run')


if __name__=='__main__': main()
