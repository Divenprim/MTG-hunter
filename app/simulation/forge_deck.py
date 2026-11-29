"""Export an enriched MTG Hunter deck to Forge's native ``.dck`` format."""

from __future__ import annotations

from typing import Any

SECTION_NAMES = {
    "commander": "Commander",
    "main": "Main",
    "side": "Sideboard",
}


def _one_line(value: Any) -> str:
    return " ".join(str(value or "").replace("=", "-").splitlines()).strip()


def export_dck(deck: dict[str, Any]) -> tuple[str, list[str]]:
    """Return Forge text and warnings for cards outside playable sections.

    Card names, rather than printing identifiers, are intentional.  MTG
    Hunter stores a canonical Oracle card while Forge owns its printing data;
    pinning a Scryfall set/collector number would make otherwise supported
    cards fail when the two databases were built on different dates.
    """
    buckets: dict[str, list[tuple[str, int]]] = {
        section: [] for section in SECTION_NAMES
    }
    warnings: list[str] = []
    for row in deck.get("cards") or []:
        quantity = int(row.get("quantity") or 0)
        if quantity <= 0:
            continue
        section = (row.get("section") or "main").lower()
        card = row.get("card") or {}
        name = _one_line(card.get("name") or row.get("name"))
        if not name:
            warnings.append("строка колоды без имени пропущена")
            continue
        if section not in buckets:
            warnings.append(f"{name}: раздел {section} не участвует в партии")
            continue
        buckets[section].append((name, quantity))

    title = _one_line(deck.get("name")) or "MTG Hunter deck"
    fmt = _one_line(deck.get("format")) or "constructed"
    lines = [
        "[metadata]",
        f"Name={title}",
        f"Deck Type={fmt}",
        "PlayerType=AI",
    ]
    for section in ("commander", "main", "side"):
        rows = buckets[section]
        if section != "main" and not rows:
            continue
        lines.extend(["", f"[{SECTION_NAMES[section]}]"])
        lines.extend(f"{quantity} {name}" for name, quantity in rows)
    return "\n".join(lines) + "\n", warnings
