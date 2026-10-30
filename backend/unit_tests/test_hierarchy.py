import asyncio
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from app.core.document_chat import ModelLimits, fits_budget, input_units
from app.core.document_hierarchy import CURRENT_BUDGET, HierarchyConfig, JobBudget
from app.services.documents.document_structure_service import group_markdown
from app.services.documents import hierarchical_document_service as hierarchy
from app.services.llm import cancellable_chat_service as transport


class StructureTests(unittest.TestCase):
    def test_lossless_generic_structures_and_tail(self):
        examples = [
            'plain paragraph\n\n'*100+'TAIL exception: not allowed.',
            '# Odd\n### Jump\n\n| a | b |\n|---|---|\n'+('| 1 | unless 2 |\n'*100)+'Appendix END',
            '```python\n# not a heading\n'+('print("中文🙂")\n'*100)+'```\nTAIL',
            '🙂中文'*1000+'FINAL NEGATION: never',
            '\n\n\t  '+'x'*2000+'\r\nEND\n',
        ]
        for text in examples:
            with self.subTest(text=text[:20]):
                ranges = group_markdown(text, lambda s: len(s.encode()) <= 200, 100)
                self.assertEqual(''.join(text[r.start:r.end] for r in ranges), text)
                self.assertEqual(ranges[0].start, 0)
                self.assertEqual(ranges[-1].end, len(text))
                self.assertTrue(all(a.end == b.start for a,b in zip(ranges,ranges[1:])))
                self.assertTrue(all(len(text[r.start:r.end].encode())<=200 for r in ranges))

    def test_limits_do_not_drop_tail(self):
        with self.assertRaisesRegex(RuntimeError, 'group count'):
            group_markdown('x'*1000, lambda s: len(s)<=100, 2)
        with self.assertRaisesRegex(RuntimeError, 'no budget'):
            group_markdown('x', lambda s: False, 6)


