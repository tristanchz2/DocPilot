import json
import unittest
from unittest.mock import MagicMock, patch

from app.services.llm.llm_service import chat_complete
from app.services.academic.concept_service import extract_concepts


class ConceptModelLimitsTests(unittest.TestCase):
    def test_concept_requests_set_budgets_without_forcing_json_mode(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "done_reason": "stop", "message": {"content": json.dumps({"concepts": [
                {"name": "Hash", "chunks": [0], "description": "Fixed length output"}
            ]})}
        }).encode()
        with patch("urllib.request.urlopen", return_value=response) as request:
            result = extract_concepts(["Hash produces fixed length output."], {"chat_provider": "ollama"})
        body = json.loads(request.call_args.args[0].data)
        self.assertEqual(body["options"]["num_ctx"], 8192)
        self.assertEqual(body["options"]["num_predict"], 1600)
        self.assertNotIn("format", body)
        self.assertEqual(result[0].name, "Hash")

    def test_truncated_concept_output_is_not_accepted(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"done_reason":"length","message":{"content":"{}"}}'
        with patch("urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "truncated"):
                chat_complete("system", "user", {"chat_provider": "ollama"}, max_output_tokens=1600)
