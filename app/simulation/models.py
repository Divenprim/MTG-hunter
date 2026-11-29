"""Engine-neutral simulation requests and result helpers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SimulationRequest:
    games: int = 1000
    hand_size: int = 7
    turns: int = 5
    seed: int | None = None
    opponents: int = 1
    mulligan: str = "none"

    def normalized(self) -> "SimulationRequest":
        return SimulationRequest(
            games=max(1, min(int(self.games), 20000)),
            hand_size=max(1, min(int(self.hand_size), 20)),
            turns=max(1, min(int(self.turns), 30)),
            seed=self.seed,
            opponents=max(1, min(int(self.opponents), 5)),
            mulligan=(self.mulligan or "none").strip().lower(),
        )

    def dump(self) -> dict[str, int | str | None]:
        request = self.normalized()
        return {
            "games": request.games,
            "hand_size": request.hand_size,
            "turns": request.turns,
            "seed": request.seed,
            "opponents": request.opponents,
            "mulligan": request.mulligan,
        }
