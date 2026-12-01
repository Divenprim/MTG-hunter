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
    for own_turn in range(1, 6):
        serial = 2 * own_turn
        actions.append({"type": "turn_began", "turn": serial - 1, "player": "Ai(2)-Goldfish"})
        actions.append({"type": "turn_began", "turn": serial, "player": "Ai(1)-Candidate"})
        if land_turn == own_turn:
            actions.append({"type": "land_played", "turn": serial,
                            "player": "Ai(1)-Candidate", "card": "Forest"})
        if spell_turn == own_turn:
            actions.append({"type": "spell_cast", "turn": serial,
                            "player": "Ai(1)-Candidate", "card": spell})
    return {
        "index": index, "outcome": outcome, "turn": 10,
        "end_reason": "WinsGameSpellEffect" if outcome == "win" else "Draw",
        "actions": actions,
    }


class TestSimulationDiagnostics(unittest.TestCase):
    def test_spy_does_not_count_combat_win_as_combo(self):
        candidate, opponent = "Ai(1)-Candidate", "Ai(2)-Goldfish"
        events = [
            {"type": "ability_activated", "card": "Balustrade Spy", "player": candidate,
             "targets": f"[{opponent}]", "turn": 7},
            {"type": "player_damaged", "source": "Generous Ent", "player": opponent,
             "combat": True, "turn": 20},
        ]
        lines = diagnose_game_records(
            [{"index": 1, "outcome": "win", "actions": events}],
            [{"name": name} for name in ("Balustrade Spy", "Dread Return", "Lotleth Giant")],
        )["combo_lines"]
        self.assertEqual([row["games"] for row in lines[0]["stages"]], [1, 0, 0, 0])
        self.assertEqual(lines[0]["other_wins"], 1)
        self.assertTrue(lines[0]["games"][0]["targeted_opponent"])

    def test_spy_counts_the_observed_reanimation_and_lethal_trigger(self):
        candidate, opponent = "Ai(1)-Candidate", "Ai(2)-Goldfish"
        events = [
            {"type": "ability_activated", "card": "Balustrade Spy", "player": candidate,
             "targets": f"[{candidate}]", "turn": 7},
            {"type": "zone_changed", "player": candidate, "card": "Lotleth Giant",
             "from": "Library", "to": "Graveyard", "turn": 7},
            {"type": "spell_cast", "player": candidate, "card": "Dread Return",
             "targets": "[Lotleth Giant (42)]", "turn": 7},
            {"type": "zone_changed", "player": candidate, "card": "Lotleth Giant",
             "from": "Graveyard", "to": "Battlefield", "turn": 7},
            {"type": "player_damaged", "player": opponent, "source": "Lotleth Giant",
             "combat": False, "turn": 7},
            {"type": "life_changed", "player": opponent, "to": 0, "turn": 7},
        ]
        lines = diagnose_game_records(
            [{"index": 1, "outcome": "win", "actions": events}],
            [{"name": name} for name in ("Balustrade Spy", "Dread Return", "Lotleth Giant")],
        )["combo_lines"]
        self.assertEqual([row["games"] for row in lines[0]["stages"]], [1, 1, 1, 1])
        self.assertEqual(lines[0]["other_wins"], 0)

    def test_poison_storm_distinguishes_old_traces_and_observed_lethal_poison(self):
        inject = {"type": "spell_resolved", "card": "Infectious Inquiry",
                  "player": "Ai(1)-Candidate"}
        fresh = {"index": 2, "outcome": "win", "opponent_loss_reason": "Poisoned",
                 "trace_schema": "mtgh-forge-events-v2", "actions": [inject,
                 {"type": "poison_changed", "player": "Ai(2)-Goldfish", "to": 10}]}
        lines = diagnose_game_records(
            [{"index": 1, "outcome": "loss", "actions": [inject]}, fresh],
            [{"name": name} for name in ("Infectious Inquiry", "Experimental Augury", "Contentious Plan")],
        )["combo_lines"]
        self.assertEqual([row["games"] for row in lines[0]["stages"]], [2, 1, 1, 1])
        self.assertEqual([row["total"] for row in lines[0]["stages"]], [2, 1, 1, 1])
        self.assertEqual(lines[0]["games"][1]["max_poison"], 10)

    def test_small_sample_is_not_presented_as_a_stable_claim(self):
        got = diagnose_game_records([game(1, land_turn=1, spell_turn=3)])
        self.assertFalse(got["sample_sufficient"])
        self.assertEqual(got["findings"][0]["code"], "small_sample")
        self.assertEqual(got["games"][0]["first_land_turn"], 1)
        self.assertEqual(got["games"][0]["first_spell_turn"], 3)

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
            "games": 2, "total": 5, "pct": 40.0, "unknown": 0,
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

    def test_missing_trace_and_game_ending_before_deadline_are_unknown(self):
        early = game(1, land_turn=None, spell_turn=None)
        early["actions"] = early["actions"][:3]
        got = diagnose_game_records([early, {"index": 2, "actions": []}])
        self.assertEqual(got["metrics"]["no_land_by_turn_2"], {
            "games": 0, "total": 0, "pct": None, "unknown": 2,
        })


if __name__ == "__main__":
    unittest.main(verbosity=2)
