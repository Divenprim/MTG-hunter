"""Contract tests for pluggable simulation engines."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app import main
from app.simulation import EngineManager, SimulationRequest, default_manager
from app.simulation.engine import SimulationEngine


def deck(lands: int = 17, spells: int = 23) -> dict:
    return {
        "cards": [
            {
                "name": "Plains", "quantity": lands, "section": "main",
                "card": {"name": "Plains", "type_line": "Basic Land — Plains", "cmc": 0},
            },
            {
                "name": "Lightning Bolt", "quantity": spells, "section": "main",
                "card": {"name": "Lightning Bolt", "type_line": "Instant", "cmc": 1},
            },
        ]
    }


class FakeEngine(SimulationEngine):
    engine_id = "fake"
    title = "Fake"
    version = "test"

    def capabilities(self):
        return {"id": self.engine_id, "available": True}

    def simulate(self, payload, request):
        return {"engine": self.engine_id, "games": request.normalized().games}


class TestSimulationRequest(unittest.TestCase):
    def test_limits_are_centralised(self):
        got = SimulationRequest(games=999999, hand_size=0, turns=90, opponents=0).normalized()
        self.assertEqual(got.games, 20000)
        self.assertEqual(got.hand_size, 1)
        self.assertEqual(got.turns, 30)
        self.assertEqual(got.opponents, 1)


class TestEngineManager(unittest.TestCase):
    def test_registry_dispatches_by_id(self):
        manager = EngineManager([FakeEngine()])
        got = manager.run("fake", deck(), SimulationRequest(games=12))
        self.assertEqual(got["games"], 12)
        self.assertTrue(got["deck_validation"]["valid"])

    def test_duplicate_ids_are_refused(self):
        manager = EngineManager([FakeEngine()])
        with self.assertRaises(ValueError):
            manager.register(FakeEngine())

    def test_unknown_engine_is_readable(self):
        with self.assertRaisesRegex(KeyError, "unknown simulation engine"):
            EngineManager().get("missing")


class TestInternalEngine(unittest.TestCase):
    def test_it_is_always_discoverable(self):
        caps = default_manager().capabilities()
        internal = next(item for item in caps if item["id"] == "internal")
        self.assertTrue(internal["available"])
        self.assertFalse(internal["rules_engine"])

    def test_seed_is_reproducible(self):
        request = SimulationRequest(games=200, seed=71)
        first = default_manager().run("internal", deck(), request)
        second = default_manager().run("internal", deck(), request)
        self.assertEqual(first["goldfish"], second["goldfish"])

    def test_unsupported_mulligan_is_not_silently_ignored(self):
        got = default_manager().run(
            "internal", deck(), SimulationRequest(mulligan="london")
        )
        self.assertIn("error", got)


class TestSimulationAPI(unittest.TestCase):
    def test_engine_discovery_uses_the_common_registry(self):
        got = main.simulation_engines()
        self.assertIn("internal", [item["id"] for item in got["engines"]])

    def test_new_endpoint_returns_engine_metadata(self):
        with patch("app.main._deck_payload", return_value=deck()):
            got = main.decks_simulation(
                "deck", main.SimulationIn(games=20, seed=4)
            )
        simulation = got["simulation"]
        self.assertEqual(simulation["engine"], "internal")
        self.assertEqual(simulation["request"]["seed"], 4)
        self.assertIn("coverage", simulation)

    def test_legacy_endpoint_keeps_its_response_shape(self):
        with patch("app.main._deck_payload", return_value=deck()):
            got = main.decks_goldfish("deck", main.GoldfishIn(games=20, seed=4))
        self.assertIn("goldfish", got)
        self.assertNotIn("engine", got["goldfish"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
