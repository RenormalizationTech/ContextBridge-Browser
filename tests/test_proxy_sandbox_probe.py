"""No-network tests for opt-in proxy sandbox fixture guards."""
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / 'tests/proxy_sandbox_probe.py'
spec = importlib.util.spec_from_file_location('proxy_sandbox_probe', PATH)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProxyFixtureGuardTests(unittest.TestCase):
    def test_run_flag_required_without_opening_sockets(self):
        with patch.object(probe.sys, 'argv', ['proxy_sandbox_probe.py']), \
             patch.object(probe.socket, 'socket', side_effect=AssertionError('socket opened')), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                probe.main()
            self.assertEqual(error.exception.code, 2)

    def test_ipv6_bind_failure_closes_ipv4_and_fails_closed(self):
        ipv4 = Mock()
        ipv4.getsockname.return_value = ('127.0.0.1', 12345)
        with patch.object(probe, 'listener', side_effect=[ipv4, OSError('unavailable')]), \
             patch.object(probe, 'child', side_effect=AssertionError('client started')):
            with self.assertRaisesRegex(probe.FixtureError, 'both IPv4 and IPv6'):
                probe.run()
        ipv4.close.assert_called_once()


if __name__ == '__main__': unittest.main()
