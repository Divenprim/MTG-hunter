"""Contract shared by built-in and external simulation engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .models import SimulationRequest


class SimulationEngine(ABC):
    """One implementation capable of simulating an enriched deck payload."""

    engine_id = ""
    title = ""
    version = ""

    @abstractmethod
    def capabilities(self) -> dict[str, Any]:
        """Describe availability, limits and modelling guarantees."""

    @abstractmethod
    def simulate(self, deck: dict[str, Any], request: SimulationRequest) -> dict[str, Any]:
        """Run a deterministic simulation when ``request.seed`` is set."""

    def validate_deck(self, deck: dict[str, Any]) -> dict[str, Any]:
        cards = deck.get("cards") or []
        unknown = [row.get("name") for row in cards if not row.get("card")]
        return {
            "valid": not unknown,
            "unknown": [name for name in unknown if name],
            "cards": sum(int(row.get("quantity") or 0) for row in cards),
        }

    def preflight(self, deck: dict[str, Any]) -> dict[str, Any]:
        """Explain whether a deck can be submitted before expensive work starts."""
        validation = self.validate_deck(deck)
        errors = [] if validation["valid"] else [
            "Не найдены карты: " + ", ".join(validation["unknown"])
        ]
        return {
            "ready": not errors,
            "engine": self.engine_id,
            "errors": errors,
            "warnings": [],
            "deck": validation,
        }
