"""Registration snapshot tests; all installations are disposable fixtures."""
import contextlib
import io
import json
import os
from pathlib import Path
import select
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
import register


class RegisterCopyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='helper-install-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.support = self.root / 'Library/Application Support'
        self.owner = self.support / 'ContextBridge Browser'
        self.launcher = self.owner / 'native-host'
        self.releases = self.owner / 'helper-releases'
        self.manifests = [self.support / browser / 'NativeMessagingHosts' / f'{register.HOST_NAME}.json'
                          for browser in ('Google/Chrome', 'Microsoft Edge')]
        self.source = self.root / 'source'
        for relative in register.HELPER_FILES:
            path = self.source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('synthetic ' + relative)

    def test_snapshot_is_private_and_contains_only_explicit_files(self):
        (self.source / 'private.txt').write_text('do not copy')
        host = register.install_helper_copy(self.source, self.support)
        release = host.parent
        files = {str(path.relative_to(release)) for path in release.rglob('*') if path.is_file()}
        self.assertEqual(files, set(register.HELPER_FILES))
        self.assertEqual(stat.S_IMODE(release.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(host.stat().st_mode), 0o600)
        self.assertEqual(host.read_text(), 'synthetic host.py')

    def test_rejects_symlink_source_and_untrusted_install_directory(self):
        source_file = self.source / 'host.py'; source_file.unlink()
        source_file.symlink_to(self.source / 'common.py')
        with self.assertRaises(ValueError): register.install_helper_copy(self.source, self.support)
        self.assertEqual(list((self.support / 'ContextBridge Browser/helper-releases').iterdir()), [])
        source_file.unlink(); source_file.write_text('host')
        owner = self.support / 'ContextBridge Browser'; owner.chmod(0o777)
        with self.assertRaises(ValueError): register.install_helper_copy(self.source, self.support)
        owner.chmod(0o700)
        releases = owner / 'helper-releases'; releases.rmdir(); releases.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError): register.install_helper_copy(self.source, self.support)

    def run_cli(self, *args):
        with patch.dict(os.environ, HOME=str(self.root), PATH=str(self.root / 'bin')), \
             patch.object(register.Path, 'home', return_value=self.root), \
             patch.object(register.sys, 'platform', 'darwin'), \
             patch.object(register.sys, 'argv', ['register.py', *args]), \
             patch.object(register, 'native_executable', return_value=True), \
             contextlib.redirect_stdout(io.StringIO()):
            register.main()

    def register(self):
        auth = self.root / 'synthetic-auth'
        auth.write_text('fixture')
        self.run_cli('--codex', '/fixture-codex', '--auth-file', str(auth), '--install-helper-copy')

    def installed_files(self):
        return {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}

    def assert_uninstall_refused(self):
        before = self.installed_files()
        with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as failure:
            self.run_cli('--uninstall')
        self.assertNotEqual(failure.exception.code, 0)
        self.assertNotIn('unrecognized arguments', errors.getvalue())
        self.assertEqual(self.installed_files(), before)

    def test_registration_capabilities_and_updates_keep_old_snapshot(self):
        self.register()
        owner = self.support / 'ContextBridge Browser'; launcher = owner / 'native-host'
        old = launcher.read_text(); releases = owner / 'helper-releases'
        first = list(releases.iterdir()); self.assertEqual(len(first), 1)
        for browser in ('Google/Chrome', 'Microsoft Edge'):
            manifest=json.loads((self.support / browser / 'NativeMessagingHosts/com.contextbridge.browser.json').read_text())
            self.assertEqual(manifest['path'], str(launcher))
        payload=json.dumps({'type':'capabilities'}).encode()
        process=subprocess.run([str(launcher),'chrome-extension://fcjinofeobipejiohnocpdimiebjdhji/'],
                               input=struct.pack('=I',len(payload))+payload,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               timeout=5,env={'HOME':str(self.root),'TMPDIR':str(self.root),'PATH':'/usr/bin:/bin','LANG':'C'})
        self.assertEqual(process.returncode,0)
        size=struct.unpack('=I',process.stdout[:4])[0]
        self.assertEqual(json.loads(process.stdout[4:4+size]),{'type':'capabilities','attachment':'utf8-text-v1','overleafLarge':True,'overleafReference':True})
        self.register()
        self.assertEqual(launcher.read_text(), old)
        self.assertEqual(list(releases.iterdir()), first)
        with patch.object(register, 'same_snapshot', return_value=False):
            self.register()
        self.assertNotEqual(launcher.read_text(),old)
        self.assertEqual(len(list(releases.iterdir())),2)
        self.assertTrue((first[0] / 'host.py').is_file())
        self.assertIn(str(first[0] / 'host.py'),old)

    def test_default_registration_still_uses_checkout(self):
        self.run_cli('--codex', '/fixture-codex')
        self.assertIn(str(ROOT / 'native/host.py'), self.launcher.read_text())
        self.assertNotIn('--auth-file', self.launcher.read_text())
        self.assertFalse(self.releases.exists())

    def test_explicit_provider_requires_absolute_executable(self):
        auth = self.root / 'synthetic-auth'
        auth.write_text('fixture')
        base = ['--codex', '/fixture-codex', '--auth-file', str(auth)]
        for provider in ('claude', 'agy'):
            with self.subTest(provider=provider):
                flag = '--' + provider
                executable = '/fixture-' + provider
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self.run_cli(*base, flag, 'relative')
                self.run_cli(*base, flag, executable)
                self.assertIn(f'{flag} {executable}', self.launcher.read_text())

    def test_default_discovery_with_only_claude(self):
        claude = self.root / 'bin/claude'
        claude.parent.mkdir()
        claude.touch(mode=0o700)
        with patch.object(register, 'discover_provider', side_effect={'claude': str(claude)}.get) as discover:
            self.run_cli()
        discover.assert_any_call('claude')
        launcher = self.launcher.read_text()
        self.assertIn(str(claude.parent), launcher)
        self.assertNotIn('--codex', launcher)
        for path in self.manifests:
            self.assertEqual(json.loads(path.read_text())['path'], str(self.launcher))

    @unittest.skipUnless(sys.platform == 'darwin', 'Finder scripts require macOS')
    def test_finder_upgrade_keeps_search_path_and_recovers_moved_cli(self):
        tools = self.root / "old tools"
        tools.mkdir()
        old = tools / 'codex'
        old.symlink_to('/usr/bin/true')
        env = dict(HOME=str(self.root), PATH=f'{tools}:/usr/bin:/bin')
        subprocess.run([sys.executable, '-B', ROOT / 'native/register.py', '--codex', old],
                       env=env, check=True, capture_output=True)
        old.rename(tools / 'claude')
        env['PATH'] = f'{Path(sys.executable).parent}:/usr/bin:/bin'
        def run(script, answer=''):
            return subprocess.run([ROOT / script], cwd=self.root, env=env, input=answer,
                                  text=True, check=True, capture_output=True, timeout=15).stdout
        self.assertIn('Claude Code — found', run('Install.command'))
        self.assertNotIn('--codex', self.launcher.read_text())
        run('Uninstall.command', 'no\n')
        self.assertTrue(self.launcher.exists())
        run('Uninstall.command', 'yes\n')
        self.assertFalse(self.launcher.exists())
        self.assertTrue((tools / 'claude').exists())

    def test_no_agents_leaves_installation_untouched(self):
        with patch.object(register, 'discover_provider', return_value=None), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.run_cli()
            self.assertFalse(self.support.exists())
            self.register()
            self.run_cli()
            launcher = self.launcher.read_text()
            self.assertIn('--codex /fixture-codex', launcher)
            self.assertIn(str(self.root / 'synthetic-auth'), launcher)
            before = self.installed_files()
            with self.assertRaises(SystemExit):
                self.run_cli('--reset-options')
            self.assertEqual(self.installed_files(), before)

    def test_uninstall_removes_only_registered_helper_and_owned_snapshots(self):
        self.register()
        snapshots = [next(self.releases.iterdir()), register.install_helper_copy(self.source, self.support).parent]
        unrelated = [self.owner / 'notes.txt', self.releases / 'notes.txt',
                     self.manifests[0].with_name('unrelated.json')]
        for path in unrelated:
            path.write_text('keep')
        self.run_cli('--uninstall')
        for path in [*self.manifests, self.launcher, *snapshots]:
            self.assertFalse(path.exists(), path)
        for path in unrelated:
            self.assertEqual(path.read_text(), 'keep')

    def test_uninstall_checks_all_manifests_before_removing_files(self):
        self.register()
        path = self.manifests[-1]
        manifest = json.loads(path.read_text())
        manifest['path'] = str(self.root / 'other-host')
        path.write_text(json.dumps(manifest))
        self.assert_uninstall_refused()

    def test_uninstall_refuses_linked_paths_before_removing_files(self):
        self.register()
        for path in (self.manifests[-1], self.launcher, self.releases):
            with self.subTest(path=path):
                original = path.rename(self.root / 'link-target')
                path.symlink_to(original, target_is_directory=original.is_dir())
                self.assert_uninstall_refused()
                self.assertTrue(path.is_symlink())
                path.unlink()
                original.rename(path)

    def test_launcher_failure_keeps_previous_release_and_launcher(self):
        self.register()
        owner = self.support / 'ContextBridge Browser'; launcher = owner / 'native-host'
        before=launcher.read_text(); releases=owner/'helper-releases'
        real_write=register.write_file
        def fail_launcher(path, content, mode):
            if path == launcher: raise OSError('synthetic launcher failure')
            return real_write(path,content,mode)
        with patch.object(register, 'same_snapshot', return_value=False), \
             patch.object(register, 'write_file', side_effect=fail_launcher):
            with self.assertRaises(OSError): self.register()
        self.assertEqual(launcher.read_text(),before)
        self.assertEqual(len(list(releases.iterdir())),2)
        self.assertTrue(all((path/'host.py').exists() for path in releases.iterdir()))

    def test_interrupted_copy_leaves_active_launcher_unchanged(self):
        self.register()
        owner=self.support/'ContextBridge Browser';launcher=owner/'native-host'
        before=launcher.read_text();releases=owner/'helper-releases'
        with patch.object(register, 'same_snapshot', return_value=False), \
             patch.object(register.shutil, 'copyfileobj', side_effect=OSError('synthetic copy failure')):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):self.register()
        self.assertEqual(launcher.read_text(),before)
        self.assertEqual(len(list(releases.iterdir())),2)
        self.assertTrue(any((path/'host.py').is_file() and (path/'copilot_cli.py').is_file()
                            for path in releases.iterdir()))

    @unittest.skipUnless(sys.platform=='darwin' and os.uname().machine=='arm64','macOS arm64 fixture')
    def test_copied_helper_selects_copilot_before_launch(self):
        marker=self.root/'copilot-called'
        copilot=self.root/'copilot'
        copilot.write_text('#!/bin/sh\ntouch '+str(marker)+'\n')
        copilot.chmod(0o700)
        self.run_cli('--install-helper-copy', '--copilot', str(copilot))
        launcher=self.support/'ContextBridge Browser/native-host'
        self.assertNotIn('--auth-file', launcher.read_text())
        p=subprocess.Popen([str(launcher),'chrome-extension://fcjinofeobipejiohnocpdimiebjdhji/'],
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                           env={'HOME':str(self.root),'TMPDIR':str(self.root),'PATH':'/usr/bin:/bin','LANG':'C'})
        try:
            data=json.dumps({'type':'select_provider','provider':'copilot'}).encode()
            p.stdin.write(struct.pack('=I',len(data))+data);p.stdin.flush()
            self.assertTrue(select.select([p.stdout],[],[],5)[0])
            length=struct.unpack('=I',p.stdout.read(4))[0]
            self.assertEqual(json.loads(p.stdout.read(length)),{'type':'provider_selected','provider':'copilot',
                             'attachment':'utf8-text-v1','overleafLarge':True,'overleafReference':True,'consent':'copilot-cli-v2','protocol':'copilot-cli-acp-v2'})
            self.assertFalse(marker.exists())
            p.stdin.close();self.assertEqual(p.wait(timeout=5),0);self.assertFalse(marker.exists())
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=3)
            if not p.stdin.closed:p.stdin.close()
            p.stdout.close();p.stderr.close()


if __name__=='__main__': unittest.main()
