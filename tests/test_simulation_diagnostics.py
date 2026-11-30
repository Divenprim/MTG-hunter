"""Diagnostics derive claims and denominators from recorded Forge events."""

from __future__ import annotations

import unittest

from app.simulation.diagnostics import diagnose_game_records


def game(index: int, *, land_turn: int | None, spell_turn: int | None,
         outcome: str = "loss", spell: str = "Hidden Strings") -> dict:
    actions = [
        {"type": "zone_changed", "turn": 0, "player": "Ai(1)-Candidate",
         "from": "Library", "to": "Hand", "card": "Forest"},
    ]
    if land_turn is not None:
        actions.append({"type": "land_played", "turn": land_turn,
                        "player": "Ai(1)-Candidate", "card": "Forest"})
    if spell_turn is not None:
        actions.append({"type": "spell_cast", "turn": spell_turn,
                        "player": "Ai(1)-Candidate", "card": spell})
    return {
        "index": index, "outcome": outcome, "turn": 10,
        "end_reason": "WinsGameSpellEffect" if outcome == "win" else "Draw",
        "actions": actions,
    }


class TestSimulationDiagnostics(unittest.TestCase):
    def test_small_sample_is_not_presented_as_a_stable_claim(self):
        got = diagnose_game_records([game(1, land_turn=1, spell_turn=3)])
        self.assertFalse(got["sample_sufficient"])
        self.assertEqual(got["findings"][0]["code"], "small_sample")
        self.assertIn("1", got["findings"][0]["evidence"])

    def test_repeated_late_starts_are_counted_with_denominators(self):
        rows = [
            game(1, land_turn=None, spell_turn=None),
            game(2, land_turn=3, spell_turn=5),
            game(3, land_turn=1, spell_turn=2),
            game(4, land_turn=1, spell_turn=3),
            game(5, land_turn=1, spell_turn=2),
        ]
        got = diagnose_game_records(rows)
        self.assertTrue(got["sample_sufficient"])
        self.assertEqual(got["metrics"]["no_land_by_turn_2"], {
            "games": 2, "total": 5, "pct": 40.0,
        })
        self.assertEqual(got["metrics"]["no_spell_by_turn_4"]["pct"], 40.0)
        self.assertEqual(
            [item["code"] for item in got["findings"]],
            ["late_first_land", "late_first_spell"],
        )

    def test_casts_and_winning_finishers_are_observed_not_guessed(self):
        rows = [
            game(1, land_turn=1, spell_turn=4, outcome="win",
                 spell="Approach of the Second Sun"),
            game(2, land_turn=1, spell_turn=3, outcome="loss",
                 spell="Hidden Strings"),
        ]
        got = diagnose_game_records(rows)
        self.assertEqual(got["winning_finishers"], [
            {"card": "Approach of the Second Sun", "wins": 1},
        ])
        self.assertEqual(got["top_casts"][0]["casts"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
