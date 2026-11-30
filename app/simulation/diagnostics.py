"""Evidence-based diagnostics over Forge's public game event stream."""

from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Any


def _candidate(value: Any) -> bool:
    return "candidate" in str(value or "").casefold()


def _percent(value: int, total: int) -> float:
    return round(value * 100.0 / total, 1) if total else 0.0


def _game_facts(raw: dict[str, Any]) -> dict[str, Any]:
    actions = [row for row in raw.get("actions") or [] if isinstance(row, dict)]
    opening = [
        str(row.get("card")) for row in actions
        if row.get("type") == "zone_changed" and _candidate(row.get("player"))
        and row.get("from") == "Library" and row.get("to") == "Hand"
        and int(row.get("turn") or 0) == 0 and row.get("card")
    ]
    lands = [
        row for row in actions
        if row.get("type") == "land_played" and _candidate(row.get("player"))
    ]
    spells = [
        row for row in actions
        if row.get("type") == "spell_cast" and _candidate(row.get("player"))
        and row.get("card")
    ]
    turns = [int(row.get("turn") or 0) for row in spells if row.get("turn") is not None]
    land_turns = [int(row.get("turn") or 0) for row in lands if row.get("turn") is not None]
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
        "spell_turns": turns,
        "first_spell_turn": min(turns) if turns else None,
        "last_spell": str(spells[-1]["card"]) if spells else None,
        "trace_truncated": bool(raw.get("trace_truncated", False)),
    }


def diagnose_game_records(records: Any) -> dict[str, Any]:
    """Summarize only observable events and attach denominators to claims."""
    rows = [_game_facts(row) for row in records or [] if isinstance(row, dict)]
    total = len(rows)
    with_trace = sum(1 for row in records or [] if isinstance(row, dict) and row.get("actions"))
    opening_sizes = [len(row["opening_hand"]) for row in rows if row["opening_hand"]]
    first_spells = [row["first_spell_turn"] for row in rows if row["first_spell_turn"] is not None]
    no_land_2 = sum(
        1 for row in rows
        if not row["land_turns"] or min(row["land_turns"]) > 2
    )
    no_spell_4 = sum(
        1 for row in rows
        if not row["spell_turns"] or min(row["spell_turns"]) > 4
    )
    cast_counts: Counter[str] = Counter()
    cast_games: Counter[str] = Counter()
    finishers: Counter[str] = Counter()
    for row in rows:
        cast_counts.update(row["spells"])
        cast_games.update(set(row["spells"]))
        if row["outcome"] == "win" and row["last_spell"]:
            finishers[row["last_spell"]] += 1

    findings: list[dict[str, Any]] = []
    if total < 5:
        findings.append({
            "code": "small_sample", "severity": "info",
            "title": "Недостаточно партий для устойчивого вывода",
            "evidence": f"Разобрано {total}; для первичной доли нужно хотя бы 5.",
            "affected_games": total, "pct": 100.0 if total else 0.0,
        })
    else:
        land_pct = _percent(no_land_2, total)
        spell_pct = _percent(no_spell_4, total)
        if land_pct >= 15:
            findings.append({
                "code": "late_first_land", "severity": "bad",
                "title": "Часть партий начинается без раннего ленддропа",
                "evidence": f"В {no_land_2} из {total} партий земля не сыграна к ходу 2.",
                "affected_games": no_land_2, "pct": land_pct,
            })
        if spell_pct >= 20:
            findings.append({
                "code": "late_first_spell", "severity": "warn",
                "title": "Колода поздно начинает разыгрывать заклинания",
                "evidence": f"В {no_spell_4} из {total} партий нет заклинания к ходу 4.",
                "affected_games": no_spell_4, "pct": spell_pct,
            })
        if not findings:
            findings.append({
                "code": "no_common_start_failure", "severity": "good",
                "title": "Частого провала старта в журнале не видно",
                "evidence": (
                    f"Без земли к ходу 2: {no_land_2}/{total}; "
                    f"без заклинания к ходу 4: {no_spell_4}/{total}."
                ),
                "affected_games": max(no_land_2, no_spell_4),
                "pct": max(_percent(no_land_2, total), _percent(no_spell_4, total)),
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
        "schema": "mtgh-diagnostics-v1",
        "games_analyzed": total,
        "games_with_event_trace": with_trace,
        "sample_sufficient": total >= 5,
        "metrics": {
            "median_opening_hand_cards": median(opening_sizes) if opening_sizes else None,
            "median_first_spell_turn": median(first_spells) if first_spells else None,
            "no_land_by_turn_2": {
                "games": no_land_2, "total": total, "pct": _percent(no_land_2, total),
            },
            "no_spell_by_turn_4": {
                "games": no_spell_4, "total": total, "pct": _percent(no_spell_4, total),
            },
        },
        "top_casts": [
            {"card": card, "casts": count, "games": cast_games[card]}
            for card, count in cast_counts.most_common(12)
        ],
        "winning_finishers": [
            {"card": card, "wins": count} for card, count in finishers.most_common(8)
        ],
        "findings": findings,
        "games": rows,
        "caveats": [
            "События показывают действия Forge, но не внутренние причины выбора AI.",
            "Соперник из Wastes проверяет работу плана, а не матчевый винрейт.",
        ],
    }
