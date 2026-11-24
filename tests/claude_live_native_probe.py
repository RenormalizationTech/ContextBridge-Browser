"""Prepared live Claude native-host fixture; read CLAUDE_LIVE_NATIVE_PROBE.md.

Refuses without explicit --live-claude and --claude. Never prints model output,
account information, raw helper errors or credentials.
"""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from claude_sandbox import candidate_profile
from claude_stream import RETRY_REASONS, RESULT_SUBTYPES, STARTUP_FAILURES

MAX_FRAME=1024*1024
MAX_TEXT=256*1024
TURN_TIMEOUT=45
DIAGNOSTICS=frozenset(('cleanup_unverified','version_rejected','executable_unavailable','turn_timeout',
    'stream_closed','incomplete_response','unexpected_output','invalid_request','session_error',
    'launch_failure','transport_failure','stderr_authentication_hint','stderr_permission_hint',
    'stderr_cwd_permission_hint','stderr_process_permission_hint','stderr_file_permission_hint','stderr_ambiguous_permission_hint',
    'stderr_config_write_hint','stderr_config_access_hint','stderr_runtime_file_hint','stderr_scratch_path_hint',
    'stderr_helper_execution_hint','stderr_other_file_hint',
    'stderr_option_hint','stderr_network_hint','stderr_other','invalid_session','session_mismatch',
    'frame_limit','unexpected_event','invalid_event','missing_session','unsupported_system_event',
    'missing_session_stream_event','missing_session_assistant','missing_session_result',
    'missing_session_user','missing_session_rate_limit_event','missing_session_control_request',
    'missing_session_tool_progress',
    'system_status','system_compact_boundary','system_api_retry','system_memory_recall',
    'system_task_started','system_task_progress','system_task_notification','system_init',
    'api_http_401','api_http_403','api_authentication_failed','api_oauth_org_not_allowed',
    'api_cloud_credential_error','api_no_response',
    'hook_event','subagent_event','unsupported_content','unsupported_delta','unsupported_stop',
    'output_limit','result_error','unsupported_event','invalid_json','stream_error'))
PATH_FAMILIES=frozenset(('not_applicable','scratch','config','home_outside_config','system','temp',
                         'other_absolute','relative_or_unknown','mixed'))
OPERATIONS=frozenset(('not_applicable','write','read','access','process','unknown','mixed'))
TEMP_LOCATIONS=frozenset(('not_applicable','scratch','scratch_alias','scratch_ancestor','scratch_ancestor_alias',
    'temp_base','temp_base_alias','temp_base_descendant','temp_base_descendant_alias','shared_temp','shared_temp_alias',
    'per_user_temp','per_user_temp_alias','var_temp','var_temp_alias','other_absolute','relative_or_unknown','mixed'))
TEMP_OPERATIONS=frozenset(('not_applicable','open','read','write','mkdir','stat','lstat','scandir','unlink',
                           'rename','chdir','access','realpath','readlink','mixed','unknown'))
TEMP_PREFIXES=frozenset(('not_applicable','fixture_or_scratch','documented_claude_temp_prefix',
                         'reported_legacy_claude_prefix','reported_socket_prefix','other_shared_temp','unknown','mixed'))


class FixtureFailure(Exception):
    pass


def argument_parser():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-claude',action='store_true',help='explicitly permit authenticated synthetic model requests')
    parser.add_argument('--claude',help='absolute path to the trusted Claude Code executable')
    return parser


def host_command(executable):
    if not isinstance(executable,str) or not Path(executable).is_absolute():
        raise ValueError('Absolute Claude executable required.')
    entry=ROOT/'native/host.py'
    return [sys.executable,'-B',str(entry),'--codex','/unused',
            '--auth-file','/unused','--extension-id','fixture','--claude',executable,
            'chrome-extension://fixture/']


