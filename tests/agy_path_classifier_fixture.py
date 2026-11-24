"""Lexical path-hint classifier; returns fixed labels without filesystem access."""
import posixpath
import re

_PATH = re.compile(r'''\b(?:open|read|write|stat|lstat|access|mkdir|chdir|unlink|rename)\s+(?:"(/[^"\n]+)"|'(/[^'\n]+)'|(/[^\s:]+))''', re.IGNORECASE)
_PROCESS = re.compile(r'\b(?:fork|vfork|posix_spawn|spawn|execve|execvp|exec)\b', re.IGNORECASE)
_SYSTEM = ('/System', '/usr', '/bin', '/sbin', '/Library')


def _valid(path):
    return isinstance(path, str) and path.startswith('/') and path != '/' and posixpath.normpath(path) == path


def _under(path, root):
    return path == root or path.startswith(root + '/')


def classify_permission_hint(message, *, installation, config, scratch):
    """Return fixed labels only; all roots must be explicit lexical absolute paths."""
    roots = (installation, config, scratch)
    if not all(_valid(root) for root in roots):
        raise ValueError('invalid classification roots')
    if not isinstance(message, str) or len(message) > 8192:
        return 'other_operation'
    hints = set()
    if _PROCESS.search(message):
        hints.add('fork_exec_candidate')
    for match in _PATH.finditer(message):
        path = next(value for value in match.groups() if value is not None)
        if not _valid(path):
            continue
        families = set()
        for label, root in (('executable_installation', installation), ('agy_config', config), ('scratch', scratch)):
            if _under(path, root):
                families.add(label)
        if any(_under(path, root) for root in _SYSTEM):
            families.add('system_runtime')
        hints.update(families or {'other_path'})
    if len(hints) > 1:
        return 'ambiguous'
    return next(iter(hints), 'other_operation')
