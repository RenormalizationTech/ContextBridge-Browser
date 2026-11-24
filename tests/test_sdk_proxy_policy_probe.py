"""No-network checks for the synthetic proxy policy fixture."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'tests'))
spec=importlib.util.spec_from_file_location('sdk_proxy_policy_probe',ROOT/'tests/sdk_proxy_policy_probe.py')
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


class ProxyPolicyTests(unittest.TestCase):
    def test_only_the_bounded_connect_authority_is_accepted(self):
        accepted=b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\n\r\n'
        self.assertTrue(probe.approved_header(accepted))
        rejected=[accepted[:-2],accepted+b'payload',accepted.replace(b'fixture.invalid:443',b'other.invalid:443'),
                  accepted.replace(b'fixture.invalid:443',b'fixture.invalid:80'),
                  accepted.replace(b'CONNECT ',b'GET '),
                  accepted.replace(b'\r\n\r\n',b'\r\nHost: evil.invalid:443\r\n\r\n'),
                  accepted.replace(b'\r\n\r\n',b'\r\nTransfer-Encoding: chunked\r\n\r\n'),
                  accepted.replace(b'\r\n\r\n',b'\r\nX-Fill: '+b'x'*probe.MAX_HEADER+b'\r\n\r\n')]
        for value in rejected:
            with self.subTest(value=value[:80]): self.assertFalse(probe.approved_header(value))

    def test_fixture_requires_explicit_opt_in(self):
        with patch.object(probe.sys,'argv',['fixture','--sdk-dir','/tmp/sdk','--node','/bin/true','--openssl','/bin/true']), \
             patch.object(probe.socket,'socket',side_effect=AssertionError('socket opened')), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):probe.main()


if __name__=='__main__':unittest.main()
