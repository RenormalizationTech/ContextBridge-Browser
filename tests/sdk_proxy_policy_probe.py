#!/usr/bin/env python3
"""Quarantined local-only synthetic HTTPS proxy design test, never a forwarder."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sdk_proxy_tls_probe import (Failure, State, TRIGGER, _sdk_paths, certificates,
                                 direct_controls, profile, run_owned)

MAX_HEADER = 2048
MAX_CONNECTIONS = 32
TARGET = b'fixture.invalid:443'


def approved_header(raw):
    """Strict, bounded test-only CONNECT parser; no upstream connection is made."""
    if len(raw) > MAX_HEADER or not raw.endswith(b'\r\n\r\n'):
        return False
    lines = raw[:-4].split(b'\r\n')
    if not lines or lines[0] != b'CONNECT '+TARGET+b' HTTP/1.1' or len(lines) > 25:
        return False
    hosts = []
    for line in lines[1:]:
        name, sep, value = line.partition(b':')
        if not sep or not name or name.strip() != name or any(c < 33 or c > 126 for c in name):
            return False
        if any(c < 32 or c > 126 for c in value):
            return False
        name = name.lower()
        if name in (b'content-length', b'transfer-encoding', b'proxy-authorization'):
            return False
        if name == b'host': hosts.append(value.strip().lower())
    return hosts == [TARGET]


class Proxy:
    def __init__(self, cert, key):
        self.sockets=[]; self.stop=threading.Event(); self.events=deque(maxlen=MAX_CONNECTIONS)
        self.connections=0
        self.context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert,key)
        try:
            v4=socket.socket(socket.AF_INET,socket.SOCK_STREAM); self.sockets.append(v4)
            v4.bind(('127.0.0.1',0)); self.port=v4.getsockname()[1]; v4.listen(8)
            v6=socket.socket(socket.AF_INET6,socket.SOCK_STREAM); self.sockets.append(v6)
            v6.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
            v6.bind(('::1',self.port)); v6.listen(8)
            for sock in self.sockets: sock.setblocking(False)
            self.thread=threading.Thread(target=self.serve,daemon=True); self.thread.start()
        except BaseException:
            for sock in self.sockets: sock.close()
            raise

    def serve(self):
        while not self.stop.is_set():
            try: readable=select.select(self.sockets,[],[],.1)[0]
            except (OSError,ValueError): return
            for listener in readable:
                try: conn,peer=listener.accept()
                except OSError: continue
                try:
                    self.connections += 1
                    if self.connections > MAX_CONNECTIONS: continue
                    if peer[0] not in ('127.0.0.1','::1'): continue
                    conn.settimeout(2)
                    try: conn=self.context.wrap_socket(conn,server_side=True)
                    except (ssl.SSLError,OSError): self.events.append('tls-rejected'); continue
                    raw=b''
                    while b'\r\n\r\n' not in raw and len(raw)<=MAX_HEADER:
                        part=conn.recv(min(512,MAX_HEADER+1-len(raw)))
                        if not part: break
                        raw+=part
                    if not approved_header(raw):
                        self.events.append('denied')
                        conn.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n')
                    elif b'X-Fixture-Opaque: yes\r\n' in raw:
                        self.events.append('opaque')
                        conn.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                        value=conn.recv(32)
                        if value==b'opaque-fixture': conn.sendall(value)
                    else:
                        self.events.append('allowed')
                        # The fixture deliberately does not establish an upstream connection.
                        conn.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
                except OSError: self.events.append('io-failed')
                finally: conn.close()

    def close(self):
        self.stop.set()
        for sock in self.sockets: sock.close()
        self.thread.join(timeout=4)
        if self.thread.is_alive(): raise Failure('proxy listener did not stop')


def tls_request(proxy, ca, family, header, *, echo=False, expect_trusted=True):
    context=ssl.create_default_context(cafile=str(ca))
    sock=socket.socket(family,socket.SOCK_STREAM);sock.settimeout(3)
    try:
        sock.connect(('127.0.0.1' if family==socket.AF_INET else '::1',proxy.port))
        try: conn=context.wrap_socket(sock,server_hostname='127.0.0.1')
        except ssl.SSLCertVerificationError:
            if expect_trusted: raise Failure('expected trusted proxy was rejected') from None
            return 'rejected'
        with conn:
            if not expect_trusted: raise Failure('impostor proxy certificate was trusted')
            conn.sendall(header)
            raw=b''
            while b'\r\n\r\n' not in raw and len(raw)<1024:
                part=conn.recv(1024)
                if not part: break
                raw+=part
            if echo:
                if not raw.startswith(b'HTTP/1.1 200 '): raise Failure('opaque fixture was not accepted')
                conn.sendall(b'opaque-fixture')
                if conn.recv(32)!=b'opaque-fixture': raise Failure('opaque fixture was not echoed')
            return raw.split(b'\r\n',1)[0].decode('ascii')
    finally: sock.close()


def private_controls(policy, scratch, key):
    env={'HOME':str(scratch),'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'}
    if not key.read_bytes(): raise Failure('private key positive control missing')
    r=subprocess.run(['/usr/bin/sandbox-exec','-p',policy,'/bin/cat',str(key)],stdin=subprocess.DEVNULL,
                     stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,env=env)
    if r.returncode==0 or r.stdout: raise Failure('sandbox could read the private key')


def bypass_controls(policy, scratch, node, proxy_port):
    v6=socket.socket(socket.AF_INET6,socket.SOCK_STREAM)
    udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    local=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        v6.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
        v6.bind(('::1',0));v6.listen(2)
        udp.bind(('127.0.0.1',proxy_port))
        path=str(scratch/'bypass.sock');local.bind(path);local.listen(2)
        with socket.create_connection(('::1',v6.getsockname()[1]),timeout=2): pass
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sender: sender.sendto(b'x',('127.0.0.1',proxy_port))
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client: client.connect(path)
        source=r'''
const net=require('net'),dgram=require('dgram'),out={};let done=0;
function finish(k,v){out[k]=v;if(++done===3)console.log(JSON.stringify(out));}
for(const [k,opts] of [['ipv6',{host:'::1',port:Number(process.argv[1])}],['unix',{path:process.argv[3]}]]){
  const s=net.createConnection(opts);s.on('connect',()=>{finish(k,'connected');s.destroy()});
  s.on('error',e=>finish(k,e.code));s.setTimeout(2000,()=>{finish(k,'timeout');s.destroy()});
}
const d=dgram.createSocket('udp4');d.send(Buffer.from('x'),Number(process.argv[2]),'127.0.0.1',e=>{finish('udp',e?e.code:'sent');d.close()});
'''
        result=subprocess.run(['/usr/bin/sandbox-exec','-p',policy,str(node),'-e',source,
                               str(v6.getsockname()[1]),str(proxy_port),path],stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,
                              env={'HOME':str(scratch),'PATH':'/usr/bin:/bin'})
        try: observed=json.loads(result.stdout)
        except (ValueError,UnicodeError): raise Failure('direct bypass control did not complete') from None
        if result.returncode or observed!={'ipv6':'EPERM','unix':'EPERM','udp':'EPERM'}:
            raise Failure('IPv6, UDP or Unix bypass was not denied')
    finally: v6.close();udp.close();local.close()


def run(sdk,node,openssl_binary):
    modules, package, runtime = _sdk_paths(sdk)
    # Darwin Unix-domain paths have a short fixed limit; keep the fixture root short.
    state=State(); base=Path(tempfile.mkdtemp(prefix='cb-policy-',dir='/private/tmp')).resolve()
    try:
        os.chmod(base,0o700); ca=certificates(openssl_binary,base)
        scratch=base/'runtime';scratch.mkdir(mode=0o700);shutil.copyfile(ca,scratch/'ca.pem')
        code=scratch/'code';code.mkdir(mode=0o700);shutil.copyfile(TRIGGER,code/'trigger.mjs')
        (code/'node_modules').symlink_to(modules,target_is_directory=True)
        proxy=Proxy(base/'trusted.pem',base/'trusted-key.pem')
        try:
            good=b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\n\r\n'
            opaque=b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\nX-Fixture-Opaque: yes\r\n\r\n'
            for family in (socket.AF_INET,socket.AF_INET6):
                if tls_request(proxy,ca,family,good)!='HTTP/1.1 502 Bad Gateway': raise Failure('allowed authority fixture failed')
                tls_request(proxy,ca,family,opaque,echo=True)
            denied=[b'CONNECT other.invalid:443 HTTP/1.1\r\nHost: other.invalid:443\r\n\r\n',
                    b'CONNECT fixture.invalid:80 HTTP/1.1\r\nHost: fixture.invalid:80\r\n\r\n',
                    b'GET https://fixture.invalid/ HTTP/1.1\r\nHost: fixture.invalid\r\n\r\n',
                    b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\nHost: evil.invalid:443\r\n\r\n',
                    b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\nX-Fill: '+b'x'*MAX_HEADER+b'\r\n\r\n']
            for header in denied:
                if tls_request(proxy,ca,socket.AF_INET,header)!='HTTP/1.1 403 Forbidden': raise Failure('disallowed authority accepted')
            policy=profile(scratch,runtime,sdk,node,proxy.port)
            direct_controls(policy,scratch,node,scratch/'ca.pem')
            bypass_controls(policy,scratch,node,proxy.port)
            private_controls(policy,scratch,base/'trusted-key.pem')
            private_controls(policy,scratch,base/'ca-key.pem')
            events=run_owned(['/usr/bin/sandbox-exec','-p',policy,str(node),str(code/'trigger.mjs'),
                              str(scratch),str(runtime),str(proxy.port),'https','node'],state,scratch)
            if events!=['started','session','tools'] or proxy.events.count('allowed')<3:
                raise Failure('pinned runtime did not reach the synthetic allowed authority')
            print('PASS: IPv4/IPv6 proxy, allowed authority, denied authorities, opaque echo and sandboxed runtime trigger.',flush=True)
            print('PASS: public CA readable; private key and direct TCP, IPv6, UDP and Unix bypass controls denied.',flush=True)
        finally:
            try: proxy.close()
            except Failure: state.cleanup_safe=False; raise
        for name in ('impostor','wrongname'):
            other=Proxy(base/(name+'.pem'),base/(name+'-key.pem'))
            try:
                for family in (socket.AF_INET,socket.AF_INET6):
                    tls_request(other,ca,family,b'',expect_trusted=False)
                before=len(other.events)
                child=base/('runtime-'+name);child.mkdir(mode=0o700);shutil.copyfile(ca,child/'ca.pem')
                code=child/'code';code.mkdir(mode=0o700);shutil.copyfile(TRIGGER,code/'trigger.mjs')
                (code/'node_modules').symlink_to(modules,target_is_directory=True)
                policy=profile(child,runtime,sdk,node,other.port)
                events=run_owned(['/usr/bin/sandbox-exec','-p',policy,str(node),str(code/'trigger.mjs'),
                                  str(child),str(runtime),str(other.port),'https','node'],state,child)
                observed=list(other.events)[before:]
                if events!=['started','session','tools'] or 'tls-rejected' not in observed or 'allowed' in observed:
                    raise Failure('pinned runtime did not reject the impostor proxy')
            finally:
                try: other.close()
                except Failure: state.cleanup_safe=False;raise
        print('PASS: pinned runtime and independent IPv4/IPv6 clients rejected wrong-CA and wrong-name certificates.',flush=True)
        print('NOTE: TLS authenticates the proxy server to a verifying client; no same-user or path/content isolation is established.')
    finally:
        if state.cleanup_safe: shutil.rmtree(base)
        else: print('Fixture state retained for inspection: '+str(base),file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true');parser.add_argument('--sdk-dir',required=True)
    parser.add_argument('--node',required=True);parser.add_argument('--openssl',required=True)
    args=parser.parse_args()
    if not args.run or sys.platform!='darwin' or os.uname().machine!='arm64':parser.error('requires --run on macOS arm64')
    sdk,node,openssl_binary=(Path(p) for p in (args.sdk_dir,args.node,args.openssl))
    if not all(p.is_absolute() for p in (sdk,node,openssl_binary)):parser.error('absolute paths required')
    sdk=sdk.resolve(strict=True);node=node.resolve(strict=True);openssl_binary=openssl_binary.resolve(strict=True)
    if not any(root in sdk.parents for root in (Path('/tmp').resolve(),Path(tempfile.gettempdir()).resolve())):
        parser.error('SDK installation must be in a temporary directory')
    run(sdk,node,str(openssl_binary))


if __name__=='__main__':
    try: main()
    except (Failure,OSError,ValueError,subprocess.TimeoutExpired) as error:
        print('FAIL: '+str(error) if isinstance(error,Failure) else 'FAIL: fixture could not complete.',file=sys.stderr)
        sys.exit(1)
