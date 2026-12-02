"""Purchase-offer message drafts, one per seller.

Written the way a person writes on a forum, not the way a shop prints a bill.
The user's instruction was explicit: greet, then list the cards by copying the
seller's own lines from their thread -- no invoice.

So a draft looks like this:

    Добрый день!

    По Вашей торговой теме интересуют:

    1 Burgeoning (NM, CN2)
    4 Lightning Bolt (NM EN CLB #187) - 145 руб

    Подскажите, всё в наличии?

Each line is the seller's own, with exactly one thing changed: the count at
its head is how many copies are wanted, not how many they have. Everything
after that first number is their text, character for character.

Why their raw line and nothing else:

  * The seller recognises their own text instantly. A normalized
    "Lightning Bolt, M10, English, LP" makes them go and look it up.
  * The line already carries the price, so restating it as "1 шт. × 2074 руб.
    = 2074 руб." adds nothing and reads like a demand.
  * Nothing is invented: no totals we computed, no prices we re-stated. If the
    seller's number is wrong, that is between them and their own line.

Why the count goes first and not at the end. It used to be appended -- "11
Burgeoning (NM, CN2) — нужно 1 шт., 2074 ₽ за шт." -- and that reads as a
correction to somebody else's line: the number a person has to act on sat
behind their own text and behind our commentary. In an order the count is
the first thing read, so it is the first character of the line.

This also means a price that lives in the listing's field rather than in its
text does not reach the message. It is in the plan on screen, where the user
reads it; the message is the seller's own words plus the count, and nothing
else.

The draft is text, and it is never sent for the user -- they paste it into
topdeck themselves, so nothing goes out under their name without them.
"""

from __future__ import annotations

import re
import threading
import time
import unicodedata
from html import unescape
from typing import Any, Callable
from urllib.parse import urlsplit

from .stock import stock_lines
from .topdeck import BASE, TopdeckError

_TOPIC_PATH = re.compile(r"^/forums/topic/(\d+)(?:-[^/]+)?/?$")
_AMOUNT = re.compile(
    r"(?<![\w/#№.–—-])(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d{1,2})?"
    r"(?:\s*(?:₽|руб(?:лей|\.)?|р\.?|rub)(?!\w))?(?![\w/–—-]|[.,]\d)", re.I,
)

GREETING = "Добрый день!"

TEMPLATES = {
    "ru_polite": {
        "intro": "По Вашей торговой теме интересуют:",
        "outro": "Подскажите, всё в наличии?",
    },
    "ru_short": {
        "intro": "Интересует:",
        "outro": "Актуально?",
    },
    "ru_bare": {
        # Nothing but the greeting and the lines, for people who add their own
        # wording every time.
        "intro": "",
        "outro": "",
    },
}


def _quote_line(line: str) -> str:
    """The seller's line, cleaned of the HTML some shops embed but otherwise
    untouched -- including their spacing quirks collapsed to single spaces."""
    text = re.sub(r"</(?:div|p|td|th)\s*>|<br\b[^>]*>", " ", line or "", flags=re.I)
    return " ".join(unescape(re.sub(r"<[^>]*>", "", text)).split())


# Количество, которым продавец начал свою строку: «11 Burgeoning»,
# «4 x Growth Spiral», «2шт. Sol Ring». Оно уступает место нашему -- всё
# остальное в строке остаётся как есть.
#
# Две цифры, не больше, и дальше обязательно не цифра: «1996 World Champion»
# начинается с числа, которое количеством не является, и срезать его значило
# бы заказать «1 World Champion» -- другую карту.
LEADING_COUNT = re.compile(r"^(\d{1,2})\s*(?:[xх×]\s*|шт\.?\s*)?(?=\D)")


