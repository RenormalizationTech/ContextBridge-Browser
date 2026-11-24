"""Non-live checks for safe Copilot probe executable discovery."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('copilot_sandbox_probe',
                                             Path(__file__).with_name('copilot_sandbox_probe.py'))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProbeDiscoveryTests(unittest.TestCase):
    def test_repository_hook_setting_is_confined_to_disposable_root(self):
        for disabled in (False, True):
            with self.subTest(disabled=disabled), tempfile.TemporaryDirectory() as temp:
                work = Path(temp) / 'work'
                work.mkdir()
                probe.write_repository_hook_setting(work, disabled)
                settings = work / '.github' / 'copilot' / 'settings.json'
                self.assertEqual(json.loads(settings.read_text()), {'disableAllHooks': disabled})
                self.assertEqual((work / '.git' / 'HEAD').read_text(), 'ref: refs/heads/main\n')
                self.assertEqual(sorted(p.name for p in Path(temp).iterdir()), ['work'])

    def test_discovers_standalone_executable_and_accepts_absolute_override(self):
        with tempfile.TemporaryDirectory() as temp:
            executable = Path(temp).resolve() / 'copilot'
            executable.write_bytes(bytes.fromhex('cffaedfe') + b'fixture')
            executable.chmod(0o700)
            with patch.object(probe.shutil, 'which', return_value=str(executable)):
                self.assertEqual(probe.find_copilot(), executable)
            with patch.object(probe.shutil, 'which', side_effect=AssertionError('unexpected PATH lookup')):
                self.assertEqual(probe.find_copilot(str(executable)), executable)

    def test_rejects_missing_relative_or_script_executables(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp).resolve() / 'copilot'
            script.write_text('#!/bin/sh\n')
            script.chmod(0o700)
            with self.assertRaises(ValueError): probe.find_copilot(str(script))
            with self.assertRaises(ValueError): probe.find_copilot('relative/copilot')
            with self.assertRaises(ValueError): probe.find_copilot(str(script.parent / 'missing'))
            with patch.object(probe.shutil, 'which', return_value=None):
                with self.assertRaises(ValueError): probe.find_copilot()


if __name__ == '__main__':
    unittest.main()
