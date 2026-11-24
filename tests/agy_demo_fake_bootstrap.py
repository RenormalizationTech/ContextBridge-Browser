"""Test-only native host using an owned fake ACP peer and no credentials."""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
import agy_demo
import host

agy_demo.valid_configuration=lambda _path:True
def launch(_path,scratch):
    (Path.home()/'fixture-agy-started').write_text('started')
    (scratch/'acp.log').write_text('synthetic startup complete')
    return subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/agy_browser_fake_acp.py')],cwd=scratch,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,bufsize=0)
agy_demo.launch=launch
sys.argv=['host.py','--codex','/unused','--auth-file','/unused','--extension-id','fixture',
          '--agy','/fake/agy','chrome-extension://fixture/']
sys.exit(host.main())
