"""Experimental Claude Ask profile; not a complete isolation boundary."""
import json
from pathlib import Path

from runtime import sandbox_profile


def candidate_profile(scratch, executable, home, shell, security, *, network):
    """Build rules from already-resolved trusted paths, with no filesystem IO."""
    paths = (scratch, executable, home, shell, security)
    if type(network) is not bool or not all(isinstance(p, Path) and p.is_absolute() for p in paths):
        raise ValueError('Invalid candidate profile paths.')
    if home == Path('/') or scratch == Path('/') or home == scratch or home in scratch.parents:
        raise ValueError('Invalid candidate scratch location.')
    project = home / 'Documents/ContextBridge'
    if executable == project or project in executable.parents:
        raise ValueError('Invalid candidate executable location.')
    quote = lambda path: json.dumps(str(path), ensure_ascii=False)
    profile = sandbox_profile(scratch, executable) + '\n(allow file-read*)\n(allow process-fork)\n'
    if not network:
        profile += '(deny network*)\n'
    for path in (home / '.claude.json', home / '.claude/settings.json', home / 'Library/Keychains/login.keychain-db'):
        profile += '(allow file-read* (literal ' + quote(path) + '))\n'
    # On the tested macOS release /bin/sh execs /bin/bash during startup.
    # This makes the shell capability effective; it is not a hook restriction.
    for path in {Path('/bin/sh'), Path('/bin/bash'), Path('/usr/bin/security'), shell, security}:
        profile += '(allow file-read* (literal ' + quote(path) + '))\n'
        profile += '(allow process-exec (literal ' + quote(path) + '))\n'
    profile += '(deny file-read* (subpath ' + quote(project) + '))\n'
    profile += '(deny file-write* (subpath ' + quote(project) + '))\n'
    return profile
