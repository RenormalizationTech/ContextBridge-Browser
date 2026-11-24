"""Synthetic pipe tests for Copilot native-messaging output."""
import json
import os
from pathlib import Path
import struct
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'native'))
from copilot_output import BrowserOutput


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.read_fd,self.write_fd=os.pipe()
        self.addCleanup(os.close,self.read_fd)
        self.addCleanup(os.close,self.write_fd)
        self.disconnected=threading.Event()

    def test_ordered_native_frames_and_unicode(self):
        output=BrowserOutput(self.write_fd,self.disconnected)
        output(type='delta',text='hello')
        output(type='done',status='completed',text='🌳')
        for expected in ({'type':'delta','text':'hello'},{'type':'done','status':'completed','text':'🌳'}):
            length=struct.unpack('=I',os.read(self.read_fd,4))[0]
            self.assertEqual(json.loads(os.read(self.read_fd,length)),expected)
        self.assertFalse(self.disconnected.is_set())

    def test_full_pipe_times_out_and_fails_closed(self):
        output=BrowserOutput(self.write_fd,self.disconnected,timeout=.1)
        while True:
            try:os.write(self.write_fd,b'x'*4096)
            except BlockingIOError:break
        while True:
            try:os.write(self.write_fd,b'x')
            except BlockingIOError:break
        with self.assertRaises(BrokenPipeError): output(type='delta',text='fixture')
        self.assertTrue(self.disconnected.is_set())
        with self.assertRaises(BrokenPipeError): output(type='done')

    def test_partial_write_failure_never_sends_another_frame(self):
        output=BrowserOutput(self.write_fd,self.disconnected)
        real_write=os.write
        calls=[]
        def partial(fd,data):
            calls.append(len(data))
            if len(calls)==1:return real_write(fd,data[:3])
            raise BrokenPipeError('fixture')
        with patch('copilot_output.os.write',side_effect=partial):
            with self.assertRaises(BrokenPipeError):output(type='delta',text='fixture')
            with self.assertRaises(BrokenPipeError):output(type='done')
        self.assertEqual(len(calls),2)
        self.assertEqual(len(os.read(self.read_fd,3)),3)
        self.assertTrue(self.disconnected.is_set())

    def test_disconnect_interrupts_full_pipe_wait(self):
        output=BrowserOutput(self.write_fd,self.disconnected,timeout=5)
        while True:
            try:os.write(self.write_fd,b'x'*4096)
            except BlockingIOError:break
        while True:
            try:os.write(self.write_fd,b'x')
            except BlockingIOError:break
        errors=[]
        def write():
            try:output(type='delta',text='fixture')
            except BrokenPipeError:errors.append('closed')
        worker=threading.Thread(target=write);worker.start()
        try:
            time.sleep(.05);self.disconnected.set();worker.join(timeout=1)
            self.assertFalse(worker.is_alive());self.assertEqual(errors,['closed'])
        finally:
            self.disconnected.set();worker.join(timeout=1)

    def test_oversized_frame_fails_without_output(self):
        output=BrowserOutput(self.write_fd,self.disconnected,max_payload=16)
        with self.assertRaises(BrokenPipeError):output(type='delta',text='synthetic')
        os.set_blocking(self.read_fd,False)
        with self.assertRaises(BlockingIOError):os.read(self.read_fd,1)
        self.assertTrue(self.disconnected.is_set())


if __name__=='__main__':unittest.main()
