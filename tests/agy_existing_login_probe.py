"""Opt-in agy existing-login diagnostic. Read AGY_EXISTING_LOGIN_PROBE.md first.

No prompt, authentication request, credential extraction or raw protocol output.
This diagnostic is not a production isolation boundary.
"""
import argparse
import json
import os
from pathlib import Path
import posixpath
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
from runtime import sandbox_profile
from common import SessionError
from agy_path_classifier_fixture import classify_permission_hint

MAX_FRAME = 256 * 1024
MAX_EVENTS = 32
MAX_DIAGNOSTIC = 65536


def remove_path_overrides(command, *, default_app, default_gemini):
    """Remove only selected diagnostic argv pairs; leave profile and environment intact."""
    result=list(command)
    for name,remove in (('--app-data-dir',default_app),('--gemini-dir',default_gemini)):
        if remove:
            if result.count(name)!=1:raise ValueError('ambiguous adapter arguments')
            index=result.index(name)
            if index+1>=len(result):raise ValueError('invalid adapter arguments')
            del result[index:index+2]
    return result


def classify_output(data):
    """Fixed lexical hints only; never return original text or paths."""
    text=bytes(data[:MAX_DIAGNOSTIC]).lower()
    if not text:return 'empty'
    labels=[]
    terms=(('process_launch',(b'fork',b'exec',b'spawn',b'launch process',b'start process')),
           ('permission_hint',(b'permission denied',b'operation not permitted',b'eacces',b'eperm')),
           ('file_access_hint',(b'open ',b'read ',b'write ',b'stat ',b'file access')),
           ('missing_runtime',(b'executable file not found',b'executable not found',b'command not found',b'no such executable',b'missing runtime')),
           ('configuration',(b'configuration',b'settings',b'config file',b'config.json',b'config error')),
           ('authentication',(b'authentication',b'not logged in',b'login required',b'not authenticated',b'credential')),
           ('network',(b'network unreachable',b'network is unreachable',b'connection refused',b'connection timed out',b'dns lookup failed')))
    for label,phrases in terms:
        if any(phrase in text for phrase in phrases):labels.append(label)
    return '+'.join(labels) if labels else 'other'


def classify_auth_output(data):
    """Line-local lexical hints, never credential values or unrecognized text."""
    rules=(('cached_login_missing',rb'\b(?:cached (?:login|credentials?)|(?:login|credentials?) cache)\b.{0,80}\b(?:missing|not found|unavailable)\b|\b(?:no|missing)\s+cached (?:login|credentials?)\b'),
           ('cached_login_expired',rb'\b(?:cached (?:login|credentials?)|(?:login|credentials?) cache)\b.{0,80}\bexpired\b|\bexpired\s+cached (?:login|credentials?)\b'),
           ('keyring_failure',rb'\b(?:keyring|keychain)\b.{0,80}\b(?:locked|failed|denied|inaccessible|unavailable|error)\b|\b(?:failed|denied|error)\b.{0,80}\b(?:keyring|keychain)\b'),
           ('refresh_failure',rb'\b(?:token refresh|refresh token|refreshing (?:the )?token)\b.{0,80}\b(?:failed|failure|error|denied)\b|\b(?:failed|failure|error)\b.{0,80}\b(?:token refresh|refresh token)\b'),
           ('auth_failure',rb'\b(?:authentication|login|sign.in)\b.{0,80}\b(?:failed|failure|denied|error)\b|\b(?:failed|failure|error)\b.{0,80}\b(?:authentication|login|sign.in)\b'),
           ('auth_success',rb'\b(?:authentication|login|sign.in)\s+(?:succeeded|successful|success)\b|\b(?:authenticated|logged in) successfully\b'))
    found=set()
    for line in bytes(data[:MAX_DIAGNOSTIC]).lower().splitlines():
        # Avoid confusing negated status or unusually long records with a failure.
        if len(line)>2048 or re.search(rb'\b(?:not|never|no)\s+(?:failed|failure|denied|error|expired)\b',line):continue
        for label,pattern in rules:
            if re.search(pattern,line):found.add(label)
    return '+'.join(label for label,_ in rules if label in found) if found else 'unknown'


