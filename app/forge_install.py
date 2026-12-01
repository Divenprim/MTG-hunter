"""Run the bundled Windows installer and expose its progress to the local UI."""

from __future__ import annotations

import os
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any, Callable


_STEPS = {"java", "forge", "verify", "extract", "build", "activate"}
_PREFIX = "MTGH_FORGE_STEP "


class ForgeInstaller:
    def __init__(self, root: str, readiness: Callable[[], dict[str, Any]]):
        self.root = Path(root)
        self.script = self.root / "engines" / "forge" / "install.ps1"
        self.powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / (
            "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        self.readiness = readiness
        self.lock = threading.Lock()
        self.state = {"status": "idle"}

    def supported(self) -> bool:
        return os.name == "nt" and self.script.is_file() and self.powershell.is_file()

    def status(self) -> dict[str, str]:
        with self.lock:
            return self.state.copy()

    def start(self) -> dict[str, str]:
        with self.lock:
            if self.state["status"] == "running":
                return self.state.copy()
            engine = self.readiness()
            if engine["available"]:
                self.state = {"status": "done"}
                return self.state.copy()
            self.state = {"status": "running", "step": "starting"}
            threading.Thread(target=self._run, args=(engine["pack_present"],),
                             daemon=True, name="forge-install").start()
            return self.state.copy()

    def _set(self, **state: str) -> None:
        with self.lock:
            self.state = state

    def _run(self, repair: bool) -> None:
        command = [
            str(self.powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "Bypass", "-File", str(self.script),
        ]
        if repair:
            command.append("-Force")
        tail: deque[str] = deque(maxlen=8)
        # A Python launcher started from PowerShell 7 can inherit module paths
        # which are incompatible with Windows PowerShell 5.1.
        env = os.environ.copy()
        env.pop("PSModulePath", None)
        try:
            with subprocess.Popen(
                command, cwd=self.root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
            ) as process:
                assert process.stdout is not None
                for line in process.stdout:
                    line = line.strip()
                    if line.startswith(_PREFIX):
                        step = line[len(_PREFIX):]
                        if step in _STEPS:
                            self._set(status="running", step=step)
                    elif line:
                        tail.append(line)
                result = process.wait()
            if result:
                self._set(status="failed", message="Установка завершилась с ошибкой.",
                          detail="\n".join(tail)[-1600:])
                return
            engine = self.readiness()
            if not engine["available"]:
                self._set(status="failed", message=engine["reason"])
                return
        except Exception as exc:
            self._set(status="failed", message="Не удалось выполнить установку Forge.",
                      detail=str(exc)[:1000])
            return
        self._set(status="done")
