"""Deterministic policy tests; no network, certificates, or credentials."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'native/experimental'))
from connect_proxy import FIXTURE_RECORDS, MAX_HEADER, Rejected, _header, parse_authority, public_addresses


def request(authority='fixture.invalid:443', headers='Host: fixture.invalid:443'):
    return f'CONNECT {authority} HTTP/1.1\r\n{headers}\r\n\r\n'.encode()


class ConnectPolicyTests(unittest.TestCase):
    def test_exact_allowlist_and_host(self):
        self.assertEqual(parse_authority(request(),FIXTURE_RECORDS),'fixture.invalid')
        for bad in (request('fixture.invalid.evil:443'), request('fixture.invalid:80'),
                    request('FIXTURE.invalid:443'), request('127.0.0.1:443'),
                    request('fixture.invalid:443@evil:443'), request(headers='Host: evil.invalid:443'),
                    request(headers='Host: fixture.invalid:443\r\nHost: fixture.invalid:443'),
                    request(headers='Host: fixture.invalid:443\r\nContent-Length: 1'),
                    request(headers='Host: fixture.invalid:443\r\nTransfer-Encoding: chunked'),
                    request(headers='Host: fixture.invalid:443\r\nProxy-Authorization: x'),
                    request().replace(b'CONNECT',b'GET'), request()[:-2], request()+b'body',
                    request(headers='Host: fixture.invalid:443\r\nX: '+('x'*MAX_HEADER)),
                    request(headers='Host: fixture.invalid:443\r\n Folded: x'),
                    b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: \xff\r\n\r\n'):
            with self.subTest(bad=bad[:80]), self.assertRaises(Rejected): parse_authority(bad,FIXTURE_RECORDS)

    def test_every_dns_answer_must_be_public_and_canonical(self):
        self.assertEqual(public_addresses(['93.184.216.34']),('93.184.216.34',))
        for addresses in ([], ['127.0.0.1'], ['::1'], ['10.0.0.1'], ['169.254.169.254'],
                          ['fc00::1'], ['fe80::1%lo0'], ['::ffff:8.8.8.8'], ['224.0.0.1'],
                          ['192.0.2.1'], ['bad'], ['93.184.216.34','127.0.0.1'],
                          ['93.184.216.34']*17):
            with self.subTest(addresses=addresses), self.assertRaises(Rejected): public_addresses(addresses)

    def test_header_deadline_does_not_restart_for_each_fragment(self):
        client=Mock();client.recv.return_value=b'x'
        with patch('connect_proxy.time.monotonic',side_effect=[0,1,2.1]):
            with self.assertRaises(TimeoutError): _header(client)
        self.assertEqual(client.recv.call_count,1)


if __name__=='__main__': unittest.main()
