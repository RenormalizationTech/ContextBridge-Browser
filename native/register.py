"""Manage the ContextBridge Native Messaging host for Chrome and Edge."""

import argparse
import base64
import filecmp
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import sys
import tempfile

from runtime import HOST_NAME, discover_provider, native_executable

PROVIDERS = {"codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "copilot": "GitHub Copilot"}
BROWSERS = ("Google/Chrome", "Microsoft Edge")

HELPER_FILES = (
    'host.py', 'codex.py', 'common.py', 'runtime.py', 'copilot_cli.py', 'copilot_output.py', 'claude_demo.py', 'agy_demo.py',
    'experimental/sdk_group.py',
    'experimental/claude_stream.py', 'experimental/claude_group.py',
    'experimental/copilot_acp.py',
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


def check_path(home, path):
    """Never traverse links in a registration or removal path."""
    current = home
    for part in path.relative_to(home).parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"Refusing symbolic link: {current}")


def previous_launcher(launcher, extension_id):
    """Read only fixed arguments from our generated launcher, without executing it."""
    if not launcher.exists():
        return None, {}, ""
    if not launcher.is_file():
        raise ValueError(f"Unexpected launcher: {launcher}")
    words = shlex.split(launcher.read_text())
    if (len(words) < 10 or words[:2] != ['#!/bin/sh', 'export'] or not words[2].startswith('PATH=')
            or words[3] != 'exec' or words[5] != '-B' or Path(words[6]).name != 'host.py'
            or words[7:9] != ['--extension-id', extension_id] or words[-1] != '$@'):
        raise ValueError(f"Unrecognized launcher. Check {launcher} before proceeding.")
    flags = words[9:-1]
    allowed = {'--' + name for name in PROVIDERS} | {'--auth-file'}
    if len(flags) % 2 or not set(flags[::2]) <= allowed:
        raise ValueError("Unrecognized helper options.")
    return Path(words[6]), dict(zip(flags[::2], flags[1::2])), words[2][5:]


def provider_options(args, saved):
    options = {} if args.reset_options else saved.copy()
    found = set()
    for name, label in PROVIDERS.items():
        flag = '--' + name
        explicit = getattr(args, name)
        if explicit is not None:
            options[flag] = explicit
        if flag in options:
            path = options[flag]
            if not Path(path).is_absolute() or not native_executable(path):
                if explicit is not None:
                    raise ValueError(f"{label} requires an absolute standalone macOS executable.")
                print(f"  {label} — saved path unavailable, checking installed locations")
                del options[flag]
        if flag not in options:
            path = discover_provider(name)
        if path:
            found.add(name)
            print(f"  {label} — found")
        elif shutil.which(name):
            print(f"  {label} — found a wrapper or unsupported executable")
        else:
            print(f"  {label} — not found")
    if not found:
        raise ValueError("No supported CLI found. Install a standalone macOS CLI, sign in and retry.")
    if args.auth_file is not None:
        options['--auth-file'] = str(args.auth_file.absolute())
    if '--auth-file' in options and ('codex' not in found or not Path(options['--auth-file']).is_file()):
        raise ValueError("Codex or its login file is unavailable. Check --auth-file or use --reset-options.")
    return [word for pair in options.items() for word in pair]


def snapshot_files(release):
    """Only recognize private snapshots with exactly the helper's file layout."""
    owned_directory(release)
    contents = set(release.rglob('*'))
    for path in contents:
        if path.is_symlink():
            raise ValueError(f"Refusing symbolic link: {path}")
    files = [release / name for name in HELPER_FILES]
    if (contents == set(files) | {release / 'experimental'}
            and all(path.is_file() for path in files)):
        return files
    return []


def same_snapshot(source, previous, releases):
    if not previous or previous.parent.parent != releases or not previous.parent.name.startswith('release-'):
        return False
    if not previous.parent.is_dir():
        return False
    return bool(snapshot_files(previous.parent)) and all(
        filecmp.cmp(source / name, previous.parent / name, shallow=False) for name in HELPER_FILES)


def uninstall(launcher, manifests, releases):
    # Check every candidate before unlinking anything. Unknown files stay put.
    snapshots = {}
    if releases.exists():
        owned_directory(releases)
        for release in releases.glob('release-*'):
            if release.is_symlink():
                raise ValueError(f"Refusing symbolic link: {release}")
            if release.is_dir():
                snapshots[release] = snapshot_files(release)
    for manifest in manifests:
        manifest.unlink(missing_ok=True)
    launcher.unlink(missing_ok=True)
    for release, files in snapshots.items():
        if not files:
            print(f"Kept unrecognized snapshot: {release}")
            continue
        for path in files:
            path.unlink()
        (release / 'experimental').rmdir()
        release.rmdir()
    for directory in (releases, launcher.parent):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    print("Helper unregistered. Remove the extension separately in Chrome or Edge.")
    print("Your CLI installations, sign-ins and browser profiles were left in place.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name, label in PROVIDERS.items():
        parser.add_argument('--' + name, help=f"Absolute path to the {label} executable")
    parser.add_argument("--auth-file", type=Path, help="Existing file-backed Codex login")
    parser.add_argument("--reset-options", action="store_true", help="Forget saved CLI and login file paths")
    parser.add_argument("--install-helper-copy", action="store_true", help="Install a private helper snapshot")
    parser.add_argument("--uninstall", action="store_true", help="Remove this user's helper registration and snapshots")
    args = parser.parse_args()
    if sys.platform != "darwin" or sys.version_info < (3, 9):
        parser.error("ContextBridge requires macOS and Python 3.9 or later.")
    if args.uninstall and any(value for key, value in vars(args).items() if key != 'uninstall'):
        parser.error("Use --uninstall by itself.")

    root = Path(__file__).resolve().parent.parent
    extension = json.loads((root / "extension/manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(base64.b64decode(extension["key"])).hexdigest()[:32]
    extension_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
    home = Path.home()
    support = home / "Library/Application Support"
    owner = support / "ContextBridge Browser"
    launcher = owner / "native-host"
    releases = owner / "helper-releases"
    manifests = [support / browser / "NativeMessagingHosts" / f"{HOST_NAME}.json" for browser in BROWSERS]
    manifest = {
        "name": HOST_NAME,
        "description": "ContextBridge Browser CLI helper",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id}/"],
    }
    try:
        for path in [launcher, releases, *manifests]:
            check_path(home, path)
        if owner.exists():
            owned_directory(owner)
        for path in manifests:
            if not path.exists():
                continue
            current = json.loads(path.read_text()) if path.is_file() else None
            if not isinstance(current, dict) or any(current.get(k) != manifest[k]
                    for k in ("name", "type", "path", "allowed_origins")):
                raise ValueError(f"Unrecognized browser registration. Check {path} before proceeding.")
        previous, saved, previous_path = previous_launcher(launcher, extension_id)
        if args.uninstall:
            uninstall(launcher, manifests, releases)
            return
        # Finder may have a shorter PATH than the Terminal used for initial setup.
        if args.install_helper_copy and previous_path and not args.reset_options:
            paths = os.get_exec_path() + previous_path.split(os.pathsep)
            os.environ["PATH"] = os.pathsep.join(dict.fromkeys(p for p in paths if os.path.isabs(p)))
        print("Checking installed agents")
        options = provider_options(args, saved)
        helper = root / 'native/host.py'
        if args.install_helper_copy:
            helper = (previous if same_snapshot(root / 'native', previous, releases)
                      else install_helper_copy(root / 'native', support))
    except (OSError, ValueError) as error:
        parser.error(str(error))

    command = [sys.executable, "-B", str(helper), "--extension-id", extension_id, *options]
    path = shlex.quote(os.environ.get('PATH') or os.defpath)
    write_file(launcher, f'#!/bin/sh\nexport PATH={path}\nexec ' + shlex.join(command) + ' "$@"\n', 0o700)
    for browser, path in zip(BROWSERS, manifests):
        write_file(path, json.dumps(manifest, indent=2) + "\n", 0o600)
        print(f"Registered {browser}")
    print("Sign in to your CLI in Terminal and choose it in the panel header. Setup does not test login.")
    print(f"Load or reload this extension folder: {root / 'extension'}")


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        sys.exit(f"Could not update the helper: {error}")
