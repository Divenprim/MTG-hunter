"""Registry and dispatch for simulation engines."""

from __future__ import annotations

from typing import Any, Callable

from .engine import SimulationEngine
from .forge import ForgeEngine
from .internal import InternalEngine
from .models import SimulationRequest


class EngineManager:
    def __init__(self, engines: list[SimulationEngine] | None = None):
        self._engines: dict[str, SimulationEngine] = {}
        for engine in engines or []:
            self.register(engine)

    def register(self, engine: SimulationEngine) -> None:
        if not engine.engine_id:
            raise ValueError("simulation engine has no id")
        if engine.engine_id in self._engines:
            raise ValueError("simulation engine already registered: " + engine.engine_id)
        self._engines[engine.engine_id] = engine

    def capabilities(self) -> list[dict[str, Any]]:
        return [self._engines[key].capabilities() for key in sorted(self._engines)]

    def get(self, engine_id: str) -> SimulationEngine:
        try:
            return self._engines[engine_id]
        except KeyError as exc:
            raise KeyError("unknown simulation engine: " + engine_id) from exc

    def preflight(self, engine_id: str, deck: dict[str, Any]) -> dict[str, Any]:
        return self.get(engine_id).preflight(deck)

    def run(
        self,
        engine_id: str,
        deck: dict[str, Any],
        request: SimulationRequest,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        engine = self.get(engine_id)
        validation = engine.validate_deck(deck)
        result = engine.simulate_with_progress(deck, request, progress)
        if "error" not in result:
            result["deck_validation"] = validation
        return result


_DEFAULT = EngineManager([InternalEngine(), ForgeEngine()])


def default_manager() -> EngineManager:
    return _DEFAULT
