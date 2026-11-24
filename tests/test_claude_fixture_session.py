"""Synthetic direct-child lifecycle tests; no Claude or credentials."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from common import SessionError
from claude_fixture_session import FixtureError, MAX_EVENTS, Session

SESSION='220e8400-e29b-41d4-a716-446655440000'
def message(question='synthetic'):
    return {'question':question,'page':{'source':'page','text':'synthetic page','title':'fixture','origin':'https://example.invalid'}}


class FixtureSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='claude-lifecycle-');self.addCleanup(self.temp.cleanup)
        self.modes=[];self.calls=[];self.processes=[]
    def factory(self,payload,session):
        self.calls.append((json.loads(payload),session))
        mode=self.modes.pop(0)
        args=[sys.executable,'-u','-B',str(ROOT/'tests/claude_fake_cli.py'),mode]
        if session:args+=['--resume',session]
        env={'HOME':self.temp.name,'TMPDIR':self.temp.name,'PATH':'/usr/bin:/bin','LANG':'C'}
        process=subprocess.Popen(args,cwd=self.temp.name,env=env,stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        self.processes.append(process)
        return process
    def session(self,**options):
        session=Session(self.factory,**options)
        self.addCleanup(lambda:self.assertTrue(session.close(timeout=3)))
        return session
    def drain(self,session):
        result=[]
        while True:
            event=session.receive(3);result.append(event)
            if event['type']=='done':return result

    def test_first_turn_and_followup_reuse_only_completed_session(self):
        self.modes=['complete','complete'];s=self.session()
        s.start(message('first'));first=self.drain(s)
        self.assertEqual(first,[{'type':'delta','text':'synthetic '},{'type':'delta','text':'response'},
                                {'type':'done','status':'completed'}])
        self.assertEqual(s.session_id,SESSION);self.assertTrue(s.cleanup_ok)
        s.start(message('followup'));self.assertEqual(self.drain(s),first)
        self.assertEqual([call[1] for call in self.calls],[None,SESSION])
        self.assertEqual([call[0]['question'] for call in self.calls],['first','followup'])

    def test_cancel_during_stream_kills_child_without_storing_session(self):
        self.modes=['stream-hang'];s=self.session()
        s.start(message());self.assertEqual(s.receive(3),{'type':'delta','text':'synthetic chunk'})
        s.cancel();self.assertEqual(s.receive(3),{'type':'done','status':'cancelled'})
        self.assertIsNone(s.session_id);self.assertTrue(s.cleanup_ok)
        self.assertIsNotNone(self.processes[0].returncode)

    def test_timeout_escalates_when_fake_child_ignores_termination(self):
        self.modes=['ignore-term'];s=self.session(turn_timeout=.2,terminate_timeout=.1,kill_timeout=1)
        start=time.monotonic();s.start(message());events=self.drain(s)
        self.assertEqual(events[-1],{'type':'done','status':'error'})
        self.assertLess(time.monotonic()-start,2);self.assertTrue(s.cleanup_ok)
        self.assertEqual(self.processes[0].returncode,-signal.SIGKILL)

    def test_mismatch_and_nonzero_exit_do_not_replace_previous_session(self):
        self.modes=['complete','wrong-session','nonzero'];s=self.session()
        s.start(message());self.drain(s);self.assertEqual(s.session_id,SESSION)
        for _ in range(2):
            s.start(message());self.assertEqual(self.drain(s)[-1],{'type':'done','status':'error'})
            self.assertEqual(s.session_id,SESSION);self.assertTrue(s.cleanup_ok)

    def test_bounded_queue_stops_flood_and_delivers_terminal_event(self):
        self.modes=['flood'];s=self.session();s.start(message())
        s.worker.join(timeout=3);self.assertFalse(s.worker.is_alive())
        events=self.drain(s)
        self.assertLessEqual(len(events),MAX_EVENTS)
        self.assertEqual(events[-1],{'type':'done','status':'error'});self.assertTrue(s.cleanup_ok)

    def test_bad_frame_and_invalid_context_fail_without_details(self):
        self.modes=['bad'];s=self.session()
        with self.assertRaises(SessionError):s.start({'question':'no page'})
        self.assertFalse(self.calls)
        s.start(message());self.assertEqual(self.drain(s),[{'type':'done','status':'error'}]);self.assertTrue(s.cleanup_ok)

    def test_close_deadline_reports_stalled_factory_not_verified(self):
        started=threading.Event();release=threading.Event();self.modes=['hang']
        def stalled(payload,session):
            started.set();release.wait(5)
            return self.factory(payload,session)
        s=Session(stalled);s.start(message())
        try:
            self.assertTrue(started.wait(2));self.assertFalse(s.close(timeout=.05))
        finally:
            release.set();s.worker.join(timeout=3)
        self.assertFalse(s.worker.is_alive());self.assertTrue(s.cleanup_ok)
        self.assertEqual(self.drain(s),[{'type':'done','status':'cancelled'}])

    def test_failed_cleanup_blocks_future_turns_and_does_not_save_session(self):
        self.modes=['complete'];s=Session(self.factory)
        original=s._stop
        def unverified(process):
            self.assertTrue(original(process))  # Clean the synthetic child safely.
            return False
        with patch.object(s,'_stop',side_effect=unverified):
            s.start(message())
            self.assertEqual(self.drain(s)[-1],{'type':'done','status':'cleanup_failed'})
        self.assertIsNone(s.session_id)
        with self.assertRaises(FixtureError):s.start(message())
        self.assertFalse(s.close())


if __name__=='__main__':unittest.main()
