"""Current-runtime regressions separated from proposed execution-report features."""
import unittest
from unittest.mock import Mock
from app.agents.config import AgentConfig
from app.agents.context import AgentContext


class RuntimeReservationTests(unittest.TestCase):
    def context(self, **config):
        ctx = AgentContext(1, 1, 'basic', {}, AgentConfig(**config))
        ctx.check = Mock(return_value=80)
        return ctx

    def test_disabled_verification_releases_reservations(self):
        ctx = self.context(verification_enabled=False, max_model_calls=2)
        self.assertTrue(ctx.can_start('decision', []))
        with ctx.stage('decision'):
            self.assertEqual(ctx.charge([], ctx.phase_limits()).timeout_seconds, 20)
        with ctx.stage('answer'):
            self.assertEqual(ctx.charge([], ctx.phase_limits()).timeout_seconds, 60)
        self.assertEqual(ctx.model_calls, 2)
        self.assertEqual(ctx.reserves('answer'), (0, 0, 0, 0))

    def test_enabled_verification_preserves_review_budget(self):
        ctx = self.context(max_model_calls=2)
        self.assertFalse(ctx.can_start('decision', []))
        with ctx.stage('answer'):
            self.assertEqual(ctx.charge([], ctx.phase_limits()).timeout_seconds, 50)
        with ctx.stage('verification'):
            ctx.charge([], ctx.phase_limits())
        self.assertEqual(ctx.model_calls, 2)

    def test_disabled_review_releases_input_and_output_budgets(self):
        ctx = self.context(verification_enabled=False, max_output_tokens=4096, max_input_units=8192)
        self.assertTrue(ctx.can_start('answer', []))
        with ctx.stage('answer'):
            ctx.charge([], ctx.phase_limits())
        self.assertFalse(ctx.can_start('answer', []))
        ctx = self.context(verification_enabled=True, max_output_tokens=4096, max_input_units=8192)
        self.assertFalse(ctx.can_start('answer', []))
