"""Set up native chat sessions and the legacy file-backed Codex runtime."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

HOST_NAME = "com.contextbridge.browser"
SYSTEM_READ_ROOTS = (
    "/System/Library", "/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld",
    "/usr/lib", "/usr/share", "/private/etc/ssl", "/private/var/db/timezone",
)
SYSTEM_READ_FILES = ("/dev/null", "/dev/urandom", "/private/etc/hosts",
                     "/private/etc/localtime", "/private/var/run/resolv.conf")
# Darwin's unistd.h defines this value. Python does not expose its name.
DARWIN_USER_TEMP_DIR = 65537


def native_executable(path):
    if not path or not Path(path).is_file() or not os.access(path, os.X_OK):
        return False
    # Thin and universal Mach-O headers, as used by the standalone macOS CLIs.
    with open(path, "rb") as file:
        return file.read(4).hex() in {"feedface", "cefaedfe", "feedfacf", "cffaedfe",
                                     "cafebabe", "bebafeca", "cafebabf", "bfbafeca"}


def discover_provider(name):
    directories = [Path(item) for item in os.get_exec_path()]
    directories.extend((Path.home() / '.local/bin', Path('/opt/homebrew/bin'), Path('/usr/local/bin')))
    for directory in dict.fromkeys(directories):
        if not directory.is_absolute():
            continue
        executable = directory / name
        try:
            if native_executable(executable):
                return str(executable)
        except OSError:
            continue
    return None


def session_root():
    """Use a private root in the current user's temporary directory."""
    temp = Path(tempfile.gettempdir()).resolve(strict=True)
    if not privately_owned(temp) and sys.platform == "darwin":
        try:
            location = os.confstr(DARWIN_USER_TEMP_DIR)
        except OSError:
            location = None
        if location:
            temp = Path(location).resolve(strict=True)
    if not privately_owned(temp):
        shared = Path('/tmp').resolve(strict=True)
        info = shared.stat()
        if info.st_uid != 0 or not info.st_mode & stat.S_ISVTX:
            raise OSError("ContextBridge requires a protected temporary directory.")
        temp = private_directory(shared / f'contextbridge-{os.geteuid()}')
    return private_directory(temp / ".ContextBridge")


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise OSError("ContextBridge temporary root must be a private directory.")
    return path


def privately_owned(path):
    info = path.stat()
    return stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not stat.S_IMODE(info.st_mode) & 0o022


def chat_root():
    return private_directory(Path.home().resolve(strict=True) / ".ContextBridge_temp")


def chat_environment(scratch):
    """Keep the native CLI environment and use private scratch for temporary files."""
    return {**os.environ, "TMPDIR": str(scratch), "NO_COLOR": "1"}


def sandbox_profile(scratch, executable, auth_file=None):
    def rule(kind, match, path):
        return f"({kind} ({match} {json.dumps(str(path), ensure_ascii=False)}))"

    read_rules = [
        rule("allow file-read*", "subpath", path) for path in (*SYSTEM_READ_ROOTS, scratch)
    ]
    read_rules.extend(
        rule("allow file-read*", "literal", path)
        for path in (*SYSTEM_READ_FILES, executable, *((auth_file,) if auth_file else ()))
    )
    return "\n".join([
        "(version 1)",
        "(allow default)",
        "(deny file-read*)",
        "(allow file-read-metadata)",
        "(deny file-write*)",
        "(deny process-exec)",
        "(deny process-fork)",
        '(allow file-read* (path-ancestors "/System/Cryptexes/OS/System/Library/dyld"'
        ' "/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld") (literal "/"))',
        rule("allow process-exec", "literal", executable),
        rule("allow file-write*", "subpath", scratch),
        rule("allow file-write-data", "literal", "/dev/null"),
        *read_rules,
    ])


def scratch_sandbox_profile(scratch, executable):
    return sandbox_profile(scratch, executable) + '\n(deny mach-lookup)\n'


def prepare(scratch, codex, auth_file):
    codex = Path(codex).resolve(strict=True)
    auth_file = Path(auth_file).resolve(strict=True)
    if not codex.is_file() or not os.access(codex, os.X_OK) or not auth_file.is_file():
        raise ValueError("Codex executable or file-backed CLI login is unavailable.")

    home = scratch / "home"
    work = scratch / "work"
    codex_home = home / ".codex"
    codex_home.mkdir(parents=True)
    work.mkdir()
    (codex_home / "auth.json").symlink_to(auth_file)
    (codex_home / "config.toml").write_text(
        '''cli_auth_credentials_store = "file"
forced_login_method = "chatgpt"
web_search = "disabled"

[features]
shell_tool = false
unified_exec = false
shell_snapshot = false
plugins = false
remote_plugin = false
hooks = false
apps = false
browser_use = false
browser_use_external = false
in_app_browser = false
code_mode = false
skill_mcp_dependency_install = false
''',
        encoding="utf-8",
    )
    env = {
        "HOME": str(home),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch),
        "PATH": "/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
    }
    args = [
        "/usr/bin/sandbox-exec", "-p", sandbox_profile(scratch, codex, auth_file),
        str(codex), "app-server", "--stdio", "--strict-config",
    ]
    return args, env, work


def launch(scratch, codex, auth_file):
    if auth_file:
        args, env, work = prepare(scratch, codex, auth_file)
    else:
        executable = Path(codex).resolve(strict=True)
        work = scratch
        env = chat_environment(scratch)
        args = [str(executable), 'app-server', '--stdio', '-c', 'web_search="disabled"']
        for feature in ('shell_tool', 'unified_exec', 'shell_snapshot', 'plugins', 'remote_plugin',
                        'hooks', 'apps', 'browser_use', 'browser_use_external', 'in_app_browser',
                        'code_mode', 'skill_mcp_dependency_install'):
            args.extend(['-c', f'features.{feature}=false'])
    process = subprocess.Popen(
        args, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8", start_new_session=True,
    )
    return process, work