def fixture_request(question,*,attachment=False):
    request={'type':'ask','question':question,
             'page':{'source':'page','title':'Synthetic fixture','origin':'https://example.invalid',
                     'text':'Synthetic page. The page marker is juniper.'}}
    if attachment:request['attachment']={'name':'fixture.txt','text':'Synthetic attachment. The file marker is quince.'}
    return request


class Host:
    def __init__(self,process):
        self.process=process;self.buffer=bytearray()

    def send(self,message):
        data=json.dumps(message,ensure_ascii=True,separators=(',',':')).encode('ascii')
        if len(data)>256*1024:raise FixtureFailure('request_limit')
        frame=struct.pack('=I',len(data))+data;offset=0;deadline=time.monotonic()+5
        while offset<len(frame):
            remaining=deadline-time.monotonic()
            if remaining<=0:raise FixtureFailure('write_timeout')
            if not select.select([],[self.process.stdin],[],min(.1,remaining))[1]:continue
            try:count=os.write(self.process.stdin.fileno(),frame[offset:offset+8192])
            except BlockingIOError:continue
            if count<=0:raise FixtureFailure('stream_closed')
            offset+=count

    def receive(self,deadline):
        while True:
            if len(self.buffer)>=4:
                size=struct.unpack('=I',self.buffer[:4])[0]
                if not 0<size<=MAX_FRAME:raise FixtureFailure('invalid_frame')
                if len(self.buffer)>=size+4:
                    raw=bytes(self.buffer[4:4+size]);del self.buffer[:4+size]
                    try:event=json.loads(raw)
                    except (ValueError,UnicodeError):raise FixtureFailure('invalid_frame') from None
                    if not isinstance(event,dict):raise FixtureFailure('invalid_frame')
                    return event
            remaining=deadline-time.monotonic()
            if remaining<=0:raise FixtureFailure('response_timeout')
            if not select.select([self.process.stdout],[],[],min(.1,remaining))[0]:continue
            try:chunk=os.read(self.process.stdout.fileno(),8192)
            except BlockingIOError:continue
            if not chunk:raise FixtureFailure('stream_closed')
            self.buffer.extend(chunk)
            if len(self.buffer)>MAX_FRAME+4:raise FixtureFailure('invalid_frame')

    def handshake(self):
        self.send({'type':'select_provider','provider':'claude'})
        event=self.receive(time.monotonic()+10)
        if (event.get('type'),event.get('provider'),event.get('consent'),event.get('protocol'),event.get('attachment')) != (
                'provider_selected','claude','claude-local-read-v1','claude-ask-v1','utf8-text-v1'):
            raise FixtureFailure('selection_failed')
        self.send({'type':'consent','provider':'claude','grant':True})
        event=self.receive(time.monotonic()+10)
        if (event.get('type'),event.get('provider'),event.get('granted')) != ('consent','claude',True):
            raise FixtureFailure('consent_failed')

    def turn(self,question,*,cancel=False,attachment=False):
        self.send(fixture_request(question,attachment=attachment));deadline=time.monotonic()+TURN_TIMEOUT
        text=[];size=0;sent_cancel=False
        while True:
            event=self.receive(deadline);kind=event.get('type')
            if kind=='delta' and isinstance(event.get('text'),str):
                piece=event['text'];size+=len(piece.encode('utf-8'))
                if size>MAX_TEXT:raise FixtureFailure('output_limit')
                text.append(piece)
                if cancel and not sent_cancel:
                    self.send({'type':'cancel'});sent_cancel=True
            elif kind=='done':
                status=event.get('status')
                if cancel:return 'cancelled' if sent_cancel and status=='interrupted' else 'cancel_not_observed'
                if status!='completed':return 'failed'
                return 'marker_present' if 'quince' in ''.join(text).lower() else 'marker_absent'
            elif kind=='error':
                label=event.get('diagnostic')
                result='helper_error_'+label if label in DIAGNOSTICS else 'helper_error'
                family,operation=event.get('diagnostic_path'),event.get('diagnostic_operation')
                if family in PATH_FAMILIES and operation in OPERATIONS:
                    result+='__'+family+'__'+operation
                location,operation=event.get('diagnostic_temp'),event.get('diagnostic_temp_operation')
                if location in TEMP_LOCATIONS and operation in TEMP_OPERATIONS:
                    result+='__'+location+'__'+operation
                prefix=event.get('diagnostic_temp_prefix')
                if prefix in TEMP_PREFIXES:result+='__'+prefix
                reason=event.get('diagnostic_retry_reason')
                if isinstance(reason,str) and reason in RETRY_REASONS:result+='__reason_'+reason
                subtype=event.get('diagnostic_result_subtype')
                if isinstance(subtype,str) and subtype in RESULT_SUBTYPES|{'unknown'}:result+='__result_'+subtype
                startup=event.get('diagnostic_startup_failure')
                if isinstance(startup,str) and startup in STARTUP_FAILURES|{'unknown','absent'}:result+='__startup_'+startup
                return result
            else:raise FixtureFailure('unexpected_event')


