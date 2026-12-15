"""Quarantined stream fixture; no real Claude executable or model requests."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'native'))
sys.path.insert(0,str(ROOT/'native/experimental'))
from common import SessionError, question_input
from claude_stream import MAX_FRAME, MAX_OUTPUT, Stream, StreamError

ID='220e8400-e29b-41d4-a716-446655440000'
OTHER='550e8400-e29b-41d4-a716-446655440000'
def line(value):return json.dumps(value).encode()+b'\n'
def init(s=ID):return {'type':'system','subtype':'init','session_id':s}
def result(s=ID):return {'type':'result','subtype':'success','is_error':False,'session_id':s}
def delta(text):return {'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'text_delta','text':text}}}

class ClaudeStreamTests(unittest.TestCase):
    def test_thinking_token_metadata_is_session_bound_and_never_rendered(self):
        parser = Stream(read_tools=())
        notice = {'type':'system', 'subtype':'thinking_tokens', 'session_id':ID}
        self.assertEqual(parser.feed(line(init()) + line(notice) + line(delta('answer'))),
                         [{'type':'delta', 'text':'answer'}])
        with self.assertRaises(StreamError):
            parser.feed(line(dict(notice, session_id=OTHER)))

    def test_followup_accepts_one_same_session_header_before_content(self):
        def followup():
            parser = Stream(read_tools=())
            parser.feed(line(init()) + line(result()))
            parser.next_turn()
            return parser

        parser = followup()
        self.assertEqual(parser.feed(line(init()) + line(delta('again')) + line(result())),
                         [{'type':'delta', 'text':'again'}, {'type':'done'}])
        for events in ([init(OTHER)], [init(), init()], [delta('early'), init()],
                       [dict(init(), tools=['Read'])], [dict(init(), mcp_servers=['server'])]):
            with self.subTest(events=events), self.assertRaises(StreamError):
                followup().feed(b''.join(map(line, events)))

    def test_read_tool_lifecycle_and_unexpected_tools_fail_closed(self):
        parser=Stream();parser.feed(line(init()))
        for tool in ('Read','Grep','Glob'):
            ident='fixture-'+tool
            events=[{'type':'stream_event','event':{'type':'content_block_start','content_block':{'type':'tool_use','name':tool,'id':ident}}},
                    {'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'input_json_delta','partial_json':'{}'}}},
                    {'type':'assistant','message':{'content':[{'type':'tool_use','name':tool,'id':ident}]}},
                    {'type':'stream_event','event':{'type':'message_delta','delta':{'stop_reason':'tool_use'}}},
                    {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':ident,'content':'synthetic-private'}]}}]
            for event in events:self.assertEqual(parser.feed(line(event)),[])
        self.assertEqual(parser.feed(line(delta('answer'))),[{'type':'delta','text':'answer'}])
        parser.feed(line(result()));self.assertEqual(parser.finish(),ID)
        for tool in ('Bash','Write','Edit','Agent','mcp__server__tool'):
            parser=Stream();parser.feed(line(init()))
            with self.assertRaises(StreamError):parser.feed(line({'type':'stream_event','event':{'type':'content_block_start',
                'content_block':{'type':'tool_use','name':tool,'id':'fixture'}}}))
        parser=Stream();parser.feed(line(init()))
        with self.assertRaises(StreamError):parser.feed(line({'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'unknown'}]}}))

    def test_documented_partial_lifecycle_emits_deltas_once_and_finishes(self):
        def stream(event):return {'type':'stream_event','session_id':ID,'parent_tool_use_id':None,'event':event}
        events=[init(),stream({'type':'message_start','message':{'content':[]}}),
                stream({'type':'content_block_start','index':0,'content_block':{'type':'text','text':''}}),
                stream({'type':'content_block_delta','index':0,'delta':{'type':'text_delta','text':'hello'}}),
                stream({'type':'content_block_stop','index':0}),
                stream({'type':'message_delta','delta':{'stop_reason':'end_turn'}}),
                stream({'type':'message_stop'}),
                {'type':'assistant','session_id':ID,'parent_tool_use_id':None,'message':{'content':[{'type':'text','text':'hello'}]}},result()]
        parser=Stream();output=[]
        for event in events:output.extend(parser.feed(line(event)))
        self.assertEqual(output,[{'type':'delta','text':'hello'},{'type':'done'}]);self.assertEqual(parser.finish(),ID)

    def test_reasoning_model_only_streams_visible_answer(self):
        parser = Stream(read_tools=())
        hidden = {'type': 'thinking', 'thinking': 'internal'}
        frames = [init(),
                  {'type':'stream_event','event':{'type':'content_block_start','content_block':hidden}},
                  {'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'thinking_delta','thinking':'internal'}}},
                  {'type':'stream_event','event':{'type':'content_block_delta','delta':{'type':'signature_delta','signature':'opaque'}}},
                  delta('answer'), {'type':'assistant','message':{'content':[hidden,{'type':'text','text':'answer'}]}},
                  result()]
        self.assertEqual(parser.feed(b''.join(map(line, frames))), [{'type':'delta','text':'answer'},{'type':'done'}])

    def test_session_checks_at_lifecycle_boundaries(self):
        for event in (init(),dict(delta('x'),session_id=OTHER),
                      {'type':'assistant','session_id':OTHER,'message':{'content':[{'type':'text','text':'x'}]}},result(OTHER)):
            parser=Stream(expected_session=ID);parser.feed(line(init()))
            with self.subTest(kind=event['type']):
                with self.assertRaises(StreamError):parser.feed(line(event))
                with self.assertRaises(StreamError):parser.finish()
        parser=Stream();parser.feed(line(init())+line(result()))
        with self.assertRaises(StreamError):parser.feed(line(result()))

    def test_fragmented_stream_and_session_association(self):
        parser=Stream(expected_session=ID)
        wire=b''.join(map(line,[init(),delta('α'),delta('two'),result()]))
        output=[]
        for byte in wire:output.extend(parser.feed(bytes([byte])))
        self.assertEqual(output,[{'type':'delta','text':'α'},{'type':'delta','text':'two'},{'type':'done'}])
        self.assertEqual(parser.finish(),ID)
        with self.assertRaises(StreamError):parser.feed(line(delta('late')))
        with self.assertRaises(StreamError):Stream(expected_session=OTHER).feed(line(init()))

    def test_turn_metadata_does_not_undo_completion_or_break_followup(self):
        rate_limit = {'type':'rate_limit_event','session_id':ID,
                      'rate_limit_info':{'status':'allowed_warning'}}
        suggestion = {'type':'prompt_suggestion','session_id':ID,'suggestion':'synthetic-private'}
        wire = b''.join(map(line, [init(), delta('answer'), rate_limit, result(), suggestion, rate_limit]))
        for chunk_size in (1, len(wire)):
            with self.subTest(chunk_size=chunk_size):
                parser = Stream(read_tools=())
                output = []
                for offset in range(0, len(wire), chunk_size):
                    output.extend(parser.feed(wire[offset:offset + chunk_size]))
                self.assertEqual(output, [{'type':'delta','text':'answer'}, {'type':'done'}])
                self.assertEqual(parser.finish(), ID)
                parser.next_turn()
                self.assertEqual(parser.feed(line(delta('follow-up')) + line(result())),
                                 [{'type':'delta','text':'follow-up'}, {'type':'done'}])

    def test_terminal_metadata_checks_shape_and_session_without_leaking_payload(self):
        suggestion = {'type':'prompt_suggestion','session_id':ID,'suggestion':'synthetic-private'}
        rate_limit = {'type':'rate_limit_event','session_id':ID,'rate_limit_info':{'status':'allowed'}}
        for event, category in ((dict(suggestion, session_id=OTHER), 'session_mismatch'),
                                (dict(suggestion, suggestion={}), 'invalid_event'),
                                (dict(rate_limit, rate_limit_info={'status':'synthetic-private'}), 'invalid_event')):
            with self.subTest(event=event['type'], category=category):
                parser = Stream()
                parser.feed(line(init()) + line(result()))
                with self.assertRaises(StreamError) as error:
                    parser.feed(line(event))
                self.assertEqual(error.exception.category, category)
                self.assertNotIn('synthetic-private', str(error.exception))

    def test_partial_trailing_record_cannot_become_output_for_a_followup(self):
        suggestion = {'type':'prompt_suggestion','session_id':ID,'suggestion':'synthetic-private'}
        for event in (suggestion, delta('stale text')):
            with self.subTest(kind=event['type']):
                first, trailing = line(init()) + line(result()), line(event)
                parser = Stream()
                self.assertEqual(parser.feed(first + trailing[:12]), [{'type':'done'}])
                parser.next_turn()
                remaining = trailing[12:] + line(delta('follow-up')) + line(result())
                if event is suggestion:
                    self.assertEqual(parser.feed(remaining), [{'type':'delta','text':'follow-up'}, {'type':'done'}])
                else:
                    with self.assertRaises(StreamError) as error:
                        parser.feed(remaining)
                    self.assertEqual(error.exception.category, 'unexpected_event')

    def test_rejects_tool_requests_and_unexpected_events_without_details(self):
        cases=[{'type':'stream_event','event':{'type':'content_block_start','content_block':{'type':'tool_use','name':'private'}}},
               {'type':'assistant','message':{'content':[{'type':'tool_use','name':'private'}]}},
               {'type':'stream_event','event':{'type':'message_delta','delta':{'stop_reason':'tool_use'}}},
               {'type':'system','subtype':'hook_started','message':'private'},
               {'type':'stream_event','parent_tool_use_id':'tool','event':{'type':'message_stop'}},
               dict(delta('wrong session'),session_id=OTHER),
               {'type':'result','subtype':'error','message':'private'}]
        for event in cases:
            with self.subTest(kind=event['type']):
                parser=Stream();parser.feed(line(init()))
                with self.assertRaises(StreamError) as error:parser.feed(line(event))
                self.assertNotIn('private',str(error.exception))
                with self.assertRaises(StreamError):parser.feed(line(result()))

    def test_sanitized_stream_failure_categories(self):
        cases=[({'type':'system','subtype':'hook_started','message':'private'},'hook_event'),
               ({'type':'system','subtype':'other','message':'private'},'unsupported_system_event'),
               ({'type':'result','subtype':'error','message':'private'},'result_error')]
        for event,category in cases:
            with self.subTest(category=category):
                parser=Stream();parser.feed(line(init()))
                with self.assertRaises(StreamError) as error:parser.feed(line(event))
                self.assertEqual(error.exception.category,category)
                self.assertNotIn('private',str(error.exception))

    def test_requesting_status_only_after_init_and_matching_session(self):
        event={'type':'system','subtype':'status','status':'requesting','session_id':ID}
        parser=Stream();parser.feed(line(init()))
        self.assertEqual(parser.feed(line(event)),[])
        parser.feed(line(result()));self.assertEqual(parser.finish(),ID)
        for bad in (dict(event,session_id=OTHER),dict(event,status='private')):
            parser=Stream();parser.feed(line(init()))
            with self.assertRaises(StreamError):parser.feed(line(bad))
        parser=Stream()
        with self.assertRaises(StreamError):parser.feed(line(event))

    def test_system_subtype_classification_is_allowlisted(self):
        for subtype,expected in [('status','system_status'),('compact_boundary','system_compact_boundary'),
                                 ('private-sensitive','unsupported_system_event'),([], 'unsupported_system_event')]:
            parser=Stream();parser.feed(line(init()))
            with self.assertRaises(StreamError) as error:
                parser.feed(line({'type':'system','subtype':subtype,'private':'secret'}))
            self.assertEqual(error.exception.category,expected)
            self.assertNotIn('secret',str(error.exception))

    def test_pre_init_event_categories_do_not_accept_or_expose_events(self):
        for kind,expected in [('result','missing_session_result'),('rate_limit_event','missing_session_rate_limit_event'),
                              ('control_request','missing_session_control_request'),('synthetic-secret','missing_session'),
                              (['synthetic-secret'],'missing_session')]:
            parser=Stream()
            with self.assertRaises(StreamError) as error:parser.feed(line({'type':kind,'private':'synthetic-secret'}))
            self.assertEqual(error.exception.category,expected)
            self.assertNotIn('synthetic-secret',str(error.exception))
        for subtype,startup,expected in [('error_during_execution','temp_dir_unusable',('error_during_execution','temp_dir_unusable')),
                                         ('synthetic-secret','synthetic-secret',('unknown','unknown')),
                                         ('success',None,('success','absent'))]:
            parser=Stream()
            with self.assertRaises(StreamError) as error:
                parser.feed(line({'type':'result','subtype':subtype,'startup_failure_reason':startup,'errors':['synthetic-secret']}))
            self.assertEqual((error.exception.result_subtype,error.exception.startup_failure),expected)
            self.assertEqual(error.exception.category,'missing_session_result')
            self.assertNotIn('synthetic-secret',str(error.exception))

    def test_authentication_markers_in_startup_and_assistant_errors(self):
        for message in (
            {'type':'result','subtype':'error_during_execution','startup_failure_reason':'gateway_signin_required'},
            {'type':'result','subtype':'error_during_execution','errors':['Authentication failed: private detail']},
            {'type':'result','subtype':'error_during_execution','result':'OAuth token has expired. Sign in again.'},
            {'type':'assistant','error':'authentication_failed'},
        ):
            for initialized in (True, False):
                with self.subTest(message=message, initialized=initialized):
                    parser = Stream()
                    if initialized:
                        parser.feed(line(init()))
                    with self.assertRaises(StreamError) as failure:
                        parser.feed(line(message))
                    self.assertEqual(failure.exception.category, 'login_failed')
                    self.assertNotIn('private detail', str(failure.exception))

    def test_retry_event_is_bounded_validated_and_safe(self):
        retry={'type':'system','subtype':'api_retry','session_id':ID,'attempt':1,'max_retries':10,
               'retry_delay_ms':500.5,'error_status':429,'error':'rate_limit'}
        parser=Stream();parser.feed(line(init()));self.assertEqual(parser.feed(line(retry)),[])
        parser.feed(line(result()));self.assertEqual(parser.finish(),ID)
        for changes,category in [({'error_status':None},'api_no_response'),
                                 ({'error_status':401,'error':'authentication_failed'},'api_http_401'),
                                 ({'error_status':403,'error':'private'},'api_http_403'),
                                 ({'error_status':None,'error':'authentication_failed'},'api_authentication_failed'),
                                 ({'error_status':500,'error':'oauth_org_not_allowed'},'api_oauth_org_not_allowed'),
                                 ({'error_status':500,'error':'cloud_credential_error'},'api_cloud_credential_error'),
                                 ({'session_id':OTHER},'session_mismatch'),
                                 ({'attempt':True},'invalid_event'),({'max_retries':1001},'invalid_event'),
                                 ({'retry_delay_ms':float('inf')},'invalid_event')]:
            parser=Stream();parser.feed(line(init()))
            with self.assertRaises(StreamError) as error:parser.feed(line(dict(retry,**changes)))
            self.assertEqual(error.exception.category,category)

        for reason,expected in [('authentication_failed','authentication_failed'),('synthetic-secret','unknown')]:
            parser=Stream();parser.feed(line(init()))
            with self.assertRaises(StreamError) as error:
                parser.feed(line(dict(retry,error_status=401,error=reason)))
            self.assertEqual(error.exception.category,'api_http_401')
            self.assertEqual(error.exception.retry_reason,expected)
            self.assertNotIn('synthetic-secret',str(error.exception))

    def test_invalid_frames_and_bounded_output(self):
        for invalid in (b'\xff\n',b'{bad}\n',b'[]\n',b'x'*(MAX_FRAME+1)):
            parser=Stream()
            with self.assertRaises(StreamError):parser.feed(invalid)
        parser=Stream();parser.feed(line(init()))
        for _ in range(MAX_OUTPUT//4096):parser.feed(line(delta('x'*4096)))
        with self.assertRaises(StreamError):parser.feed(line(delta('x')))
        parser=Stream();parser.feed(line(init())+b'{')
        with self.assertRaises(StreamError):parser.finish()
        parser=Stream();parser.feed(line(init()))
        with self.assertRaises(StreamError):parser.feed(line(result(OTHER)))
        parser=Stream()
        with self.assertRaises(StreamError):parser.feed(line(result()))

    def test_common_validation_requires_page_and_limits_attachment(self):
        page={'source':'page','text':'fixture','title':'test','origin':'https://example.invalid'}
        payload=json.loads(question_input({'question':'test','page':page,'attachment':{'name':'x.txt','text':'\ufefffixture'}}))
        self.assertEqual(payload['attachment']['text'],'\ufefffixture')
        with self.assertRaises(SessionError):question_input({'question':'test'})
        with self.assertRaises(SessionError):question_input({'question':'test','page':page,'attachment':{'name':'x.txt','text':'x'*16385}})

    def run_fake(self,mode,resume=None,cancel=False):
        read_fd, write_fd = os.pipe(); os.close(write_fd)
        command=[sys.executable,'-B',str(ROOT/'native/experimental/sdk_group.py'),str(read_fd),
                 sys.executable,'-B',str(ROOT/'tests/claude_fake_cli.py'),mode]
        if resume:command+=['--resume',resume]
        try:
            process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                     env={'PATH':'/usr/bin:/bin','LANG':'C'},pass_fds=(read_fd,),start_new_session=True,bufsize=0)
        finally:os.close(read_fd)
        parser=Stream(expected_session=resume);events=[]
        try:
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                if not select.select([process.stdout],[],[],.1)[0]:continue
                chunk=os.read(process.stdout.fileno(),4096)
                if not chunk:break
                events.extend(parser.feed(chunk))
                if cancel and parser.session:break
            if not cancel:
                self.assertEqual(parser.finish(),ID)
                self.assertEqual(events,[{'type':'delta','text':'synthetic '},{'type':'delta','text':'response'},{'type':'done'}])
            else:
                self.assertEqual(parser.session,ID)
                with self.assertRaises(StreamError):parser.finish()
        finally:
            # The fixture owns this group and signals it before reaping its leader.
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            process.wait(timeout=3);process.stdout.close()
        return process.returncode

    def test_fake_cli_first_turn_followup_and_cancel(self):
        self.run_fake('complete')
        self.run_fake('complete',resume=ID)
        self.assertIsNotNone(self.run_fake('hang',cancel=True))


if __name__=='__main__':unittest.main()
