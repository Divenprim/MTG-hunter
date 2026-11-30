"""The goldfish dialog is wired to the pluggable simulation API."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "web" / "goldfish.js").read_text(encoding="utf-8")


class TestSimulationUI(unittest.TestCase):
    def test_engine_picker_and_cancel_button_exist(self):
        self.assertIn('id="gf-engine"', HTML)
        self.assertIn('id="gf-engine-info"', HTML)
        self.assertIn('id="gf-cancel"', HTML)
        self.assertIn('id="gf-seed"', HTML)
        self.assertIn('id="gf-preflight"', HTML)
        self.assertIn('id="gf-history"', HTML)
        self.assertIn('id="gf-check-update"', HTML)

    def test_dialog_uses_the_new_api(self):
        self.assertIn("/api/simulation/engines", JS)
        self.assertIn('gfDeck.id + "/simulations"', JS)
        self.assertIn('/api/simulations/', JS)
        self.assertIn('/simulations/preflight?engine=', JS)
        self.assertIn('/simulations/history?limit=', JS)
        self.assertIn('/api/simulation/forge/check-update', JS)

    def test_unavailable_engine_is_disabled_not_hidden(self):
        self.assertIn('engine.available ? "" : " disabled"', JS)
        self.assertIn("не установлен", JS)

    def test_rules_result_is_rendered_with_real_forge_fields(self):
        for field in ("win_rate", "win_rate_ci95", "games_completed", "duration_ms", "engine_version", "result.seed"):
            self.assertIn(field, JS)
        self.assertIn("recommended_games", JS)
        self.assertIn("update.update_available", JS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
