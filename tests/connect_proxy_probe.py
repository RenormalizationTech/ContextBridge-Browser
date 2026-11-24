#!/usr/bin/env python3
"""Opt-in synthetic HTTPS proxy fixture; no credentials or external network."""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'tests'))
from runtime import sandbox_profile
from sdk_proxy_tls_probe import certificates

GROUP=ROOT/'native/experimental/sdk_group.py'
PROXY=ROOT/'native/experimental/connect_proxy.py'
PROXY_PROFILE='(version 1)(allow default)(deny network-outbound)'


class Failure(Exception): pass


class OwnedProxy:
    def __init__(self,cert,key,base,state):
        self.process=None
        self.state=state
        r,w=os.pipe();os.close(w)
        try:
            # This child may listen locally, but the kernel denies all outbound network.
            self.process=subprocess.Popen([sys.executable,'-B',str(GROUP),str(r),'/usr/bin/sandbox-exec','-p',PROXY_PROFILE,
                                           sys.executable,'-B',str(PROXY),'--fixture',str(cert),str(key)],
                                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                          pass_fds=(r,),start_new_session=True,bufsize=0,
                                          env={'HOME':str(base),'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'})
        finally: os.close(r)
        try:
            if not select.select([self.process.stdout],[],[],8)[0]: raise Failure('proxy startup deadline')
            line=self.process.stdout.readline(1025)
            if len(line)>1024: raise Failure('invalid proxy readiness')
            ready=json.loads(line)
            if not isinstance(ready,dict) or set(ready)!={'type','port'} or ready['type']!='ready' or not 1<=ready['port']<=65535:
                raise Failure('invalid proxy readiness')
            self.port=ready['port']
        except (ValueError,KeyError,TypeError,Failure):
            self.close()
            raise Failure('proxy failed to start') from None

    def close(self):
        if self.process is None: return
        process=self.process; self.process=None
        okay=True
        try: os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        except OSError: okay=False
        try: process.wait(timeout=3)
        except subprocess.TimeoutExpired: okay=False
        process.stdout.close();process.stderr.close()
        if not okay:
            self.state['safe']=False
            raise Failure('owned proxy group cleanup unverified')


def connect(proxy,ca,family,header,*,trusted=True,echo=None):
    context=ssl.create_default_context(cafile=str(ca))
    raw=socket.socket(family,socket.SOCK_STREAM);raw.settimeout(3)
    try:
        raw.connect(('127.0.0.1' if family==socket.AF_INET else '::1',proxy.port))
        try: client=context.wrap_socket(raw,server_hostname='127.0.0.1')
        except ssl.SSLCertVerificationError:
            if trusted: raise Failure('trusted proxy TLS failed') from None
            return 'rejected'
        with client:
            if not trusted: raise Failure('impostor proxy certificate was accepted')
            client.sendall(header);response=b''
            while b'\r\n\r\n' not in response and len(response)<1024:
                part=client.recv(1024)
                if not part: break
                response+=part
            status=response.split(b'\r\n',1)[0]
            if echo is not None:
                if status!=b'HTTP/1.1 200 Connection Established': raise Failure('allowed tunnel failed')
                client.sendall(echo);received=b''
                while len(received)<len(echo):
                    part=client.recv(len(echo)-len(received))
                    if not part: break
                    received+=part
                if received!=echo: raise Failure('opaque fixture echo failed')
            return status.decode('ascii')
    finally: raw.close()


def key_controls(scratch,ca,private_keys):
    public=scratch/'ca.pem';shutil.copyfile(ca,public)
    policy=sandbox_profile(scratch,Path('/bin/cat'))
    env={'HOME':str(scratch),'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'}
    def read(path):
        return subprocess.run(['/usr/bin/sandbox-exec','-p',policy,'/bin/cat',str(path)],
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,env=env)
    allowed=read(public)
    if allowed.returncode or allowed.stdout!=ca.read_bytes(): raise Failure('sandboxed public CA read failed')
    for key in private_keys:
        if not key.read_bytes(): raise Failure('private-key positive control failed')
        denied=read(key)
        if denied.returncode==0 or denied.stdout: raise Failure('sandbox read a private key')


