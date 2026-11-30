"""Adapter for the optional MTG Hunter Forge bridge.

Forge is deliberately not imported into the Python process.  The GPL rules
engine and its small bridge live in the optional Simulation Pack and exchange
one JSON document over stdin/stdout.  Keeping that boundary explicit also
makes engine failures and unsupported cards observable instead of letting them
corrupt the web process.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from .. import forge_update, storage

from .engine import SimulationEngine
from .forge_deck import export_dck
from .models import SimulationRequest

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BRIDGE = ROOT / "engines" / "forge" / "mtgh-forge-bridge.jar"
PORTABLE_JAVA = ROOT / "engines" / "forge" / "runtime" / "bin" / (
    "java.exe" if os.name == "nt" else "java"
)
BRIDGE_PROTOCOL = 1
MIN_JAVA = 17


class ForgeBridgeError(RuntimeError):
    pass


def _java_command() -> str | None:
    configured = os.environ.get("MTGH_JAVA", "").strip()
    if configured:
        return configured if Path(configured).is_file() else None
    if PORTABLE_JAVA.is_file():
        return str(PORTABLE_JAVA)
    return shutil.which("java")


def parse_java_major(output: str) -> int | None:
    """Read both legacy ``1.8`` and modern ``17`` Java version strings."""
    found = re.search(r'version\s+"([0-9]+)(?:\.([0-9]+))?', output or "", re.I)
    if not found:
        return None
    first = int(found.group(1))
    return int(found.group(2)) if first == 1 and found.group(2) else first


def _java_major(java: str) -> int | None:
    try:
        completed = subprocess.run(
            [java, "-version"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_java_major((completed.stderr or "") + "\n" + (completed.stdout or ""))


class ForgeEngine(SimulationEngine):
    engine_id = "forge"
    title = "Forge rules engine"
    version = "bridge-1"

    def __init__(
        self,
        bridge: str | os.PathLike[str] | None = None,
        runner: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        timeout: float = 120.0,
    ):
        configured = os.environ.get("MTGH_FORGE_BRIDGE", "").strip()
        self.bridge = Path(bridge or configured or DEFAULT_BRIDGE)
        self.runner = runner
        self.timeout = timeout

    def _availability(self) -> tuple[bool, str]:
        if self.runner is not None:
            return True, "test bridge"
        if not self.bridge.is_file():
            return False, "Forge Bridge не установлен"
        java = _java_command()
        if not java:
            return False, "Java не найдена; установите Simulation Pack"
        major = _java_major(java)
        if major is None:
            return False, "не удалось определить версию Java"
        if major < MIN_JAVA:
            return False, f"нужна Java {MIN_JAVA}+, найдена Java {major}"
        return True, "готов"

    def capabilities(self) -> dict[str, Any]:
        available, reason = self._availability()
        capabilities = {
            "id": self.engine_id,
            "title": self.title,
            "version": self.version,
            "protocol": BRIDGE_PROTOCOL,
            "available": available,
            "reason": reason,
            "kind": "rules",
            "rules_engine": True,
            "features": [
                "rules_text", "stack", "triggers", "goldfish",
                "seeded_runs", "win_rate", "win_turn", "win_curve",
            ],
            "mulligans": ["forge-default"],
            "formats": [
                "standard", "pioneer", "modern", "legacy", "vintage",
                "pauper", "commander",
            ],
            "recommended_games": 10,
            "max_games": 20000,
            "limits": ([
                "Forge CLI не сообщает трассу действий",
                "hand_size, turns и mulligan пока определяются самим Forge",
            ] if available else [reason]),
        }
        capabilities["update"] = forge_update.status(str(ROOT), storage.data_dir())
        return capabilities

    def preflight(self, deck: dict[str, Any]) -> dict[str, Any]:
        available, reason = self._availability()
        fmt = str(deck.get("format") or "constructed").strip().lower()
        constructed = {
            "", "constructed", "standard", "pioneer", "modern", "legacy",
            "vintage", "pauper",
        }
        errors: list[str] = []
        warnings: list[str] = []
        if not available:
            errors.append(reason)
        if fmt in constructed:
            game_type, expected = "Constructed", 60
        elif fmt in {"commander", "edh"}:
            game_type, expected = "Commander", 100
        else:
            game_type, expected = None, None
            errors.append("Forge goldfish не поддерживает формат: " + (fmt or "—"))

        counts = {"main": 0, "commander": 0, "side": 0, "maybe": 0}
        unknown: list[str] = []
        for row in deck.get("cards") or []:
            quantity = max(0, int(row.get("quantity") or 0))
            section = str(row.get("section") or "main").lower()
            counts[section] = counts.get(section, 0) + quantity
            if not row.get("card"):
                name = str(row.get("name") or "").strip()
                if name:
                    unknown.append(name)
        playable = counts["main"] + counts["commander"]
        if game_type == "Constructed" and playable < 60:
            errors.append(f"Для Constructed нужно минимум 60 карт, сейчас {playable}")
        if game_type == "Commander":
            if playable != 100:
                errors.append(f"Для Commander нужно ровно 100 карт, сейчас {playable}")
            if counts["commander"] not in {1, 2}:
                errors.append(
                    "Для Commander нужен один командир или партнёрская пара, сейчас %d"
                    % counts["commander"]
                )
        if counts["side"]:
            warnings.append(
                f"Сайдборд ({counts['side']}) экспортируется, но в одиночном goldfish не используется"
            )
        if counts["maybe"]:
            warnings.append(f"Раздел maybe ({counts['maybe']}) не участвует в симуляции")
        if unknown:
            warnings.append(
                "В локальной базе не найдены: " + ", ".join(sorted(set(unknown)))
                + "; Forge проверит их при загрузке"
            )
        return {
            "ready": not errors,
            "engine": self.engine_id,
            "engine_available": available,
            "format": fmt or "constructed",
            "game_type": game_type,
            "expected_cards": expected,
            "errors": errors,
            "warnings": warnings,
            "deck": {
                "name": deck.get("name"),
                "cards": playable,
                "sections": counts,
                "unknown": sorted(set(unknown)),
            },
            "opponent": (
                "Kozilek + 99 Wastes" if game_type == "Commander"
                else "60 Wastes" if game_type == "Constructed" else None
            ),
        }

    @staticmethod
    def _deck_payload(deck: dict[str, Any]) -> dict[str, Any]:
        cards = []
        for row in deck.get("cards") or []:
            quantity = int(row.get("quantity") or 0)
            if quantity <= 0:
                continue
            card = row.get("card") or {}
            cards.append({
                "name": card.get("name") or row.get("name"),
                "quantity": quantity,
                "section": row.get("section") or "main",
                "oracle_id": card.get("oracle_id"),
            })
        dck, warnings = export_dck(deck)
        return {
            "id": deck.get("id"),
            "name": deck.get("name"),
            "format": deck.get("format"),
            "cards": cards,
            "forge_dck": dck,
            "export_warnings": warnings,
        }

    def _subprocess_call(self, document: dict[str, Any]) -> dict[str, Any]:
        java = _java_command()
        if not self.bridge.is_file() or not java:
            raise ForgeBridgeError(self._availability()[1])
        try:
            completed = subprocess.run(
                [java, "-jar", str(self.bridge), "request"],
                input=json.dumps(document, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ForgeBridgeError(
                f"Forge Bridge не ответил за {self.timeout:g} с"
            ) from exc
        except OSError as exc:
            raise ForgeBridgeError("не удалось запустить Forge Bridge: " + str(exc)) from exc
        if completed.returncode:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise ForgeBridgeError(
                "Forge Bridge завершился с кодом %d%s"
                % (completed.returncode, (": " + detail) if detail else "")
            )
        try:
            response = json.loads(completed.stdout)
        except (TypeError, ValueError) as exc:
            raise ForgeBridgeError("Forge Bridge вернул не JSON") from exc
        if not isinstance(response, dict):
            raise ForgeBridgeError("Forge Bridge вернул неожиданный ответ")
        return response

    def _call(self, document: dict[str, Any]) -> dict[str, Any]:
        response = self.runner(document) if self.runner else self._subprocess_call(document)
        if not isinstance(response, dict):
            raise ForgeBridgeError("Forge Bridge вернул неожиданный ответ")
        if response.get("protocol") != BRIDGE_PROTOCOL:
            raise ForgeBridgeError("несовместимая версия протокола Forge Bridge")
        if response.get("error"):
            raise ForgeBridgeError(str(response["error"]))
        return response

    def simulate(self, deck: dict[str, Any], request: SimulationRequest) -> dict[str, Any]:
        available, reason = self._availability()
        if not available:
            return {"error": reason}
        request = request.normalized()
        document = {
            "protocol": BRIDGE_PROTOCOL,
            "method": "simulate",
            "deck": self._deck_payload(deck),
            "request": request.dump(),
        }
        try:
            response = self._call(document)
        except ForgeBridgeError as exc:
            return {"error": str(exc)}
        result = response.get("result")
        if not isinstance(result, dict):
            return {"error": "Forge Bridge не вернул результат симуляции"}
        return {
            "engine": self.engine_id,
            "engine_title": self.title,
            "engine_version": response.get("engine_version") or self.version,
            "protocol": BRIDGE_PROTOCOL,
            "request": request.dump(),
            "coverage": response.get("coverage") or {},
            "simulation": result,
            "warnings": response.get("warnings") or [],
        }
