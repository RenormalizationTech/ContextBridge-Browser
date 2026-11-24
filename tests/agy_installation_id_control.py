"""Synthetic, opt-in literal installation-ID read rule; not product integration."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'tests'))
from runtime import sandbox_profile
from project_sandbox_probe import python_runtime

WORKER=r'''import errno,json,sys
def check(path,mode):
 try:
  with open(path,mode) as f:
   f.read(1) if mode=='rb' else f.write(b'x')
  return 'allowed'
 except OSError as e:return 'denied' if e.errno in (errno.EACCES,errno.EPERM) else 'other'
print(json.dumps({'target_read':check(sys.argv[1],'rb'),'sibling_read':check(sys.argv[2],'rb'),
                  'target_write':check(sys.argv[1],'wb')}))
'''

def literal_rule(home):
    if not isinstance(home,Path) or not home.is_absolute() or home==Path('/'):
        raise ValueError('invalid fixture home')
    return '(allow file-read* (literal '+json.dumps(str(home/'.gemini/antigravity-cli/installation_id'))+'))\n'

def validate_metadata(home):
    """No-follow directory traversal and file metadata only; not race-proof."""
    if not isinstance(home,Path) or not home.is_absolute() or home==Path('/') or home.resolve(strict=True)!=home:
        raise ValueError('installation ID unavailable')
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fds=[]
    try:
        fds.append(os.open(home,flags))
        for name in ('.gemini','antigravity-cli'):
            fds.append(os.open(name,flags,dir_fd=fds[-1]))
            if os.fstat(fds[-1]).st_uid!=os.geteuid():raise ValueError('installation ID unavailable')
        info=os.stat('installation_id',dir_fd=fds[-1],follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1:
            raise ValueError('installation ID unavailable')
        # Detect a directory swap while the check was in progress.
        for parent,index,name in ((fds[0],1,'.gemini'),(fds[1],2,'antigravity-cli')):
            visible=os.stat(name,dir_fd=parent,follow_symlinks=False);opened=os.fstat(fds[index])
            if (visible.st_dev,visible.st_ino)!=(opened.st_dev,opened.st_ino):raise ValueError('installation ID unavailable')
    finally:
        for fd in reversed(fds):os.close(fd)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true')
    if not parser.parse_args().run:parser.error('requires --run')
    if sys.platform!='darwin':parser.error('requires macOS')
    pyroot,exe=python_runtime()
    with tempfile.TemporaryDirectory(prefix='agy-id-control-',dir='/private/tmp') as tmp:
        root=Path(tmp).resolve();scratch=root/'scratch';scratch.mkdir();home=root/'home';directory=home/'.gemini/antigravity-cli';directory.mkdir(parents=True)
        target=directory/'installation_id';sibling=directory/'sibling';target.write_bytes(b'fixture');sibling.write_bytes(b'fixture')
        rules=sandbox_profile(scratch,exe)+'\n(deny network*)\n(deny mach-lookup)\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))\n'
        env={'HOME':str(home),'TMPDIR':str(scratch),'PATH':'/usr/bin:/bin','LANG':'C'}
        command=[str(exe),'-I','-S','-B','-c',WORKER,str(target),str(sibling)]
        def run(policy):
            p=subprocess.run((['/usr/bin/sandbox-exec','-p',policy] if policy else [])+command,cwd=scratch,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
            if p.returncode or len(p.stdout)>4096:raise ValueError()
            return json.loads(p.stdout)
        try:
            cases=(('positive',None,{'target_read':'allowed','sibling_read':'allowed','target_write':'allowed'}),
                   ('candidate',rules,{'target_read':'denied','sibling_read':'denied','target_write':'denied'}),
                   ('literal',rules+literal_rule(home),{'target_read':'allowed','sibling_read':'denied','target_write':'denied'}))
            for name,policy,expected in cases:
                target.write_bytes(b'fixture')
                observed=run(policy);print(name+': '+('passed' if observed==expected else 'failed'))
                if observed!=expected:return 1
            target.unlink();target.symlink_to(sibling)
            observed=run(rules+literal_rule(home))
            passed=observed=={'target_read':'denied','sibling_read':'denied','target_write':'denied'}
            print('symlink: '+('passed' if passed else 'failed'))
            if not passed:return 1
        except (OSError,ValueError,subprocess.TimeoutExpired):print('fixture: failed');return 1
    print('cleanup: temporary_fixtures_removed');return 0

if __name__=='__main__':sys.exit(main())
