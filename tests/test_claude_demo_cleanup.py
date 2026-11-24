"""Synthetic held-group and failure controls; no Claude or credentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
import claude_demo
from common import SessionError


class CleanupTests(unittest.TestCase):
    def test_stderr_categories_are_fixed_and_do_not_leak_details(self):
        examples=((b'permission denied synthetic-private','stderr_permission_hint'),
                  (b'EPERM: mkdir /synthetic/private','stderr_other_file_hint'),
                  (b'EPERM: mkdir "/fixture/home/.claude/projects/private"','stderr_config_write_hint'),
                  (b'permission denied: open /fixture/home/.claude.json','stderr_config_access_hint'),
                  (b'EACCES: open /usr/lib/private','stderr_runtime_file_hint'),
                  (b'permission denied: write /fixture/scratch/private','stderr_scratch_path_hint'),
                  (b'operation not permitted: spawn /usr/bin/security','stderr_helper_execution_hint'),
                  (b'operation not permitted: spawn /synthetic/private','stderr_process_permission_hint'),
                  (b'getcwd: permission denied','stderr_cwd_permission_hint'),
                  (b'fork; open /usr/lib/private: permission denied','stderr_ambiguous_permission_hint'),
                  (b'login required synthetic-private','stderr_authentication_hint'),
                  (b'unknown option synthetic-private','stderr_option_hint'),
                  (b'unrelated synthetic-private','stderr_other'))
        for value,expected in examples:
            with self.subTest(expected=expected):
                result=claude_demo.stderr_hint(value,home=Path('/fixture/home'),scratch=Path('/fixture/scratch'),executable='/fixture/claude')
                self.assertEqual(result,expected);self.assertNotIn('private',result)

    def test_permission_details_do_not_expose_paths_or_query_filesystem(self):
        examples=((b"EPERM: mkdir '/fixture/home/.claude/projects/private'",('config','write')),
                  (b'permission denied: open /fixture/home/private',('home_outside_config','access')),
                  (b'EACCES: read /usr/lib/private',('system','read')),
                  (b'permission denied: write /private/tmp/other/private',('temp','write')),
                  (b'permission denied: write /fixture/scratch/private',('scratch','write')),
                  (b'EPERM: open relative/private',('relative_or_unknown','access')),
                  (b'permission denied: open /fixture/scratch/../private',('relative_or_unknown','access')),
                  (b'EPERM: spawn /usr/bin/security',('relative_or_unknown','process')),
                  (b'permission denied: read /fixture/home/private; write /usr/lib/private',('mixed','mixed')),
                  (b'no error private',('not_applicable','not_applicable')))
        with patch('claude_demo.os.stat',side_effect=AssertionError('filesystem access')), \
             patch('claude_demo.os.open',side_effect=AssertionError('filesystem access')):
            for value,expected in examples:
                with self.subTest(expected=expected):
                    result=claude_demo.permission_detail(value,home=Path('/fixture/home'),scratch=Path('/fixture/scratch'))
                    self.assertEqual(result,expected);self.assertNotIn('private',repr(result))

    def test_temporary_detail_uses_only_lexical_fixed_categories(self):
        scratch=Path('/private/tmp/fixture-root/host-scratch');base=Path('/private/tmp/fixture-root')
        examples=((b"EPERM: lstat '/private/tmp/fixture-root/host-scratch/private'",('scratch','lstat')),
                  (b"EPERM: open '/tmp/fixture-root/host-scratch/private'",('scratch_alias','open')),
                  (b"EACCES: stat '/private/tmp/fixture-root'",('temp_base','stat')),
                  (b"EACCES: access '/tmp/fixture-root'",('temp_base_alias','access')),
                  (b"EPERM: mkdir '/private/tmp'",('scratch_ancestor','mkdir')),
                  (b"EPERM: readlink '/tmp'",('scratch_ancestor_alias','readlink')),
                  (b"EPERM: write '/private/tmp/fixture-root/sibling/private'",('temp_base_descendant','write')),
                  (b"EPERM: read '/private/tmp/unrelated/private'",('shared_temp','read')),
                  (b"EPERM: stat '/var/folders/xx/fake/T/private'",('per_user_temp_alias','stat')),
                  (b"EPERM: open '/private/var/folders/xx/fake/T/private'",('per_user_temp','open')),
                  (b"EPERM: write '/var/tmp/private'",('var_temp_alias','write')),
                  (b'EPERM: open relative/private',('relative_or_unknown','open')),
                  (b'EPERM: open /tmp/fixture-root/../private',('relative_or_unknown','open')),
                  (b'permission denied: read /private/tmp/other; write /private/var/tmp/other',('mixed','mixed')),
                  (b'synthetic-private',('not_applicable','not_applicable')))
        with patch('claude_demo.os.stat',side_effect=AssertionError('filesystem access')), \
             patch('claude_demo.os.open',side_effect=AssertionError('filesystem access')):
            for value,expected in examples:
                with self.subTest(expected=expected):
                    result=claude_demo.temporary_detail(value,scratch=scratch,temp_base=base)
                    self.assertEqual(result,expected);self.assertNotIn('private',repr(result))

    def test_temp_prefix_labels_are_lexical_and_never_assert_ownership(self):
        examples=((b"EPERM: open '/tmp/claude-502/private.lock'",'documented_claude_temp_prefix'),
                  (b"EPERM: open '/tmp/claude/private.lock'",'reported_legacy_claude_prefix'),
                  (b"EPERM: open '/tmp/cc-socks/private'",'reported_socket_prefix'),
                  (b"EPERM: open '/tmp/other/private'",'other_shared_temp'),
                  (b"EPERM: open '/tmp/fixture-root/host-scratch/private'",'fixture_or_scratch'),
                  (b"EPERM: open '/tmp/claude-502-suffix/private'",'other_shared_temp'),
                  (b"EPERM: open '/tmp/claude-502/../private'",'unknown'),
                  (b"EPERM: open relative/private",'unknown'),
                  (b"EPERM: open '/tmp/claude-502/x'; open '/tmp/other/y'",'mixed'))
        with patch('claude_demo.os.stat',side_effect=AssertionError('filesystem access')), \
             patch('claude_demo.os.open',side_effect=AssertionError('filesystem access')):
            for value,expected in examples:
                with self.subTest(expected=expected):
                    result=claude_demo.temporary_prefix_detail(value,scratch='/private/tmp/fixture-root/host-scratch',
                        temp_base='/private/tmp/fixture-root',uid=502)
                    self.assertEqual(result,expected);self.assertNotIn('private',result)

    def test_launch_redirects_documented_internal_temp_to_owned_scratch(self):
        with tempfile.TemporaryDirectory(prefix='claude-temp-env-') as tmp:
            root=Path(tmp);home=root/'home';home.mkdir();scratch=root/'scratch';scratch.mkdir()
            executable=root/'fake-cli';executable.write_text('synthetic')
            with patch.object(claude_demo.Path,'home',return_value=home), \
                 patch.object(claude_demo,'checked_version') as version, \
                 patch.object(claude_demo,'owned_launch',return_value='fake') as launch:
                self.assertEqual(claude_demo.launch(str(executable),scratch),'fake')
            env=launch.call_args.args[2]
            self.assertEqual(env['TMPDIR'],str(scratch))
            self.assertEqual(env['CLAUDE_CODE_TMPDIR'],str(scratch))
            self.assertEqual(version.call_args.args[2],env)
            profile=launch.call_args.args[0][2]
            self.assertNotIn('(allow file-read* (subpath "/private/tmp"))',profile)

    def test_unverified_group_retains_scratch(self):
        fake=type('Fake',(),{'pid':123,'stdin':None,'stdout':None,'stderr':None})()
        with patch.object(claude_demo.os,'killpg',side_effect=PermissionError()), \
             patch.object(claude_demo.shutil,'rmtree') as remove:
            self.assertFalse(claude_demo.stop(fake,Path('/synthetic/scratch')))
        remove.assert_not_called()

    def test_version_check_owns_group_and_requires_success(self):
        with tempfile.TemporaryDirectory(prefix='claude-version-fixture-') as scratch:
            for output,code,expected in [('2.1.330 (Claude Code)',0,True),('2.1.331 (Claude Code)',0,False),('2.1.330 (Claude Code)',1,False)]:
                def launch(_command,_scratch,_env,*,status_pipe):
                    self.assertTrue(status_pipe)
                    r,w=os.pipe();os.close(w)
                    try:
                        script='import sys;print(sys.argv[1]);sys.exit(int(sys.argv[2]))'
                        return subprocess.Popen([sys.executable,'-B',str(ROOT/'native/experimental/sdk_group.py'),str(r),
                            sys.executable,'-c',script,output,str(code)],cwd=scratch,stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(r,),start_new_session=True,bufsize=0)
                    finally:os.close(r)
                with self.subTest(code=code,expected=expected),patch.object(claude_demo,'owned_launch',side_effect=launch):
                    if expected:claude_demo.checked_version(['a','b','c','d'],Path(scratch),{})
                    else:
                        with self.assertRaises(SessionError):claude_demo.checked_version(['a','b','c','d'],Path(scratch),{})


if __name__=='__main__':unittest.main()
