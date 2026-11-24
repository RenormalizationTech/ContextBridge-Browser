"""Bounded native-messaging output for the opt-in Copilot connection."""
import json
import os
import select
import struct
import threading
import time


class BrowserOutput:
    """Serialize complete frames; a failed or partial write ends the connection.

    The descriptor belongs to the host. It remains nonblocking for the lifetime
    of this single-provider host process; no other code may write to it.
    """
    def __init__(self, fd, disconnected, *, timeout=1, max_payload=1024*1024):
        if timeout <= 0 or max_payload <= 0:
            raise ValueError('Invalid output limits.')
        self.fd = fd
        self.disconnected = disconnected
        self.timeout = timeout
        self.max_payload = max_payload
        self.lock = threading.Lock()
        self.failed = threading.Event()
        os.set_blocking(fd, False)

    def _fail(self):
        self.failed.set()
        self.disconnected.set()
        raise BrokenPipeError('Copilot browser output unavailable.')

    def __call__(self, **message):
        if self.failed.is_set() or self.disconnected.is_set():
            self._fail()
        payload = json.dumps(message, ensure_ascii=True).encode('ascii')
        if len(payload) > self.max_payload:
            self._fail()
        frame = struct.pack('=I', len(payload)) + payload
        deadline = time.monotonic() + self.timeout
        acquired = False
        try:
            while not acquired:
                if self.failed.is_set() or self.disconnected.is_set(): self._fail()
                left = deadline - time.monotonic()
                if left <= 0: self._fail()
                acquired = self.lock.acquire(timeout=min(left, .05))
            offset = 0
            while offset < len(frame):
                if self.failed.is_set() or self.disconnected.is_set(): self._fail()
                left = deadline - time.monotonic()
                if left <= 0: self._fail()
                if not select.select([], [self.fd], [], min(left, .05))[1]: continue
                try:
                    count = os.write(self.fd, frame[offset:])
                except BlockingIOError:
                    continue
                if count <= 0: self._fail()
                offset += count
        except (OSError, ValueError):
            self._fail()
        finally:
            if acquired: self.lock.release()
