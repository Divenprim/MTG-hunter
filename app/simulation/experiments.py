"""Read models for durable, engine-neutral simulation experiments.

Engines are allowed to return richer payloads over time.  These helpers keep
the public API stable and, importantly, do not pretend that a per-game outcome
is a full rules action trace.
"""

from __future__ import annotations

from typing import Any

from .diagnostics import DIAGNOSTICS_SCHEMA, diagnose_game_records


def simulation_result(run: dict[str, Any]) -> dict[str, Any]:
    """Return the engine's aggregate simulation object from any run shape."""
    result = run.get("result")
    if not isinstance(result, dict):
        return {}
    simulation = result.get("simulation")
    return simulation if isinstance(simulation, dict) else {}


def game_records(run: dict[str, Any]) -> list[dict[str, Any]]:
    """Return sanitized per-game outcomes, never an ambiguous action trace."""
    rows = simulation_result(run).get("game_records")
    if not isinstance(rows, list):
        return []
    records: list[dict[str, Any]] = []
    for position, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            continue
        outcome = str(raw.get("outcome") or "unknown").lower()
        if outcome not in {"win", "loss", "draw", "unknown"}:
            outcome = "unknown"
        try:
            index = max(1, int(raw.get("index") or position))
        except (TypeError, ValueError):
            index = position
        try:
            turn = max(0, int(raw["turn"])) if raw.get("turn") is not None else None
        except (TypeError, ValueError):
            turn = None
        records.append({
            "index": index,
            "outcome": outcome,
            "turn": turn,
            "end_reason": str(raw.get("end_reason") or "") or None,
            **{key: raw[key] for key in ("candidate_loss_reason", "opponent_loss_reason")
               if isinstance(raw.get(key), str) and raw[key].strip()},
            "replay": raw.get("replay") if isinstance(raw.get("replay"), dict) else None,
            "trace_available": bool(raw.get("trace_available", False)),
            "trace_schema": str(raw.get("trace_schema") or "") or None,
            "trace_truncated": bool(raw.get("trace_truncated", False)),
            "action_count": len(raw.get("actions"))
            if isinstance(raw.get("actions"), list) else 0,
        })
    return records


def summary(run: dict[str, Any]) -> dict[str, Any]:
    """Compact result for agents and the UI without embedding every game."""
    simulation = simulation_result(run)
    records = game_records(run)
    result = run.get("result") if isinstance(run.get("result"), dict) else {}
    return {
        "id": run.get("id"),
        "deck_id": run.get("deck_id"),
        "deck_name": run.get("deck_name"),
        "deck_hash": run.get("deck_hash"),
        "engine": run.get("engine"),
        "engine_version": run.get("engine_version") or result.get("engine_version"),
        "status": run.get("status"),
        "created_at": run.get("created_at"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "request": run.get("request") or {},
        "error": run.get("error"),
        "metrics": {
            "games": simulation.get("games_completed", simulation.get("games")),
            "wins": simulation.get("wins"),
            "losses": simulation.get("losses"),
            "draws": simulation.get("draws"),
            "win_rate": simulation.get("win_rate"),
            "win_rate_ci95": simulation.get("win_rate_ci95"),
            "median_win_turn": simulation.get("median_win_turn"),
            "average_win_turn": simulation.get("average_win_turn"),
            "duration_ms": simulation.get("duration_ms"),
            "seed": simulation.get("seed"),
            "opponent": simulation.get("opponent"),
            "end_reasons": simulation.get("end_reasons") or {},
        },
        "observability": {
            "game_records": len(records),
            "action_traces": sum(1 for row in records if row["trace_available"]),
            "level": "actions" if records and all(
                row["trace_available"] for row in records
            ) else "outcomes" if records else "aggregate",
        },
    }


def games_page(
    run: dict[str, Any], offset: int = 0, limit: int = 100,
    outcome: str | None = None,
) -> dict[str, Any]:
    """Paginate game outcomes so large experiments stay cheap to inspect."""
    rows = game_records(run)
    wanted = (outcome or "").strip().lower()
    if wanted:
        if wanted not in {"win", "loss", "draw", "unknown"}:
            raise ValueError("outcome must be win, loss, draw or unknown")
        rows = [row for row in rows if row["outcome"] == wanted]
    start = max(0, int(offset))
    size = max(1, min(int(limit), 500))
    return {
        "experiment_id": run.get("id"),
        "offset": start,
        "limit": size,
        "total": len(rows),
        "games": rows[start:start + size],
    }


def game_detail(run: dict[str, Any], index: int) -> dict[str, Any] | None:
    """Return one game's event trace while discarding malformed event rows."""
    wanted = int(index)
    raw_rows = simulation_result(run).get("game_records")
    if not isinstance(raw_rows, list):
        return None
    for position, raw in enumerate(raw_rows, 1):
        if not isinstance(raw, dict):
            continue
        try:
            current = int(raw.get("index") or position)
        except (TypeError, ValueError):
            current = position
        if current != wanted:
            continue
        base = next((row for row in game_records(run) if row["index"] == current), None)
        if base is None:
            return None
        actions = []
        for action in raw.get("actions") or []:
            if not isinstance(action, dict):
                continue
            clean = {
                str(key): value for key, value in action.items()
                if isinstance(key, str) and (
                    value is None or isinstance(value, (str, int, float, bool))
                )
            }
            if clean.get("type"):
                actions.append(clean)
        return {
            "experiment_id": run.get("id"),
            "game": base,
            "actions": actions,
        }
    return None


def diagnostics(run: dict[str, Any]) -> dict[str, Any]:
    """Return stored diagnostics or deterministically rebuild them from events."""
    simulation = simulation_result(run)
    found = simulation.get("diagnostics")
    if isinstance(found, dict) and found.get("schema") == DIAGNOSTICS_SCHEMA:
        return found
    return diagnose_game_records(simulation.get("game_records"), (run.get("deck_snapshot") or {}).get("cards"))
