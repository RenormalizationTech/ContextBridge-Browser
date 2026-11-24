"""Disposable fake-only Claude Native Messaging host; never launches Claude."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'native'))
sys.path.insert(0, str(ROOT / 'native/experimental'))
from common import SessionError
from host import read_message, send_browser, start_reader
from claude_fixture_session import FixtureError, Session
from claude_request_fixture import request


def main():
    with tempfile.TemporaryDirectory(prefix='claude-browser-fake-') as scratch:
        def factory(payload, session_id):
            flags, wire = request({'type':'ask', **json.loads(payload)}, session_id)
            child = subprocess.Popen([sys.executable, '-B', str(ROOT/'tests/claude_browser_fake_cli.py'), *flags],
                cwd=scratch, env={'HOME':scratch, 'TMPDIR':scratch, 'PATH':'/usr/bin:/bin', 'LANG':'C'},
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            try:
                child.stdin.write(wire); child.stdin.close()
            except OSError:
                child.kill(); child.wait(timeout=2); raise
            return child
        session = Session(factory)
        events = queue.Queue(maxsize=64)
        start_reader(events, 'browser', lambda: read_message(sys.stdin.buffer.raw))
        selected = False; consented = False
        try:
            while True:
                try:
                    _, message = events.get(timeout=.03)
                    if message is None or isinstance(message, Exception): break
                    if not selected:
                        if message != {'type':'select_provider','provider':'claude'}:
                            send_browser(type='error', message='Claude fixture selection required.'); break
                        selected = True
                        send_browser(type='provider_selected', provider='claude', attachment='utf8-text-v1', protocol='claude-ask-v1', consent='claude-local-read-v1')
                    elif not consented:
                        if message != {'type':'consent','provider':'claude','grant':True}:
                            send_browser(type='error', message='Claude fixture consent required.'); break
                        consented=True;send_browser(type='consent',provider='claude',granted=True)
                    elif message.get('type') == 'ask':
                        try:
                            request(message)  # Reject unsupported preferences before passing sanitized payload.
                            session.start(message)
                        except (SessionError, FixtureError):
                            send_browser(type='done', status='failed', message='Claude fixture request is invalid or busy.')
                    elif message.get('type') == 'cancel': session.cancel()
                    else:
                        send_browser(type='error', message='Invalid Claude fixture request.'); break
                except queue.Empty:
                    pass
                try:
                    event = session.receive(.01)
                    if event['type'] == 'delta': send_browser(**event)
                    else:
                        status = {'completed':'completed', 'cancelled':'interrupted'}.get(event['status'], 'failed')
                        send_browser(type='done', status=status,
                                     message=None if status != 'failed' else 'Claude fixture failed.')
                except FixtureError:
                    pass
        finally:
            session.close(timeout=3)


if __name__ == '__main__': main()
