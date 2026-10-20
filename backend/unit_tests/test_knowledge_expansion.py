import json
import unittest
from unittest.mock import patch

from app.services import knowledge_expansion_service as service


class ExpansionTests(unittest.TestCase):
    def test_general_knowledge_uses_question_and_answer_with_no_retrieval_or_verification(self):
        with patch.object(service, "find_project_by_id", return_value={"id": 1}) as access, \
             patch.object(service, "get_user_settings", return_value={"chat_model": "test"}), \
             patch.object(service, "check_llm_configured", return_value=(True, "")), \
             patch.object(service, "bounded_chat", return_value="Illustrative example.") as model:
            result = service.generate_knowledge_expansion(1, 2, "Question", "Answer")
        self.assertEqual(result, "Illustrative example.")
        self.assertEqual(access.call_count, 2)
        messages = model.call_args.args[0]
        self.assertEqual(json.loads(messages[1]["content"]), {"question": "Question", "answer_context": "Answer"})
        self.assertIn("general knowledge beyond", messages[0]["content"])
        self.assertIn("Do not claim to have searched the web", messages[0]["content"])
        self.assertEqual(model.call_count, 1)

    def test_access_revocation_does_not_return_generated_content(self):
        with patch.object(service, "find_project_by_id", side_effect=[{"id": 1}, None]), \
             patch.object(service, "get_user_settings", return_value={}), \
             patch.object(service, "check_llm_configured", return_value=(True, "")), \
             patch.object(service, "bounded_chat", return_value="Example"):
            with self.assertRaisesRegex(RuntimeError, "access"):
                service.generate_knowledge_expansion(1, 2, "Question", "Answer")

    def test_no_access_prevents_model_call(self):
        with patch.object(service, "find_project_by_id", return_value=None), \
             patch.object(service, "bounded_chat") as model:
            with self.assertRaises(RuntimeError):
                service.generate_knowledge_expansion(1, 2, "Question", "Answer")
        model.assert_not_called()
