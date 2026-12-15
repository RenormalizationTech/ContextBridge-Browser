"""Experimental Claude stream parser used by the opt-in native adapter.

No process launch, authentication or tool enforcement. The read-tool event
subset is synthetic-tested and is not verified against a real CLI.
"""
import json
import math
import re
import uuid

MAX_FRAME = 64 * 1024
MAX_OUTPUT = 256 * 1024
READ_TOOLS = frozenset(('Read','Grep','Glob'))
RETRY_REASONS = frozenset(('authentication_failed','oauth_org_not_allowed','account_on_hold',
    'billing_error','rate_limit','overloaded','invalid_request','model_not_found',
    'server_error','max_output_tokens','cloud_credential_error','unknown'))
RESULT_SUBTYPES = frozenset(('success','error_max_turns','error_during_execution',
                             'error_max_budget_usd','error_max_structured_output_retries'))
STARTUP_FAILURES = frozenset(('org_pin_api_key_conflict','provider_not_allowed','org_verify_failed',
    'org_pin_mismatch','managed_settings_invalid','remote_settings_required_unavailable',
    'gateway_signin_required','gateway_access_denied','proxy_invalid','temp_dir_unusable',
    'cwd_unavailable','shell_tool_missing','session_held_by_background','worktree_resume_refused',
    'worktree_unverified','cli_version_too_old','bypass_root','org_config_required_unavailable',
    'org_config_refused','sandbox_required_unavailable','config_file_invalid'))


def login_failure_text(value):
    return isinstance(value, str) and re.match(
        r"^(?:error:\s*)?(?:not (?:logged in|authenticated)|authentication (?:failed|required)|"
        r"(?:your |the )?(?:oauth |access |refresh |authentication |session )?token (?:has |is )?expired|"
        r"(?:login|sign[- ]in) required|invalid api key|please run /login)"
        r"(?:$|[.:;!]|\s+[·—-]\s)", value.strip(), re.I
    ) is not None


def login_failure_result(message):
    if message.get('type') != 'result':
        return False
    subtype = message.get('subtype')
    if message.get('is_error') is not True and not (isinstance(subtype, str) and subtype.startswith('error_')):
        return False
    errors = message.get('errors')
    return (message.get('startup_failure_reason') == 'gateway_signin_required'
            or login_failure_text(message.get('result'))
            or isinstance(errors, list) and any(login_failure_text(item) for item in errors))


class StreamError(Exception):
    """Sanitized protocol failure; raw provider messages are never forwarded."""
    CATEGORIES={
        'Authentication failed.':'login_failed',
        'Invalid session.':'invalid_session','Session mismatch.':'session_mismatch',
        'Invalid frame.':'frame_limit','Unexpected event.':'unexpected_event',
        'Invalid event.':'invalid_event','Missing session.':'missing_session',
        'Unsupported system event.':'unsupported_system_event','Hook event.':'hook_event',
        'Subagent event.':'subagent_event','Unsupported content.':'unsupported_content',
        'Unsupported delta.':'unsupported_delta','Unsupported stop.':'unsupported_stop',
        'Output limit.':'output_limit','Unsupported result.':'result_error',
        'Unsupported event.':'unsupported_event','Invalid JSON.':'invalid_json',
    }

    def __init__(self,message):
        self.category=self.CATEGORIES.get(message,'stream_error')
        super().__init__(message)


def _session(value):
    try:
        if not isinstance(value, str) or str(uuid.UUID(value)) != value:
            raise ValueError()
        return value
    except (ValueError, AttributeError):
        raise StreamError('Invalid session.') from None


