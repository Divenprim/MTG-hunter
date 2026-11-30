"""Read-only Forge release discovery for the optional Simulation Pack.

The launcher calls this only when the user has already allowed update checks.
It never downloads or replaces Forge: an update of a 300+ MB GPL component
must remain an explicit, recoverable action.
"""

from __future__ import annotations

import glob
import json
import os
import re
import time
import urllib.request
from typing import Any, Callable

from .update import is_newer

REPO = "Card-Forge/forge"
RELEASES_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
CACHE_NAME = "forge-update.json"
_VERSION = re.compile(r"(?:forge-)?(\d+(?:\.\d+)+)", re.I)


class ForgeUpdateError(RuntimeError):
    pass


def installed_version(root: str) -> str | None:
    pattern = os.path.join(
        root, "engines", "forge", "forge",
        "forge-gui-desktop-*-jar-with-dependencies.jar",
    )
    for path in sorted(glob.glob(pattern), reverse=True):
        match = _VERSION.search(os.path.basename(path))
        if match:
            return match.group(1)
    return None


def read_release(payload: bytes | str) -> dict[str, Any]:
    try:
        raw = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise ForgeUpdateError("не разобрать ответ GitHub: %s" % exc) from exc
    if not isinstance(raw, dict):
        raise ForgeUpdateError("GitHub ответил не объектом")
    tag = str(raw.get("tag_name") or "")
    match = _VERSION.fullmatch(tag)
    if not match:
        raise ForgeUpdateError("непонятная версия Forge: " + (tag or "—"))
    asset: dict[str, Any] = {}
    for candidate in raw.get("assets") or []:
        name = str(candidate.get("name") or "")
        if name.startswith("forge-installer-") and name.endswith(".tar.bz2"):
            asset = candidate
            break
    url = str(asset.get("browser_download_url") or "")
    expected = "https://github.com/%s/releases/download/" % REPO
    if url and not url.startswith(expected):
        raise ForgeUpdateError("ссылка на Forge ведёт не в официальный репозиторий")
    return {
        "latest_version": match.group(1),
        "release_url": str(raw.get("html_url") or ""),
        "asset_url": url,
        "asset_size": int(asset.get("size") or 0),
        "published_at": str(raw.get("published_at") or ""),
    }


def _cache_path(data_dir: str) -> str:
    return os.path.join(data_dir, CACHE_NAME)


def _write(path: str, value: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=1)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def check(
    root: str,
    data_dir: str,
    fetch: Callable[[str], bytes | str],
) -> dict[str, Any]:
    current = installed_version(root)
    if not current:
        return {"installed": False, "update_available": False}
    release = read_release(fetch(RELEASES_URL))
    result = {
        "installed": True,
        "current_version": current,
        **release,
        "update_available": is_newer(release["latest_version"], current),
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _write(_cache_path(data_dir), result)
    return result


def fetch_latest(url: str = RELEASES_URL) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "MTG-Hunter"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read()


def status(root: str, data_dir: str) -> dict[str, Any]:
    current = installed_version(root)
    cached: dict[str, Any] = {}
    try:
        with open(_cache_path(data_dir), encoding="utf-8") as stream:
            value = json.load(stream)
            if isinstance(value, dict):
                cached = value
    except (OSError, ValueError):
        pass
    result = dict(cached)
    result["installed"] = current is not None
    result["current_version"] = current
    latest = str(result.get("latest_version") or "")
    result["update_available"] = bool(current and latest and is_newer(latest, current))
    return result
