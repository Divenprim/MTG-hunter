"""Stable automation contract used by AI clients."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from app import main


class TestAgentSource(unittest.TestCase):
    def test_plain_text_becomes_hunt_rows(self):
        payload = main.AgentPrepareIn(
            text="4 Lightning Bolt\nSideboard\n2 Counterspell",
            sections=["main"],
        )
        rows, source = main._agent_source(payload)
        self.assertEqual([(r.name, r.quantity) for r in rows],
                         [("Lightning Bolt", 4)])
        self.assertEqual(source["kind"], "text")
        self.assertEqual(source["selected_rows"], 1)

    def test_exactly_one_source_is_required(self):
        payload = main.AgentPrepareIn(
            cards=[main.WantIn(name="Fog")], text="1 Sol Ring")
        with self.assertRaises(HTTPException) as caught:
            main._agent_source(payload)
        self.assertEqual(caught.exception.status_code, 400)

    def test_agent_row_limit_is_explicit(self):
        payload = main.AgentPrepareIn(cards=[
            main.WantIn(name="Card %d" % i) for i in range(main.AGENT_MAX_ROWS + 1)
        ])
        with self.assertRaises(HTTPException) as caught:
            main._agent_source(payload)
        self.assertIn("maximum", str(caught.exception.detail))


class TestAgentResult(unittest.TestCase):
    def setUp(self):
        self.answer = {
            "hunt_id": "hunt-1",
            "wants": [{"name": "Lightning Bolt", "quantity": 1}],
            "rejected_count": 2,
            "candidates": [{"offer": "large payload"}],
            "plan": {
                "lots": [{
                    "seller_name": "Example seller",
                    "seller_kind": "user",
                    "seller_url": "https://example.invalid/topic",
                    "seller_city": "Moscow",
                    "total": 100,
                    "items": [{
                        "want": "Lightning Bolt",
                        "quantity": 1,
                        "unit_price": 100,
                        "subtotal": 100,
                        "offer": {"line": "4 Lightning Bolt NM — 100"},
                    }],
                }],
                "unfilled": [],
                "unpriced": [],
                "total": 100,
                "sellers": 1,
            },
        }

    def test_compact_by_default_and_drafts_message(self):
        with patch.object(main._seller_topics, "line", return_value="4 Lightning Bolt NM — 100"):
            result = main._agent_result(self.answer)
        self.assertNotIn("candidates", result)
        self.assertEqual(result["seller_messages"][0]["delivery"], "pm")
        self.assertIn("1 Lightning Bolt NM", result["seller_messages"][0]["message"])
        self.assertTrue(result["review_required"])
        self.assertIn("place an order", result["side_effects"]["not_performed"])

    def test_candidates_are_opt_in(self):
        result = main._agent_result(self.answer, include_candidates=True)
        self.assertEqual(result["candidates"], self.answer["candidates"])


class TestAgentEndpoints(unittest.TestCase):
    def test_prepare_reuses_the_existing_hunt_engine(self):
        fake = {
            "hunt_id": "abc",
            "wants": [{"name": "Fog", "quantity": 1}],
            "plan": {"lots": [], "unfilled": [], "total": 0, "sellers": 0},
            "candidates": [],
            "rejected_count": 0,
        }
        payload = main.AgentPrepareIn(cards=[main.WantIn(name="Fog")])
        with patch.object(main, "hunt", return_value=fake) as engine:
            result = main.agent_prepare_order(payload)
        self.assertEqual(result["hunt_id"], "abc")
        self.assertEqual(engine.call_count, 1)
        sent = engine.call_args.args[0]
        self.assertEqual(sent.wants[0].name, "Fog")

    def test_token_can_be_bearer_or_custom_header(self):
        with patch.dict(os.environ, {"MTGH_API_TOKEN": "secret"}):
            main._agent_auth(authorization="Bearer secret")
            main._agent_auth(x_mtg_hunter_token="secret")
            with self.assertRaises(HTTPException) as caught:
                main._agent_auth(authorization="Bearer wrong")
        self.assertEqual(caught.exception.status_code, 401)

    def test_small_openapi_contains_only_agent_paths(self):
        request = Request({
            "type": "http", "method": "GET", "scheme": "http",
            "server": ("127.0.0.1", 8765),
            "path": main.AGENT_API_PREFIX + "/openapi.json",
            "root_path": "", "query_string": b"", "headers": [],
        })
        schema = main.agent_openapi(request)
        self.assertTrue(schema["paths"])
        self.assertTrue(all(p.startswith(main.AGENT_API_PREFIX)
                            for p in schema["paths"]))
        self.assertNotIn("/api/hunt", schema["paths"])
        self.assertIn("AgentPrepareIn", schema["components"]["schemas"])
        self.assertLess(len(schema["components"]["schemas"]),
                        len(main.app.openapi()["components"]["schemas"]))


if __name__ == "__main__":
    unittest.main()
