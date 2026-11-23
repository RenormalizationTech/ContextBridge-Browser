"""Start Codex with a clean configuration and macOS filesystem confinement."""

import json
import os
from pathlib import Path
import subprocess

HOST_NAME = "com.contextbridge.browser"
SYSTEM_READ_ROOTS = (
    "/System/Library", "/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld",
    "/usr/lib", "/usr/share", "/private/etc/ssl", "/private/var/db/timezone",
)
SYSTEM_READ_FILES = ("/dev/null", "/dev/urandom", "/private/etc/hosts",
                     "/private/etc/localtime", "/private/var/run/resolv.conf")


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
    args, env, work = prepare(scratch, codex, auth_file)
    process = subprocess.Popen(
        args, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8", start_new_session=True,
    )
    return process, work
