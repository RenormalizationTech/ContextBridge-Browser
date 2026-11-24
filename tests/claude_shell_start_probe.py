"""Opt-in synthetic shell controls; no Claude, user configuration or credentials."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from claude_sandbox import candidate_profile
from project_sandbox_probe import python_runtime


def classify(data):
    data=bytes(data[:16384]).lower()
    permission=any(x in data for x in (b'permission denied',b'operation not permitted',b'eacces',b'eperm'))
    kind='permission' if permission else 'other' if data else 'empty'
    families=[]
    for label,needles in (('cwd',(b'getcwd',b'current directory',b'chdir')),
                           ('dyld',(b'dyld',b'library not loaded')),
                           ('system',(b'/usr/',b'/system/',b'/bin/',b'/private/etc/')),
                           ('temp',(b'/tmp/',b'/private/tmp/',b'/var/folders/',b'/private/var/folders/')),
                           ('device',(b'/dev/',)),('bash',(b'/bin/bash',)),('shell',(b'/bin/sh',b'sh:')),
                           ('exec',(b'exec',)),('open',(b'open',)),('read',(b'read',))):
        if any(n in data for n in needles):families.append(label)
    return kind, '+'.join(families) if families else 'no_known_path_hint'


WORKER=r'''import os,subprocess,sys
for stdin in (subprocess.DEVNULL, subprocess.PIPE):
 p=subprocess.run(['/bin/sh','-c','exit 0'],stdin=stdin,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=3)
 # stderr is hex-encoded for in-memory classification by the parent; never printed.
 sys.stdout.write(str(p.returncode)+' '+p.stderr[:16384].hex()+'\n')
'''


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',action='store_true')
    if not p.parse_args().run:p.error('requires --run')
    if sys.platform!='darwin':p.error('requires macOS')
    pyroot,exe=python_runtime()
    with tempfile.TemporaryDirectory(prefix='claude-shell-control-',dir='/private/tmp') as temp:
        base=Path(temp).resolve();scratch=base/'scratch';scratch.mkdir();home=base/'home';home.mkdir()
        env={'HOME':str(home),'TMPDIR':str(scratch),'PATH':'/usr/bin:/bin','LANG':'C'}
        profile=candidate_profile(scratch,exe,home,Path('/bin/sh').resolve(),Path('/usr/bin/security').resolve(),network=False)
        profile+='\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))\n'
        old_profile=profile.replace('(allow file-read* (literal "/bin/bash"))\n','').replace(
            '(allow process-exec (literal "/bin/bash"))\n','')
        worker=[str(exe),'-I','-S','-B','-c',WORKER]
        for name,rules in (('positive',None),('previous',old_profile),('candidate',profile)):
            command=(['/usr/bin/sandbox-exec','-p',rules] if rules else [])+worker
            try:
                result=subprocess.run(command,cwd=scratch,env=env,stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10)
                if result.returncode or len(result.stdout)>70000:raise ValueError()
                lines=result.stdout.splitlines()
                if len(lines)!=2:raise ValueError()
                for label,line in zip(('devnull','pipe'),lines):
                    code,_,encoded=line.partition(b' ')
                    category,path=classify(bytes.fromhex(encoded.decode('ascii')))
                    outcome='success' if code==b'0' else 'nonzero'
                    print(name+'_'+label+': '+outcome+'__'+category+'__'+path)
                    if outcome != ('nonzero' if name=='previous' else 'success'):return 1
            except (OSError,ValueError,subprocess.TimeoutExpired):
                print(name+': fixture_failure');return 1
        for name,rules in (('direct_previous',old_profile),('direct_candidate',profile)):
            try:
                result=subprocess.run(['/usr/bin/sandbox-exec','-p',rules,'/bin/sh','-c','exit 0'],
                    cwd=scratch,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,timeout=5)
                category,path=classify(result.stderr)
                print(name+': '+('success' if result.returncode==0 else 'nonzero')+'__'+category+'__'+path)
                if (result.returncode==0) != (name=='direct_candidate'):return 1
            except (OSError,subprocess.TimeoutExpired):print(name+': fixture_failure');return 1
    return 0

if __name__=='__main__':sys.exit(main())
