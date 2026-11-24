"""Registration snapshot tests; all installations are disposable fixtures."""
import contextlib
import io
import json
import os
from pathlib import Path
import select
import shutil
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

    def register(self):
        auth = self.root / 'synthetic-auth'; auth.write_text('fixture')
        args = ['register.py', '--codex', '/fixture-codex', '--auth-file', str(auth), '--install-helper-copy']
        with patch.object(register.Path, 'home', return_value=self.root), \
             patch.object(register.sys, 'platform', 'darwin'), \
             patch.object(register.sys, 'argv', args), \
             patch.object(register, 'native_executable', return_value=True), \
             contextlib.redirect_stdout(io.StringIO()):
            register.main()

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
        self.assertEqual(json.loads(process.stdout[4:4+size]),{'type':'capabilities','attachment':'utf8-text-v1'})
        self.register()
        self.assertNotEqual(launcher.read_text(),old)
        self.assertEqual(len(list(releases.iterdir())),2)
        self.assertTrue((first[0] / 'host.py').is_file())
        self.assertIn(str(first[0] / 'host.py'),old)

    def test_default_registration_still_uses_checkout(self):
        auth=self.root/'synthetic-auth';auth.write_text('fixture')
        argv=['register.py','--codex','/fixture-codex','--auth-file',str(auth)]
        with patch.object(register.Path,'home',return_value=self.root),patch.object(register.sys,'platform','darwin'), \
             patch.object(register.sys,'argv',argv),patch.object(register,'native_executable',return_value=True), \
             contextlib.redirect_stdout(io.StringIO()):
            register.main()
        owner=self.support/'ContextBridge Browser'
        self.assertIn(str(ROOT/'native/host.py'),(owner/'native-host').read_text())
        self.assertFalse((owner/'helper-releases').exists())

    def test_claude_registration_requires_explicit_absolute_executable(self):
        auth=self.root/'synthetic-auth';auth.write_text('fixture')
        base=['register.py','--codex','/fixture-codex','--auth-file',str(auth)]
        with patch.object(register.Path,'home',return_value=self.root),patch.object(register.sys,'platform','darwin'), \
             patch.object(register,'native_executable',return_value=True),contextlib.redirect_stdout(io.StringIO()):
            with patch.object(register.sys,'argv',base+['--claude','relative']), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):register.main()
            with patch.object(register.sys,'argv',base+['--claude','/fixture-claude']):register.main()
        launcher=(self.support/'ContextBridge Browser/native-host').read_text()
        self.assertIn('--claude /fixture-claude',launcher)

    def test_agy_registration_requires_explicit_absolute_executable(self):
        auth=self.root/'synthetic-auth';auth.write_text('fixture')
        base=['register.py','--codex','/fixture-codex','--auth-file',str(auth)]
        with patch.object(register.Path,'home',return_value=self.root),patch.object(register.sys,'platform','darwin'), \
             patch.object(register,'native_executable',return_value=True),contextlib.redirect_stdout(io.StringIO()):
            with patch.object(register.sys,'argv',base+['--agy','relative']), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):register.main()
            with patch.object(register.sys,'argv',base+['--agy','/fixture-agy']):register.main()
        launcher=(self.support/'ContextBridge Browser/native-host').read_text()
        self.assertIn('--agy /fixture-agy',launcher)

    def test_launcher_failure_keeps_previous_release_and_launcher(self):
        self.register()
        owner = self.support / 'ContextBridge Browser'; launcher = owner / 'native-host'
        before=launcher.read_text(); releases=owner/'helper-releases'
        real_write=register.write_file
        def fail_launcher(path, content, mode):
            if path == launcher: raise OSError('synthetic launcher failure')
            return real_write(path,content,mode)
        with patch.object(register,'write_file',side_effect=fail_launcher):
            with self.assertRaises(OSError): self.register()
        self.assertEqual(launcher.read_text(),before)
        self.assertEqual(len(list(releases.iterdir())),2)
        self.assertTrue(all((path/'host.py').exists() for path in releases.iterdir()))

    def test_interrupted_copy_leaves_active_launcher_unchanged(self):
        self.register()
        owner=self.support/'ContextBridge Browser';launcher=owner/'native-host'
        before=launcher.read_text();releases=owner/'helper-releases'
        with patch.object(register.shutil,'copyfileobj',side_effect=OSError('synthetic copy failure')):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):self.register()
        self.assertEqual(launcher.read_text(),before)
        self.assertEqual(len(list(releases.iterdir())),2)
        self.assertTrue(any((path/'host.py').is_file() and (path/'experimental/sdk_bridge/bridge.mjs').is_file()
                            for path in releases.iterdir()))

    @unittest.skipUnless(sys.platform=='darwin' and os.uname().machine=='arm64','macOS arm64 fixture')
    def test_copied_helper_selects_copilot_without_invoking_fake_gh(self):
        sdk=self.root/'sdk/node_modules/@microsoft/copilot-sdk'
        platform=self.root/'sdk/node_modules/@microsoft/copilot-sdk-darwin-arm64'
        sdk.mkdir(parents=True);(platform/'prebuilds/darwin-arm64').mkdir(parents=True)
        (sdk/'package.json').write_text(json.dumps({'version':'2.0.1','copilotRuntime':{'version':'1.0.114'}}))
        (platform/'package.json').write_text(json.dumps({'version':'2.0.1'}))
        runtime=platform/'prebuilds/darwin-arm64/copilot-runtime';shutil.copyfile('/bin/cat',runtime);runtime.chmod(0o700)
        node=self.root/'node';node.write_text('#!/bin/sh\nprintf "v24.16.0\\n"\n');node.chmod(0o700)
        marker=self.root/'gh-called';gh=self.root/'gh';gh.write_text('#!/bin/sh\ntouch '+str(marker)+'\n');gh.chmod(0o700)
        auth=self.root/'synthetic-auth';auth.write_text('fixture')
        argv=['register.py','--codex','/fixture-codex','--auth-file',str(auth),'--install-helper-copy',
              '--copilot-sdk-dir',str(self.root/'sdk'),'--copilot-node',str(node),'--copilot-gh',str(gh)]
        with patch.object(register.Path,'home',return_value=self.root),patch.object(register.sys,'argv',argv), \
             patch.object(register,'native_executable',return_value=True),contextlib.redirect_stdout(io.StringIO()):
            register.main()
        launcher=self.support/'ContextBridge Browser/native-host'
        p=subprocess.Popen([str(launcher),'chrome-extension://fcjinofeobipejiohnocpdimiebjdhji/'],
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,
                           env={'HOME':str(self.root),'TMPDIR':str(self.root),'PATH':'/usr/bin:/bin','LANG':'C'})
        try:
            data=json.dumps({'type':'select_provider','provider':'copilot'}).encode()
            p.stdin.write(struct.pack('=I',len(data))+data);p.stdin.flush()
            self.assertTrue(select.select([p.stdout],[],[],5)[0])
            length=struct.unpack('=I',p.stdout.read(4))[0]
            self.assertEqual(json.loads(p.stdout.read(length)),{'type':'provider_selected','provider':'copilot',
                             'attachment':'utf8-text-v1','consent':'gh-token-v1'})
            self.assertFalse(marker.exists())
            p.stdin.close();self.assertEqual(p.wait(timeout=5),0);self.assertFalse(marker.exists())
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=3)
            if not p.stdin.closed:p.stdin.close()
            p.stdout.close();p.stderr.close()


if __name__=='__main__': unittest.main()
