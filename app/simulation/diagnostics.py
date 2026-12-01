"""Evidence-based diagnostics over Forge's public game event stream."""

from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Any

from .combo_lines import analyze_lines

DIAGNOSTICS_SCHEMA = "mtgh-diagnostics-v3"


def _candidate(value: Any) -> bool:
    return "candidate" in str(value or "").casefold()


def _percent(value: int, total: int) -> float | None:
    return round(value * 100.0 / total, 1) if total else None


def _game_facts(raw: dict[str, Any]) -> dict[str, Any]:
    actions = [row for row in raw.get("actions") or [] if isinstance(row, dict)]
    own_turn = 0
    own_turns_completed = 0
    active_turn = False
    land_turns: list[int] = []
    spell_turns: list[int] = []
    for event in actions:
        kind = event.get("type")
        if kind == "turn_began":
            if active_turn:
                own_turns_completed = own_turn
            active_turn = _candidate(event.get("player"))
            if active_turn:
                own_turn += 1
        elif own_turn and _candidate(event.get("player")):
            if kind == "land_played":
                land_turns.append(own_turn)
            elif kind == "spell_cast" and event.get("card"):
                spell_turns.append(own_turn)
    opening = [
        str(row.get("card")) for row in actions
        if row.get("type") == "zone_changed" and _candidate(row.get("player"))
        and row.get("from") == "Library" and row.get("to") == "Hand"
        and int(row.get("turn") or 0) == 0 and row.get("card")
    ]
    spells = [
        row for row in actions
        if row.get("type") == "spell_cast" and _candidate(row.get("player"))
        and row.get("card")
    ]
    return {
        "index": int(raw.get("index") or 0),
        "outcome": str(raw.get("outcome") or "unknown"),
        "end_reason": raw.get("end_reason"),
        "turn": raw.get("turn"),
        "opening_hand": opening,
        "mulligans": sum(
            1 for row in actions
            if row.get("type") == "mulligan" and _candidate(row.get("player"))
        ),
        "land_turns": land_turns,
        "first_land_turn": min(land_turns) if land_turns else None,
        "spells": [str(row["card"]) for row in spells],
        "spell_turns": spell_turns,
        "first_spell_turn": min(spell_turns) if spell_turns else None,
        "last_spell": str(spells[-1]["card"]) if spells else None,
        "trace_truncated": bool(raw.get("trace_truncated", False)),
        "own_turns_completed": own_turns_completed,
        "has_trace": bool(actions),
    }


def diagnose_game_records(records: Any, deck: Any = None) -> dict[str, Any]:
    """Summarize only observable events and attach denominators to claims."""
    raw_games = [row for row in records or [] if isinstance(row, dict)]
    rows = [_game_facts(row) for row in raw_games]
    total = len(rows)
    with_trace = sum(row["has_trace"] for row in rows)
    opening_sizes = [len(row["opening_hand"]) for row in rows if row["opening_hand"]]
    first_spells = [row["first_spell_turn"] for row in rows if row["first_spell_turn"] is not None]
    land_metric = _early_action(rows, "first_land_turn", 2)
    spell_metric = _early_action(rows, "first_spell_turn", 4)
    cast_counts: Counter[str] = Counter()
    cast_games: Counter[str] = Counter()
    finishers: Counter[str] = Counter()
    for row in rows:
        cast_counts.update(row["spells"])
        cast_games.update(set(row["spells"]))
        if row["outcome"] == "win" and row["last_spell"]:
            finishers[row["last_spell"]] += 1

    findings: list[dict[str, Any]] = []
    if max(land_metric["total"], spell_metric["total"]) < 5:
        findings.append({
            "code": "small_sample", "severity": "info",
            "title": "Недостаточно партий для устойчивого вывода",
            "evidence": "Для оценки старта нужно хотя бы пять партий с наблюдаемыми ходами.",
            "affected_games": with_trace, "pct": _percent(with_trace, total),
        })
    else:
        if land_metric["total"] >= 5 and land_metric["pct"] >= 15:
            findings.append({
                "code": "late_first_land", "severity": "bad",
                "title": "Часть партий начинается без раннего ленддропа",
                "evidence": f'В {land_metric["games"]} из {land_metric["total"]} партий земля не сыграна ко второму своему ходу.',
                "affected_games": land_metric["games"], "pct": land_metric["pct"],
            })
        if spell_metric["total"] >= 5 and spell_metric["pct"] >= 20:
            findings.append({
                "code": "late_first_spell", "severity": "warn",
                "title": "Колода поздно начинает разыгрывать заклинания",
                "evidence": f'В {spell_metric["games"]} из {spell_metric["total"]} партий нет заклинания к четвёртому своему ходу.',
                "affected_games": spell_metric["games"], "pct": spell_metric["pct"],
            })
        if not findings and min(land_metric["total"], spell_metric["total"]) >= 5:
            findings.append({
                "code": "no_common_start_failure", "severity": "good",
                "title": "Частого провала старта в журнале не видно",
                "evidence": (
                    f'Без земли: {land_metric["games"]}/{land_metric["total"]}; '
                    f'без заклинания: {spell_metric["games"]}/{spell_metric["total"]}.'
                ),
                "affected_games": None,
                "pct": None,
            })
    if any(row["trace_truncated"] for row in rows):
        findings.append({
            "code": "trace_truncated", "severity": "warn",
            "title": "Часть журналов обрезана",
            "evidence": "Партия превысила лимит 5000 записанных событий.",
            "affected_games": sum(row["trace_truncated"] for row in rows),
            "pct": _percent(sum(row["trace_truncated"] for row in rows), total),
        })

    return {
        "schema": DIAGNOSTICS_SCHEMA,
        "games_analyzed": total,
        "games_with_event_trace": with_trace,
        "sample_sufficient": min(land_metric["total"], spell_metric["total"]) >= 5,
        "metrics": {
            "median_opening_hand_cards": median(opening_sizes) if opening_sizes else None,
            "median_first_spell_turn": median(first_spells) if first_spells else None,
            "no_land_by_turn_2": land_metric,
            "no_spell_by_turn_4": spell_metric,
        },
        "top_casts": [
            {"card": card, "casts": count, "games": cast_games[card]}
            for card, count in cast_counts.most_common(12)
        ],
        "winning_finishers": [
            {"card": card, "wins": count} for card, count in finishers.most_common(8)
        ],
        "findings": findings,
        "combo_lines": analyze_lines(raw_games, deck),
        "games": rows,
        "caveats": [
            "События показывают действия Forge, но не внутренние причины выбора AI.",
            "Соперник из Wastes проверяет работу плана, а не матчевый винрейт.",
        ],
    }


def _early_action(rows: list[dict[str, Any]], field: str, deadline: int) -> dict[str, Any]:
    known = absent = 0
    for row in rows:
        turn = row[field]
        if turn is not None and turn <= deadline:
            known += 1
        elif row["own_turns_completed"] >= deadline:
            known += 1
            absent += 1
    return {"games": absent, "total": known, "pct": _percent(absent, known),
            "unknown": len(rows) - known}
