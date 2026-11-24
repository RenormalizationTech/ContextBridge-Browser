"""Trusted synthetic stream peer for the disposable native-host fixture."""
import json
import sys
import time

SESSION = '220e8400-e29b-41d4-a716-446655440000'
args = sys.argv[1:]
assert '--tools' in args and args[args.index('--tools') + 1] == ''
assert '--strict-mcp-config' in args and '--include-partial-messages' in args
if '--resume' in args:
    assert args[args.index('--resume') + 1] == SESSION
wire = sys.stdin.buffer.readline(512 * 1024 + 1)
assert len(wire) <= 512 * 1024 and wire.endswith(b'\n')
request = json.loads(wire)
payload = json.loads(request['message']['content'])

def emit(value):
    print(json.dumps(value), flush=True)

emit({'type':'system', 'subtype':'init', 'session_id':SESSION})
emit({'type':'stream_event', 'event':{'type':'content_block_delta', 'delta':{'type':'text_delta', 'text':'synthetic follow-up' if '--resume' in args else 'synthetic response'}}})
if payload['question'] == 'cancel fixture':
    time.sleep(30)
if payload['question'] == 'tool fixture':
    emit({'type':'stream_event', 'event':{'type':'content_block_start', 'content_block':{'type':'tool_use', 'name':'synthetic-secret'}}})
    sys.exit(0)
emit({'type':'result', 'subtype':'success', 'is_error':False, 'session_id':SESSION})
