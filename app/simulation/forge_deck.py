"""Export an enriched MTG Hunter deck to Forge's native ``.dck`` format."""

from __future__ import annotations

from typing import Any

SECTION_NAMES = {
    "commander": "Commander",
    "main": "Main",
    "side": "Sideboard",
}

CONSTRUCTED_FORMATS = {
    "", "constructed", "standard", "pioneer", "modern", "legacy",
    "vintage", "pauper",
}


def _one_line(value: Any) -> str:
    return " ".join(str(value or "").replace("=", "-").splitlines()).strip()


def _deck_type(value: Any) -> str:
    """Use Forge's deck type enum, not MTG Hunter's legality label."""
    fmt = _one_line(value).lower()
    if fmt in {"commander", "edh"}:
        return "Commander"
    if fmt in CONSTRUCTED_FORMATS:
        return "Constructed"
    # Preflight rejects unsupported formats before export.  Keeping a readable
    # value here makes direct callers fail explicitly inside Forge as well.
    return _one_line(value) or "Constructed"


def _card_name(card: dict[str, Any], fallback: Any) -> str:
    """Translate Scryfall-style multiface names to Forge deck-list names.

    Forge indexes modal/transform/adventure cards by their front face, while
    true split spells such as ``Fire // Ice`` keep the combined name.
    """
    name = _one_line(card.get("name") or fallback)
    if " // " not in name:
        return name
    types = _one_line(card.get("type_line"))
    halves = [part.strip() for part in types.split(" // ")]
    first_kind = halves[0].split(" — ", 1)[0].split(" ", 1)[0].lower() if halves else ""
    is_true_split = (
        len(halves) == 2
        and first_kind in {"instant", "sorcery"}
        and "land" not in halves[1].lower()
        and "adventure" not in halves[1].lower()
    )
    return name if is_true_split else name.split(" // ", 1)[0]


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
        name = _card_name(card, row.get("name"))
        if not name:
            warnings.append("строка колоды без имени пропущена")
            continue
        if section not in buckets:
            warnings.append(f"{name}: раздел {section} не участвует в партии")
            continue
        buckets[section].append((name, quantity))

    title = _one_line(deck.get("name")) or "MTG Hunter deck"
    fmt = _deck_type(deck.get("format"))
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
