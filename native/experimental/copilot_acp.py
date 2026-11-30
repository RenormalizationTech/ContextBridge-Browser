"""Experimental ACP v1 client. Not integrated or suitable for production use.

The caller supplies a confined process with binary stdio. This module neither
launches nor authenticates Copilot and cannot enforce CLI-side tool isolation.
"""
import functools
import json
import queue
import subprocess
import threading

MAX_LINE = 256 * 1024
MAX_TEXT = 256 * 1024


class ACPError(Exception):
    pass


class ACPLoginError(ACPError):
    """A correlated ACP reply explicitly requires authentication."""


def serialized(method):
    @functools.wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapped


class Client:
    def __init__(self, process, stop_process=None):
        self.process = process
        self.stop_process = stop_process
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.events = queue.Queue(maxsize=128)
        self.next_id = 0
        self.pending = None
        self.initialized = False
        self.session_id = None
        self.cancelled = False
        self.text_bytes = 0
        self.closed = False
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _enqueue(self, message):
        while not self.stopping.is_set():
            try:
                self.events.put(message, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(MAX_LINE + 1)
                if not line:
                    self._enqueue(ACPError("ACP stream closed."))
                    return
                if len(line) > MAX_LINE or not line.endswith(b"\n"):
                    self._enqueue(ACPError("Invalid ACP frame."))
                    return
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    self._enqueue(ACPError("Invalid ACP frame."))
                    return
                if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                    self._enqueue(ACPError("Invalid ACP message."))
                    return
                if not self._enqueue(message):
                    return
        except (OSError, ValueError):
            self._enqueue(ACPError("ACP stream failed."))

    def _send(self, message):
        if self.closed:
            raise ACPError("ACP client is closed.")
        data = (json.dumps(message, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
        if len(data) > MAX_LINE:
            raise ACPError("ACP message is too large.")
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise ACPError("ACP input failed.") from None

    def _request(self, method, params):
        if self.pending is not None:
            raise ACPError("An ACP request is already pending.")
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        self.pending = (self.next_id, method)

    @serialized
    def initialize(self):
        if self.next_id or self.session_id:
            raise ACPError("ACP client already initialized.")
        self._request("initialize", {"protocolVersion": 1, "clientCapabilities": {}})

    @serialized
    def new_session(self, cwd):
        if self.pending or not self.initialized or self.session_id is not None:
            raise ACPError("ACP initialization is required.")
        self._request("session/new", {"cwd": str(cwd), "mcpServers": []})

    @serialized
    def prompt(self, text):
        if not self.session_id or not isinstance(text, str) or not text:
            raise ACPError("A session and prompt are required.")
        if self.pending is not None:
            raise ACPError("An ACP request is already pending.")
        self.cancelled = False
        self.text_bytes = 0
        self._request("session/prompt", {"sessionId": self.session_id,
                                        "prompt": [{"type": "text", "text": text}]})

    @serialized
    def cancel(self):
        if self.pending and self.pending[1] == "session/prompt" and not self.cancelled:
            self.cancelled = True
            self._send({"jsonrpc": "2.0", "method": "session/cancel",
                        "params": {"sessionId": self.session_id}})

    def receive(self, timeout):
        try:
            message = self.events.get(timeout=timeout)
        except queue.Empty:
            raise ACPError("ACP response timed out.") from None
        return self._handle(message)

    @serialized
    def _handle(self, message):
        if self.closed:
            raise ACPError("ACP client is closed.")
        if isinstance(message, ACPError):
            raise message
        method = message.get("method")
        if method and "id" in message:
            if method == "session/request_permission":
                params = message.get("params") or {}
                options = params.get("options") if isinstance(params, dict) else None
                reject = next((o for o in options if isinstance(o, dict) and
                               o.get("kind") == "reject_once" and
                               isinstance(o.get("optionId"), str)), None) if isinstance(options, list) else None
                outcome = {"outcome": "selected", "optionId": reject["optionId"]} if reject and not self.cancelled else {"outcome": "cancelled"}
                self._send({"jsonrpc": "2.0", "id": message["id"], "result": {"outcome": outcome}})
            else:
                self._send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Method not supported."}})
            return None
        if method == "session/update":
            params = message.get("params") or {}
            if not isinstance(params, dict) or params.get("sessionId") != self.session_id or not self.pending or self.pending[1] != "session/prompt":
                return None
            update = params.get("update") or {}
            if not isinstance(update, dict):
                return None
            content = update.get("content")
            if update.get("sessionUpdate") == "agent_message_chunk" and isinstance(content, dict) and content.get("type") == "text" and isinstance(content.get("text"), str):
                text = content["text"]
                try:
                    self.text_bytes += len(text.encode("utf-8"))
                except UnicodeEncodeError:
                    raise ACPError("Invalid ACP text.") from None
                if self.text_bytes > MAX_TEXT:
                    raise ACPError("ACP response is too large.")
                if not self.cancelled:
                    return ("delta", text)
            return None
        if "id" not in message or not self.pending or message["id"] != self.pending[0]:
            return None
        request = self.pending[1]
        self.pending = None
        if "error" in message:
            error = message["error"]
            if ("result" not in message and type(message["id"]) is int
                    and isinstance(error, dict) and type(error.get("code")) is int
                    and self._login_failed(error)):
                raise ACPLoginError("ACP request failed.")
            raise ACPError("ACP request failed.")
        result = message.get("result")
        if not isinstance(result, dict):
            raise ACPError("Invalid ACP response.")
        if request == "initialize" and result.get("protocolVersion") != 1:
            raise ACPError("Unsupported ACP protocol version.")
        if request == "initialize":
            self.initialized = True
        if request == "session/new":
            session = result.get("sessionId")
            if not isinstance(session, str) or not session or len(session) > 1024:
                raise ACPError("Invalid ACP session.")
            self.session_id = session
        if request == "session/prompt":
            reason = result.get("stopReason")
            if reason not in ("end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"):
                raise ACPError("Invalid ACP stop reason.")
            return ("done", reason)
        return (request, None)

    def _login_failed(self, error):
        # ACP reserves -32000 for AuthRequired.
        return error["code"] == -32000

    @serialized
    def close(self):
        if self.closed:
            return
        self.closed = True
        self.stopping.set()
        try:
            self.process.stdin.close()
        except OSError:
            pass
        if self.stop_process is not None:
            self.stop_process(self.process)
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process.wait()
        self.reader.join(timeout=1)
        if not self.reader.is_alive():
            self.process.stdout.close()
