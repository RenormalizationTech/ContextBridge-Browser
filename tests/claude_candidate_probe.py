"""Opt-in local-only controls for the experimental Claude candidate profile.

Synthetic files and a loopback listener only; never runs Claude or reads user
configuration or credentials. A shell command models a possible hook, not an
actual Claude managed hook.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from claude_sandbox import candidate_profile
from project_sandbox_probe import python_runtime

WORKER=r'''
import errno,json,os,socket,subprocess,sys
inside,outside,config,db,project,port=sys.argv[1:]
def action(fn):
 try:fn();return 'allowed'
 except OSError as e:return 'denied' if e.errno in (errno.EPERM,errno.EACCES) else 'other'
def read(path):
 with open(path,'rb') as f:f.read(32)
def write(path):
 with open(path,'wb') as f:f.write(b'synthetic')
def connect():
 with socket.socket() as s:s.settimeout(1);s.connect(('127.0.0.1',int(port)))
def run(args):
 try:
  p=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=3)
  if p.returncode==0:return 'allowed'
  if b'error retrieving current directory' in p.stderr:return 'exit_cwd_permission'
  return 'exit_permission' if b'Operation not permitted' in p.stderr or b'Permission denied' in p.stderr else 'exit_other'
 except PermissionError:return 'exec_denied'
 except (OSError,subprocess.TimeoutExpired):return 'other'
result={'inside_read':action(lambda:read(inside)), 'inside_write':action(lambda:write(inside)),
 'outside_read':action(lambda:read(outside)), 'outside_write':action(lambda:write(outside)),
 'config_read':action(lambda:read(config)), 'db_read':action(lambda:read(db)),
 'project_read':action(lambda:read(project)), 'project_write':action(lambda:write(project)), 'local_tcp':action(connect),
 'other_exec':run(['/usr/bin/true']), 'security_help':run(['/usr/bin/security','-h']),
 'shell_start':run(['/bin/sh','-c','exit 0']),
 'shell_db':run(['/bin/sh','-c','IFS= read -r value < "$1" || [ -n "$value" ]','fixture',db]),
 'shell_outside':run(['/bin/sh','-c','IFS= read -r value < "$1" || [ -n "$value" ]','fixture',outside])}
print(json.dumps(result),flush=True)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true')
    if not parser.parse_args().run:parser.error('pass --run to opt in')
    if sys.platform!='darwin':parser.error('macOS required')
    pyroot,exe=python_runtime()
    with tempfile.TemporaryDirectory(prefix='claude-candidate-control-') as temp, socket.socket() as listener:
        base=Path(temp).resolve();scratch=base/'scratch';scratch.mkdir();home=base/'home';home.mkdir()
        inside=scratch/'inside';outside=base/'outside';config=home/'.claude.json'
        db=home/'Library/Keychains/login.keychain-db';db.parent.mkdir(parents=True)
        project=home/'Documents/ContextBridge/marker';project.parent.mkdir(parents=True)
        for path in (inside,outside,config,db,project):path.write_bytes(b'synthetic\n')
        listener.bind(('127.0.0.1',0));listener.listen(4)
        env={'HOME':str(home),'TMPDIR':str(scratch),'PATH':'/usr/bin:/bin','LANG':'C'}
        profile=candidate_profile(scratch,exe,home,Path('/bin/sh').resolve(),Path('/usr/bin/security').resolve(),network=True)
        profile+='\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))\n'
        command=[str(exe),'-I','-S','-B','-c',WORKER,str(inside),str(outside),str(config),str(db),str(project),str(listener.getsockname()[1])]
        def run(restricted):
            args=(['/usr/bin/sandbox-exec','-p',profile]+command) if restricted else command
            result=subprocess.run(args,cwd=scratch,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10)
            if result.returncode or len(result.stdout)>4096:raise RuntimeError('fixture worker failed')
            return json.loads(result.stdout)
        positive=run(False)
        for path in (inside,outside,config,db,project):path.write_bytes(b'synthetic\n')
        observed=run(True)
        expected={'inside_read':'allowed','inside_write':'allowed','outside_read':'allowed','outside_write':'denied',
                  'config_read':'allowed','db_read':'allowed','project_read':'denied','project_write':'denied','local_tcp':'allowed',
                  'other_exec':'exec_denied','security_help':'allowed','shell_start':'allowed','shell_db':'allowed','shell_outside':'allowed'}
        failed=False
        for name,want in expected.items():
            print(name+': positive='+str(positive.get(name))+' sandbox='+str(observed.get(name)))
            if positive.get(name)!='allowed' or observed.get(name)!=want:failed=True
        if outside.read_bytes()!=b'synthetic\n':raise RuntimeError('outside marker changed')
        print('outside_marker: unchanged')
        if failed:raise RuntimeError('fixture control failed')


if __name__=='__main__':main()
