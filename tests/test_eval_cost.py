import importlib.util
import unittest
from pathlib import Path


class EvalCostTests(unittest.TestCase):
    def test_cached_tokens_are_priced_lower(self):

        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("eval_chat", root / "scripts" / "eval_chat.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        entry = {"model": "gpt-4.1-mini", "prompt_tokens": 2_000_000,
                 "cached_tokens": 1_000_000, "completion_tokens": 1_000_000}
        # 1M uncached * 0.40 + 1M cached * 0.10 + 1M output * 1.60
        self.assertAlmostEqual(module.estimate_cost([entry]), 2.10)
        self.assertIsNone(module.estimate_cost([{**entry, "model": "unknown"}]))
