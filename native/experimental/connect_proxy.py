"""Synthetic-only HTTPS CONNECT proxy experiment; it cannot connect upstream.

No product imports this module. The only resolver and upstream are fixed
fixtures; accepted tunnel bytes are echoed by a local socketpair.
"""
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import socket
import ssl
import sys
import threading
import time

MAX_HEADER = 2048
MAX_HEADERS = 24
MAX_CONNECTIONS = 32
MAX_TUNNEL_BYTES = 16384
IO_TIMEOUT = 2
LIFETIME = 45
FIXTURE_HOST = 'fixture.invalid'
# TEST-NET addresses are synthetic; no socket is ever opened to these addresses.
FIXTURE_RECORDS = {FIXTURE_HOST: ('93.184.216.34', '2606:2800:220:1:248:1893:25c8:1946')}
LABEL = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')


class Rejected(Exception):
    pass


def parse_authority(request, allowed):
    """Accept a complete bounded CONNECT header and return one exact host."""
    if not isinstance(request, bytes) or len(request) > MAX_HEADER or not request.endswith(b'\r\n\r\n'):
        raise Rejected()
    try:
        lines = request[:-4].decode('ascii').split('\r\n')
    except UnicodeDecodeError:
        raise Rejected() from None
    if len(lines) < 2 or len(lines)-1 > MAX_HEADERS:
        raise Rejected()
    parts = lines[0].split(' ')
    if len(parts) != 3 or parts[0] != 'CONNECT' or parts[2] != 'HTTP/1.1':
        raise Rejected()
    authority = parts[1]
    host, sep, port = authority.rpartition(':')
    if (not sep or port != '443' or not host or len(host) > 253 or host != host.lower()
            or not all(LABEL.fullmatch(label) for label in host.split('.')) or host not in allowed):
        raise Rejected()
    hosts = []
    for line in lines[1:]:
        name, sep, value = line.partition(':')
        if (not sep or not name or name.strip() != name or
                not all(33 <= ord(c) <= 126 and c not in '()<>@,;:\\"/[]?={} \t' for c in name) or
                any(ord(c) < 32 or ord(c) > 126 for c in value)):
            raise Rejected()
        lower = name.lower()
        if lower in ('content-length', 'transfer-encoding', 'proxy-authorization'):
            raise Rejected()
        if lower == 'host': hosts.append(value.strip())
    if hosts != [authority]:
        raise Rejected()
    return host


def public_addresses(values):
    """Fail closed on empty, excessive, malformed or any nonpublic address."""
    if not isinstance(values, (list, tuple)) or not 0 < len(values) <= 16:
        raise Rejected()
    addresses = []
    for value in values:
        if not isinstance(value, str) or '%' in value:
            raise Rejected()
        try: address = ipaddress.ip_address(value)
        except ValueError: raise Rejected() from None
        if (getattr(address, 'ipv4_mapped', None) is not None or not address.is_global or
                address.is_multicast or address.is_reserved or address.is_loopback or
                address.is_link_local or address.is_unspecified):
            raise Rejected()
        addresses.append(str(address))
    return tuple(addresses)


def fixture_resolve(host):
    # No DNS query: only the fixed synthetic record is available to this experiment.
    return public_addresses(FIXTURE_RECORDS.get(host))


def _header(client):
    data = bytearray()
    deadline = time.monotonic() + IO_TIMEOUT
    while b'\r\n\r\n' not in data and len(data) <= MAX_HEADER:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout()
        client.settimeout(remaining)
        part = client.recv(min(512, MAX_HEADER + 1 - len(data)))
        if not part: break
        data.extend(part)
    return bytes(data)


def _fake_echo(sock):
    try:
        sock.settimeout(IO_TIMEOUT)
        while data := sock.recv(4096): sock.sendall(data)
    except OSError:
        pass
    finally:
        sock.close()


def _handle(raw, context):
    raw.settimeout(IO_TIMEOUT)
    try:
        client = context.wrap_socket(raw, server_side=True)
    except (OSError, ssl.SSLError):
        raw.close()
        return
    with client:
        try:
            try:
                host = parse_authority(_header(client), FIXTURE_RECORDS)
                fixture_resolve(host)
            except Rejected:
                client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n')
                return
            client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            local, peer = socket.socketpair()
            thread = threading.Thread(target=_fake_echo, args=(peer,), daemon=True)
            thread.start()
            try:
                local.settimeout(IO_TIMEOUT)
                transferred = 0
                deadline = time.monotonic() + IO_TIMEOUT
                while transferred < MAX_TUNNEL_BYTES:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0: break
                    client.settimeout(remaining)
                    data = client.recv(min(4096, MAX_TUNNEL_BYTES-transferred))
                    if not data: break
                    transferred += len(data)
                    local.sendall(data)
                    reply = bytearray()
                    while len(reply) < len(data):
                        part = local.recv(len(data)-len(reply))
                        if not part: break
                        reply.extend(part)
                    if len(reply) != len(data): break
                    client.sendall(reply)
            finally:
                local.close(); thread.join(timeout=IO_TIMEOUT + 1)
        except (OSError, ssl.SSLError):
            return


def serve(cert, key):
    """Run fixed fixtures on two local listeners. No outbound connects or DNS."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    sockets = []
    try:
        v4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM); sockets.append(v4)
        v4.bind(('127.0.0.1',0)); v4.listen(8)
        v6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM); sockets.append(v6)
        v6.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
        v6.bind(('::1',v4.getsockname()[1])); v6.listen(8)
        for sock in sockets: sock.setblocking(False)
        print(json.dumps({'type':'ready','port':v4.getsockname()[1]}),flush=True)
        deadline=time.monotonic()+LIFETIME; accepted=0
        while accepted < MAX_CONNECTIONS and time.monotonic() < deadline:
            try: readable, _, _ = select.select(sockets, [], [], min(.2, max(0,deadline-time.monotonic())))
            except (OSError, ValueError): break
            for listener in readable:
                try: raw, peer=listener.accept()
                except OSError: continue
                accepted+=1
                if peer[0] not in ('127.0.0.1','::1'):
                    raw.close(); continue
                _handle(raw,context)
                if accepted >= MAX_CONNECTIONS: break
    finally:
        for sock in sockets: sock.close()


def main():
    # No general proxy CLI: all hostnames, resolution and upstreams are synthetic.
    if len(sys.argv) != 4 or sys.argv[1] != '--fixture' or not all(Path(p).is_absolute() for p in sys.argv[2:]):
        return 2
    try: serve(sys.argv[2],sys.argv[3])
    except (OSError,ValueError): return 1
    return 0


if __name__ == '__main__': sys.exit(main())
