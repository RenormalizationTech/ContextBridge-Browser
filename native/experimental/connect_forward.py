"""Fake-only resolver and opaque relay experiment; not a network proxy.

The resolver, socket factory and readiness waiter are caller-supplied fixtures.
This module neither performs DNS nor opens sockets. It is not wired to the
synthetic TLS listener or any product component.
"""
import ipaddress
import socket
import threading
import time

from connect_proxy import Rejected, parse_authority

MAX_ANSWERS = 16
MAX_BUFFER = 65536
MAX_TRANSFER = 1024 * 1024


class ForwardError(Exception):
    pass


def validate_answers(records):
    """Validate the entire getaddrinfo-shaped response before returning any target."""
    if not isinstance(records, (tuple, list)) or not 0 < len(records) <= MAX_ANSWERS:
        raise ForwardError('Invalid destination records.')
    targets = []
    for record in records:
        if not isinstance(record, tuple) or len(record) != 5:
            raise ForwardError('Invalid destination records.')
        family, kind, protocol, _, address = record
        if (family not in (socket.AF_INET, socket.AF_INET6) or kind != socket.SOCK_STREAM or
                protocol not in (0, socket.IPPROTO_TCP) or not isinstance(address, tuple)):
            raise ForwardError('Invalid destination records.')
        if family == socket.AF_INET:
            if len(address) != 2: raise ForwardError('Invalid destination records.')
        elif len(address) != 4 or address[2:] != (0, 0):
            raise ForwardError('Invalid destination records.')
        host, port = address[:2]
        if not isinstance(host, str) or '%' in host or type(port) is not int or port != 443:
            raise ForwardError('Invalid destination records.')
        try: ip = ipaddress.ip_address(host)
        except ValueError: raise ForwardError('Invalid destination records.') from None
        if (ip.version != (4 if family == socket.AF_INET else 6) or
                getattr(ip, 'ipv4_mapped', None) is not None or not ip.is_global or
                ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_unspecified):
            raise ForwardError('Invalid destination records.')
        target = (family, (str(ip), 443) if family == socket.AF_INET else (str(ip), 443, 0, 0))
        if target not in targets: targets.append(target)
    return tuple(targets)


def relay(client, upstream, wait, stop, *, seconds=10, idle=3, max_transfer=MAX_TRANSFER):
    """Relay fake streams with bounded buffers and half-close; caller owns sockets.

    wait(readers, writers, timeout) is injected and must return ready objects.
    Callbacks and sockets must respect the supplied deadlines and nonblocking I/O.
    """
    if seconds <= 0 or idle <= 0 or not 0 < max_transfer <= MAX_TRANSFER:
        raise ForwardError('Invalid relay limits.')
    for stream in (client, upstream): stream.setblocking(False)
    outgoing = {client: bytearray(), upstream: bytearray()}
    peer = {client: upstream, upstream: client}
    eof, shutdown = set(), set()
    total = 0
    deadline = time.monotonic() + seconds
    idle_deadline = time.monotonic() + idle
    while True:
        if stop.is_set(): raise ForwardError('Session stopped.')
        now = time.monotonic()
        if now >= deadline or now >= idle_deadline: raise ForwardError('Relay deadline exceeded.')
        for source in eof:
            target = peer[source]
            if not outgoing[target] and target not in shutdown:
                try: target.shutdown(socket.SHUT_WR)
                except OSError: raise ForwardError('Relay shutdown failed.') from None
                shutdown.add(target)
        if len(eof) == 2 and not outgoing[client] and not outgoing[upstream]: return
        readers = [s for s in (client, upstream) if s not in eof and len(outgoing[peer[s]]) < MAX_BUFFER]
        writers = [s for s in (client, upstream) if outgoing[s]]
        try: readable, writable = wait(readers, writers, min(.1, deadline-now, idle_deadline-now))
        except (OSError, ValueError): raise ForwardError('Relay readiness failed.') from None
        if any(s not in readers for s in readable) or any(s not in writers for s in writable):
            raise ForwardError('Invalid readiness result.')
        progress = False
        for source in readable:
            target = peer[source]
            limit = min(16384, MAX_BUFFER-len(outgoing[target]))
            try: data = source.recv(limit)
            except (BlockingIOError, InterruptedError): continue
            except OSError: raise ForwardError('Relay read failed.') from None
            if not isinstance(data, bytes) or len(data) > limit: raise ForwardError('Invalid relay data.')
            if not data: eof.add(source)
            else:
                total += len(data)
                if total > max_transfer: raise ForwardError('Relay byte limit exceeded.')
                outgoing[target].extend(data)
            progress = True
        for target in writable:
            try: count = target.send(outgoing[target])
            except (BlockingIOError, InterruptedError): continue
            except OSError: raise ForwardError('Relay write failed.') from None
            if not isinstance(count, int) or count <= 0 or count > len(outgoing[target]):
                raise ForwardError('Invalid relay write.')
            del outgoing[target][:count]
            progress = True
        if progress: idle_deadline = time.monotonic() + idle


