"""Test-only native host using an owned fake ACP peer and no credentials."""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
import agy_demo
import copilot_cli
import host

provider='copilot' if sys.argv[1:]==['copilot'] else 'agy'
agy_demo.valid_configuration=lambda _path:True
def launch(_path,scratch):
    (Path.home()/'fixture-agy-started').write_text('started')
    (scratch/'acp.log').write_text('synthetic startup complete')
    version='1.0.115' if provider=='copilot' else '1.5.16'
    mode = 'auth-required' if (Path.home() / 'fixture-auth-required').exists() else 'normal'
    return subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/agy_browser_fake_acp.py'),version,mode],cwd=scratch,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,bufsize=0)
agy_demo.launch=launch
copilot_cli.launch=launch
sys.argv=['host.py','--codex','/unused','--auth-file','/unused','--extension-id','fixture',
          '--'+provider,sys.executable,'chrome-extension://fixture/']
sys.exit(host.main())
