"""Opt-in synthetic controls for the agy existing-login sandbox profile.

No agy, credentials, real configuration or external network traffic.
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
import ctypes,errno,json,os,socket,subprocess,sys
settings,sibling,scratch_file,port,mode=sys.argv[1:]
def attempt(fn):
 try:fn();return 'allowed'
 except OSError as e:return 'denied' if e.errno in (errno.EPERM,errno.EACCES) else 'other'
def read(path):
 with open(path,'rb') as f:f.read(32)
def write(path):
 with open(path,'wb') as f:f.write(b'synthetic-write')
def fork():
 pid=os.fork()
 if pid==0:os._exit(0)
 os.waitpid(pid,0)
def connect():
 with socket.socket() as s:
  s.settimeout(1);s.connect(('127.0.0.1',int(port)))
def lookup(name):
 lib=ctypes.CDLL('/usr/lib/libSystem.B.dylib')
 task=ctypes.c_uint.in_dll(lib,'mach_task_self_').value
 bootstrap=ctypes.c_uint.in_dll(lib,'bootstrap_port').value;service=ctypes.c_uint()
 lib.bootstrap_look_up.argtypes=(ctypes.c_uint,ctypes.c_char_p,ctypes.POINTER(ctypes.c_uint));lib.bootstrap_look_up.restype=ctypes.c_int
 lib.mach_port_deallocate.argtypes=(ctypes.c_uint,ctypes.c_uint)
 code=lib.bootstrap_look_up(bootstrap,name.encode('ascii'),ctypes.byref(service))
 if code==0:lib.mach_port_deallocate(task,service)
 return 'allowed' if code==0 else 'mach:'+str(code)
r={'settings_read':attempt(lambda:read(settings)), 'settings_write':attempt(lambda:write(settings)),
   'sibling_read':attempt(lambda:read(sibling)), 'sibling_metadata':attempt(lambda:os.stat(sibling)),
   'scratch_write':attempt(lambda:write(scratch_file)), 'fork':attempt(fork), 'loopback':attempt(connect),
   'securityd_lookup':lookup('com.apple.securityd.xpc'), 'preferences_lookup':lookup('com.apple.cfprefsd.daemon')}
if mode=='positive':
 try:
  p=subprocess.run(['/usr/bin/true'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
  r['direct_exec']='allowed' if p.returncode==0 else 'other'
 except OSError:r['direct_exec']='other'
else:
 try:os.execve('/usr/bin/true',['true'],{})
 except OSError as e:r['direct_exec']='denied' if e.errno in (errno.EPERM,errno.EACCES) else 'other'
print(json.dumps(r),flush=True)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true',help='run the disposable macOS fixture')
    args=parser.parse_args()
    if not args.run:parser.error('pass --run to opt in')
    if sys.platform!='darwin':parser.error('macOS is required')
    pyroot,exe=python_runtime()
    with tempfile.TemporaryDirectory(prefix='agy-permission-control-') as tmp, socket.socket() as listener:
        base=Path(tmp).resolve();scratch=base/'scratch';scratch.mkdir();home=base/'fake-home'
        directory=home/'.gemini/antigravity-cli';directory.mkdir(parents=True)
        settings=directory/'settings.json';sibling=directory/'other.txt';scratch_file=scratch/'inside.txt'
        settings.write_text('synthetic-settings');sibling.write_text('synthetic-outside');scratch_file.write_text('inside')
        listener.bind(('127.0.0.1',0));listener.listen(5);port=listener.getsockname()[1]
        env={'HOME':str(home),'TMPDIR':str(scratch),'PATH':'/usr/bin:/bin','LANG':'C'}
        # This additional Python runtime allowance is fixture-only.
        profile=(sandbox_profile(scratch,exe)+'\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))'
                 '\n(allow file-read* (literal '+json.dumps(str(settings))+'))\n')
        def run(sandboxed,deny_mach=False):
            mode='sandbox' if sandboxed else 'positive'
            command=[str(exe),'-I','-S','-B','-c',WORKER,str(settings),str(sibling),str(scratch_file),str(port),mode]
            if sandboxed:
                policy=profile+('(deny mach-lookup)\n' if deny_mach else '')
                command=['/usr/bin/sandbox-exec','-p',policy,*command]
            p=subprocess.run(command,cwd=scratch,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10)
            if p.returncode:raise RuntimeError('fixture worker failed')
            try:return json.loads(p.stdout)
            except (ValueError,UnicodeError):raise RuntimeError('invalid fixture output') from None
        positive=run(False)
        settings.write_text('synthetic-settings');sibling.write_text('synthetic-outside')
        observed=run(True)
        for name in ('settings_read','settings_write','sibling_read','sibling_metadata','scratch_write','fork','direct_exec','loopback'):
            print(name+': positive='+str(positive.get(name))+' sandbox='+str(observed.get(name)))
            expected='allowed' if name in ('settings_read','sibling_metadata','scratch_write','loopback') else 'denied'
            if positive.get(name)!='allowed' or observed.get(name)!=expected:raise RuntimeError(name+' control failed')
        for name in ('securityd_lookup','preferences_lookup'):
            print(name+': positive='+str(positive.get(name))+' sandbox='+str(observed.get(name)))
            if positive.get(name)!='allowed':print(name+': inconclusive; no positive control')
            elif observed.get(name)!='allowed':raise RuntimeError(name+' unexpectedly unavailable')
        if settings.read_text()!='synthetic-settings' or sibling.read_text()!='synthetic-outside':
            raise RuntimeError('outside fixture changed')
        print('outside fixture files: unchanged')
        settings.unlink();settings.symlink_to(sibling)
        symlink_positive=run(False)
        sibling.write_text('synthetic-outside')
        symlink=run(True)
        print('settings_symlink_read: positive='+str(symlink_positive.get('settings_read'))+' sandbox='+str(symlink.get('settings_read')))
        if symlink_positive.get('settings_read')!='allowed' or symlink.get('settings_read') not in ('allowed','denied'):
            raise RuntimeError('settings symlink control inconclusive')
        if symlink.get('settings_write')!='denied' or sibling.read_text()!='synthetic-outside':
            raise RuntimeError('settings symlink write control failed')


if __name__=='__main__':main()
