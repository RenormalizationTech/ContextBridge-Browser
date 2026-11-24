"""Fake-only ACP Native Messaging host. Never starts agy or handles credentials."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from common import SessionError, question_input
from host import read_message, send_browser, start_reader
from copilot_acp import ACPError, Client


def main():
    with tempfile.TemporaryDirectory(prefix='agy-browser-fake-') as scratch:
        child=subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/agy_browser_fake_acp.py')],
            cwd=scratch,env={'HOME':scratch,'TMPDIR':scratch,'PATH':'/usr/bin:/bin','LANG':'C'},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        client=Client(child); events=queue.Queue(maxsize=64); selected=False; ready=False; active=False
        deadline=time.monotonic()+5
        start_reader(events,'browser',lambda:read_message(sys.stdin.buffer.raw))
        try:
            while True:
                try:
                    _,message=events.get(timeout=.02)
                    if message is None or isinstance(message,Exception): break
                    if not selected:
                        if message != {'type':'select_provider','provider':'agy'}:
                            send_browser(type='error',message='Antigravity fixture selection required.');break
                        selected=True;client.initialize();deadline=time.monotonic()+5
                    elif message.get('type')=='ask':
                        try:
                            if not ready or active: raise SessionError('Fixture unavailable.')
                            if any(message.get(k) not in (None,'') for k in ('model','effort')): raise SessionError('Unsupported preference.')
                            client.prompt(question_input(message)); active=True; deadline=time.monotonic()+5
                        except (SessionError,ACPError,UnicodeError):
                            send_browser(type='done',status='failed',message='Antigravity fixture request is invalid or unavailable.')
                    elif message.get('type')=='cancel' and active:
                        client.cancel();deadline=time.monotonic()+3
                    else:
                        send_browser(type='error',message='Invalid Antigravity fixture request.');break
                except queue.Empty: pass
                if not selected: continue
                try: event=client.receive(.01)
                except ACPError as error:
                    if str(error)=='ACP response timed out.':
                        if (not ready or active) and time.monotonic()>deadline: raise
                        continue
                    raise
                if event is None: continue
                kind,value=event
                if kind=='initialize':client.new_session(scratch);deadline=time.monotonic()+5
                elif kind=='session/new':
                    ready=True;send_browser(type='provider_selected',provider='agy',attachment='utf8-text-v1',protocol='agy-page-acp-v1')
                elif kind=='delta':send_browser(type='delta',text=value)
                elif kind=='done':
                    active=False;status='completed' if value=='end_turn' else 'interrupted' if value=='cancelled' else 'failed'
                    send_browser(type='done',status=status,message=None if status!='failed' else 'Antigravity fixture failed.')
        except (ACPError,OSError,ValueError):
            try:send_browser(type='error',message='Antigravity fixture failed.')
            except OSError:pass
        finally:client.close()


if __name__=='__main__':main()
