"""No-network checks for the quarantined SDK proxy fixture."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('sdk_proxy_tls_probe', ROOT/'tests/sdk_proxy_tls_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProbeChecks(unittest.TestCase):
    def test_requires_explicit_run_before_network(self):
        with patch.object(probe.sys, 'argv', ['fixture','--sdk-dir','/tmp/sdk','--node','/bin/true','--openssl','/bin/true']), \
             patch.object(probe.socket, 'socket', side_effect=AssertionError('socket opened')), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit): probe.main()

    def test_requires_http_and_trusted_https_positive_controls(self):
        with self.assertRaises(probe.Failure): probe.check_observations('http', [])
        with self.assertRaises(probe.Failure): probe.check_observations('https-node', ['tls-failed-other'])
        probe.check_observations('http', ['fixture-connect'])
        probe.check_observations('https-node', ['tls-established','fixture-connect'])

    def test_rejects_impostor_and_unexpected_requests(self):
        for case in ('https-none','https-internal-wrong-ca','https-internal-wrong-name'):
            with self.subTest(case=case):
                probe.check_observations(case, ['tls-failed-other'])
                with self.assertRaises(probe.Failure): probe.check_observations(case, ['tls-established','fixture-connect'])
                with self.assertRaises(probe.Failure): probe.check_observations(case, [])
        with self.assertRaises(probe.Failure): probe.check_observations('http', ['fixture-connect','other-request'])


if __name__ == '__main__': unittest.main()
