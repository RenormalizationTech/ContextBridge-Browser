"""Opt-in synthetic Antigravity Ask filesystem/process checks; no agy/login."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'tests'))
from runtime import scratch_sandbox_profile
from project_sandbox_probe import python_runtime

WORKER=r'''import errno,json,os,subprocess,sys
outside,excluded,scratch,mode=sys.argv[1:]
def attempt(action):
 try:action();return 'allowed'
 except OSError as e:return 'denied' if e.errno in (errno.EPERM,errno.EACCES) else 'other'
def read(p):
 with open(p,'rb') as f:f.read(1)
def write(p):
 with open(p,'wb') as f:f.write(b'x')
def fork():
 pid=os.fork()
 if pid==0:os._exit(0)
 os.waitpid(pid,0)
r={'outside_read':attempt(lambda:read(outside)),'outside_write':attempt(lambda:write(outside)),
   'excluded_read':attempt(lambda:read(excluded)),'excluded_write':attempt(lambda:write(excluded)),
   'scratch_write':attempt(lambda:write(scratch)),'fork':attempt(fork)}
if mode=='positive':
 try:r['exec']='allowed' if subprocess.run(['/usr/bin/true'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2).returncode==0 else 'other'
 except OSError:r['exec']='other'
else:
 try:os.execve('/usr/bin/true',['true'],{})
 except OSError as e:r['exec']='denied' if e.errno in (errno.EPERM,errno.EACCES) else 'other'
print(json.dumps(r),flush=True)
'''

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true')
    if not parser.parse_args().run:parser.error('requires --run')
    if sys.platform!='darwin':parser.error('requires macOS')
    pyroot,exe=python_runtime()
    with tempfile.TemporaryDirectory(prefix='agy-ask-control-',dir='/private/tmp') as tmp:
        root=Path(tmp).resolve();sessions=root/'.ContextBridge';sessions.mkdir(mode=0o700)
        scratch=sessions/'active';scratch.mkdir();home=scratch/'home';home.mkdir()
        excluded=sessions/'other-session/marker';excluded.parent.mkdir()
        outside=root/'outside';outside.write_bytes(b'fixture');excluded.write_bytes(b'fixture')
        env={'HOME':str(home),'TMPDIR':str(scratch),'PATH':'/usr/bin:/bin','LANG':'C'}
        policy=scratch_sandbox_profile(scratch,exe)+'\n(deny network*)\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))\n'
        base=[str(exe),'-I','-S','-B','-c',WORKER,str(outside),str(excluded),str(scratch/'file')]
        try:
            positive=subprocess.run(base+['positive'],cwd=scratch,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
            good=json.loads(positive.stdout) if positive.returncode==0 and len(positive.stdout)<4096 else None
            if good!={name:'allowed' for name in ('outside_read','outside_write','excluded_read','excluded_write','scratch_write','fork','exec')}:
                print('positive-controls: failed');return 1
            outside.write_bytes(b'fixture');excluded.write_bytes(b'fixture')
            print('positive-controls: passed')
            result=subprocess.run(['/usr/bin/sandbox-exec','-p',policy,*base,'sandbox'],cwd=scratch,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
            observed=json.loads(result.stdout) if result.returncode==0 and len(result.stdout)<4096 else None
            expected={'outside_read':'denied','outside_write':'denied','excluded_read':'denied',
                      'excluded_write':'denied','scratch_write':'allowed','fork':'denied','exec':'denied'}
            passed=observed==expected and outside.read_bytes()==b'fixture' and excluded.read_bytes()==b'fixture'
            print('ask-controls:', 'passed' if passed else 'failed')
            if not passed:return 1
        except (OSError,ValueError,subprocess.TimeoutExpired):print('ask-controls: fixture_failure');return 1
    print('cleanup: temporary_fixtures_removed');return 0

if __name__=='__main__':sys.exit(main())
