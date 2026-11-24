"""Opt-in synthetic policy-cache read control; no Claude or user files."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from claude_sandbox import candidate_profile
from project_sandbox_probe import python_runtime

WORKER=r'''import errno,json,sys
cache,sibling,scratch=sys.argv[1:]
def test(path,mode):
 try:
  with open(path,mode) as f:
   f.read() if mode=='rb' else f.write(b'fixture')
  return 'allowed'
 except OSError as e:return 'denied' if e.errno in (errno.EACCES,errno.EPERM) else 'other'
print(json.dumps({'cache_read':test(cache,'rb'),'sibling_read':test(sibling,'rb'),
                  'cache_write':test(cache,'wb'),'scratch_write':test(scratch,'wb')}))
'''

def literal_cache_rule(home):
    return '(allow file-read* (literal '+json.dumps(str(home/'.claude/remote-settings.json'))+'))\n'

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true')
    if not parser.parse_args().run:parser.error('requires --run')
    if sys.platform!='darwin':parser.error('requires macOS')
    pyroot,exe=python_runtime()
    with tempfile.TemporaryDirectory(prefix='claude-cache-control-',dir='/private/tmp') as tmp:
        root=Path(tmp).resolve();home=root/'home';scratch=root/'scratch';home.mkdir();scratch.mkdir()
        config=home/'.claude';config.mkdir();cache=config/'remote-settings.json';sibling=config/'unrelated'
        for path in (cache,sibling):path.write_bytes(b'fixture')
        profile=candidate_profile(scratch,exe,home,Path('/bin/sh').resolve(),Path('/usr/bin/security').resolve(),network=False)
        profile+='\n(allow file-read* (subpath '+json.dumps(str(pyroot))+'))\n'
        env={'HOME':str(home),'TMPDIR':str(scratch),'PATH':'/usr/bin:/bin','LANG':'C'}
        command=[str(exe),'-I','-S','-B','-c',WORKER,str(cache),str(sibling),str(scratch/'output')]
        cases=(('positive',None,{'cache_read':'allowed','sibling_read':'allowed','cache_write':'allowed','scratch_write':'allowed'}),
               ('candidate',profile,{'cache_read':'denied','sibling_read':'denied','cache_write':'denied','scratch_write':'allowed'}),
               ('literal_control',profile+literal_cache_rule(home),{'cache_read':'allowed','sibling_read':'denied','cache_write':'denied','scratch_write':'allowed'}))
        for label,rules,expected in cases:
            try:
                cache.write_bytes(b'fixture')
                result=subprocess.run((['/usr/bin/sandbox-exec','-p',rules] if rules else [])+command,
                    cwd=scratch,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
                if result.returncode or len(result.stdout)>4096:raise ValueError()
                observed=json.loads(result.stdout)
                print(label+': '+('passed' if observed==expected else 'failed'))
                if observed!=expected:return 1
            except (OSError,ValueError,subprocess.TimeoutExpired):print(label+': fixture_failure');return 1
    print('cleanup: temporary_fixtures_removed')
    return 0

if __name__=='__main__':sys.exit(main())