class FakeOnlyGateway:
    """Bound concurrent fixture sessions; close cancels active relays.

    The caller transfers client ownership. A factory returns a fresh fake stream;
    connect() receives only a validated numeric address. Resolver, connect, and
    waiter callbacks must honor their timeouts; this class cannot interrupt a
    callback that blocks indefinitely. No real network implementation exists.
    """
    def __init__(self, allowed, resolver, factory, wait, *, concurrency=2, deadline=10):
        if not isinstance(allowed, (set, frozenset)) or not allowed or not 1 <= concurrency <= 16 or deadline <= 0:
            raise ValueError('Invalid fixture policy.')
        self.allowed = frozenset(allowed)
        self.resolver, self.factory, self.wait = resolver, factory, wait
        self.capacity = threading.BoundedSemaphore(concurrency)
        self.deadline = deadline
        self.stopped = threading.Event()

    def close(self):
        self.stopped.set()

    def run(self, client, header):
        acquired = False
        upstream = None
        try:
            if self.stopped.is_set() or not self.capacity.acquire(blocking=False):
                raise ForwardError('Session unavailable.')
            acquired = True
            if self.stopped.is_set(): raise ForwardError('Session stopped.')
            deadline = time.monotonic() + self.deadline
            try: host = parse_authority(header, self.allowed)
            except Rejected: raise ForwardError('Invalid destination.') from None
            remaining = deadline-time.monotonic()
            if self.stopped.is_set() or remaining <= 0: raise ForwardError('Session stopped or expired.')
            try: targets = validate_answers(self.resolver(host, 443, remaining))
            except ForwardError: raise
            except Exception: raise ForwardError('Destination resolution failed.') from None
            if self.stopped.is_set() or time.monotonic() >= deadline: raise ForwardError('Session stopped or expired.')
            for family, address in targets:
                if self.stopped.is_set() or time.monotonic() >= deadline: break
                candidate = None
                try:
                    candidate = self.factory(family)
                    candidate.settimeout(max(0, deadline-time.monotonic()))
                    candidate.connect(address)
                    upstream = candidate
                    break
                except (OSError, TimeoutError):
                    if candidate is not None: candidate.close()
                except Exception:
                    if candidate is not None: candidate.close()
                    raise ForwardError('Destination connection failed.') from None
                if self.stopped.is_set() or time.monotonic() >= deadline: break
            if upstream is None or self.stopped.is_set() or time.monotonic() >= deadline:
                raise ForwardError('Destination connection failed.')
            relay(client, upstream, self.wait, self.stopped, seconds=deadline-time.monotonic())
        finally:
            try:
                if upstream is not None: upstream.close()
            finally:
                try: client.close()
                finally:
                    if acquired: self.capacity.release()
