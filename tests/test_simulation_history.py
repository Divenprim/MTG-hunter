"""Simulation results remain attributable after the deck is edited."""

from __future__ import annotations

import os
import tempfile
import unittest

from app.simulation import EngineManager, SimulationJobManager, SimulationRequest
from app.simulation.history import SimulationHistory, deck_snapshot, snapshot_hash
from tests.test_simulation import FakeEngine, deck


class TestSimulationHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history = SimulationHistory(os.path.join(self.tmp.name, "user.sqlite"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_hash_is_stable_but_changes_with_cards(self):
        first = deck_snapshot({"id": "d", "cards": deck()["cards"]})
        reordered = dict(first)
        reordered["cards"] = list(reversed(first["cards"]))
        self.assertEqual(snapshot_hash(first), snapshot_hash(deck_snapshot(reordered)))
        changed = deck(18, 22)
        self.assertNotEqual(snapshot_hash(first), snapshot_hash(deck_snapshot(changed)))

    def test_completed_background_run_is_saved_with_snapshot(self):
        payload = deck()
        payload.update({"id": "deck-1", "name": "Saved deck", "format": "pauper"})
        jobs = SimulationJobManager(
            EngineManager([FakeEngine()]), history=self.history
        )
        try:
            submitted = jobs.submit("fake", payload, SimulationRequest(games=13, seed=8))
            done = jobs.wait(submitted["id"], 2)
            self.assertEqual(done["status"], "completed")
            rows = self.history.list("deck-1")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["request"]["seed"], 8)
            stored = self.history.get(submitted["id"])
            self.assertEqual(stored["deck_snapshot"]["name"], "Saved deck")
            self.assertEqual(stored["result"]["games"], 13)
        finally:
            jobs.close()

    def test_unknown_run_is_none(self):
        self.assertIsNone(self.history.get("missing"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
