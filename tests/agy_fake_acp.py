"""Synthetic ACP peer for tests; never launches agy or accesses credentials."""
import json
import os
import sys
import time


def read():
    line = sys.stdin.buffer.readline()
    if not line:
        raise EOFError()
    return json.loads(line)


def emit(message, fragmented=False):
    frame = json.dumps(message, ensure_ascii=False, separators=(',', ':')).encode() + b'\n'
    if fragmented:
        for offset in range(0, len(frame), 3):
            os.write(sys.stdout.fileno(), frame[offset:offset+3])
    else:
        os.write(sys.stdout.fileno(), frame)


mode = sys.argv[1]
if mode == 'bad-json':
    os.write(1, b'{bad}\n')
elif mode == 'truncated':
    os.write(1, b'{"jsonrpc":"2.0"')
elif mode == 'oversized':
    os.write(1, b'x' * (256 * 1024 + 1) + b'\n')
elif mode == 'wrong-envelope':
    emit({'jsonrpc':'1.0', 'id':1, 'result':{}})
elif mode == 'wait':
    time.sleep(30)
else:
    init = read()
    assert init['method'] == 'initialize' and init['params']['protocolVersion'] == 1
    emit({'jsonrpc':'2.0','id':init['id'],'result':{'protocolVersion':1,'agentCapabilities':{}}}, True)
    new = read()
    assert new['method'] == 'session/new' and new['params']['mcpServers'] == []
    assert new['params']['cwd'] == sys.argv[2]
    if mode == 'invalid-session':
        emit({'jsonrpc':'2.0','id':new['id'],'result':{'sessionId':''}})
        sys.exit(0)
    if mode == 'server-error':
        emit({'jsonrpc':'2.0','id':new['id'],'error':{'code':-32000,'message':'synthetic-private-detail'}})
        sys.exit(0)
    emit({'jsonrpc':'2.0','id':new['id'],'result':{'sessionId':'fixture-session'}}, True)
    prompt = read()
    assert prompt['method']=='session/prompt' and prompt['params']['sessionId']=='fixture-session'
    assert prompt['params']['prompt']==[{'type':'text','text':'synthetic page question'}]
    emit({'jsonrpc':'2.0','id':100,'method':'session/request_permission','params':{
        'sessionId':'fixture-session','options':[{'kind':'allow_once','optionId':'allow'},
                                                  {'kind':'reject_once','optionId':'reject'}]}})
    assert read()['result']['outcome'] == {'outcome':'selected','optionId':'reject'}
    emit({'jsonrpc':'2.0','id':101,'method':'fs/read_text_file','params':{'sessionId':'fixture-session'}})
    assert read()['error']['code'] == -32601
    emit({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':'other',
        'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'wrong'}}}})
    emit({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':'fixture-session',
        'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'synthetic α'}}}}, True)
    emit({'jsonrpc':'2.0','id':prompt['id'],'result':{'stopReason':'end_turn'}})
    follow = read()
    assert follow['method']=='session/prompt' and follow['params']['sessionId']=='fixture-session'
    cancel = read()
    assert cancel['method']=='session/cancel' and cancel['params']['sessionId']=='fixture-session'
    emit({'jsonrpc':'2.0','id':102,'method':'session/request_permission','params':{'sessionId':'fixture-session','options':[]}})
    assert read()['result']['outcome'] == {'outcome':'cancelled'}
    emit({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':'fixture-session',
        'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'late'}}}})
    emit({'jsonrpc':'2.0','id':follow['id'],'result':{'stopReason':'cancelled'}})
