"""Register the unpacked demo's Native Messaging host for Chrome and Edge."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

from runtime import HOST_NAME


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
    root = Path(__file__).resolve().parent.parent
    extension = json.loads((root / "extension/manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(base64.b64decode(extension["key"])).hexdigest()[:32]
    extension_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))

    app_support = Path.home() / "Library/Application Support"
    launcher = app_support / "ContextBridge Browser" / "native-host"
    command = [sys.executable, "-B", str(root / "native/host.py"),
               "--codex", str(Path(args.codex).absolute()),
               "--auth-file", str(args.auth_file.absolute()), "--extension-id", extension_id]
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
