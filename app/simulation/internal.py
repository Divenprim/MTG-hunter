"""Adapter for MTG Hunter's existing lightweight goldfish model."""

from __future__ import annotations

from typing import Any

from .. import goldfish
from .engine import SimulationEngine
from .models import SimulationRequest


class InternalEngine(SimulationEngine):
    engine_id = "internal"
    title = "MTG Hunter — быстрый голдфиш"
    version = "1"

    def capabilities(self) -> dict[str, Any]:
        return {
            "id": self.engine_id,
            "title": self.title,
            "version": self.version,
            "available": True,
            "kind": "heuristic",
            "features": ["opening_hands", "land_drops", "castable_by_turn"],
            "rules_engine": False,
            "stack": False,
            "triggers": False,
            "mulligans": ["none"],
            "max_games": 20000,
            "limits": [
                "не исполняет текст карт",
                "не моделирует рампу, туторы и кантрипы",
                "не моделирует противника",
            ],
        }

    def simulate(self, deck: dict[str, Any], request: SimulationRequest) -> dict[str, Any]:
        request = request.normalized()
        if request.mulligan != "none":
            return {"error": "внутренний движок пока не моделирует муллиганы"}
        result = goldfish.simulate(
            deck,
            games=request.games,
            hand_size=request.hand_size,
            turns=request.turns,
            seed=request.seed,
        )
        if "error" in result:
            return result
        return {
            "engine": self.engine_id,
            "engine_title": self.title,
            "engine_version": self.version,
            "request": request.dump(),
            "coverage": {
                "kind": "structural",
                "cards": result.get("library", 0),
                "rules_text": 0,
                "rules_text_pct": 0.0,
            },
            "goldfish": result,
            "warnings": list(result.get("assumptions") or []),
        }
