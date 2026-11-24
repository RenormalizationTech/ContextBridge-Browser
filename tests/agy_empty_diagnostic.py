"""Opt-in empty-HOME, no-network/Mach agy ACP diagnostic. No prompts."""
import argparse
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
from runtime import sandbox_profile


def sanitize(message):
    if not isinstance(message,str) or len(message)>8192:return 'unavailable'
    text=message.replace('\n',' ').replace('\r',' ')
    text=re.sub(r'https?://\S+', '[url]',text,flags=re.I)
    text=re.sub(r'(?<!\w)(?:/[\w.\-+@]+)+/?', '[path]',text)
    text=re.sub(r'\b[\w.+-]+@[\w.-]+\b','[address]',text)
    text=re.sub(r'\b[0-9a-f]{8}-[0-9a-f-]{27,}\b','[id]',text,flags=re.I)
    text=re.sub(r'\b(?=[A-Za-z0-9_=-]{12,}\b)(?=[A-Za-z0-9_=-]*[0-9_=])[A-Za-z0-9_=-]+\b','[token]',text)
    text=re.sub(r'\b\d{4,}\b','[number]',text)
    return ''.join(c if c.isascii() and c.isprintable() else '?' for c in text)[:1000]


def path_hint(message, *, scratch, home, app, gemini, executable):
    if not isinstance(message,str) or len(message)>8192:return 'unknown'
    paths=re.findall(r'(?<!\w)(?:/[\w.\-+@]+)+/?',message)
    labels=set()
    for value in paths:
        path=Path(value)
        for label,root in (('app',app),('gemini',gemini),('home',home),('scratch',scratch),('executable',executable)):
            if path==root or root in path.parents:
                labels.add(label);break
        else:labels.add('other')
    return next(iter(labels)) if len(labels)==1 else 'mixed' if labels else 'unknown'


def exchange(process,buf,number,method,params):
    payload=json.dumps({'jsonrpc':'2.0','id':number,'method':method,'params':params}).encode()+b'\n'
    process.stdin.write(payload);process.stdin.flush();deadline=time.monotonic()+12;count=0
    while time.monotonic()<deadline:
        while b'\n' in buf:
            line,_,remainder=buf.partition(b'\n');buf[:]=remainder;count+=1
            if count>32:return 'event_limit',None
            value=json.loads(line)
            if not isinstance(value,dict) or value.get('jsonrpc')!='2.0':return 'invalid_envelope',None
            if value.get('id')==number and 'method' not in value:
                if 'error' in value:
                    error=value['error'];return 'error',error.get('message') if isinstance(error,dict) else None
                result=value.get('result')
                if method=='initialize':return ('initialized_v1' if isinstance(result,dict) and result.get('protocolVersion')==1 else 'invalid_result'),None
                return ('session_created' if isinstance(result,dict) and isinstance(result.get('sessionId'),str) and result['sessionId'] else 'invalid_result'),None
            if 'method' in value and 'id' in value:return 'server_request',None
        if select.select([process.stdout],[],[],.2)[0]:
            data=os.read(process.stdout.fileno(),8192)
            if not data:return 'stream_closed',None
            buf.extend(data)
            if len(buf)>256*1024:return 'frame_limit',None
    return 'timeout',None


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true');parser.add_argument('--agy')
    parser.add_argument('--relative-app',action='store_true',help='diagnostic relative app-data argument')
    args=parser.parse_args()
    if not args.run or not args.agy or not Path(args.agy).is_absolute():parser.error('requires --run and absolute --agy')
    if sys.platform!='darwin':parser.error('macOS required')
    try:
        executable=Path(args.agy).resolve(strict=True)
        root=Path(tempfile.mkdtemp(prefix='agy-empty-diagnostic-',dir='/private/tmp')).resolve()
    except OSError:print('diagnostic: setup_unavailable');return 1
    process=None;safe=False
    try:
        scratch=root/'scratch';scratch.mkdir();home=scratch/'home';home.mkdir()
        app=scratch/'app';app.mkdir();gemini=scratch/'gemini';gemini.mkdir()
        profile=sandbox_profile(scratch,executable)+'\n(deny network*)\n(deny mach-lookup)\n'
        env={'HOME':str(home),'TMPDIR':str(scratch),'XDG_CONFIG_HOME':str(scratch/'config'),
             'XDG_DATA_HOME':str(scratch/'data'),'XDG_CACHE_HOME':str(scratch/'cache'),
             'PATH':'/usr/bin:/bin','LANG':'C','NO_COLOR':'1'}
        r,w=os.pipe();os.close(w)
        try:
            command=[sys.executable,'-B',str(ROOT/'native/experimental/sdk_group.py'),str(r),
                '/usr/bin/sandbox-exec','-p',profile,str(executable),'acp','--stdio','--disable-telemetry',
                '--include-default-customizations=false','--app-data-dir',app.name if args.relative_app else str(app),'--gemini-dir',str(gemini),
                '--log-file',str(scratch/'acp.log')]
            process=subprocess.Popen(command,cwd=scratch,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,pass_fds=(r,),start_new_session=True,bufsize=0)
        finally:os.close(r)
        buf=bytearray();first,_=exchange(process,buf,1,'initialize',{'protocolVersion':1,'clientCapabilities':{}})
        print('initialize:',first,flush=True)
        if first=='initialized_v1':
            result,message=exchange(process,buf,2,'session/new',{'cwd':str(scratch),'mcpServers':[]})
            print('session/new:',result,flush=True)
            if result=='error':
                print('sanitized-error:',sanitize(message),flush=True)
                print('error-path-hint:',path_hint(message,scratch=scratch,home=home,app=app,gemini=gemini,executable=executable),flush=True)
    except (OSError,ValueError,TypeError):print('diagnostic: transport_or_startup_failure')
    finally:
        if process is None:safe=True
        else:
            try:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=3);safe=True
            except (OSError,subprocess.TimeoutExpired):pass
            for stream in (process.stdin,process.stdout):
                try:stream.close()
                except OSError:pass
        if safe:
            try:shutil.rmtree(root);print('cleanup: owned_group_and_scratch_removed; escaped_descendants_unverified')
            except OSError:print('cleanup: removal_failed; fixture retained at',root)
        else:print('cleanup: unverified; fixture retained at',root)
    return 0 if safe else 1

if __name__=='__main__':sys.exit(main())
