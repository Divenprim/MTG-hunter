"""Recognize two named combo lines from recorded actions and game outcomes."""

from __future__ import annotations

from typing import Any


_SPY = {"Balustrade Spy", "Dread Return", "Lotleth Giant"}
_INJECTORS = {"Infectious Inquiry", "Prologue to Phyresis"}
_PROLIFERATE = {
    "Contentious Plan", "Experimental Augury", "Steady Progress",
    "Thirsting Roots", "Vivisurgeon's Insight", "Unnatural Restoration",
}


def _spy(game: dict[str, Any]) -> dict[str, Any]:
    stage = 0
    self_target_turn = return_turn = giant_hit_turn = None
    opponent_target = False
    for event in game["actions"]:
        kind, card, turn = event.get("type"), event.get("card"), event.get("turn")
        player = str(event.get("player") or "").casefold()
        targets = str(event.get("targets") or "").casefold()
        if "candidate" in player:
            if card == "Balustrade Spy" and kind == "ability_activated":
                stage = max(stage, 1)
                self_target_turn = turn if "candidate" in targets else None
                opponent_target |= "goldfish" in targets
            elif (self_target_turn is not None and turn == self_target_turn
                  and kind == "zone_changed" and event.get("from") == "Library"
                  and event.get("to") == "Graveyard"):
                stage = max(stage, 2)
            elif (stage >= 2 and kind == "spell_cast" and card == "Dread Return"
                  and "lotleth giant" in targets):
                return_turn = turn
            elif (return_turn is not None and return_turn == turn and kind == "zone_changed"
                  and card == "Lotleth Giant" and event.get("from") == "Graveyard"
                  and event.get("to") == "Battlefield"):
                stage = max(stage, 3)
        if "goldfish" in player and stage >= 3:
            if kind == "player_damaged":
                giant_hit_turn = turn if (turn == return_turn and not event.get("combat")
                                          and event.get("source") == "Lotleth Giant") else None
            elif kind == "life_changed" and giant_hit_turn is not None and giant_hit_turn == turn:
                if event.get("to", 1) <= 0 and game.get("outcome") == "win":
                    stage = 4
                giant_hit_turn = None
    return {"stage": stage, "targeted_opponent": opponent_target}


def _poison(game: dict[str, Any]) -> dict[str, Any]:
    starts = False
    known = game.get("trace_schema") == "mtgh-forge-events-v2"
    maximum = 0
    for event in game["actions"]:
        player = str(event.get("player") or "").casefold()
        if ("candidate" in player and event.get("type") == "spell_resolved"
                and event.get("card") in _INJECTORS):
            starts = True
        if "goldfish" in player and event.get("type") == "poison_changed":
            known = True
            maximum = max(maximum, event.get("to") or 0)
    if game.get("outcome") == "win" and game.get("opponent_loss_reason") == "Poisoned":
        return {"stage": 4, "max_poison": max(maximum, 10)}
    return {"stage": 3 if maximum >= 2 else 2 if maximum else int(starts),
            "max_poison": maximum if known else None}


def analyze_lines(games: list[dict[str, Any]], deck: Any) -> list[dict[str, Any]]:
    names = {str(row.get("name") or "") for row in deck or []
             if row.get("section", "main") in {"main", "commander"}}
    definitions = []
    if _SPY <= names:
        definitions.append(("spy", "Spy Combo", _spy, [
            "Сработал триггер Balustrade Spy",
            "Spy перемолол карты своей библиотеки",
            "Dread Return вернул Lotleth Giant",
            "Урон с триггера Giant завершил партию",
        ]))
    if names & _INJECTORS and len(names & _PROLIFERATE) >= 2:
        definitions.append(("poison", "Poison Storm", _poison, [
            "Разрешился стартовый спелл или появился яд",
            "У соперника появился хотя бы один жетон яда",
            "У соперника стало два или больше жетонов яда",
            "Соперник проиграл от яда",
        ]))
    observed = [game for game in games if game.get("actions") and not game.get("trace_truncated")]
    output = []
    for code, title, inspect, labels in definitions:
        counts = [0] * len(labels)
        unknown = [len(games) - len(observed)] * len(labels)
        reports = []
        other_wins = 0
        for game in observed:
            report = inspect(game)
            stage = report["stage"]
            missing_poison = code == "poison" and report["max_poison"] is None
            for index in range(len(labels)):
                counts[index] += stage > index
                unknown[index] += missing_poison and index > 0
            other_wins += game.get("outcome") == "win" and stage < len(labels) and not missing_poison
            reports.append({"index": game.get("index"), **report,
                            "candidate_loss_reason": game.get("candidate_loss_reason")})
        output.append({
            "id": code, "title": title, "other_wins": other_wins, "games": reports,
            "stages": [{"label": label, "games": count, "total": len(games) - missed,
                        "unknown": missed}
                       for label, count, missed in zip(labels, counts, unknown)],
        })
    return output
