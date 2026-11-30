"""Synthetic ACP peer for the disposable browser fixture; never runs agy."""
import json
import sys


def read():
    line = sys.stdin.buffer.readline(256 * 1024 + 1)
    if not line: raise EOFError()
    assert len(line) <= 256 * 1024 and line.endswith(b'\n')
    return json.loads(line)


def send(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


init=read(); assert init['method']=='initialize'
version = sys.argv[1] if len(sys.argv) > 1 else '1.5.12'
send({'jsonrpc':'2.0','id':init['id'],'result':{'protocolVersion':1,'agentInfo':{'version':version}}})
new=read(); assert new['method']=='session/new' and new['params']['mcpServers']==[]
if sys.argv[2:] == ['auth-required']:
    send({'jsonrpc':'2.0','id':new['id'],'error':{'code':-32000,'message':'synthetic-private'}})
    sys.exit()
send({'jsonrpc':'2.0','id':new['id'],'result':{'sessionId':'fixture-session'}})
turn=0
while True:
    try: prompt=read()
    except EOFError: break
    assert prompt['method']=='session/prompt' and prompt['params']['sessionId']=='fixture-session'
    text=prompt['params']['prompt'][0]['text']
    payload=json.loads(text.split('\n',1)[-1] if text.startswith('Answer the user') else text)
    if payload['question'] in ('auth fixture', 'expired fixture', 'ambiguous fixture'):
        detail = 'Not authenticated. synthetic-private' if payload['question'] == 'auth fixture' else 'Permission denied checking login configuration'
        if version == '1.0.115' and payload['question'] == 'auth fixture':
            detail = 'No authentication information found. synthetic-private'
        if payload['question'] == 'expired fixture':
            detail = 'Your access token has expired. synthetic-private'
        send({'jsonrpc':'2.0','id':prompt['id'],'error':{'code':-32603,'message':detail}})
        sys.exit()
    turn+=1
    send({'jsonrpc':'2.0','id':100+turn,'method':'session/request_permission','params':{
        'sessionId':'fixture-session','options':[{'kind':'allow_once','optionId':'allow'}, {'kind':'reject_once','optionId':'reject'}]}})
    assert read()['result']['outcome']=={'outcome':'selected','optionId':'reject'}
    send({'jsonrpc':'2.0','id':200+turn,'method':'fs/read_text_file','params':{'sessionId':'fixture-session'}})
    assert read()['error']['code']==-32601
    send({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':'fixture-session',
        'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'synthetic first' if turn==1 else 'synthetic follow-up'}}}})
    if payload['question'] in ('cancel fixture','cancel complete fixture'):
        cancel=read(); assert cancel['method']=='session/cancel'
        reason='end_turn' if payload['question']=='cancel complete fixture' else 'cancelled'
    else: reason='end_turn'
    send({'jsonrpc':'2.0','id':prompt['id'],'result':{'stopReason':reason}})
