"""Adapter for the optional MTG Hunter Forge bridge.

Forge is deliberately not imported into the Python process.  The GPL rules
engine and its small bridge live in the optional Simulation Pack and exchange
one JSON document over stdin/stdout.  Keeping that boundary explicit also
makes engine failures and unsupported cards observable instead of letting them
corrupt the web process.
"""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from .. import forge_update, formats, storage

from .engine import SimulationEngine
from .diagnostics import diagnose_game_records
from .forge_deck import export_dck
from .models import SimulationRequest

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BRIDGE = ROOT / "engines" / "forge" / "mtgh-forge-bridge.jar"
PORTABLE_JAVA = ROOT / "engines" / "forge" / "runtime" / "bin" / (
    "java.exe" if os.name == "nt" else "java"
)
BRIDGE_PROTOCOL = 1
BRIDGE_BUILD = 4
MIN_JAVA = 17


class ForgeBridgeError(RuntimeError):
    pass


class _WorkerUnavailable(ForgeBridgeError):
    """The installed bridge predates the persistent-worker entry point."""


class _WorkerStale(_WorkerUnavailable):
    """The worker runs, but lacks features shipped with this application."""


def _tool(java: str, name: str) -> Path | None:
    suffix = ".exe" if os.name == "nt" else ""
    candidate = Path(java).resolve().with_name(name + suffix)
    return candidate if candidate.is_file() else None


def rebuild_bridge(java: str, forge: Path, output: Path = DEFAULT_BRIDGE) -> None:
    """Compile the bundled bridge with the Simulation Pack's own JDK."""
    javac = _tool(java, "javac")
    jar = _tool(java, "jar")
    source_root = ROOT / "engine-bridges" / "forge" / "src"
    sources = sorted((source_root / "main" / "java").rglob("*.java"))
    sources += sorted((source_root / "forge" / "java").rglob("*.java"))
    if not javac or not jar or not sources:
        raise ForgeBridgeError(
            "не удалось обновить Forge Bridge: в Simulation Pack нет JDK или исходников"
        )
    try:
        with tempfile.TemporaryDirectory(prefix="mtgh-forge-bridge-") as folder:
            temporary = Path(folder)
            classes = temporary / "classes"
            classes.mkdir()
            compiled = subprocess.run(
                [str(javac), "-source", "17", "-target", "17", "-encoding", "UTF-8",
                 "-d", str(classes), "-cp", str(forge), *map(str, sources)],
                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False,
            )
            if compiled.returncode:
                raise ForgeBridgeError(
                    "не удалось скомпилировать Forge Bridge: "
                    + (compiled.stderr or compiled.stdout or "javac error").strip()
                )
            manifest = temporary / "MANIFEST.MF"
            manifest.write_text("Main-Class: mtgh.forgebridge.Main\r\n", encoding="ascii")
            draft = temporary / "mtgh-forge-bridge.jar"
            packed = subprocess.run(
                [str(jar), "--create", "--file", str(draft), "--manifest", str(manifest),
                 "-C", str(classes), "."],
                capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
            )
            if packed.returncode:
                raise ForgeBridgeError(
                    "не удалось упаковать Forge Bridge: "
                    + (packed.stderr or packed.stdout or "jar error").strip()
                )
            output.parent.mkdir(parents=True, exist_ok=True)
            replacement = output.with_suffix(".new.jar")
            shutil.copyfile(draft, replacement)
            os.replace(replacement, output)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ForgeBridgeError("не удалось обновить Forge Bridge: " + str(exc)) from exc


def _forge_jar() -> Path | None:
    configured = os.environ.get("MTGH_FORGE_JAR", "").strip()
    if configured:
        candidate = Path(configured)
        return candidate if candidate.is_file() else None
    folder = ROOT / "engines" / "forge" / "forge"
    return next(folder.glob("forge-gui-desktop-*-jar-with-dependencies.jar"), None)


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


