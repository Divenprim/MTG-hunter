"""Experiment API exposes honest, paginated per-game evidence."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app import main
from app.simulation.experiments import game_detail, game_records, games_page, summary


def completed_run() -> dict:
    return {
        "id": "run-7",
        "deck_id": "deck-1",
        "deck_name": "Lotus Field",
        "deck_hash": "abc123",
        "engine": "forge",
        "status": "completed",
        "request": {"games": 3, "seed": 71},
        "result": {
            "engine_version": "forge-2.0.16",
            "simulation": {
                "games_completed": 3,
                "wins": 1,
                "losses": 1,
                "draws": 1,
                "win_rate": 33.33,
                "seed": 71,
                "game_records": [
                    {"index": 1, "outcome": "win", "turn": 5,
                     "end_reason": "LifeReachedZero", "trace_available": True,
                     "trace_schema": "mtgh-forge-events-v1",
                     "actions": [
                         {"sequence": 1, "turn": 1, "type": "land_played",
                          "player": "Candidate", "card": "Forest"},
                         "noise",
                     ],
                     "replay": {"seed": 71, "game_index": 1}},
                    {"index": 2, "outcome": "loss", "turn": 8,
                     "end_reason": "LifeReachedZero", "trace_available": False,
                     "replay": {"seed": 71, "game_index": 2}},
                    {"index": 3, "outcome": "draw", "turn": 100,
                     "end_reason": "Draw", "trace_available": False,
                     "replay": {"seed": 71, "game_index": 3}},
                ],
            },
        },
    }


class TestExperimentReadModels(unittest.TestCase):
    def test_summary_names_its_actual_observability_level(self):
        got = summary(completed_run())
        self.assertEqual(got["metrics"]["games"], 3)
        self.assertEqual(got["engine_version"], "forge-2.0.16")
        self.assertEqual(got["observability"], {
            "game_records": 3, "action_traces": 1, "level": "outcomes",
        })

    def test_games_are_filterable_and_paginated(self):
        got = games_page(completed_run(), offset=0, limit=1, outcome="loss")
        self.assertEqual(got["total"], 1)
        self.assertEqual(got["games"][0]["index"], 2)
        self.assertEqual(got["games"][0]["replay"]["seed"], 71)

    def test_malformed_engine_rows_are_sanitized(self):
        run = completed_run()
        run["result"]["simulation"]["game_records"] = [
            {"index": "bad", "outcome": "victory", "turn": "never"}, "noise"
        ]
        self.assertEqual(game_records(run), [{
            "index": 1, "outcome": "unknown", "turn": None,
            "end_reason": None, "replay": None, "trace_available": False,
            "trace_schema": None, "trace_truncated": False, "action_count": 0,
        }])

    def test_invalid_outcome_filter_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "outcome"):
            games_page(completed_run(), outcome="maybe")

    def test_one_game_exposes_only_structured_actions(self):
        got = game_detail(completed_run(), 1)
        self.assertEqual(got["game"]["action_count"], 2)
        self.assertEqual(got["actions"], [{
            "sequence": 1, "turn": 1, "type": "land_played",
            "player": "Candidate", "card": "Forest",
        }])
        self.assertIsNone(game_detail(completed_run(), 99))


class TestExperimentAPI(unittest.TestCase):
    def test_summary_and_games_use_durable_history(self):
        history = type("History", (), {"get": lambda self, run_id: completed_run()})()
        jobs = type("Jobs", (), {
            "get": lambda self, run_id: (_ for _ in ()).throw(KeyError(run_id)),
        })()
        with patch("app.main.simulation_jobs", return_value=jobs), \
                patch("app.main.simulation_history", return_value=history):
            compact = main.experiment_run_summary("run-7")
            games = main.experiment_run_games("run-7", outcome="win")
        self.assertEqual(compact["summary"]["observability"]["level"], "outcomes")
        self.assertEqual(games["games"][0]["outcome"], "win")

    def test_game_endpoint_returns_event_trace(self):
        history = type("History", (), {"get": lambda self, run_id: completed_run()})()
        jobs = type("Jobs", (), {
            "get": lambda self, run_id: (_ for _ in ()).throw(KeyError(run_id)),
        })()
        with patch("app.main.simulation_jobs", return_value=jobs), \
                patch("app.main.simulation_history", return_value=history):
            got = main.experiment_run_game("run-7", 1)
        self.assertEqual(got["actions"][0]["type"], "land_played")

    def test_diagnostics_endpoint_can_rebuild_old_stored_runs(self):
        history = type("History", (), {"get": lambda self, run_id: completed_run()})()
        jobs = type("Jobs", (), {
            "get": lambda self, run_id: (_ for _ in ()).throw(KeyError(run_id)),
        })()
        with patch("app.main.simulation_jobs", return_value=jobs), \
                patch("app.main.simulation_history", return_value=history):
            got = main.experiment_run_diagnostics("run-7")
        self.assertEqual(got["diagnostics"]["games_analyzed"], 3)
        self.assertEqual(got["diagnostics"]["findings"][0]["code"], "small_sample")

    def test_missing_experiment_is_404(self):
        history = type("History", (), {"get": lambda self, run_id: None})()
        jobs = type("Jobs", (), {
            "get": lambda self, run_id: (_ for _ in ()).throw(KeyError(run_id)),
        })()
        with patch("app.main.simulation_jobs", return_value=jobs), \
                patch("app.main.simulation_history", return_value=history):
            got = main.experiment_run("missing")
        self.assertEqual(got.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