class Stream:
    """Single-owner, single-turn, incremental newline-delimited JSON parser."""
    def __init__(self, expected_session=None, *, read_tools=READ_TOOLS):
        self.expected = _session(expected_session) if expected_session is not None else None
        self.session = None
        self.allow_init = True
        self.done = False
        self.failed = False
        self.buffer = bytearray()
        self.trailing_partial = False
        self.output_size = 0
        self.tool_ids = set()
        self.read_tools = frozenset(read_tools)

    def feed(self, data):
        if self.failed:
            raise StreamError('Stream unavailable.')
        try:
            if not isinstance(data, bytes) or len(data) > MAX_FRAME:
                raise StreamError('Invalid frame.')
            events = []
            for piece in data.splitlines(keepends=True):
                if len(self.buffer) + len(piece) > MAX_FRAME:
                    raise StreamError('Invalid frame.')
                self.buffer.extend(piece)
                if piece.endswith(b'\n'):
                    line = bytes(self.buffer); self.buffer.clear()
                    message = json.loads(line.decode('utf-8', errors='strict'))
                    event = self._event(message, after_result=self.done or self.trailing_partial)
                    self.trailing_partial = False
                    if event is not None:
                        events.append(event)
            return events
        except StreamError as error:
            self.failed = True
            self.buffer.clear()
            failure=StreamError('Invalid or unsupported stream.');failure.category=error.category
            failure.retry_reason=getattr(error,'retry_reason',None)
            failure.result_subtype=getattr(error,'result_subtype',None)
            failure.startup_failure=getattr(error,'startup_failure',None)
            raise failure from None
        except (ValueError, TypeError, UnicodeError):
            self.failed = True
            self.buffer.clear()
            raise StreamError('Invalid JSON.') from None

    def _event(self, message, *, after_result):
        if not isinstance(message, dict):
            raise StreamError('Invalid event.')
        kind = message.get('type')
        # The CLI can emit session metadata on either side of the result.
        if self.session is not None and kind in ('rate_limit_event', 'prompt_suggestion'):
            if _session(message.get('session_id')) != self.session:
                raise StreamError('Session mismatch.')
            if kind == 'rate_limit_event':
                info = message.get('rate_limit_info')
                if not isinstance(info, dict) or info.get('status') not in ('allowed', 'allowed_warning', 'rejected'):
                    raise StreamError('Invalid event.')
            elif not isinstance(message.get('suggestion'), str):
                raise StreamError('Invalid event.')
            return None
        if after_result:
            raise StreamError('Unexpected event.')
        if kind == 'system' and message.get('subtype') == 'init' and self.allow_init:
            if not self.read_tools and (message.get('tools') or message.get('mcp_servers')):
                raise StreamError('Unsupported content.')
            session = _session(message.get('session_id'))
            if self.session is not None and session != self.session:
                raise StreamError('Session mismatch.')
            if self.expected is not None and session != self.expected:
                raise StreamError('Session mismatch.')
            self.session = session
            self.allow_init = False
            return None
        if kind == 'system':
            if message.get('subtype') in ('hook_started','hook_response','hook_progress'):
                raise StreamError('Hook event.')
            subtype = message.get('subtype')
            if subtype == 'api_retry' and self.session is not None:
                if _session(message.get('session_id')) != self.session:
                    raise StreamError('Session mismatch.')
                attempt, maximum, delay = (message.get(k) for k in ('attempt','max_retries','retry_delay_ms'))
                status, reason = message.get('error_status'), message.get('error')
                if (type(attempt) is not int or type(maximum) is not int or not 1 <= attempt <= maximum <= 1000
                    or type(delay) not in (int,float) or not math.isfinite(delay) or not 0 <= delay <= 3600000
                    or (status is not None and (type(status) is not int or not 100 <= status <= 599))
                    or not isinstance(reason,str) or len(reason) > 100):
                    raise StreamError('Invalid event.')
                # Stop on actionable authentication or absent HTTP response; do not forward provider text.
                auth_reason = {'authentication_failed':'api_authentication_failed',
                               'oauth_org_not_allowed':'api_oauth_org_not_allowed',
                               'cloud_credential_error':'api_cloud_credential_error'}
                category = {401:'api_http_401',403:'api_http_403'}.get(status) or auth_reason.get(reason)
                if category:
                    error=StreamError('Unsupported system event.');error.category=category
                    error.retry_reason=reason if reason in RETRY_REASONS else 'unknown'
                    raise error
                if status is None:
                    error=StreamError('Unsupported system event.');error.category='api_no_response'
                    error.retry_reason=reason if reason in RETRY_REASONS else 'unknown'
                    raise error
                return None
            if subtype == 'thinking_tokens' and self.session is not None:
                if _session(message.get('session_id')) != self.session:
                    raise StreamError('Session mismatch.')
                return None  # Usage metadata does not contribute to the reply.
            if subtype == 'status' and message.get('status') == 'requesting' and self.session is not None:
                if 'session_id' in message and _session(message['session_id']) != self.session:
                    raise StreamError('Session mismatch.')
                return None
            error = StreamError('Unsupported system event.')
            known = ('status', 'compact_boundary', 'api_retry', 'memory_recall',
                     'task_started', 'task_progress', 'task_notification', 'init')
            error.category = 'system_' + subtype if isinstance(subtype, str) and subtype in known else 'unsupported_system_event'
            raise error
        self.allow_init = False
        if self.session is not None and 'session_id' in message and _session(message['session_id']) != self.session:
            raise StreamError('Session mismatch.')
        if kind == 'assistant' and message.get('parent_tool_use_id') is None and message.get('error') == 'authentication_failed':
            raise StreamError('Authentication failed.')
        if login_failure_result(message):
            raise StreamError('Authentication failed.')
        if self.session is None:
            error=StreamError('Missing session.')
            known=('stream_event','assistant','result','user','rate_limit_event','control_request','tool_progress')
            if isinstance(kind,str) and kind in known:error.category='missing_session_'+kind
            if kind == 'result':
                subtype=message.get('subtype');startup=message.get('startup_failure_reason')
                error.result_subtype=subtype if isinstance(subtype,str) and subtype in RESULT_SUBTYPES else 'unknown'
                error.startup_failure=(startup if isinstance(startup,str) and startup in STARTUP_FAILURES
                                       else 'absent' if startup is None else 'unknown')
            raise error
        if kind == 'stream_event':
            if message.get('parent_tool_use_id') is not None:
                raise StreamError('Subagent event.')
            event = message.get('event')
            if not isinstance(event, dict):
                raise StreamError('Invalid event.')
            subtype = event.get('type')
            if subtype == 'content_block_delta':
                delta = event.get('delta')
                if isinstance(delta, dict) and delta.get('type') in ('thinking_delta', 'signature_delta'):
                    field = 'thinking' if delta['type'] == 'thinking_delta' else 'signature'
                    if not isinstance(delta.get(field), str):raise StreamError('Unsupported delta.')
                    return None
                if isinstance(delta,dict) and delta.get('type')=='input_json_delta' and self.tool_ids:
                    if not isinstance(delta.get('partial_json'),str):raise StreamError('Unsupported delta.')
                    return None
                if not isinstance(delta, dict) or delta.get('type') != 'text_delta' or not isinstance(delta.get('text'), str):
                    raise StreamError('Unsupported delta.')
                text = delta['text']
                self.output_size += len(text.encode('utf-8'))
                if self.output_size > MAX_OUTPUT:
                    raise StreamError('Output limit.')
                return {'type': 'delta', 'text': text}
            if subtype == 'content_block_start':
                block = event.get('content_block')
                if isinstance(block,dict) and block.get('type')=='tool_use':
                    ident=block.get('id')
                    if (block.get('name') not in self.read_tools or not isinstance(ident,str) or not 0<len(ident)<=256
                        or len(self.tool_ids)>=64 or ident in self.tool_ids):raise StreamError('Unsupported content.')
                    self.tool_ids.add(ident);return None
                if not isinstance(block, dict) or block.get('type') not in ('text', 'thinking', 'redacted_thinking'):
                    raise StreamError('Unsupported content.')
                return None
            if subtype == 'message_delta':
                delta = event.get('delta')
                if not isinstance(delta, dict) or (delta.get('stop_reason') == 'tool_use' and not self.tool_ids):
                    raise StreamError('Unsupported stop.')
                return None
            if subtype in ('message_start', 'message_stop', 'content_block_stop'):
                return None
            raise StreamError('Unsupported event.')
        if kind == 'assistant':
            if message.get('parent_tool_use_id') is not None:
                raise StreamError('Subagent event.')
            body = message.get('message')
            blocks = body.get('content') if isinstance(body, dict) else None
            if not isinstance(blocks, list) or any(not isinstance(b,dict) or not (
                b.get('type') in ('text','thinking','redacted_thinking') or (b.get('type')=='tool_use' and b.get('name') in self.read_tools
                                           and b.get('id') in self.tool_ids)) for b in blocks):
                raise StreamError('Unsupported content.')
            return None  # Deltas already provided the text.
        if kind == 'user':
            if message.get('parent_tool_use_id') is not None:raise StreamError('Subagent event.')
            body=message.get('message');blocks=body.get('content') if isinstance(body,dict) else None
            if not isinstance(blocks,list) or not blocks:raise StreamError('Unsupported content.')
            for block in blocks:
                if not isinstance(block,dict) or block.get('type')!='tool_result':raise StreamError('Unsupported content.')
                ident=block.get('tool_use_id')
                if not isinstance(ident,str) or ident not in self.tool_ids:raise StreamError('Unsupported content.')
                self.tool_ids.remove(ident)
            return None
        if kind == 'result' and message.get('subtype') == 'success' and message.get('is_error') is False:
            if self.tool_ids:raise StreamError('Unsupported result.')
            if _session(message.get('session_id')) != self.session:
                raise StreamError('Session mismatch.')
            self.done = True
            return {'type': 'done'}
        if kind == 'result':raise StreamError('Unsupported result.')
        raise StreamError('Unsupported event.')

    def finish(self):
        if self.failed or self.buffer or not self.done:
            self.failed = True
            self.buffer.clear()
            raise StreamError('Incomplete stream.')
        return self.session

    def next_turn(self):
        """Continue the session after a completed result."""
        if self.failed or not self.done or self.session is None:
            raise StreamError('Cannot continue stream.')
        # A trailing record that started before this turn must still be metadata.
        self.trailing_partial = bool(self.buffer)
        # Some CLI versions repeat the session header before each turn.
        self.allow_init = True
        self.done = False
        self.output_size = 0
