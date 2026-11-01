import unittest
from unittest.mock import patch

from app.services.documents import summary_service as summaries
from app.services.rag.chunker.tokens import approx_token_count, detect_language


class SummaryBudgetTests(unittest.TestCase):
    def test_language_budgets_and_hard_limits(self):
        for body in ('This is a technical document. ' * 50, '本文介绍文档检索与上下文摘要。' * 50,
                     '中文 context retrieval 测试。' * 50, 'Das ist der technische Bericht. ' * 50):
            budget = summaries.chunk_summary_budget(body)
            self.assertEqual(budget, approx_token_count(body.strip(), detect_language(body.strip())) // 10)
            for output in (body * 3, '中' * 1000 + ' word' * 1000, 'Longword' * 1000):
                result = summaries.limit_chunk_summary(output, budget)
                self.assertLessEqual(approx_token_count(result, detect_language(result)), budget)
                self.assertNotIn('\ufffd', result)

    def test_short_outputs_are_not_padded(self):
        self.assertEqual(summaries.limit_chunk_summary(' Brief context. ', 20), 'Brief context.')
        self.assertEqual(summaries.limit_chunk_summary('anything', 0), '')
        self.assertEqual(summaries.chunk_summary_budget('tiny'), 0)

    def test_prompt_and_output_use_each_chunk_budget(self):
        chunks = ['word ' * 100, '中文内容' * 100, 'tiny']
        with patch.object(
            summaries, '_call_llm_for_chunk_json', return_value={'0': 'context ' * 200, '1': '文档上下文' * 200, '2': 'unwanted'}
        ) as model:
            result = summaries.generate_chunk_summaries('document', chunks, user_settings={'chat_model': 'test'})
        prompt = model.call_args.kwargs['user_prompt']
        for i in (0, 1):
            budget = summaries.chunk_summary_budget(chunks[i])
            self.assertIn(f'index="{i}" max_summary_tokens="{budget}"', prompt)
            self.assertLessEqual(approx_token_count(result[i], detect_language(result[i])), budget)
        self.assertEqual(result[2], '')
        self.assertNotIn('index="2"', prompt)

    def test_all_tiny_chunks_skip_model(self):
        with patch.object(summaries, '_call_llm_for_chunk_json') as model:
            self.assertEqual(summaries.generate_chunk_summaries('document', ['tiny', '短'], user_settings={'chat_model': 'test'}), ['', ''])
        model.assert_not_called()

    def test_batches_preserve_global_indices_and_missing_results(self):
        chunks = ['body ' * 100] * 3
        with patch.object(
            summaries, '_call_llm_for_chunk_json', side_effect=[{'0': 'first'}, {'2': 'third'}]
        ) as model:
            result = summaries.generate_chunk_summaries('document', chunks, user_settings={'chat_model': 'test'}, batch_size=2)
        self.assertEqual(result, ['first', '', 'third'])
        self.assertIn('index="2"', model.call_args.kwargs['user_prompt'])

    def test_failure_keeps_empty_summaries(self):
        with patch.object(
            summaries, '_call_llm_for_chunk_json', side_effect=RuntimeError('offline')
        ):
            self.assertEqual(summaries.generate_chunk_summaries('document', ['body ' * 100], user_settings={'chat_model': 'test'}), [''])


class ModelConfigurationTests(unittest.TestCase):
    def test_installed_model_is_checked_in_test_environment(self):
        with patch.dict('os.environ', {'PYTEST_CURRENT_TEST': 'configuration check'}), patch.object(
            summaries, 'get_json', return_value={'models': [{'name': 'llama3.2:latest'}]}
        ) as request:
            self.assertEqual(summaries.check_llm_configured({'chat_model': 'llama3.2'}), (True, ''))
        request.assert_called_once()

    def test_missing_model_is_not_accepted(self):
        with patch.object(summaries, 'get_json', return_value={'models': [{'name': 'other:latest'}]}):
            ok, reason = summaries.check_llm_configured({'chat_model': 'llama3.2'})
        self.assertFalse(ok)
        self.assertIn('not installed', reason)

    def test_provider_failure_is_not_accepted(self):
        from app.services.llm.model_errors import ModelServiceError
        with patch.object(summaries, 'get_json', side_effect=ModelServiceError('offline', code='provider_connection_error')):
            self.assertEqual(summaries.check_llm_configured({'chat_model': 'llama3.2'}), (False, 'offline'))