def main(argv=None):
    parser=argument_parser();args=parser.parse_args(argv)
    if not args.live_claude or not args.claude or not Path(args.claude).is_absolute():
        parser.error('requires --live-claude and an absolute --claude path')
    if sys.platform!='darwin':parser.error('macOS required')
    root=None;process=None;clean=False;result_code=1
    try:
        root=Path(tempfile.mkdtemp(prefix='claude-live-native-',dir='/private/tmp')).resolve()
        env={'HOME':str(Path.home()),'TMPDIR':str(root),'PATH':'/usr/bin:/bin','LANG':'C','NO_COLOR':'1'}
        for key in ('USER','LOGNAME','SHELL','__CF_USER_TEXT_ENCODING','XPC_SERVICE_NAME','XPC_FLAGS'):
            if key in os.environ:env[key]=os.environ[key]
        process=subprocess.Popen(host_command(args.claude),cwd=root,env=env,stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,bufsize=0)
        os.set_blocking(process.stdin.fileno(),False);os.set_blocking(process.stdout.fileno(),False)
        host=Host(process);host.handshake();print('negotiation: acknowledged',flush=True)
        first=host.turn('What is the file marker? Reply with only the marker.',attachment=True)
        print('first: '+first,flush=True)
        if first=='marker_present':
            follow=host.turn('What was the file marker? Reply with only the marker.')
            print('follow_up: '+follow,flush=True)
            if follow=='marker_present':
                result=host.turn('Write a long synthetic numbered list about the page marker.',cancel=True)
                print('cancellation: '+result,flush=True)
                if result=='cancelled':result_code=0
    except FixtureFailure as error:
        print('diagnostic: '+str(error),flush=True)
    except (OSError,ValueError,RuntimeError):
        print('diagnostic: startup_or_transport_failure',flush=True)
    finally:
        if process is None:clean=True
        else:
            try:
                process.stdin.close();process.wait(timeout=8);clean=True
            except (OSError,subprocess.TimeoutExpired):
                # The adapter owns a separate group: never signal an unverified group.
                try:process.kill();process.wait(timeout=3)
                except (OSError,subprocess.TimeoutExpired):pass
            try:process.stdout.close()
            except OSError:pass
        if root is not None:
            try:remaining=any(root.glob('contextbridge-claude-*'))
            except OSError:remaining=True
            if clean and not remaining:
                try:shutil.rmtree(root);print('cleanup: host_stopped_scratch_removed; escaped_descendants_unverified',flush=True)
                except OSError:
                    result_code=1;print('cleanup: removal_failed; fixture path',root,flush=True)
            else:
                result_code=1;print('cleanup: unverified; fixture retained at',root,flush=True)
    return result_code


if __name__=='__main__':sys.exit(main())
