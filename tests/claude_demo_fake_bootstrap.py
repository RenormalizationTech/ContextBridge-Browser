"""Test-only host launcher with a synthetic CLI; no sandbox or credentials."""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
import claude_demo
import host

claude_demo.valid_configuration=lambda _path:True
def launch(_path,scratch):
    (Path.home()/'fixture-launch-marker').write_text('started')
    return subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/claude_demo_fake_cli.py')],cwd=scratch,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True,bufsize=0)
claude_demo.launch=launch
sys.argv=['host.py','--codex','/unused','--auth-file','/unused','--extension-id','fixture',
          '--claude',sys.executable,'chrome-extension://fixture/']
sys.exit(host.main())
