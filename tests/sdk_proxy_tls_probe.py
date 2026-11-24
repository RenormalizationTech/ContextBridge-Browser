#!/usr/bin/env python3
"""Opt-in local-only SDK proxy TLS experiment. Never uses a login or a model."""
import argparse
import errno
import hashlib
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
import threading
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
sys.path.insert(0, str(ROOT / 'native/experimental'))
from runtime import sandbox_profile
from sdk_supervisor import _sdk_paths

GROUP = ROOT / 'native/experimental/sdk_group.py'
TRIGGER = ROOT / 'tests/sdk_proxy_tls_fixture.mjs'


class Failure(Exception):
    pass


class State:
    def __init__(self): self.cleanup_safe = True


def run_owned(command, state, scratch, timeout=35):
    """Keep an owned leader unreaped until the entire group is signalled."""
    read_fd, write_fd = os.pipe(); os.close(write_fd)
    try:
        process = subprocess.Popen([sys.executable, '-B', str(GROUP), str(read_fd), *command],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   pass_fds=(read_fd,), start_new_session=True, bufsize=0,
                                   env={'HOME':str(scratch), 'PATH':'/usr/bin:/bin', 'LANG':'en_US.UTF-8'})
    finally:
        os.close(read_fd)
    data = bytearray()
    deadline = time.monotonic() + timeout
    try:
        while True:
            remaining = deadline-time.monotonic()
            if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                raise Failure('fixture runtime deadline')
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk: break
            data.extend(chunk)
            if len(data) > 16384: raise Failure('fixture output exceeded limit')
        if not select.select([process.stderr], [], [], 3)[0] or os.read(process.stderr.fileno(), 1) != b'0':
            raise Failure('fixture process failed')
        allowed = {'started', 'session', 'tools', 'operation_failed', 'stop_failed'}
        lines = data.decode('ascii', errors='replace').splitlines()
        if any(line not in allowed for line in lines): raise Failure('unexpected fixture output')
        return lines
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            state.cleanup_safe = False
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            state.cleanup_safe = False
        process.stdout.close(); process.stderr.close()
        if not state.cleanup_safe:
            raise Failure('owned process group cleanup unverified')


