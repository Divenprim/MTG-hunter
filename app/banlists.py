"""Refresh format restrictions from Scryfall without rebuilding the card database."""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from . import storage
from .cards import SCRYFALL_SEARCH, USER_AGENT, normalize_name

REFRESH_SECONDS = 6 * 60 * 60
RETRY_SECONDS = 15 * 60
OFFICIAL_URL = "https://magic.wizards.com/en/banned-restricted-list"
_STATUS = ("banned", "restricted")


def _https_url(value: Any, hosts: set[str]) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.netloc in hosts:
            return value
    except ValueError:
        pass
    return None


def _record(card: dict[str, Any]) -> dict[str, Any]:
    faces = card.get("card_faces") or []
    image = card.get("image_uris") or (faces[0].get("image_uris") if faces else None) or {}
    return {
        "name": card["name"],
        "image": _https_url(image.get("normal") or image.get("small"),
                            {"cards.scryfall.io", "c1.scryfall.com"}),
        "url": _https_url(card.get("scryfall_uri"), {"scryfall.com"}),
    }


def fetch_lists(formats: list[str]) -> dict[str, list[dict[str, Any]]]:
    query = " or ".join(f"{status}:{fmt}" for fmt in formats for status in _STATUS)
    if not query:
        raise ValueError("No formats to refresh")
    result: dict[str, dict[str, dict[str, Any]]] = {fmt: {} for fmt in formats}
    params = {"q": query, "unique": "cards", "include_extras": "true", "order": "name"}
    url = SCRYFALL_SEARCH
    seen: set[str] = set()
    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        for _page in range(20):
            response = session.get(url, params=params, timeout=20, allow_redirects=False)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload.get("data"), list) or not payload["data"]:
                raise ValueError("Empty Scryfall restrictions response")
            for card in payload["data"]:
                for fmt, status in (card.get("legalities") or {}).items():
                    if fmt in result and status in _STATUS:
                        key = normalize_name(card["name"])
                        row = {**_record(card), "status": status}
                        previous = result[fmt].get(key)
                        if previous is None or (status == previous["status"] and not previous["image"]) or (
                                previous["status"] != "banned" and status == "banned"):
                            result[fmt][key] = row
            if not payload.get("has_more"):
                return {fmt: sorted(rows.values(), key=lambda row: row["name"].casefold())
                        for fmt, rows in result.items()}
            url = payload.get("next_page")
            if (not _https_url(url, {"api.scryfall.com"}) or
                    urlsplit(url).path != "/cards/search" or url in seen):
                raise ValueError("Invalid Scryfall page link")
            seen.add(url)
            params = None
    raise ValueError("Scryfall restrictions exceeded the page limit")


def offline_rows(conn: Any, fmt: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT c.name, COALESCE(c.image_normal, f.image_normal, c.image_small, f.image_small) AS image,
                  json_extract(c.legalities, '$.' || ?) AS status
           FROM cards c
           LEFT JOIN card_faces f ON f.card_id = c.id AND f.face_index = 0
           WHERE c.representative = 1 AND json_extract(c.legalities, '$.' || ?) IN ('banned', 'restricted')
           ORDER BY c.name COLLATE NOCASE""",
        (fmt, fmt),
    )
    return [dict(row) for row in rows]


class BanLists:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.refreshing: set[str] = set()
        self.failed_until: dict[str, float] = {}

    def get(self, data_dir: str, formats: list[str], fmt: str) -> dict[str, Any]:
        path = os.path.join(data_dir, "banlists.json")
        with self.lock:
            cached = storage.load_json(path, {})
            valid = isinstance(cached, dict) and cached.get("schema") == 1
            lists = cached.get("lists") if valid else {}
            checked = cached.get("checked") if valid else 0
            if not isinstance(lists, dict) or not isinstance(checked, (int, float)):
                lists, checked = {}, 0
            stale = set(formats) != set(lists) or time.time() - checked >= REFRESH_SECONDS
            failed = self.failed_until.get(path, 0) > time.monotonic()
            if stale and not failed and path not in self.refreshing:
                self.refreshing.add(path)
                threading.Thread(target=self._refresh, args=(path, formats),
                                 name="banlists-refresh", daemon=True).start()
            running = path in self.refreshing
        return {
            "cards": lists.get(fmt),
            "checked_at": datetime.fromtimestamp(checked, timezone.utc).isoformat() if checked else None,
            "refreshing": running, "stale": stale, "refresh_failed": failed,
        }

    def _refresh(self, path: str, formats: list[str]) -> None:
        try:
            lists = fetch_lists(formats)
            storage.save_json(path, {"schema": 1, "checked": time.time(), "lists": lists})
        except (OSError, ValueError, TypeError, KeyError, requests.RequestException):
            with self.lock:
                self.failed_until[path] = time.monotonic() + RETRY_SECONDS
        finally:
            with self.lock:
                self.refreshing.discard(path)
