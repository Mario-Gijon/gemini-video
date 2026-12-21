from decimal import Decimal
import unittest
from gemini_video.metrics import extract_usage, estimate_cost


class MetricsTests(unittest.TestCase):
    def test_missing_is_not_zero_and_details_allowlisted(self):
        usage = extract_usage({"prompt_token_count": 0, "total_token_count": -1,
                               "prompt_tokens_details": [{"modality": "VIDEO", "token_count": 7},
                                                         {"modality": "secret", "token_count": True}]})
        self.assertEqual(usage["prompt_token_count"], 0)
        self.assertIsNone(usage["total_token_count"])
        self.assertEqual(usage["prompt_tokens_details"][1], {"modality": "OTHER", "token_count": None})

    def test_static_disjoint_cache(self):
        usage = extract_usage({"prompt_token_count": 1000, "cached_content_token_count": 400,
                               "tool_use_prompt_token_count": 0, "candidates_token_count": 100,
                               "thoughts_token_count": 200, "total_token_count": 1300})
        estimate = estimate_cost(usage, "gemini-helium", "STATIC")
        self.assertEqual(estimate.status, "complete")
        self.assertEqual(estimate.components["uncached_input"], Decimal("0.000900"))
        self.assertEqual(estimate.components["cache_read"], Decimal("0.000030"))
        self.assertEqual(estimate.components["output_including_thinking"], Decimal("0.002250"))

    def test_agentic_overlap_and_missing(self):
        usage = extract_usage({"prompt_token_count": 10, "cached_content_token_count": 200,
                               "tool_use_prompt_token_count": 90, "candidates_token_count": 2,
                               "thoughts_token_count": 3})
        estimate = estimate_cost(usage, "gemini-helium", "AGENTIC")
        self.assertEqual(estimate.status, "partial")
        self.assertEqual(set(estimate.components), {"output_including_thinking"})
        self.assertEqual(estimate.components["output_including_thinking"], Decimal("0.0000375"))
        self.assertEqual(estimate_cost(usage, "gemini-helium", "STATIC").status, "partial")
        self.assertIsNone(estimate_cost(extract_usage(None), "gemini-helium", "AGENTIC").as_dict()["estimated_usd"])

    def test_no_other_tariff_or_tier(self):
        usage = extract_usage({"service_tier": "flex", "candidates_token_count": 2, "thoughts_token_count": 3})
        self.assertEqual(estimate_cost(usage, "gemini-helium", "STATIC").status, "unavailable")
        self.assertEqual(estimate_cost({}, "other", "STATIC").status, "unavailable")

    def test_inconsistent_total_never_complete(self):
        usage = extract_usage({"prompt_token_count": 1000, "cached_content_token_count": 400,
                               "tool_use_prompt_token_count": 0, "candidates_token_count": 100,
                               "thoughts_token_count": 200, "total_token_count": 1400})
        estimate = estimate_cost(usage, "gemini-helium", "STATIC")
        self.assertEqual(estimate.status, "partial")
        self.assertEqual(set(estimate.components), {"output_including_thinking"})
        usage["total_token_count"] = 20
        self.assertEqual(estimate_cost(usage, "gemini-helium", "STATIC").status, "unavailable")
