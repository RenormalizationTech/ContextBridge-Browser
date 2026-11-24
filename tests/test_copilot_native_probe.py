"""No-credential checks for the opt-in adapter fixture."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / 'tests/copilot_native_probe.py'


@unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64' and shutil.which('node'), 'macOS arm64 and Node required')
class ProbeTests(unittest.TestCase):
    def test_default_uses_synthetic_sdk_and_never_invokes_gh(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / 'gh-called'
            gh = Path(tmp) / 'gh'
            gh.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\nexit 1\n')
            gh.chmod(0o700)
            result = subprocess.run([sys.executable, '-B', str(PROBE), '--node', shutil.which('node')],
                                    env={**os.environ, 'PATH': tmp}, capture_output=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertIn(b'synthetic positive control reached import', result.stdout)
            self.assertFalse(marker.exists())

    def test_live_requires_pinned_sdk_argument_before_gh(self):
        result = subprocess.run([sys.executable, '-B', str(PROBE), '--live-gh'], capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'--live-gh and --sdk-dir', result.stderr)


if __name__ == '__main__': unittest.main()
