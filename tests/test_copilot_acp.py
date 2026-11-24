"""Deterministic protocol tests; no Copilot executable or credentials."""
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "native" / "experimental"))
from copilot_acp import ACPError, Client, MAX_LINE

FAKE = r'''
import json, sys

def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
def read():
    return json.loads(sys.stdin.readline())
init = read()
assert init["method"] == "initialize" and init["params"]["protocolVersion"] == 1
emit({"jsonrpc":"2.0", "id":init["id"], "result":{"protocolVersion":1}})
new = read()
assert new["method"] == "session/new" and new["params"]["mcpServers"] == []
emit({"jsonrpc":"2.0", "id":new["id"], "result":{"sessionId":"test"}})
prompt = read()
assert prompt["method"] == "session/prompt" and prompt["params"]["sessionId"] == "test"
emit({"jsonrpc":"2.0", "method":"session/update", "params":{"sessionId":"other", "update":{"sessionUpdate":"agent_message_chunk", "content":{"type":"text", "text":"wrong"}}}})
emit({"jsonrpc":"2.0", "id":900, "method":"session/request_permission", "params":{"options":[{"kind":"allow_once", "optionId":"yes"}, {"kind":"reject_once", "optionId":"no"}]}})
assert read()["result"]["outcome"] == {"outcome":"selected", "optionId":"no"}
emit({"jsonrpc":"2.0", "id":901, "method":"fs/read_text_file", "params":{}})
assert read()["error"]["code"] == -32601
emit({"jsonrpc":"2.0", "method":"session/update", "params":{"sessionId":"test", "update":{"sessionUpdate":"agent_message_chunk", "content":{"type":"text", "text":"hello"}}}})
emit({"jsonrpc":"2.0", "id":prompt["id"], "result":{"stopReason":"end_turn"}})
second = read()
assert second["method"] == "session/prompt"
cancel = read()
assert cancel["method"] == "session/cancel" and cancel["params"]["sessionId"] == "test"
emit({"jsonrpc":"2.0", "id":902, "method":"session/request_permission", "params":{"options":[]}})
assert read()["result"]["outcome"] == {"outcome":"cancelled"}
emit({"jsonrpc":"2.0", "method":"session/update", "params":{"sessionId":"test", "update":{"sessionUpdate":"agent_message_chunk", "content":{"type":"text", "text":"late"}}}})
emit({"jsonrpc":"2.0", "id":second["id"], "result":{"stopReason":"cancelled"}})
'''


class ACPTests(unittest.TestCase):
    def launch(self, source):
        p = subprocess.Popen([sys.executable, "-u", "-c", source], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: p.stderr.close())
        client = Client(p)
        self.addCleanup(client.close)
        return client

    def test_exchange_stream_permissions_cancel_and_followup(self):
        c = self.launch(FAKE)
        c.initialize()
        self.assertEqual(c.receive(3), ("initialize", None))
        c.new_session('/scratch')
        self.assertEqual(c.receive(3), ("session/new", None))
        c.prompt('question')
        self.assertIsNone(c.receive(3))
        self.assertIsNone(c.receive(3))
        self.assertIsNone(c.receive(3))
        self.assertEqual(c.receive(3), ("delta", "hello"))
        self.assertEqual(c.receive(3), ("done", "end_turn"))
        c.prompt('follow-up')
        c.cancel()
        self.assertIsNone(c.receive(3))
        self.assertIsNone(c.receive(3))
        self.assertEqual(c.receive(3), ("done", "cancelled"))
        self.assertEqual(c.process.wait(timeout=3), 0)

    def test_invalid_oversized_and_timeout_responses(self):
        for source in ("print('not json', flush=True)",
                       f"print('x' * {MAX_LINE + 1}, flush=True)"):
            with self.subTest(source=source[:20]):
                c = self.launch(source)
                with self.assertRaises(ACPError): c.receive(3)
        c = self.launch('import time; time.sleep(5)')
        with self.assertRaisesRegex(ACPError, 'timed out'): c.receive(0.05)

    def test_slow_consumer_applies_backpressure_without_dropping(self):
        source = "import json,time; [print(json.dumps({'jsonrpc':'2.0','method':'notice','params':{'i':i}}),flush=True) for i in range(150)]; time.sleep(1)"
        c = self.launch(source)
        deadline = time.monotonic() + 3
        while c.events.qsize() < 128 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(c.events.qsize(), 128)
        time.sleep(0.25)
        for _ in range(150):
            self.assertIsNone(c.receive(3))

    def test_concurrent_cancel_and_permission_reply_are_complete_frames(self):
        source = r"""
import json, sys
read = lambda: json.loads(sys.stdin.readline())
def emit(m): print(json.dumps(m), flush=True)
p = read()
emit({'jsonrpc':'2.0','id':77,'method':'session/request_permission','params':{'options':[]}})
a, b = read(), read()
assert {a.get('method'), b.get('method')} == {None, 'session/cancel'}
assert next(m for m in (a,b) if m.get('id') == 77)['result']['outcome']['outcome'] == 'cancelled'
emit({'jsonrpc':'2.0','id':p['id'],'result':{'stopReason':'cancelled'}})
"""
        c = self.launch(source)
        c.session_id = 'test'
        c.prompt('question')
        deadline = time.monotonic() + 3
        while c.events.empty() and time.monotonic() < deadline:
            time.sleep(0.005)
        barrier = threading.Barrier(3)
        failures = []
        def run(fn):
            try:
                barrier.wait()
                fn()
            except Exception as error:
                failures.append(error)
        threads = [threading.Thread(target=run, args=(fn,)) for fn in (c.cancel, lambda: c.receive(3))]
        for thread in threads: thread.start()
        barrier.wait()
        for thread in threads: thread.join(timeout=3)
        self.assertFalse(failures)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(c.receive(3), ('done', 'cancelled'))
        self.assertEqual(c.process.wait(timeout=3), 0)

    def test_supplied_process_cleanup_is_called_once(self):
        process = subprocess.Popen([sys.executable, '-u', '-c', 'import time; time.sleep(20)'],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        calls = []
        def stop(p):
            calls.append(p.pid)
            p.terminate()
        c = Client(process, stop_process=stop)
        c.close()
        c.close()
        self.assertEqual(calls, [process.pid])
        self.assertIsNotNone(process.poll())

    def test_rejected_second_prompt_preserves_cancelled_turn(self):
        c = self.launch('import time; time.sleep(5)')
        c.session_id = 'test'
        c.prompt('first')
        c.cancel()
        c.text_bytes = 7
        with self.assertRaises(ACPError):
            c.prompt('second')
        self.assertTrue(c.cancelled)
        self.assertEqual(c.text_bytes, 7)
        self.assertIsNone(c._handle({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
            'sessionId': 'test', 'update': {'sessionUpdate': 'agent_message_chunk',
                                             'content': {'type': 'text', 'text': 'late'}}}}))

    def test_remote_error_does_not_disclose_details(self):
        c = self.launch('import json,sys; m=json.loads(sys.stdin.readline()); print(json.dumps({"jsonrpc":"2.0","id":m["id"],"error":{"code":-32000,"message":"private detail"}}),flush=True)')
        c.initialize()
        with self.assertRaisesRegex(ACPError, '^ACP request failed\\.$'):
            c.receive(3)
        with self.assertRaises(ACPError): c.new_session('/scratch')


if __name__ == '__main__':
    unittest.main()
