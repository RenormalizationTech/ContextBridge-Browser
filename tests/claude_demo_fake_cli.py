"""Synthetic persistent stream peer for Claude native adapter tests."""
import json
import sys
import time

SESSION='220e8400-e29b-41d4-a716-446655440000'
turn=0
for line in sys.stdin.buffer:
    message=json.loads(line)
    if message['type']=='control_request':
        print(json.dumps({'type':'control_response','response':{'subtype':'error','request_id':'models',
                          'error':'Authentication required: synthetic-private'}}), flush=True)
        sys.exit(1)
    payload=json.loads(message['message']['content']);turn+=1
    if payload['question']=='stderr auth fixture':
        print('Not logged in · Please run /login', file=sys.stderr, flush=True)
        sys.exit(1)
    if payload['question']=='permission fixture':
        print('synthetic-private: permission denied',file=sys.stderr,flush=True);sys.exit(1)
    if turn==1:print(json.dumps({'type':'system','subtype':'init','session_id':SESSION}),flush=True)
    if payload['question'] in ('auth fixture','ambiguous fixture'):
        detail = ('Not logged in · Please run /login' if payload['question']=='auth fixture'
                  else 'Permission denied checking login configuration')
        print(json.dumps({'type':'result','session_id':SESSION,'is_error':True,'subtype':'success','result':detail}), flush=True)
        sys.exit(1)
    if payload['question']=='read fixture':
        print(json.dumps({'type':'stream_event','event':{'type':'content_block_start','content_block':{'type':'tool_use','name':'Read','id':'fixture-read'}}}),flush=True)
        print(json.dumps({'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'input_json_delta','partial_json':'{}'}}}),flush=True)
        print(json.dumps({'type':'assistant','message':{'content':[{'type':'tool_use','name':'Read','id':'fixture-read'}]}}),flush=True)
        print(json.dumps({'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'fixture-read','content':'synthetic-private'}]}}),flush=True)
    print(json.dumps({'type':'stream_event','session_id':SESSION,'event':{'type':'content_block_delta','delta':{'type':'text_delta','text':'first' if turn==1 else 'followup'}}}),flush=True)
    if payload['question']=='cancel fixture':time.sleep(30)
    if payload['question']=='tool fixture':
        print(json.dumps({'type':'stream_event','event':{'type':'content_block_start','content_block':{'type':'tool_use','name':'synthetic-secret'}}}),flush=True)
        time.sleep(30)
    if payload['question']=='metadata fixture':
        print(json.dumps({'type':'rate_limit_event','session_id':SESSION,
                          'rate_limit_info':{'status':'allowed_warning'}}),flush=True)
    print(json.dumps({'type':'result','subtype':'success','is_error':False,'session_id':SESSION}),flush=True)
    if payload['question']=='metadata fixture':
        print(json.dumps({'type':'prompt_suggestion','session_id':SESSION,
                          'suggestion':'synthetic-private'}),flush=True)
