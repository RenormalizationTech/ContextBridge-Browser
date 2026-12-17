"""Native Messaging bridge for a single local CLI conversation."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import queue
import signal
import struct
import sys
import tempfile
import threading

from common import CONTEXT_CAPABILITIES, SessionError
from codex import CodexLoginError, Session, read_rpc
from runtime import chat_root, discover_provider, launch

MAX_MESSAGE = 256 * 1024
_browser_write_lock = threading.Lock()


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return data


def read_message(stream):
    header = read_exact(stream, 4)
    if not header:
        return None
    if len(header) != 4:
        raise SessionError("Incomplete browser message.")
    size = struct.unpack("=I", header)[0]
    if not 0 < size <= MAX_MESSAGE:
        raise SessionError("Browser message exceeds the size limit.")
    payload = read_exact(stream, size)
    if len(payload) != size:
        raise SessionError("Incomplete browser message.")
    message = json.loads(payload)
    if not isinstance(message, dict):
        raise SessionError("Invalid browser message.")
    return message


def send_browser(**message):
    payload = json.dumps(message, ensure_ascii=True).encode("ascii")
    if len(payload) > 1024 * 1024:
        raise SessionError("Codex response exceeded the browser message size limit.")
    with _browser_write_lock:
        sys.stdout.buffer.write(struct.pack("=I", len(payload)) + payload)
        sys.stdout.buffer.flush()


def pump(events, source, read):
    try:
        while (message := read()) is not None:
            events.put((source, message))
    except (ValueError, SessionError):
        events.put((source, SessionError(f"Invalid {source} protocol message.")))
    except OSError:
        pass
    finally:
        events.put((source, None))


def start_reader(events, source, read):
    thread = threading.Thread(target=pump, args=(events, source, read), daemon=True)
    thread.start()
    return thread


def close_process(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def provider_path(args, name):
    configured = getattr(args, name)
    if configured:
        return configured if Path(configured).is_file() and os.access(configured, os.X_OK) else None
    return discover_provider(name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex")
    parser.add_argument("--auth-file")
    parser.add_argument("--extension-id", required=True)
    parser.add_argument("--copilot-sdk-dir")
    parser.add_argument("--copilot-node")
    parser.add_argument("--copilot-gh")
    parser.add_argument("--copilot", help="Path to installed GitHub Copilot CLI")
    parser.add_argument("--claude", help="Path to installed Claude Code")
    parser.add_argument("--agy", help="Path to installed Antigravity")
    parser.add_argument("origin")
    parser.add_argument("browser_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.origin != f"chrome-extension://{args.extension_id}/":
        return 1
    try:
        # Handle the one-shot capability request before starting the provider.
        try:
            first = read_message(sys.stdin.buffer.raw)
        except (ValueError, SessionError):
            raise SessionError("Invalid browser protocol message.") from None
        if first is None:
            return 0
        if first.get("type") == "capabilities":
            capabilities = {"type": "capabilities", **CONTEXT_CAPABILITIES}
            provider = first.get("checkProvider")
            if provider in ("codex", "claude", "agy", "copilot") and not provider_path(args, provider):
                capabilities["diagnostic"] = "cli_not_found"
            send_browser(**capabilities)
            return 0
        if first.get("type") == "hello":
            send_browser(type="capabilities", **CONTEXT_CAPABILITIES)
            try:
                first = read_message(sys.stdin.buffer.raw)
            except (ValueError, SessionError):
                raise SessionError("Invalid browser protocol message.") from None
            if first is None:
                return 0
        elif first.get("type") == "ask":
            # Advertise on this chat connection, including attachment-free chats.
            send_browser(type="capabilities", **CONTEXT_CAPABILITIES)
        if first.get("type") == "select_provider" or (first.get("type") == "models" and "provider" in first):
            provider = first.get("provider")
            providers = {"claude": ("Claude Code", "claude_demo"),
                         "agy": ("Antigravity", "agy_demo"),
                         "copilot": ("Copilot CLI", "copilot_cli")}
            if not isinstance(provider, str) or provider not in providers:
                send_browser(type="error", message="Unsupported provider.")
                return 0
            label, module = providers[provider]
            executable = provider_path(args, provider)
            if not executable:
                send_browser(type="error", diagnostic="cli_not_found", message=f"{label} CLI not found.")
                return 0
            import_module(module).run(first, lambda: read_message(sys.stdin.buffer.raw), send_browser,
                                      executable, output_fd=sys.stdout.fileno())
            return 0
        codex = provider_path(args, "codex")
        if not codex:
            send_browser(type="error", diagnostic="cli_not_found", message="Codex CLI not found.")
            return 0
        if args.auth_file and not Path(args.auth_file).is_file():
            raise CodexLoginError()
        with tempfile.TemporaryDirectory(prefix="contextbridge-browser-", dir=chat_root()) as scratch:
            process, work = launch(Path(scratch).resolve(), codex, args.auth_file)
            codex_reader = None
            try:
                events = queue.Queue()
                events.put(("browser", first))
                # The one-shot catalog can return while the browser's pipe is
                # still open. Read raw so a blocked reader holds no buffer lock.
                start_reader(events, "browser", lambda: read_message(sys.stdin.buffer.raw))
                codex_reader = start_reader(events, "codex", lambda: read_rpc(process.stdout))
                Session(process, work, events, send_browser).run()
            finally:
                close_process(process)
                if codex_reader is not None:
                    codex_reader.join()
    except CodexLoginError as error:
        send_browser(type="error", diagnostic="login_failed", message=str(error))
        return 1
    except SessionError as error:
        send_browser(type="error", message=str(error))
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        send_browser(type="error", message="The Codex helper could not start or received an invalid response.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
