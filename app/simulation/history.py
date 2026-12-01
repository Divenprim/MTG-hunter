"""Durable simulation run history tied to an immutable deck snapshot."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from ..storage import connect_user_db, user_db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS simulation_runs (
    id              TEXT PRIMARY KEY,
    deck_id         TEXT,
    deck_name       TEXT,
    deck_hash       TEXT NOT NULL,
    deck_snapshot   TEXT NOT NULL,
    engine          TEXT NOT NULL,
    engine_version  TEXT,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    started_at      TEXT,
    finished_at     TEXT,
    request_json    TEXT NOT NULL,
    result_json     TEXT,
    error           TEXT
);
CREATE INDEX IF NOT EXISTS idx_simulation_runs_deck
    ON simulation_runs(deck_id, created_at DESC);
"""


def deck_snapshot(deck: dict[str, Any]) -> dict[str, Any]:
    cards = []
    for row in deck.get("cards") or []:
        card = row.get("card") or {}
        cards.append({
            "name": card.get("name") or row.get("name"),
            "quantity": int(row.get("quantity") or 0),
            "section": row.get("section") or "main",
            "set_code": row.get("set_code"),
            "collector_number": row.get("collector_number"),
        })
    cards.sort(key=lambda item: (
        str(item["section"]), str(item["name"]).casefold(),
        str(item.get("set_code") or ""), str(item.get("collector_number") or ""),
    ))
    return {
        "id": deck.get("id"),
        "name": deck.get("name"),
        "format": deck.get("format"),
        "cards": cards,
    }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class SimulationHistory:
    def __init__(self, path: str | None = None):
        self.path = path or user_db_path()

    def connect(self) -> sqlite3.Connection:
        # History traffic is tiny and may come from worker and web threads.
        # Short-lived connections avoid leaking a thread-bound SQLite handle
        # after a simulation executor exits on Windows.
        return connect_user_db(SCHEMA, self.path)

    def record(self, run: dict[str, Any], deck: dict[str, Any]) -> None:
        snapshot = deck_snapshot(deck)
        result = run.get("result") if isinstance(run.get("result"), dict) else None
        engine_version = result.get("engine_version") if result else None
        connection = self.connect()
        try:
            with connection:
                connection.execute(
                """
                INSERT OR REPLACE INTO simulation_runs
                    (id, deck_id, deck_name, deck_hash, deck_snapshot, engine,
                     engine_version, status, created_at, started_at, finished_at,
                     request_json, result_json, error)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    run["id"], run.get("deck_id"), run.get("deck_name"),
                    snapshot_hash(snapshot), json.dumps(snapshot, ensure_ascii=False),
                    run.get("engine") or "", engine_version, run.get("status") or "",
                    run.get("created_at") or "", run.get("started_at"),
                    run.get("finished_at"),
                    json.dumps(run.get("request") or {}, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    run.get("error"),
                    ),
                )
        finally:
            connection.close()

    @staticmethod
    def _decode(row: sqlite3.Row, full: bool = False) -> dict[str, Any]:
        item = dict(row)
        item["request"] = json.loads(item.pop("request_json") or "{}")
        raw_result = item.pop("result_json")
        result = json.loads(raw_result) if raw_result else None
        if full:
            item["deck_snapshot"] = json.loads(item["deck_snapshot"])
            item["result"] = result
        else:
            item.pop("deck_snapshot", None)
            simulation = (result or {}).get("simulation") or {}
            item["summary"] = {
                "games": simulation.get("games_completed", simulation.get("games")),
                "wins": simulation.get("wins"),
                "losses": simulation.get("losses"),
                "draws": simulation.get("draws"),
                "win_rate": simulation.get("win_rate"),
                "duration_ms": simulation.get("duration_ms"),
                "seed": simulation.get("seed"),
                "median_win_turn": simulation.get("median_win_turn"),
                "win_rate_ci95": simulation.get("win_rate_ci95"),
                "opponent": simulation.get("opponent"),
            }
        return item

    def list(self, deck_id: str, limit: int = 30) -> list[dict[str, Any]]:
        connection = self.connect()
        try:
            rows = connection.execute(
                "SELECT * FROM simulation_runs WHERE deck_id = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (deck_id, max(1, min(int(limit), 100))),
            ).fetchall()
        finally:
            connection.close()
        return [self._decode(row) for row in rows]

    def get(self, run_id: str) -> dict[str, Any] | None:
        connection = self.connect()
        try:
            row = connection.execute(
                "SELECT * FROM simulation_runs WHERE id = ?", (run_id,)
            ).fetchone()
        finally:
            connection.close()
        return self._decode(row, full=True) if row else None


_DEFAULT: SimulationHistory | None = None


def default_history() -> SimulationHistory:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = SimulationHistory()
    return _DEFAULT