class HierarchyTests(unittest.TestCase):
    def setUp(self):
        self.config = replace(HierarchyConfig(), note_bytes=1000)
        self.budget = JobBudget(self.config)
        self.token = CURRENT_BUDGET.set(self.budget)
        self.addCleanup(CURRENT_BUDGET.reset, self.token)
        self.limits = ModelLimits(4096, 512, 10)
        self.record = {'filename':'generic.md','markdown': 'Normal rule: permitted.\n\n'*180+'EXCEPTION at end: not permitted when 7 days overdue.'}

    def fake(self, messages, settings, limits):
        self.budget.charge(messages, limits)
        data = messages[-1]['content']
        if 'Extract question' in messages[0]['content']:
            return 'EXCEPTION: not permitted when 7 days overdue.' if 'EXCEPTION at end' in data else 'Normally permitted.'
        return 'Normally permitted, except not when 7 days overdue.'

    def test_tail_and_cross_group_exception_and_final(self):
        seen = []
        def fake(messages, settings, limits):
            seen.append(messages)
            return self.fake(messages,settings,limits)
        with patch.object(hierarchy, 'bounded_chat', side_effect=fake):
            answer = hierarchy.answer_hierarchy(self.record, 'Explain rule and exceptions', [], {}, self.limits, lambda: None)
        self.assertIn('7 days', answer)
        self.assertIn('EXCEPTION: not permitted', seen[-1][-1]['content'])
        extract_data = [m[-1]['content'].split('\n\nDATA:\n',1)[1] for m in seen if 'Extract question' in m[0]['content']]
        self.assertEqual(''.join(extract_data), self.record['markdown'])
        self.assertEqual(self.budget.calls,len(seen))
        self.assertTrue(all(fits_budget(m,self.limits if i==len(seen)-1 else replace(self.limits,max_output_tokens=768)) for i,m in enumerate(seen)))

    def test_partial_failure_no_final(self):
        with patch.object(hierarchy,'bounded_chat',side_effect=['first notes',RuntimeError('possibly truncated')]) as llm:
            with self.assertRaisesRegex(RuntimeError,'no partial answer'):
                hierarchy.answer_hierarchy(self.record,'overview',[],{},self.limits,lambda:None)
        self.assertEqual(llm.call_count,2)

    def test_permission_or_version_failure_before_model(self):
        with patch.object(hierarchy,'bounded_chat') as llm:
            with self.assertRaisesRegex(RuntimeError,'permission'):
                hierarchy.answer_hierarchy(self.record,'overview',[],{},self.limits,
                    lambda: (_ for _ in ()).throw(RuntimeError('permission changed')))
            llm.assert_not_called()

    def test_plan_cap_rejects_before_calls(self):
        self.budget.config = replace(self.config,calls=2)
        with patch.object(hierarchy,'bounded_chat') as llm:
            with self.assertRaisesRegex(RuntimeError,'shared call/input/output'):
                hierarchy.answer_hierarchy(self.record,'overview',[],{},self.limits,lambda:None)
            llm.assert_not_called()

    def test_readback_requires_literal_basis(self):
        self.assertEqual(hierarchy.selected_readback('the exception is 7','summarize'),[])
        windows=hierarchy.selected_readback('prefix\nexception is 7\ntail','Explain "exception is 7"')
        self.assertEqual(len(windows),1)
        self.assertEqual(windows[0].content,'prefix\nexception is 7\ntail')

    def test_budget_caps_and_time_reserve(self):
        self.budget.config = replace(self.config,input_units=100)
        with self.assertRaisesRegex(RuntimeError,'exhausted'):
            self.budget.charge([{'content':'x'*101}],self.limits)
        self.budget.config = self.config
        self.budget.final_reserved=True
        with patch('app.core.document_hierarchy.time.monotonic',return_value=self.budget.deadline-10):
            with self.assertRaisesRegex(RuntimeError,'time reserve'):
                self.budget.charge([{'content':'x'}],self.limits)

    def test_invalid_notes_fail_closed(self):
        for value in ('', ' ' * 5, 'x' * 1001):
            with self.subTest(value=value[:10]), patch.object(hierarchy,'bounded_chat',return_value=value):
                with self.assertRaisesRegex(RuntimeError,'no partial answer'):
                    hierarchy.answer_hierarchy(self.record,'overview',[],{},self.limits,lambda:None)

    def test_merge_progress_and_final_fit_exemption(self):
        # Exercise bounded orchestration independently of worst-case planner admission.
        from app.services.documents.document_structure_service import SourceRange
        planned = hierarchy.Plan(tuple(SourceRange(i,i+1) for i in range(4)), ((2,2),), 7, 100, 100)
        self.record['markdown']='abcd'
        self.budget.config=replace(self.config,note_bytes=3000)
        limits=replace(self.limits,context_tokens=5000)
        with patch.object(hierarchy,'plan_hierarchy',return_value=planned), patch.object(hierarchy,'bounded_chat',side_effect=['x'*1300]*4+['x'*2600]*2) as llm:
            with self.assertRaisesRegex(RuntimeError,'reduce the input'):
                hierarchy.answer_hierarchy(self.record,'overview',[],{},limits,lambda:None)
            self.assertEqual(llm.call_count,6) # real two-child merges must shrink
        # If merged notes fit the final input, no reduction ratio is required.
        self.budget=JobBudget(replace(self.config,note_bytes=3000,reduction=.9))
        CURRENT_BUDGET.set(self.budget)
        with patch.object(hierarchy,'plan_hierarchy',return_value=planned), patch.object(hierarchy,'bounded_chat',side_effect=['x'*1300]*4+['x'*1200]*2+['final']) as llm:
            result=hierarchy.answer_hierarchy(self.record,'overview',[],{},limits,lambda:None)
            self.assertEqual(result,'final')
            self.assertEqual(llm.call_count,7)


class CancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_cancels_and_joins_model(self):
        started, closed = asyncio.Event(),asyncio.Event()
        async def fake(*args):
            started.set()
            try:
                await asyncio.sleep(100)
            finally:
                closed.set()
        async def disconnected():
            return started.is_set()
        def operation():
            return transport.CURRENT_TRANSPORT.get().call([],{},ModelLimits(4096,500,10))
        with patch.object(transport,'async_bounded_chat',side_effect=fake):
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                await transport.execute_cancellable(operation,disconnected,2)
        self.assertTrue(closed.is_set())
        self.assertFalse(any(t is not asyncio.current_task() and not t.done() for t in asyncio.all_tasks()))

    async def test_deadline_cancels_and_joins_model(self):
        closed=asyncio.Event()
        async def fake(*args):
            try: await asyncio.sleep(100)
            finally: closed.set()
        async def disconnected(): return False
        def operation(): return transport.CURRENT_TRANSPORT.get().call([],{},ModelLimits(4096,500,10))
        with patch.object(transport,'async_bounded_chat',side_effect=fake):
            with self.assertRaisesRegex(RuntimeError,'deadline'):
                await transport.execute_cancellable(operation,disconnected,.05)
        self.assertTrue(closed.is_set())

    async def test_stop_reasons(self):
        for reason in ('length',None,'content_filter'):
            with self.assertRaisesRegex(RuntimeError,'truncated'):
                transport.completion({'choices':[{'finish_reason':reason,'message':{'content':'partial'}}]},'online')
        self.assertEqual(transport.completion({'choices':[{'finish_reason':'stop','message':{'content':'ok'}}]},'online'),'ok')


class AsyncHttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_payload_and_finish_reason(self):
        import httpx
        settings={'chat_provider':'online','chat_model':'mock','chat_base_url':'http://mock.invalid','chat_api_key':'mock-only'}
        limits=ModelLimits(4096,512,1)
        real_client=httpx.AsyncClient
        seen=[]
        def handle(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'answer'}}]})
        with patch.object(transport.httpx,'AsyncClient',side_effect=lambda **kw: real_client(transport=httpx.MockTransport(handle),**kw)):
            result=await transport.async_bounded_chat([{'role':'user','content':'q'}],settings,limits)
        self.assertEqual(result,'answer')
        self.assertEqual(seen[0]['max_tokens'],512)
        self.assertEqual(seen[0]['messages'][0]['content'],'q')

    async def test_stream_timeout_closes_response_and_releases_slot(self):
        import httpx
        closed=asyncio.Event()
        class Slow(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'{'
                await asyncio.sleep(100)
            async def aclose(self): closed.set()
        real_client=httpx.AsyncClient
        mock=httpx.MockTransport(lambda r: httpx.Response(200,stream=Slow()))
        with patch.object(transport.httpx,'AsyncClient',side_effect=lambda **kw: real_client(transport=mock,**kw)):
            with self.assertRaisesRegex(RuntimeError,'timed out'):
                await transport.async_bounded_chat([{'role':'user','content':'q'}],
                    {'chat_provider':'ollama','chat_model':'mock','chat_base_url':'http://mock.invalid'},ModelLimits(4096,512,.02))
        self.assertTrue(closed.is_set())
        self.assertEqual(transport._SLOTS[asyncio.get_running_loop()]._value,1)
    async def test_concurrency_slot_is_shared_across_requests(self):
        import httpx
        active=maximum=0
        async def handle(request):
            nonlocal active,maximum
            active+=1
            maximum=max(maximum,active)
            try:
                await asyncio.sleep(.01)
                return httpx.Response(200,json={'done':True,'done_reason':'stop','message':{'content':'ok'}})
            finally:
                active-=1
        real_client=httpx.AsyncClient
        settings={'chat_provider':'ollama','chat_model':'mock','chat_base_url':'http://mock.invalid'}
        with patch.object(transport.httpx,'AsyncClient',side_effect=lambda **kw: real_client(transport=httpx.MockTransport(handle),**kw)):
            answers=await asyncio.gather(*(transport.async_bounded_chat([{'role':'user','content':'q'}],settings,ModelLimits(4096,512,1)) for _ in range(3)))
        self.assertEqual(answers,['ok']*3)
        self.assertEqual(maximum,1)


class IntegrationTests(unittest.TestCase):
    def test_hierarchy_entry_and_legacy_paths(self):
        from contextlib import ExitStack
        import test_document_chat as baseline
        from app.services.documents import document_chat_service as chat
        text='First rule allowed.\n\n'*1000+'Last exception: never after 7 days.'
        record={**baseline.RECORD, 'markdown':text, 'sha256':baseline.fulltext.content_hash(text),
                'total_chunks':1, 'source_ranges':[{'chunk_index':0,'start':0,'end':len(text)}]}
        chunk={'document_id':7,'chunk_index':0,'content':text}
        import os
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ,{**baseline.FLAGS,'DOCUMENT_HIERARCHY_ENABLED':'true'}))
            stack.enter_context(patch('urllib.request.urlopen',side_effect=AssertionError('network forbidden')))
            stack.enter_context(patch('psycopg.connect',side_effect=AssertionError('database forbidden')))
            stack.enter_context(patch.object(chat,'find_project_by_id',return_value={'id':3}))
            stack.enter_context(patch.object(chat,'get_user_settings',return_value=baseline.SETTINGS))
            stack.enter_context(patch.object(chat,'list_project_documents',return_value=[{'id':7,'filename':'a.md'}]))
            stack.enter_context(patch.object(chat,'get_project_document',return_value={'project_id':3,'status':'ready','processing_stage':'completed'}))
            stack.enter_context(patch.object(chat,'get_fulltext',return_value=record))
            stack.enter_context(patch.object(chat,'get_document_chunks',return_value=[chunk]))
            llm=stack.enter_context(patch.object(chat,'bounded_chat',return_value=baseline.route()))
            hierarchical=stack.enter_context(patch.object(chat,'answer_hierarchy',return_value='complete hierarchical answer'))
            rag=stack.enter_context(patch.object(chat,'execute_rag_chat',return_value=chat._response('local',baseline.SETTINGS)))
            result=chat.execute_project_chat(3,2,'Summarize a.md')
            self.assertEqual(result.answer,'complete hierarchical answer')
            self.assertEqual(result.answer_path, 'fulltext_hierarchical')
            self.assertEqual(result.sources[0].content,text)
            self.assertIsNone(result.sources[0].score)
            hierarchical.assert_called_once()
            llm.return_value=baseline.route('enumeration')
            refusal = chat.execute_project_chat(3,2,'List everything in a.md')
            self.assertIn('Exhaustive requests require the full text', refusal.answer)
            self.assertIsNone(refusal.answer_path)
            self.assertEqual(hierarchical.call_count,1)
            llm.return_value=baseline.route('local')
            self.assertEqual(chat.execute_project_chat(3,2,'Local fact in a.md',top_k=2).answer,'local')
            self.assertEqual(rag.call_args.kwargs['document_ids'],[7])
            self.assertEqual(rag.call_args.args[4],2)
            llm.return_value=baseline.route()
            hierarchical.side_effect=RuntimeError('possibly truncated')
            with self.assertRaisesRegex(RuntimeError, 'possibly truncated'):
                chat.execute_project_chat(3,2,'Summarize a.md')
            hierarchical.side_effect=None
            llm.return_value=baseline.route('local')
            # Bad hierarchy settings cannot break local routing or a direct answer.
            stack.enter_context(patch.dict(os.environ,{'DOCUMENT_HIERARCHY_MAX_CALLS':'invalid'}))
            self.assertEqual(chat.execute_project_chat(3,2,'Local fact in a.md').answer,'local')
            llm.return_value=baseline.route()
            with self.assertRaisesRegex(RuntimeError,'MAX_CALLS'):
                chat.execute_project_chat(3,2,'Summarize a.md')

class DatabaseCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_connection_registration_and_cancel(self):
        from app import database
        from unittest.mock import MagicMock
        conn=MagicMock()
        conn.closed=False
        session=transport.RequestTransport(asyncio.get_running_loop())
        token=transport.CURRENT_TRANSPORT.set(session)
        try:
            with patch.object(database.psycopg,'connect',return_value=conn) as connect:
                self.assertIs(await asyncio.to_thread(database.connect),conn)
            self.assertEqual(connect.call_args.kwargs['connect_timeout'],2)
            self.assertEqual(connect.call_args.kwargs['options'],'-c statement_timeout=5000')
            await session.stop()
            conn.cancel_safe.assert_called_once_with(timeout=1)
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                await asyncio.to_thread(database.connect)
        finally:
            transport.CURRENT_TRANSPORT.reset(token)