def outbound_control(base):
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(2)
    try:
        with socket.create_connection(listener.getsockname(),timeout=2): pass
        code="import socket,sys;s=socket.socket();s.settimeout(2)\ntry:s.connect(('127.0.0.1',int(sys.argv[1])));print('unexpected')\nexcept OSError as e:print('blocked' if e.errno==1 else 'other')\ns.close()"
        result=subprocess.run(['/usr/bin/sandbox-exec','-p',PROXY_PROFILE,sys.executable,'-B','-c',code,str(listener.getsockname()[1])],
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,
                              env={'HOME':str(base),'PATH':'/usr/bin:/bin'})
        if result.returncode or result.stdout.strip()!=b'blocked':raise Failure('proxy sandbox outbound control failed')
    finally: listener.close()


def run(openssl):
    base=Path(tempfile.mkdtemp(prefix='cb-connect-fixture-',dir='/private/tmp')).resolve()
    state={'safe':True}
    try:
        os.chmod(base,0o700);ca=certificates(openssl,base);scratch=base/'runtime';scratch.mkdir(mode=0o700)
        key_controls(scratch,ca,[base/'ca-key.pem',base/'trusted-key.pem']);outbound_control(base)
        proxy=OwnedProxy(base/'trusted.pem',base/'trusted-key.pem',base,state)
        try:
            allowed=b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\n\r\n'
            for family in (socket.AF_INET,socket.AF_INET6):
                connect(proxy,ca,family,allowed,echo=b'opaque fixture bytes')
            denied=[b'CONNECT other.invalid:443 HTTP/1.1\r\nHost: other.invalid:443\r\n\r\n',
                    b'CONNECT fixture.invalid:80 HTTP/1.1\r\nHost: fixture.invalid:80\r\n\r\n',
                    b'GET fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\n\r\n',
                    b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\nHost: evil.invalid:443\r\n\r\n',
                    b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\nX: '+b'x'*2048+b'\r\n\r\n']
            for header in denied:
                if connect(proxy,ca,socket.AF_INET,header)!='HTTP/1.1 403 Forbidden':raise Failure('invalid CONNECT was accepted')
            context=ssl.create_default_context(cafile=str(ca))
            with socket.create_connection(('127.0.0.1',proxy.port),timeout=3) as raw:
                with context.wrap_socket(raw,server_hostname='127.0.0.1') as client:
                    client.settimeout(4);client.sendall(b'CONNECT fixture.invalid:443 HTTP/1.1\r\n')
                    if client.recv(1):raise Failure('incomplete request was not closed on deadline')
        finally:
            proxy.close()
        for name in ('impostor','wrongname'):
            proxy=OwnedProxy(base/(name+'.pem'),base/(name+'-key.pem'),base,state)
            try:
                for family in (socket.AF_INET,socket.AF_INET6):connect(proxy,ca,family,b'',trusted=False)
            finally:
                proxy.close()
        print('PASS: IPv4/IPv6 TLS, synthetic opaque echo, authority denials, certificate impostors and owned-group cleanup.')
        print('PASS: sandbox reads public CA but denies both private keys; proxy sandbox denies outbound network.')
    finally:
        if state['safe']: shutil.rmtree(base)
        else: print('Retained fixture state for inspection: '+str(base),file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true');parser.add_argument('--openssl',required=True)
    args=parser.parse_args()
    if not args.run or sys.platform!='darwin':parser.error('requires --run on macOS')
    binary=Path(args.openssl)
    if not binary.is_absolute():parser.error('absolute OpenSSL path required')
    run(str(binary.resolve(strict=True)))


if __name__=='__main__':
    try:main()
    except (Failure,OSError,ValueError,subprocess.TimeoutExpired) as error:
        print('FAIL: '+str(error) if isinstance(error,Failure) else 'FAIL: fixture could not complete.',file=sys.stderr)
        sys.exit(1)
