"""Adversarial tests on disposable files only; macOS mount checks required."""
import ctypes
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'native' / 'experimental'))
import project_reader as reader


@unittest.skipUnless(sys.platform == 'darwin', 'Darwin mount identity required')
class ProjectReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'root'
        self.root.mkdir()
        (self.root / 'nested').mkdir()
        (self.root / 'nested' / 'note.txt').write_text('hello é', encoding='utf-8')
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)

    def read(self, *paths):
        return reader.read_files(self.fd, list(paths))

    def test_explicit_regular_text_and_bom(self):
        (self.root / 'bom.md').write_bytes(b'\xef\xbb\xbftext')
        self.assertEqual(self.read('nested/note.txt', 'bom.md'), [
            {'path': 'nested/note.txt', 'text': 'hello é'}, {'path': 'bom.md', 'text': '\ufefftext'}])

    def test_traversal_symlinks_hardlinks_and_special_files(self):
        outside = self.base / 'outside.txt'; outside.write_text('outside')
        (self.root / 'escape.txt').symlink_to(outside)
        (self.root / 'alias').symlink_to(self.root / 'nested', target_is_directory=True)
        os.link(outside, self.root / 'hard.txt')
        os.mkfifo(self.root / 'pipe.txt')
        for path in ('../outside.txt', '/etc/passwd.txt', 'nested/../x.txt', 'nested//note.txt',
                     'escape.txt', 'alias/note.txt', 'hard.txt', 'pipe.txt', 'nested'):
            with self.subTest(path=path), self.assertRaises(reader.ProjectReadError):
                self.read(path)

    def test_limits_and_invalid_text(self):
        for name, content in [('invalid.txt', b'\xff'), ('binary.txt', b'hello\0'),
                              ('empty.txt', b'   '), ('large.txt', b'x' * (reader.MAX_FILE_BYTES + 1))]:
            (self.root / name).write_bytes(content)
            with self.subTest(name=name), self.assertRaises(reader.ProjectReadError): self.read(name)
        with self.assertRaises(reader.ProjectReadError): self.read()
        with self.assertRaises(reader.ProjectReadError): self.read(*(['nested/note.txt'] * 4))
        with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt', 'nested/note.txt')
        for i in range(3): (self.root / f'{i}.txt').write_bytes(b'x' * reader.MAX_FILE_BYTES)
        with self.assertRaises(reader.ProjectReadError): self.read('0.txt', '1.txt', '2.txt')

    def test_probe_selects_framework_and_nonframework_python(self):
        probe_file = Path(__file__).resolve().parent / 'project_sandbox_probe.py'
        spec = importlib.util.spec_from_file_location('project_sandbox_probe', probe_file)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        prefix = self.base / 'python'; prefix.mkdir()
        framework = prefix / 'Resources/Python.app/Contents/MacOS/Python'
        framework.parent.mkdir(parents=True)
        framework.write_text('fixture'); framework.chmod(0o700)
        native = prefix / 'python3'; native.write_text('fixture'); native.chmod(0o700)
        with patch.object(probe.sys, 'base_prefix', str(prefix)), \
             patch.object(probe.sysconfig, 'get_config_var', return_value='Python'):
            self.assertEqual(probe.python_runtime(), (prefix.resolve(), framework.resolve()))
        with patch.object(probe.sys, 'base_prefix', str(prefix)), \
             patch.object(probe.sys, '_base_executable', str(native)), \
             patch.object(probe.sysconfig, 'get_config_var', return_value=''):
            self.assertEqual(probe.python_runtime(), (prefix.resolve(), native.resolve()))

    def test_darwin_abi_symbol_selection(self):
        class Function:
            def __call__(self, _fd, pointer):
                data = ctypes.cast(pointer, ctypes.POINTER(reader._StatFS)).contents
                data.mntonname = b'/fixture'
                return 0
        class Library:
            def __init__(self):
                self.names = []
            def __getattr__(self, name):
                self.names.append(name)
                return Function()
        self.assertEqual(ctypes.sizeof(reader._StatFS), 2168)
        self.assertEqual(reader._StatFS.fsid.offset, 48)
        self.assertEqual(reader._StatFS.mntonname.offset, 88)
        for machine, expected in [('arm64', 'fstatfs'), ('x86_64', 'fstatfs$INODE64')]:
            library = Library()
            with self.subTest(machine=machine), patch.object(reader.platform, 'machine', return_value=machine), \
                 patch.object(reader.ctypes, 'CDLL', return_value=library):
                self.assertEqual(reader._mount(self.fd)[1], b'/fixture')
                self.assertEqual(library.names, [expected])
        with patch.object(reader.platform, 'machine', return_value='other'):
            with self.assertRaises(reader.ProjectReadError): reader._mount(self.fd)

    def test_intermediate_directory_swapped_before_open(self):
        nested = self.root / 'nested'
        outside = self.base / 'foreign'; outside.mkdir()
        (outside / 'note.txt').write_text('outside')
        original_open = os.open
        switched = False
        def race(path, flags, *args, **kwargs):
            nonlocal switched
            if path == 'nested' and not switched:
                switched = True
                nested.rename(self.base / 'moved')
                nested.symlink_to(outside, target_is_directory=True)
            return original_open(path, flags, *args, **kwargs)
        with patch.object(reader.os, 'open', side_effect=race):
            with patch.object(reader.os, 'supports_dir_fd', {reader.os.open, reader.os.stat}):
                with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt')
        self.assertTrue(switched)

    def test_intermediate_directory_moved_after_open_is_rejected(self):
        nested = self.root / 'nested'
        outside = self.base / 'foreign'; outside.mkdir()
        (outside / 'note.txt').write_text('outside')
        original_open = os.open
        switched = False
        def race(path, flags, *args, **kwargs):
            nonlocal switched
            if path == 'note.txt' and not switched:
                switched = True
                nested.rename(self.base / 'moved')
                nested.symlink_to(outside, target_is_directory=True)
            return original_open(path, flags, *args, **kwargs)
        with patch.object(reader.os, 'open', side_effect=race):
            with patch.object(reader.os, 'supports_dir_fd', {reader.os.open, reader.os.stat}):
                with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt')
        self.assertTrue(switched)

    def test_reader_closes_owned_descriptors_on_success_and_failure(self):
        original_open, original_dup, original_close = os.open, os.dup, os.close
        opened = set()
        def track_open(*args, **kwargs):
            fd = original_open(*args, **kwargs); opened.add(fd); return fd
        def track_dup(*args, **kwargs):
            fd = original_dup(*args, **kwargs); opened.add(fd); return fd
        def track_close(fd):
            original_close(fd); opened.discard(fd)
        with patch.object(reader.os, 'open', side_effect=track_open), \
             patch.object(reader.os, 'dup', side_effect=track_dup), \
             patch.object(reader.os, 'close', side_effect=track_close):
            with patch.object(reader.os, 'supports_dir_fd', {reader.os.open, reader.os.stat}):
                self.read('nested/note.txt')
                self.assertFalse(opened)
                with self.assertRaises(reader.ProjectReadError): self.read('nested/missing.txt')
                self.assertFalse(opened)
        self.assertTrue(os.fstat(self.fd))

    def test_mount_identity_mismatch_fails_closed(self):
        actual = reader._mount(self.fd)
        with patch.object(reader, '_mount', side_effect=[actual, ('other', b'mount')]):
            with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt')

    def test_file_replaced_by_symlink_before_open(self):
        target = self.root / 'nested' / 'note.txt'
        outside = self.base / 'outside.txt'; outside.write_text('outside')
        real_open = os.open
        switched = False
        def race(path, flags, *args, **kwargs):
            nonlocal switched
            if path == 'note.txt' and not switched:
                switched = True
                target.unlink(); target.symlink_to(outside)
            return real_open(path, flags, *args, **kwargs)
        with patch.object(reader.os, 'open', side_effect=race):
            # Preserve the platform-capability test when os.open is mocked.
            with patch.object(reader.os, 'supports_dir_fd', {reader.os.open, reader.os.stat}):
                with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt')
        self.assertTrue(switched)

    def test_file_replaced_by_fifo_before_open(self):
        target = self.root / 'nested' / 'note.txt'
        real_open = os.open
        switched = False
        def race(path, flags, *args, **kwargs):
            nonlocal switched
            if path == 'note.txt' and not switched:
                switched = True
                target.unlink(); os.mkfifo(target)
            return real_open(path, flags, *args, **kwargs)
        with patch.object(reader.os, 'open', side_effect=race):
            with patch.object(reader.os, 'supports_dir_fd', {reader.os.open, reader.os.stat}):
                with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt')
        self.assertTrue(switched)

    def test_replacement_after_read_is_rejected(self):
        target = self.root / 'nested' / 'note.txt'
        real_read = os.read
        replaced = False
        def race(fd, count):
            nonlocal replaced
            result = real_read(fd, count)
            if result and not replaced:
                replaced = True
                target.rename(self.root / 'nested' / 'old.txt')
                target.write_text('replacement')
            return result
        with patch.object(reader.os, 'read', side_effect=race):
            with self.assertRaises(reader.ProjectReadError): self.read('nested/note.txt')
        self.assertTrue(replaced)


if __name__ == '__main__':
    unittest.main()
