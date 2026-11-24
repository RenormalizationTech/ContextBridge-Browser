"""Prepared status-only diagnostic. Read CLAUDE_KEYCHAIN_STATUS_PROBE.md first.

This deliberately grants the CLI direct read access to a sensitive Keychain
database. It is not approved for execution by its presence in the repository.
"""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
from runtime import sandbox_profile
from experimental.claude_sandbox import candidate_profile

MAX_OUTPUT = 64 * 1024


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--run-status', action='store_true')
    result.add_argument('--allow-keychain-db-read', action='store_true')
    result.add_argument('--general-mach-lookup', action='store_true')
    result.add_argument('--candidate-network', action='store_true')
    result.add_argument('--normal-baseline', action='store_true')
    result.add_argument('--safe-details', action='store_true')
    result.add_argument('--claude')
    return result


def profile_for(scratch, executable, home, helper_paths, resolved_project=None, *, general_mach=False):
    """Construct a candidate profile; caller must supply controlled paths."""
    quote = lambda path: json.dumps(str(path), ensure_ascii=False)
    profile = sandbox_profile(scratch, executable)
    profile += '\n(deny network*)\n(allow process-fork)\n'
    if not general_mach:
        profile += '(deny mach-lookup)\n(allow mach-lookup (global-name "com.apple.securityd.xpc") (global-name "com.apple.cfprefsd.daemon"))\n'
    for path in (home / '.claude.json', home / '.claude/settings.json',
                 home / 'Library/Keychains/login.keychain-db'):
        profile += '(allow file-read* (literal ' + quote(path) + '))\n'
    for path in helper_paths:
        profile += '(allow file-read* (literal ' + quote(path) + '))\n'
        profile += '(allow process-exec (literal ' + quote(path) + '))\n'
    for path in {home / 'Documents/ContextBridge', resolved_project or home / 'Documents/ContextBridge'}:
        profile += '(deny file-read* (subpath ' + quote(path) + '))\n'
    return profile


def classify(raw):
    """Return one fixed label; ignore all account and credential fields."""
    if len(raw) > MAX_OUTPUT:
        return 'output_limit'
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return 'unknown'
    logged_in = value.get('loggedIn') if isinstance(value, dict) else None
    return 'logged_in' if logged_in is True else 'not_logged_in' if logged_in is False else 'unknown'


def classify_details(raw):
    """Classify only fixed status fields; discard all other JSON values."""
    status = classify(raw)
    try:
        value = json.loads(raw) if len(raw) <= MAX_OUTPUT else {}
    except (ValueError, UnicodeError):
        value = {}
    if not isinstance(value, dict): value = {}
    def safe(key, values):
        v = value.get(key)
        return v if isinstance(v, str) and v in values else 'unknown'
    method = safe('authMethod', {'none','claude.ai','oauth_token','api_key','api_key_helper','third_party'})
    provider = safe('apiProvider', {'firstParty','bedrock','vertex','foundry'})
    subscription = safe('subscriptionType', {'free','pro','max','ultra','team','enterprise'})
    return status, method, provider, subscription


def cleanup(root, process):
    verified = process is None
    if process is not None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=3)
            verified = True
        except (OSError, subprocess.TimeoutExpired):
            verified = False
        if process.stdout is not None:
            try: process.stdout.close()
            except OSError: pass
    if not verified:
        print('cleanup: unverified; fixture retained at', root)
        return
    try:
        shutil.rmtree(root)
        print('cleanup: owned_group_and_scratch_removed; escaped_descendants_unverified')
    except OSError:
        print('cleanup: scratch_removal_failed; fixture path', root)


def main(argv=None):
    args = parser().parse_args(argv)
    if not args.run_status or not args.allow_keychain_db_read or not args.claude or not Path(args.claude).is_absolute():
        parser().error('requires --run-status, --allow-keychain-db-read and an absolute --claude path')
    if args.normal_baseline and (args.candidate_network or args.general_mach_lookup):
        parser().error('baseline cannot be combined with sandbox options')
    if args.candidate_network and args.general_mach_lookup:
        parser().error('candidate already permits general Mach lookup')
    if sys.platform != 'darwin':
        parser().error('requires macOS')
    try:
        executable = Path(args.claude).resolve(strict=True)
        excluded_project = (Path.home() / 'Documents/ContextBridge').resolve()
        if (executable == excluded_project or excluded_project in executable.parents or
                not executable.is_file() or not os.access(executable, os.X_OK)):
            raise ValueError()
        helpers = {path for original in (Path('/bin/sh'), Path('/usr/bin/security'))
                   for path in (original, original.resolve(strict=True))}
        root = Path(tempfile.mkdtemp(prefix='claude-keychain-status-', dir='/private/tmp')).resolve()
    except (OSError, ValueError):
        print('diagnostic: setup_unavailable')
        return 1
    process = None
    try:
        scratch = root / 'scratch'; scratch.mkdir(mode=0o700)
        home = Path.home()
        if args.normal_baseline:
            env = dict(os.environ); env['TMPDIR'] = str(scratch)
        else:
            env = {'HOME':str(home), 'TMPDIR':str(scratch), 'PATH':'/usr/bin:/bin', 'LANG':'C', 'NO_COLOR':'1'}
            if args.candidate_network: env['CLAUDE_CODE_TMPDIR'] = str(scratch)
            for key in ('USER','LOGNAME','SHELL','__CF_USER_TEXT_ENCODING','XPC_SERVICE_NAME','XPC_FLAGS'):
                if key in os.environ: env[key] = os.environ[key]
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        try:
            command = [sys.executable, '-B', str(ROOT/'native/experimental/sdk_group.py'), str(read_fd)]
            if not args.normal_baseline:
                profile = (candidate_profile(scratch, executable, home, Path('/bin/sh').resolve(),
                                             Path('/usr/bin/security').resolve(), network=True)
                           if args.candidate_network else profile_for(scratch, executable, home, helpers, excluded_project,
                                                                      general_mach=args.general_mach_lookup))
                command += ['/usr/bin/sandbox-exec', '-p', profile]
            command += [str(executable), 'auth', 'status', '--json']
            process = subprocess.Popen(command, cwd=scratch, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(read_fd,),
                start_new_session=True, bufsize=0)
        finally:
            os.close(read_fd)
        data = bytearray(); deadline = time.monotonic() + 12; result = 'timeout'
        while time.monotonic() < deadline:
            if not select.select([process.stdout], [], [], min(.2, deadline-time.monotonic()))[0]: continue
            chunk = os.read(process.stdout.fileno(), 8192)
            if not chunk:
                result = classify_details(data) if args.safe_details else classify(data); break
            data.extend(chunk)
            if len(data) > MAX_OUTPUT:
                result = 'output_limit'; break
        data.clear()
        if isinstance(result, tuple):
            print('auth-status:',result[0]);print('auth-method:',result[1]);print('provider:',result[2]);print('subscription:',result[3])
        else: print('auth-status:', result)
    except (OSError, ValueError, RuntimeError):
        print('diagnostic: startup_or_transport_failure')
    finally:
        cleanup(root, process)
    return 0


if __name__ == '__main__':
    sys.exit(main())