class _ForgeWorker:
    """One JSON-lines connection to a Forge JVM with card data kept warm."""

    def __init__(self, java: str, bridge: Path, forge: Path, timeout: float):
        self.java = java
        self.bridge = bridge
        self.forge = forge
        self.timeout = timeout
        self._request_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        atexit.register(self.cancel)

    def _stop(self, process: subprocess.Popen[str] | None = None) -> bool:
        with self._state_lock:
            current = self._process
            if process is not None and current is not process:
                return False
            self._process = None
        if current is None or current.poll() is not None:
            return False
        current.terminate()
        try:
            current.wait(timeout=5)
        except subprocess.TimeoutExpired:
            current.kill()
            current.wait(timeout=5)
        return True

    def cancel(self) -> bool:
        return self._stop()

    def _start(self) -> subprocess.Popen[str]:
        with self._state_lock:
            current = self._process
            if current is not None and current.poll() is None:
                return current
            process = subprocess.Popen(
                [
                    self.java, "-Djava.awt.headless=true", "-cp",
                    os.pathsep.join((str(self.bridge), str(self.forge))),
                    "mtgh.forgebridge.PersistentWorker",
                ],
                cwd=str(self.forge.parent),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
            self._process = process
        expired = threading.Event()
        timer = threading.Timer(self.timeout, lambda: (expired.set(), self._stop(process)))
        timer.daemon = True
        timer.start()
        try:
            line = process.stdout.readline() if process.stdout else ""
        finally:
            timer.cancel()
        if expired.is_set():
            raise _WorkerUnavailable(
                f"Forge worker не запустился за {self.timeout:g} с"
            )
        try:
            ready = json.loads(line)
        except (TypeError, ValueError) as exc:
            self._stop(process)
            raise _WorkerUnavailable("Forge worker недоступен в установленном bridge") from exc
        if not isinstance(ready, dict) or ready.get("protocol") != BRIDGE_PROTOCOL \
                or ready.get("type") != "ready":
            self._stop(process)
            raise _WorkerUnavailable("Forge worker вернул неожиданный ответ")
        if int(ready.get("bridge_build") or 0) < BRIDGE_BUILD:
            self._stop(process)
            raise _WorkerStale("Forge Bridge требует обновления")
        return process

    def call(
        self,
        document: dict[str, Any],
        progress: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any]:
        with self._request_lock:
            process = self._start()
            if not process.stdin or not process.stdout:
                self._stop(process)
                raise ForgeBridgeError("не удалось открыть канал Forge worker")
            try:
                process.stdin.write(json.dumps(document, ensure_ascii=False) + "\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._stop(process)
                raise ForgeBridgeError("Forge worker завершился до начала расчёта") from exc

            games = int((document.get("request") or {}).get("games", 1))
            timeout = max(self.timeout, min(3600, games * 3))
            expired = threading.Event()
            timer = threading.Timer(timeout, lambda: (expired.set(), self._stop(process)))
            timer.daemon = True
            timer.start()
            try:
                while True:
                    line = process.stdout.readline()
                    if not line:
                        if expired.is_set():
                            raise ForgeBridgeError(
                                f"Forge worker не ответил за {timeout:g} с"
                            )
                        raise ForgeBridgeError("Forge worker был остановлен")
                    try:
                        response = json.loads(line)
                    except ValueError as exc:
                        raise ForgeBridgeError("Forge worker вернул не JSON") from exc
                    if not isinstance(response, dict):
                        raise ForgeBridgeError("Forge worker вернул неожиданный ответ")
                    if response.get("type") == "progress":
                        if progress:
                            progress(response)
                        continue
                    return response
            finally:
                timer.cancel()


class ForgeEngine(SimulationEngine):
    engine_id = "forge"
    title = "Forge rules engine"
    version = "bridge-4"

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
        self._worker: _ForgeWorker | None = None

    def _availability(self) -> tuple[bool, str]:
        if self.runner is not None:
            return True, "test bridge"
        if not self.bridge.is_file():
            return False, "Forge Bridge не установлен"
        if self.bridge == DEFAULT_BRIDGE and _forge_jar() is None:
            return False, "В Simulation Pack отсутствует Forge JAR"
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
                "live_progress", "cancellation", "warm_worker",
                "per_game_outcomes", "replay_coordinates", "event_traces",
            ],
            "mulligans": ["forge-default"],
            "formats": [
                "standard", "pioneer", "modern", "legacy", "vintage",
                "pauper", "commander",
            ],
            "recommended_games": 10,
            "max_games": 20000,
            "limits": ([
                "Журнал содержит публичные события, но не рассуждения AI и не каждый пас приоритета",
                "hand_size, turns и mulligan пока определяются самим Forge",
            ] if available else [reason]),
        }
        capabilities["update"] = forge_update.status(str(ROOT), storage.data_dir())
        capabilities["pack_present"] = (
            self.bridge.is_file() or PORTABLE_JAVA.parent.parent.exists()
            or (DEFAULT_BRIDGE.parent / "forge").exists()
            or capabilities["update"]["installed"]
        )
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
        legality = formats.check(deck, fmt) if fmt in formats.FORMAT_SIZE else None
        return {
            "ready": not errors,
            "engine": self.engine_id,
            "engine_available": available,
            "format": fmt or "constructed",
            "game_type": game_type,
            "expected_cards": expected,
            "errors": errors,
            "warnings": warnings,
            "legality": {
                "format": fmt,
                "fits": legality["verdict"] == "fits",
                "problems": [row["text"] for row in legality["rules"]] +
                [f'{row["name"]}: {row["text"]}' for row in legality["blockers"]],
            } if legality else None,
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
        return self._call_with_progress(document, None)

    def _call_with_progress(
        self,
        document: dict[str, Any],
        progress: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any]:
        if self.runner:
            response = self.runner(document)
        else:
            java = _java_command()
            forge = _forge_jar()
            if java and forge:
                if self._worker is None:
                    self._worker = _ForgeWorker(java, self.bridge, forge, self.timeout)
                try:
                    response = self._worker.call(document, progress)
                except _WorkerStale:
                    self._worker = None
                    try:
                        rebuild_bridge(java, forge, self.bridge)
                        self._worker = _ForgeWorker(java, self.bridge, forge, self.timeout)
                        response = self._worker.call(document, progress)
                    except ForgeBridgeError:
                        self._worker = None
                        response = self._subprocess_call(document)
                except _WorkerUnavailable:
                    self._worker = None
                    response = self._subprocess_call(document)
            else:
                response = self._subprocess_call(document)
        if not isinstance(response, dict):
            raise ForgeBridgeError("Forge Bridge вернул неожиданный ответ")
        if response.get("protocol") != BRIDGE_PROTOCOL:
            raise ForgeBridgeError("несовместимая версия протокола Forge Bridge")
        if response.get("error"):
            raise ForgeBridgeError(str(response["error"]))
        return response

    def supports_cancellation(self) -> bool:
        return self.runner is None and _forge_jar() is not None

    def cancel(self) -> bool:
        return self._worker.cancel() if self._worker else False

    def simulate(self, deck: dict[str, Any], request: SimulationRequest) -> dict[str, Any]:
        return self.simulate_with_progress(deck, request)

    def simulate_with_progress(
        self,
        deck: dict[str, Any],
        request: SimulationRequest,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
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
            response = self._call_with_progress(document, progress)
        except ForgeBridgeError as exc:
            return {"error": str(exc)}
        result = response.get("result")
        if not isinstance(result, dict):
            return {"error": "Forge Bridge не вернул результат симуляции"}
        result["diagnostics"] = diagnose_game_records(result.get("game_records"), deck.get("cards"))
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
