"""Register the unpacked demo's Native Messaging host for Chrome and Edge."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import sys
import tempfile

from runtime import HOST_NAME

HELPER_FILES = (
    'host.py', 'codex.py', 'common.py', 'runtime.py', 'copilot_demo.py', 'copilot_output.py', 'claude_demo.py', 'agy_demo.py',
    'experimental/copilot_native.py', 'experimental/sdk_supervisor.py', 'experimental/sdk_group.py',
    'experimental/claude_stream.py', 'experimental/claude_sandbox.py', 'experimental/claude_group.py',
    'experimental/claude_real_candidate.py', 'experimental/claude_request_fixture.py',
    'experimental/copilot_acp.py',
    'experimental/sdk_bridge/bridge.mjs',
)


def owned_directory(path):
    """Require an owner-controlled directory, never a symlink at this level."""
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o022):
        raise ValueError('Helper installation directory is not owner-controlled.')


def install_helper_copy(source, app_support):
    """Create a new snapshot without touching earlier installs or the launcher."""
    if source.is_symlink() or not source.is_dir():
        raise ValueError('Helper source directory is unavailable or a symlink.')
    app_support.mkdir(mode=0o700, parents=True, exist_ok=True)
    owner = app_support / 'ContextBridge Browser'
    owned_directory(owner)
    releases = owner / 'helper-releases'
    owned_directory(releases)
    # Validate the complete fixed source list before creating a release.
    for relative in HELPER_FILES:
        path = source / relative
        if path.is_symlink() or not path.is_file():
            raise ValueError('A required helper source file is unavailable or a symlink.')
        parent = path.parent
        while parent != source:
            if parent.is_symlink():
                raise ValueError('A helper source directory is a symlink.')
            parent = parent.parent
    release = Path(tempfile.mkdtemp(prefix='release-', dir=releases))
    # If copying fails, leave this private incomplete snapshot for inspection;
    # never remove a snapshot that might have been referenced by a launcher.
    for relative in HELPER_FILES:
        dest = release / relative
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(source / relative, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as src:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                raise ValueError('A helper source is not a regular file.')
            with dest.open('xb') as target:
                shutil.copyfileobj(src, target)
        dest.chmod(0o600)
    return release / 'host.py'


def native_executable(path):
    if not path or not os.access(path, os.X_OK):
        return False
    # Thin and universal Mach-O headers. A script wrapper would need to launch
    # its interpreter, which the helper's sandbox blocks.
    with open(path, "rb") as file:
        magic = file.read(4).hex()
    return magic in {"feedface", "cefaedfe", "feedfacf", "cffaedfe",
                     "cafebabe", "bebafeca", "cafebabf", "bfbafeca"}


def write_file(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
            file.close()
            temporary.chmod(mode)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default=shutil.which("codex"), help="Native Codex executable")
    default_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    parser.add_argument("--auth-file", type=Path, default=default_home / "auth.json")
    parser.add_argument("--copilot-sdk-dir", help="Opt in to the pinned experimental Copilot SDK")
    parser.add_argument("--copilot-node", help="Absolute trusted Node executable")
    parser.add_argument("--copilot-gh", help="Absolute trusted gh executable")
    parser.add_argument("--claude", help="Opt in to experimental Claude Code using an absolute native executable")
    parser.add_argument("--agy", help="Opt in to experimental Antigravity using an absolute native executable")
    parser.add_argument("--install-helper-copy", action="store_true",
                        help="Install a private helper snapshot under Application Support")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("The demo helper requires macOS.")
    try:
        executable_ok = native_executable(args.codex)
    except OSError:
        executable_ok = False
    if not executable_ok:
        parser.error("Supply a standalone macOS Codex binary with --codex.")
    if not args.auth_file.is_file():
        parser.error("A file-backed Codex CLI login is required. See README.md.")
    if args.claude:
        try: claude_ok = Path(args.claude).is_absolute() and native_executable(args.claude)
        except OSError: claude_ok = False
        if not claude_ok: parser.error("Claude requires an absolute standalone macOS executable.")
    if args.agy:
        try: agy_ok = Path(args.agy).is_absolute() and native_executable(args.agy)
        except OSError: agy_ok = False
        if not agy_ok: parser.error("Antigravity requires an absolute standalone macOS executable.")
    copilot = (args.copilot_sdk_dir, args.copilot_node, args.copilot_gh)
    if any(copilot):
        from copilot_demo import valid_configuration
        if not all(copilot) or not valid_configuration(*copilot):
            parser.error("Copilot requires macOS arm64 and absolute paths to the pinned SDK, Node and gh.")
    root = Path(__file__).resolve().parent.parent
    extension = json.loads((root / "extension/manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(base64.b64decode(extension["key"])).hexdigest()[:32]
    extension_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))

    app_support = Path.home() / "Library/Application Support"
    launcher = app_support / "ContextBridge Browser" / "native-host"
    helper = root / "native/host.py"
    if args.install_helper_copy:
        try:
            helper = install_helper_copy(root / 'native', app_support)
        except (OSError, ValueError) as error:
            parser.error(f"Could not install helper snapshot: {error}")
    command = [sys.executable, "-B", str(helper),
               "--codex", str(Path(args.codex).absolute()),
               "--auth-file", str(args.auth_file.absolute()), "--extension-id", extension_id]
    if all(copilot):
        command.extend(["--copilot-sdk-dir", args.copilot_sdk_dir,
                        "--copilot-node", args.copilot_node, "--copilot-gh", args.copilot_gh])
    if args.claude:command.extend(["--claude",args.claude])
    if args.agy:command.extend(["--agy",args.agy])
    write_file(launcher, '#!/bin/sh\nexec ' + shlex.join(command) + ' "$@"\n', 0o700)
    manifest = json.dumps({
        "name": HOST_NAME,
        "description": "ContextBridge Browser Codex helper",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id}/"],
    }, indent=2) + "\n"
    for browser in ("Google/Chrome", "Microsoft Edge"):
        path = app_support / browser / "NativeMessagingHosts" / f"{HOST_NAME}.json"
        write_file(path, manifest, 0o600)
        print(f"Registered {browser}: {path}")
    print(f"Expected unpacked extension ID: {extension_id}")


if __name__ == "__main__":
    main()
