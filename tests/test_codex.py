"""Regression tests for the Codex session boundary without a live CLI."""

import io
import json
from pathlib import Path
import queue
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "native"))
from codex import CodexLoginError, Session
from common import SessionError, question_input
import host
from host import read_message


class Process:
    def __init__(self):
        self.stdin = io.StringIO()


class CodexSessionTest(unittest.TestCase):
    def setUp(self):
        self.process = Process()
        self.messages = []
        self.session = Session(self.process, "/scratch/work", queue.Queue(),
                               lambda **message: self.messages.append(message))

    def test_host_immediate_eof_and_eof_after_hello_never_launch(self):
        command=['host.py','--codex','/unused','--auth-file','/unused','--extension-id','fixture','chrome-extension://fixture/']
        for messages in ([None], [{'type':'hello'},None]):
            with self.subTest(messages=messages), patch.object(sys,'argv',command), \
                 patch.object(host,'read_message',side_effect=messages), \
                 patch.object(host,'send_browser') as send, patch.object(host,'launch') as launch:
                self.assertEqual(host.main(),0)
                launch.assert_not_called()
                self.assertEqual(send.call_count, 0 if messages==[None] else 1)

    def test_claude_selection_fails_closed_without_starting_codex(self):
        command=['host.py','--codex','/unused','--auth-file','/unused','--extension-id','fixture','chrome-extension://fixture/']
        with patch.object(sys,'argv',command), \
             patch.object(host,'read_message',return_value={'type':'select_provider','provider':'claude'}), \
             patch.object(host,'discover_provider',return_value=None), \
             patch.object(host,'send_browser') as send, patch.object(host,'launch') as launch:
            self.assertEqual(host.main(),0)
            launch.assert_not_called()
            send.assert_called_once_with(type='error', diagnostic='cli_not_found', message='Claude Code CLI not found.')

    def test_agy_selection_fails_closed_without_starting_codex(self):
        command=['host.py','--codex','/unused','--auth-file','/unused','--extension-id','fixture','chrome-extension://fixture/']
        with patch.object(sys,'argv',command), \
             patch.object(host,'read_message',return_value={'type':'select_provider','provider':'agy'}), \
             patch.object(host,'discover_provider',return_value=None), \
             patch.object(host,'send_browser') as send, patch.object(host,'launch') as launch:
            self.assertEqual(host.main(),0)
            launch.assert_not_called()
            send.assert_called_once_with(type='error', diagnostic='cli_not_found', message='Antigravity CLI not found.')

    def test_authentication_failures(self):
        self.ask()
        self.respond(self.requests()[-1], {})
        with self.assertRaises(CodexLoginError):
            self.respond(self.requests()[-1], {"account": None})
        self.session.call("account/read", {}, lambda result: None)
        with self.assertRaises(CodexLoginError):
            self.session.rpc_message({"id": self.requests()[-1]["id"],
                                      "error": {"message": "Your access token has expired"}})

    def test_authentication_failure_after_turn_started(self):
        self.start_turn()
        params = {"threadId": self.session.thread, "turnId": self.session.turn}
        self.session.rpc_message({"method": "error", "params": {
            **params, "error": {"codexErrorInfo": "unauthorized"}, "willRetry": False}})
        with self.assertRaises(CodexLoginError):
            self.session.rpc_message({"method": "turn/completed", "params": {
                **params, "turn": {"id": self.session.turn, "status": "failed"}}})

    def requests(self):
        return [json.loads(line) for line in self.process.stdin.getvalue().splitlines()]

    def respond(self, request, result):
        self.session.rpc_message({"id": request["id"], "result": result})

    def ask(self):
        self.session.browser_message({"type": "ask", "question": "What?", "page": {
            "source": "selection", "text": "Hello", "title": "Title", "origin": "https://example.test"}})

    def initialize(self):
        self.respond(self.requests()[-1], {})
        self.respond(self.requests()[-1], {"account": {"type": "chatgpt"}})

    def start_thread(self):
        self.ask()
        self.initialize()
        request = self.requests()[-1]
        self.assertEqual(request["method"], "thread/start")
        self.assertEqual(request["params"]["sandbox"], "read-only")
        self.assertEqual(request["params"]["approvalPolicy"], "never")
        self.assertEqual(request["params"]["runtimeWorkspaceRoots"], ["/scratch/work"])
        self.assertEqual(request["params"]["dynamicTools"], [])
        self.respond(request, {"approvalPolicy": "never", "sandbox": {"type": "readOnly"},
                               "thread": {"id": "thread"}})

    def start_turn(self):
        self.start_thread()
        request = self.requests()[-1]
        self.assertEqual(request["method"], "turn/start")
        self.assertEqual(json.loads(request["params"]["input"][0]["text"])["page"]["text"], "Hello")
        self.respond(request, {"turn": {"id": "turn"}})

    def test_stream_followup_and_reject_server_requests(self):
        self.start_turn()
        self.session.rpc_message({"id": 99, "method": "tool/call"})
        self.assertEqual(self.requests()[-1]["error"]["code"], -32601)
        for thread, turn, text in [("other", "turn", "wrong"), ("thread", "other", "wrong"),
                                   ("thread", "turn", "answer")]:
            self.session.rpc_message({"method": "item/agentMessage/delta", "params": {
                "threadId": thread, "turnId": turn, "delta": text}})
        self.session.rpc_message({"method": "turn/completed", "params": {
            "threadId": "thread", "turn": {"id": "turn", "status": "completed"}}})
        self.assertEqual(self.messages, [{"type": "delta", "text": "answer"},
                                         {"type": "done", "status": "completed", "message": None}])
        self.ask()
        self.assertEqual(self.requests()[-1]["method"], "turn/start")
        self.assertEqual(self.requests()[-1]["params"]["threadId"], "thread")

    def test_cancel_before_turn_id_and_resume(self):
        self.start_thread()
        turn_request = self.requests()[-1]
        self.session.browser_message({"type": "cancel"})
        self.respond(turn_request, {"turn": {"id": "turn"}})
        interrupt = self.requests()[-1]
        self.assertEqual(interrupt["method"], "turn/interrupt")
        self.session.rpc_message({"id": interrupt["id"], "error": {"message": "already finished"}})
        self.session.rpc_message({"method": "item/agentMessage/delta", "params": {
            "threadId": "thread", "turnId": "turn", "delta": "late"}})
        self.session.rpc_message({"method": "turn/completed", "params": {
            "threadId": "thread", "turn": {"id": "turn", "status": "completed"}}})
        self.assertEqual(self.messages, [{"type": "done", "status": "interrupted", "message": None}])
        self.ask()
        self.assertEqual(self.requests()[-1]["method"], "turn/start")

    def test_cancel_during_initialization_and_permission_check(self):
        self.ask()
        self.session.browser_message({"type": "cancel"})
        self.initialize()
        self.respond(self.requests()[-1], {"approvalPolicy": "never", "sandbox": {"type": "readOnly"},
                                          "thread": {"id": "thread"}})
        self.assertEqual(self.messages[-1]["status"], "interrupted")
        self.assertFalse(any(r.get("method") == "turn/start" for r in self.requests()))
        other = Session(Process(), "/scratch/work", queue.Queue(), lambda **_: None)
        with self.assertRaises(SessionError):
            other.thread_ready({"approvalPolicy": "never", "sandbox": {"type": "workspaceWrite"}})

    def test_catalog_pagination_and_default_fallback(self):
        self.session.browser_message({"type": "models"})
        self.initialize()
        self.respond(self.requests()[-1], {"data": [
            {"model": "hidden", "hidden": True},
            {"model": "one", "supportedReasoningEfforts": [
                {"reasoningEffort": "low"}, {"reasoningEffort": "ultra"}],
             "defaultReasoningEffort": "ultra"}], "nextCursor": "next"})
        self.assertEqual(self.requests()[-1]["params"], {"cursor": "next"})
        self.respond(self.requests()[-1], {"data": [], "nextCursor": None})
        self.assertEqual(self.requests()[-1]["method"], "thread/start")
        self.respond(self.requests()[-1], {"model": "one", "reasoningEffort": "low"})
        self.assertEqual(self.messages[-1], {"type": "models", "defaultModel": "one", "models": [
            {"id": "one", "label": "one", "efforts": ["low"], "defaultEffort": "low"}]})
        self.assertTrue(self.session.catalog_complete)

    def test_invalid_input_does_not_start_provider(self):
        self.session.browser_message({"type": "ask", "question": "", "page": {}})
        self.assertEqual(self.messages[-1]["status"], "failed")
        self.assertEqual(self.requests(), [])

    def test_input_size_boundaries(self):
        for field, limit in (("question", 4000), ("text", 24000),
                             ("title", 300), ("origin", 2048)):
            with self.subTest(field=field):
                message = {"question": "Q", "page": {"source": "page", "text": "T",
                                                     "title": "T", "origin": "O"}}
                target = message if field == "question" else message["page"]
                target[field] = "x" * limit
                question_input(message)
                target[field] += "x"
                with self.assertRaises(SessionError):
                    question_input(message)

    def test_ultra_effort_is_rejected_before_start(self):
        self.session.browser_message({"type": "ask", "question": "What?", "effort": "ultra",
                                      "page": {"source": "page", "text": "T",
                                               "title": "T", "origin": "O"}})
        self.assertEqual(self.messages[-1]["status"], "failed")
        self.assertIn("Ultra effort", self.messages[-1]["message"])
        self.assertEqual(self.requests(), [])

    def test_disconnect_cleans_up_process_and_scratch(self):
        process = Mock()
        process.pid = 12345
        process.poll.return_value = None
        reader = Mock()
        scratch_paths = []

        def launch(scratch, _codex, _auth):
            scratch_paths.append(scratch)
            self.assertTrue(scratch.is_dir())
            self.assertEqual(scratch.parent.name, '.ContextBridge_temp')
            return process, scratch

        def start_reader(events, source, _read):
            if source == "browser":
                events.put(("browser", None))
            return reader

        args = ["host.py", "--codex", sys.executable,
                "--extension-id", "abc", "chrome-extension://abc/"]
        with tempfile.TemporaryDirectory() as folder, patch('runtime.Path.home', return_value=Path(folder)), \
             patch.object(sys, "argv", args), patch.object(host, "read_message", return_value={"type": "ask"}), \
             patch.object(host, "launch", side_effect=launch), patch.object(host, "send_browser"), \
             patch.object(host, "start_reader", side_effect=start_reader), \
             patch.object(host.os, "killpg") as killpg:
            self.assertEqual(host.main(), 0)
        killpg.assert_called_once_with(process.pid, host.signal.SIGKILL)
        process.wait.assert_called_once_with()
        reader.join.assert_called_once_with()
        self.assertFalse(scratch_paths[0].exists())

    def test_attachment_validation_and_capability(self):
        base = {"question": "Q", "page": {"source": "page", "text": "T", "title": "T", "origin": "O"}}
        data = {**base, "attachment": {"name": "notes.md", "text": "é" * 8192}}
        self.assertEqual(json.loads(question_input(data))["attachment"], data["attachment"])
        for bad in [None, {}, {"name": "a.pdf", "text": "text"},
                    {"name": "../a.txt", "text": "text"}, {"name": "a.txt", "text": "\x00"},
                    {"name": "a.txt", "text": "é" * 8193}, {"name": "a.txt", "text": "\ud800"},
                    {"name": "a.txt", "text": "   "}, {"name": "a.txt", "text": "text", "path": "/tmp"}]:
            with self.subTest(bad=repr(bad)), self.assertRaises(SessionError):
                question_input({**base, "attachment": bad})
        self.assertNotIn("attachment", json.loads(question_input(base)))
        bom = {"name": "bom.txt", "text": "\ufeffhello"}
        self.assertEqual(json.loads(question_input({**base, "attachment": bom}))["attachment"], bom)

    def test_capability_roundtrip_without_starting_provider(self):
        command = [sys.executable, "-B", str(Path(host.__file__)), "--codex", "/no/such/codex",
                   "--auth-file", "/no/such/auth", "--extension-id", "abc", "chrome-extension://abc/"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            payload = json.dumps({"type": "capabilities"}).encode()
            process.stdin.write(struct.pack("=I", len(payload)) + payload)
            process.stdin.flush()
            self.assertEqual(read_message(process.stdout), {"type": "capabilities", "attachment": "utf8-text-v1"})
            self.assertEqual(process.wait(timeout=5), 0)

    def test_chat_hello_acknowledges_without_starting_provider(self):
        command = [sys.executable, "-B", str(Path(host.__file__)), "--codex", "/no/such/codex",
                   "--auth-file", "/no/such/auth", "--extension-id", "abc", "chrome-extension://abc/"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            payload = json.dumps({"type": "hello"}).encode()
            process.stdin.write(struct.pack("=I", len(payload)) + payload)
            process.stdin.flush()
            self.assertEqual(read_message(process.stdout), {"type": "capabilities", "attachment": "utf8-text-v1"})
            process.stdin.close()
            self.assertEqual(process.wait(timeout=5), 0)

    def test_attachment_free_chat_advertises_its_own_capabilities(self):
        command = [sys.executable, "-B", str(Path(host.__file__)), "--codex", "/no/such/codex",
                   "--auth-file", "/no/such/auth", "--extension-id", "abc", "chrome-extension://abc/"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            payload = json.dumps({"type": "ask"}).encode()
            process.stdin.write(struct.pack("=I", len(payload)) + payload)
            process.stdin.flush()
            self.assertEqual(read_message(process.stdout), {"type": "capabilities", "attachment": "utf8-text-v1"})
            self.assertEqual(read_message(process.stdout)["diagnostic"], "cli_not_found")
            self.assertEqual(process.wait(timeout=5), 0)

    def test_browser_frame_validation(self):
        payload = json.dumps({"type": "cancel"}).encode()
        self.assertEqual(read_message(io.BytesIO(struct.pack("=I", len(payload)) + payload)), {"type": "cancel"})
        with self.assertRaises(SessionError):
            read_message(io.BytesIO(struct.pack("=I", 10) + b"{}"))
        with self.assertRaises(SessionError):
            read_message(io.BytesIO(struct.pack("=I", host.MAX_MESSAGE + 1)))


if __name__ == "__main__":
    unittest.main()
