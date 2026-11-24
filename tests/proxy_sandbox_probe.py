#!/usr/bin/env python3
"""Opt-in macOS loopback sandbox fixture. No upstream traffic or TLS."""
import argparse
import errno
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import threading

CLIENT = r'''
import json, socket, sys
cfg = json.loads(sys.argv[1]); result = {}
def attempt(name, family, kind, address):
    s = socket.socket(family, kind); s.settimeout(2)
    try:
        if kind == socket.SOCK_DGRAM: s.sendto(b'fixture', address)
        else: s.connect(address)
        result[name] = 'connected'
    except OSError as error: result[name] = 'errno:' + str(error.errno)
    finally: s.close()
def request(family, address, line, echo=False):
    s = socket.socket(family, socket.SOCK_STREAM); s.settimeout(2); s.connect(address)
    try:
        s.sendall(line + b'\r\nHost: fixture\r\n\r\n')
        data = b''
        while b'\r\n\r\n' not in data:
            part = s.recv(512)
            if not part or len(data) + len(part) > 1024: raise RuntimeError('response')
            data += part
        if echo and data.startswith(b'HTTP/1.1 200'):
            s.sendall(b'opaque-fixture')
            result['opaque'] = s.recv(32) == b'opaque-fixture'
        return data.split(b'\r\n', 1)[0].decode('ascii')
    finally: s.close()
p = cfg['proxy']; o = cfg['other']; u = cfg['udp']; v = cfg['ipv6']; unix = cfg['unix']
attempt('other_tcp', socket.AF_INET, socket.SOCK_STREAM, ('127.0.0.1', o))
attempt('other_udp', socket.AF_INET, socket.SOCK_DGRAM, ('127.0.0.1', u))
attempt('same_port_udp', socket.AF_INET, socket.SOCK_DGRAM, ('127.0.0.1', p))
attempt('other_ipv6', socket.AF_INET6, socket.SOCK_STREAM, ('::1', v))
attempt('unix', socket.AF_UNIX, socket.SOCK_STREAM, unix)
result['allow_v4'] = request(socket.AF_INET, ('127.0.0.1', p), b'CONNECT good.fixture.invalid:443 HTTP/1.1', True)
result['allow_v6'] = request(socket.AF_INET6, ('::1', p), b'CONNECT good.fixture.invalid:443 HTTP/1.1')
result['bad_host'] = request(socket.AF_INET, ('127.0.0.1', p), b'CONNECT good.fixture.invalid.evil:443 HTTP/1.1')
result['bad_port'] = request(socket.AF_INET, ('127.0.0.1', p), b'CONNECT good.fixture.invalid:80 HTTP/1.1')
result['bad_method'] = request(socket.AF_INET, ('127.0.0.1', p), b'GET http://good.fixture.invalid/ HTTP/1.1')
print(json.dumps(result))
'''


class FixtureError(Exception):
    pass


def listener(family, address):
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind(address)
        sock.listen(12)
        sock.settimeout(.1)
        return sock
    except BaseException:
        sock.close()
        raise


def capture_check(family, address, reuse, owner, ipv6_only=True):
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, int(ipv6_only))
        if reuse:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        try:
            sock.bind(address)
            sock.listen(1)
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                return 'blocked'
            raise
        client = socket.socket(family, socket.SOCK_STREAM)
        try:
            client.settimeout(2)
            client.connect(owner.getsockname())
            readable, _, _ = select.select([owner, sock], [], [], 2)
            if len(readable) != 1:
                raise FixtureError('listener routing control was inconclusive')
            accepted, _ = readable[0].accept()
            accepted.close()
            return 'owner' if readable[0] is owner else 'other'
        finally:
            client.close()
    finally:
        sock.close()


def serve(sock, stop, counts):
    while not stop.is_set():
        try:
            conn, _ = sock.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        with conn:
            conn.settimeout(2)
            try:
                data = b''
                while b'\r\n\r\n' not in data and len(data) < 1024:
                    chunk = conn.recv(min(1024 - len(data), 512))
                    if not chunk:
                        break
                    data += chunk
                first = data.split(b'\r\n', 1)[0]
                if first == b'CONNECT good.fixture.invalid:443 HTTP/1.1':
                    counts.append('allow')
                    conn.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                    try:
                        chunk = conn.recv(32)
                        if chunk == b'opaque-fixture':
                            conn.sendall(chunk)
                    except (OSError, socket.timeout):
                        pass
                else:
                    counts.append('deny')
                    conn.sendall(b'HTTP/1.1 403 Forbidden\r\n\r\n')
            except OSError:
                pass