def read_fixture_log(scratch, *, auth_details=False):
    """Read only a no-follow regular scratch log, with an explicit byte cap."""
    try:
        fd=os.open(scratch/'acp.log',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            meta=os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1:return 'unavailable'
            data=os.read(fd,MAX_DIAGNOSTIC+1)
            label=classify_output(data)+('__truncated' if len(data)>MAX_DIAGNOSTIC else '')
            return label+('__auth_'+classify_auth_output(data) if auth_details else '')
        finally:os.close(fd)
    except FileNotFoundError:return 'absent'
    except OSError:return 'unavailable'


def collect_stderr(stream, target):
    """Drain continuously; retain only a bounded prefix in memory."""
    try:
        while True:
            data=os.read(stream.fileno(),8192)
            if not data:return
            remaining=MAX_DIAGNOSTIC+1-len(target)
            if remaining>0:target.extend(data[:remaining])
    except OSError:return


def report_cleanup(root, safe):
    """Report only the locally generated fixture path if cleanup is incomplete."""
    if not safe:
        print('cleanup: unverified; fixture retained at', root)
        return False
    try:
        shutil.rmtree(root)
        print('cleanup: owned_group_and_scratch_removed')
        return True
    except OSError:
        print('cleanup: scratch_removal_failed; fixture path', root)
        return False


def permission_operation(message, settings_path, scratch_path):
    """Classify explicit synthetic-looking hints without filesystem access."""
    if not isinstance(message, str) or len(message) > 8192:
        return 'other_operation'
    hints = set()
    if re.search(r'\b(?:fork|vfork|posix_spawn|spawn|execve|execvp|exec)\b', message, re.IGNORECASE):
        hints.add('fork_exec_candidate')
    # A narrow set of operation/path forms; ambiguous or unparsed paths stay unknown.
    pattern = r'\b(?:open|read|write|stat|lstat|access|mkdir|chdir|unlink|rename)\s+(?:"(/[^"\n]+)"|\'(/[^\'\n]+)\'|(/[^\s:]+))'
    for match in re.finditer(pattern, message, re.IGNORECASE):
        path = next(value for value in match.groups() if value is not None)
        if not path.startswith('/') or posixpath.normpath(path) != path:
            continue
        if path == settings_path:
            hints.add('settings_path_candidate')
        elif path == scratch_path or path.startswith(scratch_path + '/'):
            hints.add('scratch_path_candidate')
        else:
            hints.add('outside_path_candidate')
    if len(hints) > 1:
        return 'ambiguous'
    return next(iter(hints), 'other_operation')


def classify(error, settings_path, scratch_path):
    """Return allowlisted labels only; never expose the server's error text."""
    if not isinstance(error, dict):
        return 'invalid_error', None, 'not_applicable'
    value = error.get('code')
    code = value if type(value) is int and -(2**31) <= value < 2**31 else None
    message = error.get('message')
    text = message.lower() if isinstance(message, str) and len(message) <= 8192 else ''
    categories = (
        ('authentication_required', ('authentication required', 'not authenticated', 'not logged in', 'login required', 'sign in required')),
        ('network_unavailable', ('network is unreachable', 'network unavailable', 'connection refused',
                                 'connection timed out', 'dns lookup failed', 'failed to fetch')),
        ('permission_denied', ('operation not permitted', 'permission denied')),
        ('unsupported_option', ('unknown option', 'unrecognized option', 'unrecognised option', 'unknown flag', 'unsupported option')),
        ('missing_executable', ('executable file not found', 'executable not found', 'command not found', 'no such executable')),
        ('missing_config', ('configuration file not found', 'config file not found', 'missing configuration file', 'missing config file')),
        ('agent_error', ('agent execution terminated due to error', 'failed to start agent', 'agent initialization failed')),
        ('session_error', ('failed to create session', 'failed to start session', 'session initialization failed', 'session not found')),
    )
    for category, phrases in categories:
        if any(phrase in text for phrase in phrases):
            detail = permission_operation(message, settings_path, scratch_path) if category == 'permission_denied' else 'not_applicable'
            return category, code, detail
    if code == -32000:return 'authentication_required', code, 'not_applicable'
    return 'other_error', code, 'not_applicable'


def classify_response(error, settings_path, scratch_path, path_families=None):
    category, code, detail = classify(error, settings_path, scratch_path)
    family = None
    if category == 'permission_denied' and path_families is not None:
        family = classify_permission_hint(error.get('message'), **path_families)
    return category, code, detail, family


def classify_error_data(error):
    """Bounded allowlisted traversal; return only fixed structure and hint labels."""
    if not isinstance(error,dict) or 'data' not in error:return 'absent','none','none'
    root=error['data']
    shape=('null' if root is None else 'object' if isinstance(root,dict) else
           'array' if isinstance(root,list) else 'string' if isinstance(root,str) else 'scalar')
    keys_allowed=('message','error','cause','details','data','code','name')
    seen_keys=set();hints=set();stack=[(root,0,None)];visited=0;truncated=False
    codes={'EACCES':'permission_denied','EPERM':'permission_denied','ENOENT':'missing_path',
           'ENOTFOUND':'network_unavailable','ETIMEDOUT':'network_unavailable','ECONNREFUSED':'network_unavailable'}
    while stack:
        value,depth,key=stack.pop();visited+=1
        if visited>64:truncated=True;break
        if depth>5:truncated=True;continue
        if isinstance(value,dict):
            for name in keys_allowed:
                if name in value:
                    seen_keys.add(name);stack.append((value[name],depth+1,name))
        elif isinstance(value,list):
            if len(value)>32:truncated=True
            stack.extend((item,depth+1,None) for item in value[:32])
        elif isinstance(value,str) and (key in ('message','error','cause','details','data','code','name') or key is None):
            if len(value)>8192:truncated=True;continue
            if key in ('code','name') and value in codes:hints.add(codes[value])
            category,_,_=classify({'message':value},'','')
            if category not in ('other_error','invalid_error'):hints.add(category)
        elif key=='code' and type(value) is int and value==-32000:
            hints.add('authentication_required')
    structure='+'.join(k for k in keys_allowed if k in seen_keys) or 'none'
    categories=('authentication_required','network_unavailable','permission_denied','unsupported_option',
                'missing_executable','missing_config','missing_path','agent_error','session_error')
    labels='+'.join(k for k in categories if k in hints) or 'none'
    return shape,structure,labels+('+truncated' if truncated else '')


def classify_config_hint(message, *, home):
    """Classify only documented paths and operation verbs, without filesystem access."""
    if not isinstance(message,str) or len(message)>8192:return 'unknown','unknown'
    root=str(home).rstrip('/')
    known={root+'/.gemini/antigravity-cli/settings.json':'settings',
           root+'/.gemini/antigravity-cli/keybindings.json':'keybindings',
           root+'/.gemini/config/hooks.json':'hooks',
           root+'/.gemini/config/mcp_config.json':'mcp_config',
           root+'/.gemini':'gemini_directory',root+'/.gemini/antigravity-cli':'cli_directory',
           root+'/.gemini/config':'config_directory',
           root+'/.gemini/antigravity-cli/log':'log_directory',
           root+'/.gemini/antigravity-cli/mcp':'mcp_directory',
           root+'/.gemini/antigravity-cli/updater':'updater_directory',
           root+'/.gemini/antigravity-cli/updater/last_check.timestamp':'updater_timestamp',
           root+'/.gemini/antigravity-cli/updater/update.lock':'updater_lock'}
    pattern=r'\b(open|read|write|stat|lstat|access|mkdir|chdir|unlink|rename)\s+(?:"(/[^"\n]+)"|\'(/[^\'\n]+)\'|(/[^\s:,]+))'
    paths=set();operations=set()
    for match in re.finditer(pattern,message,re.IGNORECASE):
        operation=match.group(1).lower();path=next(x for x in match.groups()[1:] if x is not None)
        if posixpath.normpath(path)!=path:continue
        label=known.get(path)
        # Executable literals are only candidates: they do not establish that
        # these strings are filenames or which component accesses them.
        if label is None and path.startswith(root+'/.gemini/'):
            label={'installation_id':'installation_id_static_candidate',
                   'antigravity_ide_installation_id':'ide_installation_id_static_candidate'}.get(posixpath.basename(path))
        if label is None and re.fullmatch(re.escape(root+'/.gemini/antigravity-cli/log/')+r'acp-[^/]+\.log',path):
            label='acp_log'
        paths.add(label or 'other_path');operations.add(operation)
    def one(items):return next(iter(items)) if len(items)==1 else 'mixed' if items else 'unknown'
    return one(paths),one(operations)


def classify_installation_location(message, *, home):
    """Locate an exact lexical basename; return no path or identity value."""
    if not isinstance(message,str) or len(message)>8192:return 'unknown'
    root=str(home).rstrip('/')+'/.gemini/antigravity-cli'
    pattern=r'\b(?:open|read|write|stat|lstat|access|mkdir|chdir|unlink|rename)\s+(?:"(/[^"\n]+)"|\'(/[^\'\n]+)\'|(/[^\s:,]+))'
    labels=set()
    for match in re.finditer(pattern,message,re.IGNORECASE):
        path=next(x for x in match.groups() if x is not None)
        if posixpath.normpath(path)!=path or posixpath.basename(path)!='installation_id':continue
        if path==root+'/installation_id':labels.add('direct_cli_config')
        elif path.startswith(root+'/'):labels.add('nested_cli_config')
        else:labels.add('other_location')
    return next(iter(labels)) if len(labels)==1 else 'mixed' if labels else 'unknown'


def report_permission(prefix, detail, family):
    print(prefix + '-operation:', detail)
    if family is not None:
        print(prefix + '-path-family:', family)


def exchange(process, buffer, number, method, params, settings_path, scratch_path, timeout=12, path_families=None, error_data_report=None, config_hint_report=None):
    wire = json.dumps({'jsonrpc':'2.0','id':number,'method':method,'params':params},
                      separators=(',', ':')).encode('ascii') + b'\n'
    process.stdin.write(wire)
    process.stdin.flush()
    deadline = time.monotonic() + timeout
    events = 0
    while time.monotonic() < deadline:
        while b'\n' in buffer:
            raw, _, remaining = buffer.partition(b'\n')
            buffer[:] = remaining
            events += 1
            if events > MAX_EVENTS:
                return 'event_limit', None, 'not_applicable', None
            try:
                message = json.loads(raw)
            except (ValueError, UnicodeError):
                return 'invalid_json', None, 'not_applicable', None
            if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
                return 'invalid_envelope', None, 'not_applicable', None
            if message.get('id') == number and 'method' not in message:
                if 'error' in message:
                    if error_data_report is not None:error_data_report(classify_error_data(message['error']))
                    if config_hint_report is not None and isinstance(message['error'],dict):
                        config_hint_report(message['error'].get('message'))
                    return classify_response(message['error'], settings_path, scratch_path, path_families)
                result = message.get('result')
                if not isinstance(result, dict):
                    return 'invalid_result', None, 'not_applicable', None
                if method == 'initialize':
                    return ('initialized_v1' if result.get('protocolVersion') == 1 else 'unsupported_version'), None, 'not_applicable', None
                session = result.get('sessionId')
                return ('session_created' if isinstance(session, str) and bool(session) else 'invalid_session'), None, 'not_applicable', None
            # Do not answer authentication, permission, filesystem, or other requests.
            if 'method' in message and 'id' in message:
                return 'server_request', None, 'not_applicable', None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if not select.select([process.stdout], [], [], min(.2, remaining))[0]:
            continue
        chunk = os.read(process.stdout.fileno(), 8192)
        if not chunk:
            return 'stream_closed', None, 'not_applicable', None
        buffer.extend(chunk)
        if len(buffer) > MAX_FRAME:
            return 'frame_limit', None, 'not_applicable', None
    return 'timeout', None, 'not_applicable', None


def argument_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--use-existing-login', action='store_true',
                        help='explicitly allow the CLI to attempt its existing login')
    parser.add_argument('--agy', help='absolute path to trusted agy executable')
    parser.add_argument('--classify-path-families', action='store_true',
                        help='also report broad lexical permission-error path hints')
    parser.add_argument('--adapter-scratch-options', action='store_true',
                        help='use the actual native adapter launcher and scratch state options')
    parser.add_argument('--classify-process-output', action='store_true',
                        help='classify bounded stderr and owned scratch log after cleanup')
    parser.add_argument('--classify-auth-details', action='store_true',
                        help='add fixed line-local authentication hints')
    parser.add_argument('--classify-error-data', action='store_true',
                        help='report fixed nested JSON-RPC error data categories')
    parser.add_argument('--classify-config-hint',action='store_true',help='report documented path and operation hints')
    parser.add_argument('--classify-installation-location',action='store_true',help='report fixed installation-ID location category')
    parser.add_argument('--default-app-data',action='store_true',help='diagnostic: omit app-data override')
    parser.add_argument('--default-gemini-dir',action='store_true',help='diagnostic: omit Gemini override')
    parser.add_argument('--allow-installation-id-read',action='store_true',help='diagnostic-only validated literal read')
    return parser


