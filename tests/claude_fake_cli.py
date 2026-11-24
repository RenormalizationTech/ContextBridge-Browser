"""Synthetic NDJSON producer only; never invokes Claude or uses credentials."""
import json
import signal
import sys
import time

SESSION = '220e8400-e29b-41d4-a716-446655440000'


def emit(message):
    print(json.dumps(message), flush=True)


mode = sys.argv[1]
if len(sys.argv) > 2:
    assert sys.argv[2:] == ['--resume', SESSION]
if mode == 'ignore-term':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if mode == 'bad':
    print('{bad}', flush=True)
    sys.exit(0)
emit({'type':'system','subtype':'init','session_id':
      '550e8400-e29b-41d4-a716-446655440000' if mode == 'wrong-session' else SESSION})
if mode in ('hang', 'ignore-term'):
    time.sleep(30)
elif mode == 'stream-hang':
    emit({'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'text_delta','text':'synthetic chunk'}}})
    time.sleep(30)
elif mode == 'flood':
    for _ in range(80):
        emit({'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'text_delta','text':'x'}}})
    time.sleep(30)
else:
    def event(value):
        emit({'type':'stream_event','session_id':SESSION,'parent_tool_use_id':None,'event':value})
    event({'type':'message_start','message':{'content':[]}})
    event({'type':'content_block_start','index':0,'content_block':{'type':'text','text':''}})
    for text in ('synthetic ', 'response'):
        event({'type':'content_block_delta','index':0,'delta':{'type':'text_delta','text':text}})
    event({'type':'content_block_stop','index':0})
    event({'type':'message_delta','delta':{'stop_reason':'end_turn'}})
    event({'type':'message_stop'})
    emit({'type':'assistant','session_id':SESSION,'parent_tool_use_id':None,'message':{'content':[{'type':'text','text':'synthetic response'}]}})
    emit({'type':'result','subtype':'success','is_error':False,'session_id':SESSION})
    if mode == 'nonzero':sys.exit(1)