def child(config, profile=None):
    command = [sys.executable, '-B', '-c', CLIENT, json.dumps(config)]
    if profile is not None:
        command = ['/usr/bin/sandbox-exec', '-p', profile, *command]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=15,
                            env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    if result.returncode:
        if b'sandbox_apply: Operation not permitted' in result.stderr:
            raise FixtureError('parent sandbox prevented applying the fixture profile')
        raise FixtureError('fixture client failed with exit status ' + str(result.returncode))
    try:
        return json.loads(result.stdout)
    except (ValueError, UnicodeError):
        raise FixtureError('fixture client returned invalid output') from None


def run():
    sockets, threads = [], []
    stop = threading.Event()
    counts = []
    try:
        with tempfile.TemporaryDirectory(prefix='contextbridge-proxy-fixture-') as tmp:
            v4 = listener(socket.AF_INET, ('127.0.0.1', 0)); sockets.append(v4)
            port = v4.getsockname()[1]
            try:
                v6 = listener(socket.AF_INET6, ('::1', port)); sockets.append(v6)
            except OSError:
                raise FixtureError('cannot reserve the same port on both IPv4 and IPv6 loopback') from None
            collisions = []
            for family, address, ipv6_only in ((socket.AF_INET, ('127.0.0.1', port), True),
                                               (socket.AF_INET, ('0.0.0.0', port), True),
                                               (socket.AF_INET6, ('::1', port), True),
                                               (socket.AF_INET6, ('::', port), True),
                                               (socket.AF_INET6, ('::', port), False)):
                for reuse in (False, True):
                    owner = v4 if family == socket.AF_INET else v6
                    result = capture_check(family, address, reuse, owner, ipv6_only)
                    if result != 'blocked':
                        collisions.append((address[0], reuse, ipv6_only, result))
            other = listener(socket.AF_INET, ('127.0.0.1', 0)); sockets.append(other)
            other6 = listener(socket.AF_INET6, ('::1', 0)); sockets.append(other6)
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sockets.append(udp)
            udp.bind(('127.0.0.1', 0))
            same_udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sockets.append(same_udp)
            same_udp.bind(('127.0.0.1', port))
            unix_path = str(Path(tmp) / 'fixture.sock')
            unix = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); sockets.append(unix)
            unix.bind(unix_path); unix.listen(4)
            for sock in (v4, v6):
                thread = threading.Thread(target=serve, args=(sock, stop, counts), daemon=True)
                thread.start(); threads.append(thread)
            config = {'proxy': port, 'other': other.getsockname()[1], 'udp': udp.getsockname()[1],
                      'ipv6': other6.getsockname()[1], 'unix': unix_path}
            baseline = child(config)
            profile = ('(version 1)\n(allow default)\n(deny network-outbound)\n'
                       f'(allow network-outbound (remote tcp "localhost:{port}"))\n')
            restricted = child(config, profile)
            controls = ('other_tcp', 'other_udp', 'same_port_udp', 'other_ipv6', 'unix')
            for key in controls:
                if baseline.get(key) != 'connected' or restricted.get(key) != 'errno:' + str(errno.EPERM):
                    raise FixtureError('direct connection control failed: ' + key)
            for output in (baseline, restricted):
                for key in ('allow_v4', 'allow_v6'):
                    if output.get(key) != 'HTTP/1.1 200 Connection Established':
                        raise FixtureError('loopback proxy connection failed: ' + key)
                for key in ('bad_host', 'bad_port', 'bad_method'):
                    if output.get(key) != 'HTTP/1.1 403 Forbidden':
                        raise FixtureError('proxy negative control failed: ' + key)
                if output.get('opaque') is not True:
                    raise FixtureError('opaque tunnel control failed')
            if counts.count('allow') != 4 or counts.count('deny') != 6:
                raise FixtureError('proxy observation counts did not match')
            print('PASS: direct other-port TCP/UDP/IPv6, same-port UDP and Unix socket denied; unrestricted controls connected.')
            print('PASS: both loopback proxy families reached; synthetic allowed and denied CONNECT controls matched.')
            print('PASS: opaque tunnel bytes passed; no upstream network, TLS or model request was used.')
            if collisions:
                for address, reuse, ipv6_only, routed in collisions:
                    print(f'CONFLICT: another listener started on {address}, reuse={reuse}, ipv6_only={ipv6_only}; loopback routed to {routed}.')
                raise FixtureError('exclusive TCP port ownership was not established')
            print('PASS: IPv4 and IPv6 listeners owned the port; loopback and wildcard competing listeners failed.')
    finally:
        stop.set()
        for sock in sockets:
            sock.close()
        for thread in threads:
            thread.join(timeout=3)
        if any(thread.is_alive() for thread in threads):
            raise FixtureError('proxy fixture did not stop')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='run local-only sandbox fixture')
    args = parser.parse_args()
    if not args.run or sys.platform != 'darwin':
        parser.error('requires --run on macOS')
    try:
        run()
    except (FixtureError, OSError, subprocess.TimeoutExpired) as error:
        print('FAIL: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