def main():
    parser = argument_parser()
    args = parser.parse_args()
    if not args.use_existing_login or not args.agy or not Path(args.agy).is_absolute():
        parser.error('requires --use-existing-login and an absolute --agy path')
    if args.classify_process_output and not args.adapter_scratch_options:
        parser.error('process output classification requires adapter scratch options')
    if args.classify_auth_details and not args.classify_process_output:
        parser.error('authentication hints require process output classification')
    if (args.default_app_data or args.default_gemini_dir) and not args.adapter_scratch_options:
        parser.error('path comparison requires adapter scratch options')
    if args.allow_installation_id_read and not (args.adapter_scratch_options and args.default_app_data and args.default_gemini_dir):
        parser.error('installation ID comparison requires adapter and both default paths')
    if sys.platform != 'darwin':
        parser.error('this diagnostic requires macOS')
    try:
        executable = Path(args.agy).resolve(strict=True)
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise ValueError()
    except (OSError, ValueError):
        parser.error('agy executable unavailable')

    try:
        root = Path(tempfile.mkdtemp(prefix='agy-existing-login-')).resolve()
    except OSError:
        print('diagnostic: scratch_unavailable')
        return
    scratch = root / 'scratch'
    process = None
    safe = False
    stderr_data=bytearray();stderr_thread=None
    try:
        scratch.mkdir(mode=0o700)
        # Only this documented settings path is additionally readable. The
        # diagnostic does not open it, inspect it, or copy it.
        settings = Path.home() / '.gemini/antigravity-cli/settings.json'
        path_families = (dict(installation=str(executable.parent), config=str(settings.parent),
                              scratch=str(scratch)) if args.classify_path_families else None)
        profile = (sandbox_profile(scratch, executable) + '\n(allow file-read* (literal '
                   + json.dumps(str(settings)) + '))\n')
        env = {'HOME':str(Path.home()), 'TMPDIR':str(scratch), 'PATH':'/usr/bin:/bin',
               'LANG':'C', 'NO_COLOR':'1'}
        if args.adapter_scratch_options:
            env.update({'XDG_CONFIG_HOME':str(scratch/'config'),'XDG_DATA_HOME':str(scratch/'data'),
                        'XDG_CACHE_HOME':str(scratch/'cache')})
        # A held group leader stays alive until signalled, avoiding reaping
        # before group cleanup. The pipe is empty, never a credential.
        if args.adapter_scratch_options:
            import agy_demo
            original_popen=subprocess.Popen
            (scratch/'app').mkdir();(scratch/'gemini').mkdir()
            def diagnostic_popen(command,*a,**kw):
                command=list(command)+['--app-data-dir','app','--gemini-dir',str(scratch/'gemini')]
                return original_popen(remove_path_overrides(command,default_app=args.default_app_data,
                                      default_gemini=args.default_gemini_dir),*a,**kw)
            def diagnostic_profile(scratch_path,exe_path,home_path):
                policy=(sandbox_profile(scratch_path,exe_path)+'\n(allow file-read* (literal '+
                        json.dumps(str(home_path/'.gemini/antigravity-cli/settings.json'))+'))\n'+
                        '(deny file-read* (subpath '+json.dumps(str(home_path/'Documents/ContextBridge'))+'))\n')
                if args.allow_installation_id_read:
                    from agy_installation_id_control import literal_rule,validate_metadata
                    validate_metadata(home_path);policy+='\n'+literal_rule(home_path)
                return policy
            with patch.object(agy_demo.subprocess,'Popen',diagnostic_popen), \
                 patch.object(agy_demo,'profile',diagnostic_profile), patch.dict(os.environ,env,clear=True):
                process = agy_demo.launch(executable,scratch,stderr=subprocess.PIPE) if args.classify_process_output else agy_demo.launch(executable,scratch)
            if args.classify_process_output:
                stderr_thread=threading.Thread(target=collect_stderr,args=(process.stderr,stderr_data),daemon=True)
                stderr_thread.start()
        else:
            empty_r, empty_w = os.pipe()
            os.close(empty_w)
            try:
                command = [sys.executable, '-B', str(ROOT/'native/experimental/sdk_group.py'), str(empty_r),
                           '/usr/bin/sandbox-exec', '-p', profile, str(executable), 'acp', '--stdio',
                           '--disable-telemetry', '--log-file', str(scratch/'acp.log')]
                process = subprocess.Popen(command, cwd=scratch, env=env, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           pass_fds=(empty_r,), start_new_session=True, bufsize=0)
            finally:
                os.close(empty_r)
        buffer = bytearray()
        first, code, detail, family = exchange(process, buffer, 1, 'initialize', {'protocolVersion':1,'clientCapabilities':{}}, str(settings), str(scratch), path_families=path_families)
        print('initialize:', first)
        if first == 'permission_denied':
            report_permission('initialize', detail, family)
        if first == 'initialized_v1':
            def report_data(labels):print('session-error-data:', '__'.join(labels))
            def report_config(message):
                if args.classify_config_hint:print('session-config-hint:', '__'.join(classify_config_hint(message,home=Path.home())))
                if args.classify_installation_location:print('session-installation-location:',classify_installation_location(message,home=Path.home()))
            result, code, detail, family = exchange(process, buffer, 2, 'session/new', {'cwd':str(scratch),'mcpServers':[]}, str(settings), str(scratch), path_families=path_families,
                error_data_report=report_data if args.classify_error_data else None,
                config_hint_report=report_config if args.classify_config_hint or args.classify_installation_location else None)
            print('session/new:', result)
            if result == 'permission_denied':
                report_permission('session', detail, family)
            if code is not None:
                print('json-rpc-code:', code)
        else:
            print('session/new: not_sent')
    except (OSError, ValueError, RuntimeError, SessionError):
        print('diagnostic: transport_or_startup_failure')
    finally:
        if process is None:
            safe = True
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
                safe = True
            except (OSError, subprocess.TimeoutExpired):
                pass
            if stderr_thread is not None:
                stderr_thread.join(timeout=2)
                if stderr_thread.is_alive():print('stderr-hints: incomplete')
                else:
                    hints=classify_output(stderr_data)+('__truncated' if len(stderr_data)>MAX_DIAGNOSTIC else '')
                    if args.classify_auth_details:hints+='__auth_'+classify_auth_output(stderr_data)
                    print('stderr-hints:',hints)
                if not stderr_thread.is_alive():process.stderr.close()
            for stream in (process.stdin, process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass
        if args.classify_process_output:
            print('log-hints:',read_fixture_log(scratch,auth_details=args.classify_auth_details) if safe else 'cleanup_unverified')
        stderr_data.clear()
        report_cleanup(root, safe)


if __name__ == '__main__':
    main()
