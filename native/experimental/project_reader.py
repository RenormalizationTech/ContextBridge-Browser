"""Experimental macOS descriptor-relative project reader; not a sandbox."""
import ctypes
import os
import platform
import re
import stat
import sys

MAX_FILES = 3
MAX_FILE_BYTES = 16 * 1024
MAX_TOTAL_BYTES = 32 * 1024
MAX_COMPONENTS = 16
EXTENSIONS = ('.txt', '.md', '.markdown', '.csv', '.tsv', '.json', '.tex')
BAD_CONTROLS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')


class ProjectReadError(Exception):
    pass


class _StatFS(ctypes.Structure):
    # Darwin's struct statfs from <sys/mount.h>.
    _fields_ = [('bsize', ctypes.c_uint32), ('iosize', ctypes.c_int32),
                ('blocks', ctypes.c_uint64), ('bfree', ctypes.c_uint64),
                ('bavail', ctypes.c_uint64), ('files', ctypes.c_uint64),
                ('ffree', ctypes.c_uint64), ('fsid', ctypes.c_int32 * 2),
                ('owner', ctypes.c_uint32), ('type', ctypes.c_uint32),
                ('flags', ctypes.c_uint32), ('subtype', ctypes.c_uint32),
                ('fstypename', ctypes.c_char * 16), ('mntonname', ctypes.c_char * 1024),
                ('mntfromname', ctypes.c_char * 1024), ('flags_ext', ctypes.c_uint32),
                ('reserved', ctypes.c_uint32 * 7)]


def _mount(fd):
    if sys.platform != 'darwin':
        raise ProjectReadError('Mount identity is unavailable on this platform.')
    libc = ctypes.CDLL(None, use_errno=True)
    machine = platform.machine()
    if machine == 'arm64':
        symbol = 'fstatfs'
    elif machine == 'x86_64':
        symbol = 'fstatfs$INODE64'
    else:
        raise ProjectReadError('Mount identity is unavailable on this architecture.')
    try:
        fstatfs = getattr(libc, symbol)
    except AttributeError:
        raise ProjectReadError('Mount identity is unavailable on this platform.') from None
    fstatfs.argtypes = [ctypes.c_int, ctypes.POINTER(_StatFS)]
    fstatfs.restype = ctypes.c_int
    data = _StatFS()
    if fstatfs(fd, ctypes.byref(data)) != 0 or not data.mntonname:
        raise ProjectReadError('Could not verify mount identity.')
    return (tuple(data.fsid), bytes(data.mntonname))


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _components(path):
    if not isinstance(path, str) or not path or len(path) > 1024 or path.startswith('/') or '\\' in path or BAD_CONTROLS.search(path):
        raise ProjectReadError('Invalid relative path.')
    parts = path.split('/')
    if len(parts) > MAX_COMPONENTS or any(not part or part in ('.', '..') or len(part.encode('utf-8')) > 255 for part in parts):
        raise ProjectReadError('Invalid relative path.')
    if not parts[-1].lower().endswith(EXTENSIONS):
        raise ProjectReadError('Unsupported file type.')
    return parts


def _open_path(root, parts, root_dev, mount):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    current = os.dup(root)
    chain = []
    try:
        for index, part in enumerate(parts):
            is_directory = index < len(parts) - 1
            before = os.stat(part, dir_fd=current, follow_symlinks=False)
            if (not stat.S_ISDIR(before.st_mode) if is_directory else not stat.S_ISREG(before.st_mode)):
                raise ProjectReadError('Unsupported file or directory.')
            if before.st_dev != root_dev or (not is_directory and before.st_nlink != 1):
                raise ProjectReadError('File crosses a boundary or has multiple links.')
            child = os.open(part, flags | (os.O_DIRECTORY if is_directory else 0), dir_fd=current)
            try:
                after = os.fstat(child)
                if _identity(before) != _identity(after) or _mount(child) != mount:
                    raise ProjectReadError('File changed or crossed a mount boundary.')
                chain.append((part, _identity(after)))
            except BaseException:
                os.close(child)
                raise
            os.close(current)
            current = child
        return current, chain
    except BaseException:
        os.close(current)
        raise


def read_files(root_fd, paths):
    """Read explicit relative paths from an already-open directory descriptor.

    Returns no content if any path is invalid or changes. Caller retains root_fd.
    """
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= MAX_FILES:
        raise ProjectReadError('Select one to three files.')
    try:
        if not all(hasattr(os, name) for name in ('O_NOFOLLOW', 'O_DIRECTORY', 'O_NONBLOCK', 'O_CLOEXEC')) or os.open not in os.supports_dir_fd or os.stat not in os.supports_dir_fd or os.stat not in os.supports_follow_symlinks:
            raise ProjectReadError('Required descriptor protections are unavailable.')
        parts_list = [_components(path) for path in paths]
        if len(set(paths)) != len(paths):
            raise ProjectReadError('Duplicate file path.')
        root_info = os.fstat(root_fd)
        if not stat.S_ISDIR(root_info.st_mode):
            raise ProjectReadError('Root must be an open directory.')
        mount = _mount(root_fd)
        results = []
        total = 0
        for path, parts in zip(paths, parts_list):
            fd, chain = _open_path(root_fd, parts, root_info.st_dev, mount)
            try:
                before = os.fstat(fd)
                if before.st_size > MAX_FILE_BYTES:
                    raise ProjectReadError('File exceeds size limit.')
                data = bytearray()
                while len(data) <= MAX_FILE_BYTES:
                    chunk = os.read(fd, min(4096, MAX_FILE_BYTES + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) > MAX_FILE_BYTES or _identity(os.fstat(fd)) != _identity(before):
                    raise ProjectReadError('File changed or exceeds size limit.')
                check, new_chain = _open_path(root_fd, parts, root_info.st_dev, mount)
                os.close(check)
                if chain != new_chain or _mount(root_fd) != mount:
                    raise ProjectReadError('File or directory changed.')
            finally:
                os.close(fd)
            total += len(data)
            if total > MAX_TOTAL_BYTES:
                raise ProjectReadError('Total size limit exceeded.')
            try:
                text = data.decode('utf-8')
            except UnicodeDecodeError:
                raise ProjectReadError('File must be UTF-8.') from None
            if not text.strip() or BAD_CONTROLS.search(text):
                raise ProjectReadError('File must contain text without binary controls.')
            results.append({'path': path, 'text': text})
        return results
    except (OSError, ValueError, UnicodeError, TypeError):
        raise ProjectReadError('Could not safely read project file.') from None
