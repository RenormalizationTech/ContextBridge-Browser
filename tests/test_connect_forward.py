"""Deterministic fake resolver/socket tests; no network calls."""
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'native/experimental'))
from connect_forward import FakeOnlyGateway, ForwardError, MAX_BUFFER, validate_answers

HOST='fixture.invalid'
HEADER=b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\n\r\n'
def record(host, family=socket.AF_INET, port=443, scope=0):
    return (family,socket.SOCK_STREAM,socket.IPPROTO_TCP,'',
            (host,port) if family==socket.AF_INET else (host,port,0,scope))


class FakeSocket:
    def __init__(self, incoming=(), fail=False):
        self.incoming=list(incoming);self.fail=fail;self.sent=bytearray();self.addresses=[]
        self.closed=False;self.shutdowns=[];self.timeout=None;self.send_limit=3
    def settimeout(self,value): self.timeout=value
    def setblocking(self,value): pass
    def connect(self,address):
        self.addresses.append(address)
        if self.fail: raise OSError('synthetic')
    def recv(self,size):
        if not self.incoming:return b''
        data=self.incoming.pop(0)
        if len(data)>size:self.incoming.insert(0,data[size:]);return data[:size]
        return data
    def send(self,data):
        count=min(self.send_limit,len(data));self.sent.extend(data[:count]);return count
    def shutdown(self,how):self.shutdowns.append(how)
    def close(self):self.closed=True


def ready(readers,writers,timeout): return readers,writers


class ForwardTests(unittest.TestCase):
    def gateway(self,resolver,factory,**options):
        return FakeOnlyGateway({HOST},resolver,factory,ready,**options)

    def test_rebinding_is_not_queried_and_connect_uses_validated_numeric_address(self):
        calls=[]; upstream=FakeSocket([b'answer']);client=FakeSocket([b'question'])
        def resolve(host,port,timeout):
            calls.append((host,port));return [record('93.184.216.34')] if len(calls)==1 else [record('127.0.0.1')]
        g=self.gateway(resolve,lambda _:upstream)
        g.run(client,HEADER)
        self.assertEqual(calls,[(HOST,443)])
        self.assertEqual(upstream.addresses,[('93.184.216.34',443)])
        self.assertEqual(upstream.sent,b'question');self.assertEqual(client.sent,b'answer')
        self.assertEqual(upstream.shutdowns,[socket.SHUT_WR]);self.assertEqual(client.shutdowns,[socket.SHUT_WR])
        self.assertTrue(client.closed and upstream.closed)

    def test_all_answers_must_be_valid_before_any_dial(self):
        invalid=[[record('93.184.216.34'),record('127.0.0.1')],
                 [record('::ffff:8.8.8.8',socket.AF_INET6)],
                 [record('fe80::1',socket.AF_INET6,scope=4)],
                 [record('93.184.216.34',port=80)],
                 [record('8.8.8.8',socket.AF_INET6)],
                 [record('224.0.0.1')],[],[record('8.8.8.8')]*17]
        for records in invalid:
            with self.subTest(records=records):
                calls=[];client=FakeSocket()
                g=self.gateway(lambda *args:records,lambda family:calls.append(family))
                with self.assertRaises(ForwardError):g.run(client,HEADER)
                self.assertEqual(calls,[]);self.assertTrue(client.closed)

    def test_malformed_authority_does_not_invoke_resolver(self):
        for header in (HEADER.replace(b'fixture.invalid:443',b'evil.invalid:443'),
                       HEADER.replace(b'CONNECT',b'GET'),HEADER+b'payload'):
            with self.subTest(header=header):
                calls=[];client=FakeSocket()
                g=self.gateway(lambda *args:calls.append(args),lambda _:FakeSocket())
                with self.assertRaises(ForwardError):g.run(client,header)
                self.assertEqual(calls,[]);self.assertTrue(client.closed)

    def test_failed_dial_is_closed_and_retry_uses_only_validated_records(self):
        first=FakeSocket(fail=True);second=FakeSocket();client=FakeSocket()
        socks=iter([first,second])
        g=self.gateway(lambda *a:[record('8.8.8.8'),record('1.1.1.1')],lambda _:next(socks))
        g.run(client,HEADER)
        self.assertEqual(first.addresses,[('8.8.8.8',443)]);self.assertTrue(first.closed)
        self.assertEqual(second.addresses,[('1.1.1.1',443)]);self.assertTrue(second.closed)

    def test_bounded_transfer_fails_and_closes(self):
        client=FakeSocket([b'x'*(1024*1024+1)]);upstream=FakeSocket([b''])
        upstream.send_limit=16384
        g=self.gateway(lambda *a:[record('8.8.8.8')],lambda _:upstream)
        with self.assertRaises(ForwardError):g.run(client,HEADER)
        self.assertTrue(client.closed and upstream.closed)
        self.assertLessEqual(len(upstream.sent),1024*1024)

    def test_rejects_concurrent_over_capacity_and_stop_cleans_active(self):
        entered=threading.Event();release=threading.Event();errors=[]
        def resolve(*args): entered.set();release.wait(timeout=2);return [record('8.8.8.8')]
        g=self.gateway(resolve,lambda _:FakeSocket(),concurrency=1)
        first=FakeSocket();second=FakeSocket()
        def run():
            try:g.run(first,HEADER)
            except ForwardError as error:errors.append(str(error))
        worker=threading.Thread(target=run);worker.start()
        try:
            self.assertTrue(entered.wait(1))
            with self.assertRaises(ForwardError):g.run(second,HEADER)
            self.assertTrue(second.closed)
            g.close();release.set();worker.join(timeout=2)
            self.assertFalse(worker.is_alive());self.assertTrue(first.closed);self.assertTrue(errors)
        finally:release.set();worker.join(timeout=2)

    def test_relay_bounds_buffer_even_with_misbehaving_fake(self):
        class BadSocket(FakeSocket):
            def recv(self,size): return b'x'*(MAX_BUFFER+1)
        client=BadSocket();upstream=FakeSocket()
        g=self.gateway(lambda *a:[record('8.8.8.8')],lambda _:upstream)
        with self.assertRaises(ForwardError):g.run(client,HEADER)
        self.assertTrue(client.closed and upstream.closed)

    def test_no_progress_deadline_closes_both_streams(self):
        client=FakeSocket();upstream=FakeSocket()
        g=FakeOnlyGateway({HOST},lambda *a:[record('8.8.8.8')],lambda _:upstream,
                          lambda r,w,t:([],[]))
        # Clock advances only after the relay starts, so no wall-clock wait is needed.
        values=iter([0,0,0,0,0,0,0,0,0,0,4])
        with patch('connect_forward.time.monotonic',side_effect=lambda:next(values,4)):
            with self.assertRaises(ForwardError):g.run(client,HEADER)
        self.assertTrue(client.closed and upstream.closed)

    def test_stop_during_relay_closes_owned_streams(self):
        client=FakeSocket();upstream=FakeSocket();g=None
        def stop_wait(readers,writers,timeout):
            g.close()
            return [],[]
        g=FakeOnlyGateway({HOST},lambda *a:[record('8.8.8.8')],lambda _:upstream,stop_wait)
        with self.assertRaises(ForwardError):g.run(client,HEADER)
        self.assertTrue(client.closed and upstream.closed)


if __name__=='__main__':unittest.main()