def _key(line: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", line).casefold().split())


def _body(line: str) -> str:
    return LEADING_COUNT.sub("", line, count=1)


def _without_tail_price(line: str) -> str:
    for match in _AMOUNT.finditer(line):
        prefix = line[:match.start()].rstrip()
        if match.end() == len(line) and prefix and not prefix.endswith(("#", "№", "/")):
            return prefix.rstrip(" -—–:=\t")
    return line


def _find_source(listing: str, lines: list[str]) -> str | None:
    hint = _key(_quote_line(listing))
    if not hint:
        return None
    keyed = {_key(line): line for line in lines}
    if hint in keyed:
        return keyed[hint]
    target = _key(_body(hint))
    matches = {line for key, line in keyed.items() if _key(_body(key)) == target}
    if not matches:
        target_no_price = _without_tail_price(target)
        first_word = target.split()[0]
        for key, line in keyed.items():
            body = _body(key)
            if first_word not in body.split():
                continue
            if target_no_price != target and _without_tail_price(body) == target_no_price:
                matches.add(line)
                continue
            for match in _AMOUNT.finditer(body):
                before = body[:match.start()].rstrip()
                if before.endswith(("#", "№", "/")):
                    continue
                without_amount = before.rstrip(" -—–:=\t") + " " + body[match.end():]
                if _key(without_amount) == target:
                    matches.add(line)
    return next(iter(matches)) if len(matches) == 1 else None


class SellerTopics:
    """Fetch each public sale topic once and keep it briefly for replans."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.cache: dict[str, tuple[float, list[str]]] = {}
        self.next_request = 0.0

    def line(self, offer: dict[str, Any], fetch: Callable[[str], str]) -> str | None:
        try:
            url = urlsplit(str(offer.get("url") or ""))
        except ValueError:
            return None
        match = _TOPIC_PATH.fullmatch(url.path)
        if url.scheme != "https" or url.netloc != "topdeck.ru" or not match:
            return None
        topic = BASE + "/forums/topic/" + match.group(1) + "/"
        with self.lock:
            now = time.monotonic()
            cached = self.cache.get(topic)
            if cached and cached[0] > now:
                lines = cached[1]
            else:
                if self.next_request > now:
                    time.sleep(self.next_request - now)
                self.next_request = time.monotonic() + 1.5
                try:
                    lines = stock_lines(fetch(topic))
                except (OSError, ValueError, TopdeckError):
                    lines = []
                if len(self.cache) >= 64:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[topic] = (time.monotonic() + (300 if lines else 30), lines)
        return _find_source(offer.get("line", ""), lines)


def _item_line(item: dict[str, Any], source_line: str | None = None) -> str:
    """One line of the request: the count, then the seller's own text.

    The count comes first because that is what the line is for -- how many
    copies are wanted. Their own leading count is replaced by it; the rest of
    the line is not touched at all, so they recognise their listing and read
    their own price in their own words.
    """
    offer = item.get("offer") or {}
    quoted = source_line.strip() if source_line is not None else _quote_line(offer.get("line", ""))
    want_qty = int(item.get("quantity") or 0) or 1
    if not quoted:
        # No line from the seller: fall back to the plain name, which is all we
        # honestly have -- still with the count in front.
        return "%d %s" % (want_qty, item.get("want", ""))

    return "%d %s" % (want_qty, _body(quoted))


def draft_for_lot(lot: dict[str, Any], template: str = "ru_polite",
                  source_lines: list[str | None] | None = None) -> str:
    tpl = TEMPLATES.get(template, TEMPLATES["ru_polite"])
    blocks: list[str] = [GREETING]

    if tpl["intro"]:
        blocks.append(tpl["intro"])

    items = lot.get("items", [])
    listing = ([_item_line(item) for item in items] if source_lines is None else
               [_item_line(item, line) for item, line in zip(items, source_lines) if line is not None])
    listing = [l for l in listing if l]
    if listing:
        blocks.append("\n".join(listing))

    if tpl["outro"]:
        blocks.append(tpl["outro"])

    # A blank line between blocks, single newlines inside the card list.
    return "\n\n".join(blocks)


def drafts_for_plan(plan: dict[str, Any], template: str = "ru_polite",
                    source: Callable[[dict[str, Any]], str | None] | None = None) -> list[dict[str, Any]]:
    out = []
    for lot in plan.get("lots", []):
        source_lines = None
        unverified = []
        updated = []
        if source is not None and lot["seller_kind"] == "user":
            source_lines = []
            for item in lot.get("items", []):
                offer = item.get("offer") or {}
                line = source(offer)
                source_lines.append(line)
                if line is None:
                    unverified.append({"name": item["want"], "url": offer.get("url")})
                elif _key(_body(line)) != _key(_body(_quote_line(offer.get("line", "")))):
                    updated.append(item["want"])
        out.append(
            {
                "seller_name": lot["seller_name"],
                "seller_kind": lot["seller_kind"],
                "seller_url": lot.get("seller_url"),
                "seller_city": lot.get("seller_city"),
                "total": lot["total"],
                "message": ("" if source_lines is not None and not any(source_lines) else
                            draft_for_lot(lot, template, source_lines)),
                "unverified": unverified,
                "updated_from_topic": updated,
                # Shops take orders on their own site, not by forum PM.
                "delivery": "site" if lot["seller_kind"] == "shop" else "pm",
            }
        )
    return out
