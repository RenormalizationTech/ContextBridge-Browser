"""Synthetic Claude CLI lifecycle experiment; never launch a real provider.

The supplied factory must create only a trusted fake process. No sandbox,
credential handling, browser integration, or descendant cleanup is provided.
"""
import os
import queue
import select
import subprocess
import threading
import time

from common import question_input
from claude_stream import Stream

MAX_EVENTS = 64


class FixtureError(Exception):
    pass


class Session:
    """One worker owns the fake direct child; cancel and receive are thread-safe."""
    def __init__(self, factory, *, turn_timeout=5, terminate_timeout=.25, kill_timeout=1):
        if min(turn_timeout, terminate_timeout, kill_timeout) <= 0:
            raise ValueError('Invalid fixture deadlines.')
        self.factory = factory
        self.turn_timeout = turn_timeout
        self.terminate_timeout = terminate_timeout
        self.kill_timeout = kill_timeout
        self.events = queue.Queue(maxsize=MAX_EVENTS)
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.worker = None
        self.active = False
        self.session_id = None
        self.cleanup_ok = None
        self.closed = False

    def start(self, message):
        payload = question_input(message)
        with self.lock:
            if self.closed or self.active or self.cleanup_ok is False:
                raise FixtureError('Fixture session unavailable.')
            if not self.events.empty():
                raise FixtureError('Drain fixture events before the next turn.')
            self.cancelled.clear()
            self.cleanup_ok = None
            self.active = True
            self.worker = threading.Thread(target=self._run, args=(payload, self.session_id), daemon=True)
            try:
                self.worker.start()
            except RuntimeError:
                self.active = False
                raise FixtureError('Fixture worker unavailable.') from None

    def cancel(self):
        self.cancelled.set()

    def receive(self, timeout):
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            raise FixtureError('Fixture event timed out.') from None

    def close(self, timeout=3):
        with self.lock:
            self.closed = True
            self.cancelled.set()
            worker = self.worker
        if worker is not None:
            worker.join(timeout=timeout)
            return not worker.is_alive() and self.cleanup_ok is True
        return True

    def _stop(self, process):
        """Bound waits for this direct child only; no process-group assumptions."""
        try:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=self.terminate_timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=self.kill_timeout)
            return True
        except (OSError, subprocess.TimeoutExpired):
            return False
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    try: stream.close()
                    except OSError: pass

    def _run(self, payload, expected):
        process = None
        outcome = 'error'
        accepted_session = None
        try:
            if self.cancelled.is_set():
                outcome = 'cancelled'
                return
            process = self.factory(payload, expected)
            parser = Stream(expected_session=expected)
            os.set_blocking(process.stdout.fileno(), False)
            deadline = time.monotonic() + self.turn_timeout
            while True:
                if self.cancelled.is_set():
                    outcome = 'cancelled'
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if not select.select([process.stdout], [], [], min(remaining, .05))[0]:
                    continue
                try:
                    chunk = os.read(process.stdout.fileno(), 8192)
                except BlockingIOError:
                    continue
                if not chunk:
                    accepted_session = parser.finish()
                    try: code = process.wait(timeout=min(remaining, .25))
                    except subprocess.TimeoutExpired: break
                    if code == 0:
                        outcome = 'completed'
                    break
                for event in parser.feed(chunk):
                    if event['type'] == 'delta':
                        # Keep one queue slot for the final outcome.
                        if self.events.qsize() >= MAX_EVENTS - 1:
                            raise FixtureError('Fixture output queue full.')
                        self.events.put_nowait(event)
        except Exception:
            # Neither fake-process nor parser details are surfaced to callers.
            outcome = 'error'
        finally:
            cleaned = self._stop(process) if process is not None else True
            with self.lock:
                self.cleanup_ok = cleaned
                if not cleaned:
                    outcome = 'cleanup_failed'
                if outcome == 'completed' and not self.cancelled.is_set():
                    self.session_id = accepted_session
                elif outcome == 'completed':
                    outcome = 'cancelled'
                self.events.put_nowait({'type':'done', 'status':outcome})
                self.active = False