def openssl(binary, args, base, success=True):
    r = subprocess.run([binary, *map(str,args)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=15,
                       env={'HOME':str(base), 'PATH':'/usr/bin:/bin', 'OPENSSL_CONF':'/dev/null'})
    if (r.returncode == 0) != success: raise Failure('certificate preparation or verification failed')


def certificates(binary, base):
    ca, key = base/'ca.pem', base/'ca-key.pem'
    openssl(binary, ['req','-x509','-newkey','rsa:2048','-nodes','-keyout',key,'-out',ca,
                     '-days','1','-subj','/CN=Fixture CA','-addext','basicConstraints=critical,CA:TRUE',
                     '-addext','keyUsage=critical,keyCertSign,cRLSign','-addext','subjectKeyIdentifier=hash'], base)
    for name, host in [('trusted','localhost'), ('wrongname','other.fixture.invalid')]:
        skey, csr, cert, ext = (base/(name+x) for x in ('-key.pem','.csr','.pem','.ext'))
        ext.write_text('subjectAltName=DNS:'+host+(',IP:127.0.0.1' if name == 'trusted' else '')+
                       '\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
                       'extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n')
        openssl(binary, ['req','-newkey','rsa:2048','-nodes','-keyout',skey,'-out',csr,'-subj','/CN='+host], base)
        openssl(binary, ['x509','-req','-in',csr,'-CA',ca,'-CAkey',key,'-set_serial', '101' if name=='trusted' else '102',
                         '-days','1','-out',cert,'-extfile',ext], base)
        openssl(binary, ['verify','-CAfile',ca,'-verify_ip','127.0.0.1',cert], base, name=='trusted')
    openssl(binary, ['req','-x509','-newkey','rsa:2048','-nodes','-keyout',base/'impostor-key.pem',
                     '-out',base/'impostor.pem','-days','1','-subj','/CN=localhost',
                     '-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'], base)
    openssl(binary, ['verify','-CAfile',ca,'-verify_ip','127.0.0.1',base/'impostor.pem'], base, False)
    return ca


class LocalProxy:
    def __init__(self, scheme, cert, key):
        self.scheme = scheme; self.events = []; self.stop = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(('127.0.0.1',0)); self.sock.listen(10); self.sock.settimeout(.1)
        self.port = self.sock.getsockname()[1]
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        self.thread = threading.Thread(target=self.serve, daemon=True); self.thread.start()

    def serve(self):
        while not self.stop.is_set():
            try: conn, peer = self.sock.accept()
            except socket.timeout: continue
            except OSError: return
            try:
                if peer[0] != '127.0.0.1': continue
                conn.settimeout(2)
                if self.scheme == 'https':
                    try:
                        conn = self.context.wrap_socket(conn, server_side=True)
                        self.events.append('tls-established')
                    except ssl.SSLError as error:
                        reason = error.reason if error.reason in ('SSLV3_ALERT_CERTIFICATE_UNKNOWN', 'TLSV1_ALERT_UNKNOWN_CA', 'WRONG_VERSION_NUMBER', 'HTTP_REQUEST') else 'other'
                        self.events.append('tls-failed-'+str(reason)); continue
                    except OSError:
                        self.events.append('tls-failed-os'); continue
                data = b''
                while b'\r\n\r\n' not in data and len(data) < 4096:
                    part = conn.recv(1024)
                    if not part: break
                    data += part
                first = data.split(b'\r\n',1)[0]
                self.events.append('fixture-connect' if first == b'CONNECT fixture.invalid:443 HTTP/1.1' else 'other-request')
                conn.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:
                self.events.append('socket-error')
            finally:
                conn.close()

    def verify_client(self, ca, expect):
        context = ssl.create_default_context(cafile=str(ca))
        try:
            with socket.create_connection(('127.0.0.1',self.port),timeout=3) as raw:
                with context.wrap_socket(raw,server_hostname='127.0.0.1') as secure:
                    secure.sendall(b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid\r\n\r\n')
                    if not secure.recv(256).startswith(b'HTTP/1.1 502'): raise Failure('TLS control response failed')
            good = True
        except ssl.SSLCertVerificationError as error:
            good = False
            verify_code = error.verify_code
        if good != expect:
            raise Failure('independent TLS certificate control failed (verify code '+str(verify_code if not good else 0)+')')
        deadline=time.monotonic()+2
        needed = 2 if good else 1
        while len(self.events) < needed and time.monotonic()<deadline: time.sleep(.01)
        if len(self.events) < needed: raise Failure('TLS server control did not settle')
        self.events.clear()

    def close(self):
        self.stop.set(); self.sock.close(); self.thread.join(timeout=4)
        if self.thread.is_alive(): raise Failure('proxy listener did not stop')


def profile(scratch, runtime, sdk, node, port):
    policy = sandbox_profile(scratch, runtime).replace('(deny process-fork)', '(allow process-fork)')
    for executable in (node, Path('/bin/cat')):
        policy += '\n(allow process-exec (literal '+json.dumps(str(executable))+'))'
        policy += '\n(allow file-read* (literal '+json.dumps(str(executable))+'))'
    return policy+'\n(allow file-read* (subpath '+json.dumps(str(sdk))+'))\n(deny network-outbound)\n(allow network-outbound (remote tcp "localhost:'+str(port)+'"))\n'


def direct_controls(policy, scratch, node, ca):
    env={'HOME':str(scratch), 'PATH':'/usr/bin:/bin', 'LANG':'en_US.UTF-8'}
    r=subprocess.run(['/usr/bin/sandbox-exec','-p',policy,'/bin/cat',str(ca)],stdin=subprocess.DEVNULL,
                     stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,env=env)
    if r.returncode or hashlib.sha256(r.stdout).digest()!=hashlib.sha256(ca.read_bytes()).digest():
        raise Failure('sandboxed CA read failed')
    other=socket.socket(); other.bind(('127.0.0.1',0)); other.listen(2)
    try:
        with socket.create_connection(other.getsockname(),timeout=2): pass
        source="const s=require('net').connect(Number(process.argv[1]),'127.0.0.1');s.on('connect',()=>{console.log('unexpected');s.destroy()});s.on('error',e=>console.log(e.code==='EPERM'?'blocked':'other'));setTimeout(()=>s.destroy(),2000).unref()"
        r=subprocess.run(['/usr/bin/sandbox-exec','-p',policy,str(node),'-e',source,str(other.getsockname()[1])],
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,env=env)
        if r.returncode or r.stdout.strip()!=b'blocked': raise Failure('direct egress control failed')
    finally: other.close()


def check_observations(name, observed):
    if any(value in ('other-request', 'socket-error', 'tls-failed-os') for value in observed):
        raise Failure('proxy received an unexpected fixture event')
    if name == 'http':
        if 'fixture-connect' not in observed:
            raise Failure('HTTP positive control failed; HTTPS results cannot be interpreted')
    elif name in ('https-none', 'https-internal-wrong-ca', 'https-internal-wrong-name'):
        if 'fixture-connect' in observed or not any(value.startswith('tls-failed-') for value in observed):
            raise Failure('untrusted proxy was not rejected')
    elif 'tls-established' not in observed or 'fixture-connect' not in observed:
        raise Failure('trusted HTTPS proxy positive control failed')


def run(sdk, node, openssl_binary):
    modules, package, runtime = _sdk_paths(sdk)
    state = State(); base = Path(tempfile.mkdtemp(prefix='contextbridge-sdk-trust-')).resolve()
    try:
        os.chmod(base,0o700)
        ca=certificates(openssl_binary,base)
        print('PASS: generated CA and OpenSSL trusted/wrong-CA/wrong-name controls.',flush=True)
        cases=[('http','http','none','trusted'),('https-none','https','none','trusted'),
               ('https-node','https','node','trusted'),('https-ssl','https','ssl','trusted'),
               ('https-both','https','both','trusted'),('https-internal','https','internal','trusted'),
               ('https-internal-wrong-ca','https','internal','impostor'),
               ('https-internal-wrong-name','https','internal','wrongname')]
        for name, scheme, mode, certificate in cases:
            scratch=base/name; scratch.mkdir(mode=0o700)
            shutil.copyfile(ca,scratch/'ca.pem')
            code=scratch/'code';code.mkdir(mode=0o700)
            shutil.copyfile(TRIGGER,code/'trigger.mjs');(code/'node_modules').symlink_to(modules,target_is_directory=True)
            server=LocalProxy(scheme,base/(certificate+'.pem'),base/(certificate+'-key.pem'))
            try:
                if scheme=='https': server.verify_client(ca,certificate=='trusted')
                policy=profile(scratch,runtime,sdk,node,server.port)
                direct_controls(policy,scratch,node,scratch/'ca.pem')
                events=run_owned(['/usr/bin/sandbox-exec','-p',policy,str(node),str(code/'trigger.mjs'),
                                  str(scratch),str(runtime),str(server.port),scheme,mode],state,scratch)
                if events != ['started','session','tools']:
                    raise Failure('runtime startup or session fixture failed')
                observed=list(server.events)
                print(name+': sandboxed PEM read and direct denial passed; runtime events '+str(observed),flush=True)
                check_observations(name, observed)
            finally:
                try: server.close()
                except Failure:
                    state.cleanup_safe = False
                    raise
    finally:
        if state.cleanup_safe: shutil.rmtree(base)
        else: print('Fixture state retained for inspection: '+str(base),file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true'); parser.add_argument('--sdk-dir',required=True)
    parser.add_argument('--node',required=True); parser.add_argument('--openssl',required=True)
    args=parser.parse_args()
    if not args.run or sys.platform!='darwin' or os.uname().machine!='arm64': parser.error('requires --run on macOS arm64')
    sdk=Path(args.sdk_dir)
    node=Path(args.node); openssl_binary=Path(args.openssl)
    if not all(p.is_absolute() for p in (sdk,node,openssl_binary)): parser.error('absolute paths required')
    sdk=sdk.resolve(strict=True);node=node.resolve(strict=True);openssl_binary=openssl_binary.resolve(strict=True)
    if not any(root in sdk.parents for root in (Path('/tmp').resolve(),Path(tempfile.gettempdir()).resolve())):
        parser.error('SDK installation must be in a temporary directory')
    run(sdk,node,str(openssl_binary))


if __name__=='__main__':
    try: main()
    except (Failure,OSError,ValueError,subprocess.TimeoutExpired) as error:
        # Fixture errors contain only fixed categories, paths are reported separately on retained state.
        print('FAIL: '+str(error) if isinstance(error,Failure) else 'FAIL: fixture could not complete.',file=sys.stderr)
        sys.exit(1)
