"""The hunt: deck + collection -> missing cards -> offers -> a buying plan.

Two ideas carry this module.

1. We never overwrite the seller's own words. topdeck's `line` is shown as-is
   next to whatever we managed to parse out of it, so the user can always see
   what they are actually buying and catch our mistakes.

2. Buying 8 cards from one seller beats buying them from 8 sellers -- one
   shipment, one conversation. So the plan is built by greedy seller coverage,
   not by picking the globally cheapest copy of each card independently.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable

from .cards import CardDB, normalize_name
from .lineparse import ParsedLine, SetIndex, parse_line
from .offermatch import MATCH, OTHER, OfferMatcher, price_check, qty_check
from .topdeck import Offer, TopdeckClient

CONDITION_ORDER = ["DMG", "HP", "MP", "LP", "EX", "NM", "M"]


def condition_rank(grade: str | None) -> int:
    if not grade:
        return -1
    try:
        return CONDITION_ORDER.index(grade)
    except ValueError:
        return -1


@dataclass
class Want:
    """A card the user needs, and how many."""

    name: str
    quantity: int
    set_code: str | None = None
    section: str = "main"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Filters:
    """User preferences. Nothing here silently drops data -- every rejected
    offer keeps a reason, so the UI can explain an empty result."""

    languages: list[str] = field(default_factory=list)  # empty = any
    min_condition: str | None = None
    max_price: int | None = None  # rubles per copy
    min_seller_refs: int | None = None
    include_shops: bool = True
    include_users: bool = True
    require_stated_language: bool = False
    require_stated_condition: bool = False
    exclude_proxy: bool = True
    cities: list[str] = field(default_factory=list)


"""How sure we are that this listing is the card the user asked for.

Necessary because a seller who writes nothing ("4 Lightning Bolt") or bundles
printings ("(разные)", "[2 рус, 1 eng]") passes almost any filter by default --
and since such lots are often the cheapest, a naive plan puts them first. Rank
by certainty before price so a guessed match never outranks a stated one.
"""
CERTAINTY_ORDER = {"exact": 0, "partial": 1, "ambiguous": 2}


def assess(parsed: ParsedLine, filters: "Filters",
           basic_land: bool = False) -> tuple[str, list[str]]:
    """How sure we are that this listing is the card the user asked for.

    `basic_land` turns off the set requirement, and only that. The certainty
    rule exists so a guessed printing never outranks a stated one -- you must
    not be sent a different card because it was cheaper. A basic land has no
    different card to be sent: any Forest is a Forest, the deck does not pin
    printings anyway, and treating "сет не указан" as a doubt made the plan buy
    a land for 36 roubles while the same shop had one for 11.

    Language and condition still count, basic or not: those the user filtered
    on themselves.
    """
    if parsed.mixed or len(parsed.languages) > 1:
        return "ambiguous", ["seller bundles different printings or languages"]

    gaps: list[str] = []
    if not parsed.set_code and not basic_land:
        gaps.append("set not stated")
    if filters.languages and not parsed.language:
        gaps.append("language not stated")
    if filters.min_condition and not parsed.condition:
        gaps.append("condition not stated")
    return ("partial" if gaps else "exact"), gaps


@dataclass
class Candidate:
    """One offer, parsed and judged against the filters."""

    offer: Offer
    parsed: ParsedLine
    want: str
    printing: dict[str, Any] | None = None
    rejected: str | None = None
    certainty: str = "partial"
    gaps: list[str] = field(default_factory=list)
    unmatched: bool = False
    # Why this offer's price cannot be trusted, when topdeck's number and the
    # seller's own line disagree. Kept apart from `rejected` because the filter
    # pass recomputes that one, and used to wipe this verdict with it -- which
    # is how a card the seller priced at 900 kept showing up as 13 roubles.
    price_dispute: str | None = None
    # Сколько копий написано в строке продавца, когда число topdeck с ней не
    # сходится. Строка продавца -- истина: "4 × Спираль Роста" topdeck считает
    # за одну штуку, и план из-за этого докупал три копии втридорога.
    qty_in_line: int | None = None
    qty_dispute: str | None = None
    # Цена, написанная в строке продавца, когда topdeck не дал своей. Это не
    # спор: спорить не с чем, число всего одно. Прежде оно просто пропадало --
    # разбор его доставал, а дальше карта шла как «цена неизвестна»: в конец
    # сортировки и нулём в итог.
    price_in_line: int | None = None
    # Set when the user says "not this one" / "not this card at all". Separate
    # from `rejected` (a filter verdict) so a refusal can be taken back without
    # losing the filter's reason, and so the plan can be rebuilt from the same
    # offers with no new topdeck requests.
    refused: str | None = None

    @property
    def stock(self) -> int:
        """Сколько копий у продавца по нашим лучшим сведениям.

        Всё, что считает запасы -- план, проход улучшения, свёртка, -- ходит
        сюда, а не в offer.qty: там лежит число topdeck, каким бы оно ни было.
        """
        if self.qty_in_line and self.qty_dispute:
            return self.qty_in_line
        return self.offer.qty

    @property
    def unit_price(self) -> int:
        """Цена за штуку по нашим лучшим сведениям.

        Если topdeck числа не дал, а продавец написал его в строке -- берём
        написанное. Спорить не с чем: число одно.
        """
        if self.offer.cost > 0:
            return self.offer.cost
        return self.price_in_line or 0

    @property
    def priced(self) -> bool:
        """Знаем ли мы цену вообще. Ноль -- это «не знаем», а не «даром»."""
        return self.unit_price > 0

    @property
    def price_rank(self) -> int:
        """Цена для сортировки: «нет цены» — это дороже всего, а не даром.

        Ноль в цене значит «topdeck не дал числа», а не «бесплатно». Как
        обычное число он выигрывал бы любое сравнение «дешевле» -- и план
        уносил бы карту к продавцу, про чью цену мы ничего не знаем, показывая
        её нулём. Это тот же род ошибки, что и недоверенная цена: неизвестное
        не должно притворяться выгодным.
        """
        return self.unit_price if self.priced else 10 ** 9

    @property
    def certainty_rank(self) -> int:
        return CERTAINTY_ORDER.get(self.certainty, 1)

    def as_dict(self) -> dict[str, Any]:
        d = self.offer.as_dict()
        d["parsed"] = self.parsed.as_dict()
        d["want"] = self.want
        d["rejected"] = self.rejected
        d["certainty"] = self.certainty
        d["gaps"] = self.gaps
        d["unmatched"] = self.unmatched
        d["refused"] = self.refused
        d["price_dispute"] = self.price_dispute
        d["qty_in_line"] = self.qty_in_line
        d["qty_dispute"] = self.qty_dispute
        d["price_in_line"] = self.price_in_line
        d["stock"] = self.stock
        d["printing"] = (
            {
                "set_code": self.printing.get("set_code"),
                "set_name": self.printing.get("set_name"),
                "collector_number": self.printing.get("collector_number"),
                "image_small": self.printing.get("image_small"),
                "image_normal": self.printing.get("image_normal"),
                "prices": self.printing.get("prices"),
                "rarity": self.printing.get("rarity"),
                "match": self.printing.get("printing_match"),
            }
            if self.printing
            else None
        )
        return d


def compute_wants(
    entries: Iterable[Any],
    collection: dict[str, int] | None = None,
    sections: Iterable[str] = ("main", "side", "commander"),
    ordered: dict[str, int] | None = None,
) -> list[Want]:
    """Deck minus what you own, and optionally minus what is already coming.

    `collection` and `ordered` both map a lowercased card name to a count.
    Cards already ordered are only subtracted when the caller asks: a card in
    the post is not a card you have, and whether to hunt for it again is the
    user's decision, not ours.
    """
    # Ключ один на всю программу -- normalize_name. Голый .lower() не
    # приводит типографский апостроф к обычному, и «Urza’s Saga» из
    # вставленного декшита не сходилась с «Urza's Saga» из коллекции: охота
    # покупала то, что уже лежит в коробке. Внутри базы карт типографских
    # апострофов нет, поэтому сканер этого не замечал, а вставленный список --
    # замечал каждый раз.
    collection = {normalize_name(k): v for k, v in (collection or {}).items()}
    ordered = {normalize_name(k): v for k, v in (ordered or {}).items()}
    needed: dict[str, Want] = {}
    net: dict[str, int] = {}
    wanted_sections = set(sections)

    for e in entries:
        section = getattr(e, "section", "main")
        if section not in wanted_sections:
            continue
        name = getattr(e, "name", "").strip()
        if not name:
            continue
        qty = int(getattr(e, "quantity", 1) or 1)
        key = normalize_name(name)
        if getattr(e, "net_of_collection", False):
            net[key] = net.get(key, 0) + qty
        if key in needed:
            needed[key].quantity += qty
        else:
            needed[key] = Want(
                name=name, quantity=qty, set_code=getattr(e, "set_code", None), section=section
            )

    out: list[Want] = []
    for key, want in needed.items():
        residual = net.get(key, 0)
        gross = want.quantity - residual
        short = max(0, gross - collection.get(key, 0)) + residual - ordered.get(key, 0)
        if short > 0:
            want.quantity = short
            out.append(want)
    return out


def judge(cand: Candidate, filters: Filters) -> str | None:
    """Return a rejection reason, or None if the offer passes."""
    p, o = cand.parsed, cand.offer

    if o.seller.is_shop and not filters.include_shops:
        return "shops excluded"
    if not o.seller.is_shop and not filters.include_users:
        return "private sellers excluded"

    if filters.exclude_proxy and "proxy" in p.treatments:
        return "proxy"

    if filters.max_price is not None and o.cost > filters.max_price:
        return "over the price cap (%d > %d rub)" % (o.cost, filters.max_price)

    if filters.languages:
        if p.language:
            if p.language not in filters.languages:
                return "language %s not wanted" % p.language
        elif p.languages:
            if not set(p.languages) & set(filters.languages):
                return "languages %s not wanted" % ",".join(p.languages)
        elif filters.require_stated_language:
            return "language not stated"

    if filters.min_condition:
        floor = condition_rank(filters.min_condition)
        if p.condition:
            if condition_rank(p.condition) < floor:
                return "condition %s below %s" % (p.condition, filters.min_condition)
        elif filters.require_stated_condition:
            return "condition not stated"

    if filters.min_seller_refs is not None and not o.seller.is_shop:
        if (o.seller.refs or 0) < filters.min_seller_refs:
            return "seller has %d refs (< %d)" % (o.seller.refs or 0, filters.min_seller_refs)

    if filters.cities:
        city = (o.seller.city or o.city or "").lower()
        if city and not any(c.lower() in city for c in filters.cities):
            return "city %s not wanted" % city

    return None


def resolve_printing(parsed: ParsedLine, offer: Offer, db: CardDB) -> dict[str, Any] | None:
    """Best effort: pin the offer to an actual printing so we can show the
    right image and a reference price.

    Помечает, **как** печать определена: по сету с номером, по одному сету или
    вовсе никак -- тогда берётся представительная печать карты. Последний
    случай и есть тот, где под строкой «Sol Ring (m10) 80» оказывается
    картинка из совсем другого сета: номера 80 в m10 нет, и показывается то,
    что программа знает о карте вообще. Само по себе это не беда -- арт для
    опознания, -- но сказать об этом надо, иначе выглядит как ошибка.
    """
    if parsed.set_code and parsed.collector_number:
        hit = db.by_set_number(parsed.set_code, parsed.collector_number)
        if hit:
            return dict(hit, printing_match="exact")
    card = db.by_name(offer.eng_name or offer.name)
    if card and parsed.set_code:
        for pr in db.printings(card.get("oracle_id") or ""):
            if pr.get("set_code") == parsed.set_code:
                return dict(pr, printing_match="set")
    if card is None:
        return None
    return dict(card, printing_match="fallback" if parsed.set_code else "unstated")


class Hunter:
    def __init__(
        self,
        db: CardDB,
        client: TopdeckClient | None = None,
        set_index: SetIndex | None = None,
    ) -> None:
        self.db = db
        self.client = client or TopdeckClient()
        self.set_index = set_index or SetIndex.load()
        # Базовая земля или нет -- вопрос к базе карт, и один раз на имя.
        self._basic_cache: dict[str, bool] = {}

    def _alias_map(self, wants: list[Want]) -> dict[str, Want]:
        """Map every name a wanted card may be listed under -> that want.

        Built from the card_names index, so a want for "Brazen Borrower" also
        matches a listing that says "Petty Theft", and "Удар Молнии" matches
        "Lightning Bolt". Exact matching only: substring matching once let a
        listing for "Tiamat's Fanatics" be sold to us as "Tiamat".
        """
        alias_to_want: dict[str, Want] = {}
        for w in wants:
            aliases = {normalize_name(w.name)}
            card = self.db.by_name(w.name)
            if card and card.get("oracle_id"):
                aliases.update(self.db.aliases_for_oracle(card["oracle_id"]))
            for alias in aliases:
                if alias:
                    alias_to_want.setdefault(alias, w)
        return alias_to_want

    @staticmethod
    def _query_names(wants: list[Want]) -> list[str]:
        """Под какими именами искать. У двусторонних карт их два.

        Полное имя карты -- «Search for Azcanta // Azcanta, the Sunken Ruin», и
        так её пишут единицы: на topdeck по такому запросу находилось три
        объявления, а по лицевой стороне -- двадцать три. Продавцы пишут лицо.

        Поэтому у двусторонних спрашиваем оба имени. Это не лишний запрос:
        поиск принимает список имён одной строкой, и лицевая сторона просто
        добавляется в тот же список. Разобрать, к какому желанию относится
        найденное, всё равно умеет карта псевдонимов -- она знает обе стороны.
        """
        out: list[str] = []
        seen: set[str] = set()
        for w in wants:
            variants = [w.name]
            if "//" in w.name:
                front = w.name.split("//")[0].strip()
                if front:
                    variants.append(front)
            for name in variants:
                key = normalize_name(name)
                if key and key not in seen:
                    seen.add(key)
                    out.append(name.strip())
        return out

    def gather(self, wants: list[Want], batch_size: int = 8) -> list[Candidate]:
        """Search topdeck for every wanted card and parse each listing."""
        alias_to_want = self._alias_map(wants)
        matcher = OfferMatcher(self.db)
        candidates: list[Candidate] = []
        # Одно объявление может прийти дважды. Двусторонние карты мы нарочно
        # спрашиваем обоими именами -- полным и лицевым, -- и строка продавца,
        # где есть оба, вернётся в двух ответах. Дальше по пути дедупа нет
        # нигде, а запас считается по объекту: из строки на три копии план
        # брал четыре и говорил «всё закрыто». Ключ объявления у дублей
        # совпадает -- он и отсеивает.
        seen_offers: set[str] = set()
        names = self._query_names(wants)

        for i in range(0, len(names), batch_size):
            batch = names[i : i + batch_size]
            offers = self.client.search(batch)
            for o in offers:
                if o.key in seen_offers:
                    continue
                seen_offers.add(o.key)
                parsed = parse_line(
                    o.line, self.set_index, o.eng_name, o.rus_name, [o.name]
                )
                want = None
                for raw in (o.eng_name, o.rus_name, o.name):
                    if not raw:
                        continue
                    want = alias_to_want.get(normalize_name(raw))
                    if want is not None:
                        break

                cand = Candidate(
                    offer=o,
                    parsed=parsed,
                    want=want.name if want else (o.eng_name or o.name),
                )

                if want is None:
                    cand.rejected = "другая карта: topdeck отдал %r" % (
                        o.eng_name or o.name
                    )
                    cand.unmatched = True
                else:
                    # `eng_name` is the name we ASKED FOR, not the card the
                    # seller lists -- topdeck answers "Burgeoning" with
                    # "Urban Burgeoning" at a tenth of the price. Verify
                    # against the seller's own line before spending money.
                    verdict = matcher.classify(want.name, o.line)
                    if verdict["verdict"] == OTHER:
                        cand.rejected = verdict["reason"]
                        cand.unmatched = True
                    elif verdict["verdict"] != MATCH:
                        cand.rejected = verdict["reason"]
                        cand.unmatched = True
                    else:
                        # A price topdeck misread must not win the cheapest
                        # slot; the offer stays visible with the reason.
                        price = price_check(o.cost, o.line)
                        if price["disputed"]:
                            cand.price_dispute = price["reason"]
                            cand.rejected = price["reason"]
                        elif o.cost <= 0 and price["written"]:
                            # topdeck числа не дал, а продавец написал --
                            # берём написанное, иначе карта уйдёт в «цена
                            # неизвестна» при известной цене.
                            cand.price_in_line = price["written"]
                        # Количество -- наоборот: спор решается в пользу
                        # строки, и предложение остаётся годным.
                        count = qty_check(o.qty, o.line)
                        if count["disputed"]:
                            cand.qty_in_line = count["written"]
                            cand.qty_dispute = count["reason"]
                candidates.append(cand)
        return candidates

    def _is_basic_land(self, name: str) -> bool:
        """Basic по типу карты, а не по списку имён: так работают и «Снежный
        Лес», и Wastes, и русские имена, которые уже разрешены в английские."""
        key = normalize_name(name or "")
        if key not in self._basic_cache:
            card = self.db.by_name(name) if name else None
            type_line = ((card or {}).get("type_line") or "").lower()
            self._basic_cache[key] = "basic" in type_line and "land" in type_line
        return self._basic_cache[key]

    def apply_filters(self, candidates: list[Candidate], filters: Filters) -> list[Candidate]:
        for c in candidates:
            # An offer for a different card stays rejected whatever the filters
            # say -- do not let judge() overwrite that verdict.
            if not c.unmatched:
                # A disputed price survives the filter pass: it is not a
                # preference, it is a number we cannot trust.
                c.rejected = judge(c, filters) or c.price_dispute
            c.certainty, c.gaps = assess(
                c.parsed, filters, basic_land=self._is_basic_land(c.want))
        return candidates

    def resolve(self, candidates: list[Candidate]) -> list[Candidate]:
        cache: dict[str, dict[str, Any] | None] = {}
        for c in candidates:
            key = "%s|%s|%s" % (
                c.offer.eng_name,
                c.parsed.set_code or "",
                c.parsed.collector_number or "",
            )
            if key not in cache:
                cache[key] = resolve_printing(c.parsed, c.offer, self.db)
            c.printing = cache[key]
        return candidates


# --------------------------------------------------------------------------- #
# Buying plan
# --------------------------------------------------------------------------- #

@dataclass
class PlanItem:
    want: str
    quantity: int
    unit_price: int
    candidate: Candidate

    def as_dict(self) -> dict[str, Any]:
        return {
            "want": self.want,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "subtotal": self.quantity * self.unit_price,
            "offer": self.candidate.as_dict(),
        }


@dataclass
class SellerLot:
    seller_name: str
    seller_kind: str
    seller_city: str | None
    seller_refs: int | None
    seller_url: str | None
    items: list[PlanItem] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(i.quantity * i.unit_price for i in self.items)

    @property
    def distinct_cards(self) -> int:
        return len(self.items)

    def as_dict(self) -> dict[str, Any]:
        return {
            "seller_name": self.seller_name,
            "seller_kind": self.seller_kind,
            "seller_city": self.seller_city,
            "seller_refs": self.seller_refs,
            "seller_url": self.seller_url,
            "items": [i.as_dict() for i in self.items],
            "total": self.total,
            "distinct_cards": self.distinct_cards,
            "total_copies": sum(i.quantity for i in self.items),
        }


def seller_key_of(cand: "Candidate") -> str:
    """Seller identity: shops collapse by domain, users by profile id."""
    s = cand.offer.seller
    return "shop:%s" % s.name if s.is_shop else "user:%s" % (s.id or s.name)


@dataclass
class Assignment:
    """One decision: this many copies of this card, from this listing."""

    want_key: str
    candidate: "Candidate"
    quantity: int
    pinned: bool = False
    # Every listing for this card, so the improvement pass has somewhere to look.
    alternatives: list = field(default_factory=list)


def _lots_from(assignments: list[Assignment],
               name_of: dict[str, str]) -> list[SellerLot]:
    grouped: dict[str, list[Assignment]] = defaultdict(list)
    for a in assignments:
        if a.quantity > 0:
            grouped[seller_key_of(a.candidate)].append(a)

    lots: list[SellerLot] = []
    for _, group in grouped.items():
        sample = group[0].candidate.offer.seller
        lots.append(
            SellerLot(
                seller_name=sample.name,
                seller_kind=sample.kind,
                seller_city=sample.city,
                seller_refs=sample.refs,
                seller_url=sample.profile_url,
                items=[
                    PlanItem(
                        want=name_of.get(a.want_key, a.candidate.want),
                        quantity=a.quantity,
                        unit_price=a.candidate.unit_price,
                        candidate=a.candidate,
                    )
                    for a in group
                ],
            )
        )
    return lots


def _improve(assignments: list[Assignment]) -> list[dict[str, Any]]:
    """Move cards to sellers already in the plan when they are cheaper there.

    The greedy pass assigns a card to the first seller who covers it and never
    looks back, which can leave a card in a shop's lot at 500 roubles while a
    seller already in the plan sells it at 400 -- the same postage, less money.

    So after any strategy, every unpinned assignment is offered to the cheapest
    listing among the sellers the plan already involves. Certainty is never
    traded away for price -- a listing that states its set and condition is not
    replaced by a vaguer cheaper one -- and a seller left with nothing simply
    drops out, which makes the plan cheaper AND shorter.
    """
    moves: list[dict[str, Any]] = []

    for _ in range(40):                      # converges in a couple of rounds
        used: dict[int, int] = defaultdict(int)
        for a in assignments:
            used[id(a.candidate)] += a.quantity
        in_plan = {seller_key_of(a.candidate) for a in assignments if a.quantity > 0}

        # Every listing that a seller already in the plan could supply.
        pool: dict[str, list[Candidate]] = defaultdict(list)
        for a in assignments:
            for alt in a.alternatives:
                if seller_key_of(alt) in in_plan:
                    pool[a.want_key].append(alt)

        changed = False
        for a in list(assignments):
            if a.pinned or a.quantity <= 0:
                continue
            here = a.candidate
            better = None
            for alt in pool.get(a.want_key, []):
                if alt is here:
                    continue
                free = alt.stock - used[id(alt)]
                if free <= 0:
                    continue
                if alt.price_rank >= here.price_rank:
                    continue
                # Certainty first: this is the rule the whole program follows.
                if alt.certainty_rank > here.certainty_rank:
                    continue
                if better is None or (alt.price_rank, alt.certainty_rank) < (
                        better.price_rank, better.certainty_rank):
                    better = alt
            if better is None:
                continue

            take = min(a.quantity, better.stock - used[id(better)])
            if take <= 0:
                continue

            moves.append({
                "want": a.candidate.want,
                "quantity": take,
                "from_seller": here.offer.seller.name,
                "from_price": here.unit_price,
                "to_seller": better.offer.seller.name,
                "to_price": better.unit_price,
                "saved": (here.unit_price - better.unit_price) * take,
            })
            used[id(here)] -= take
            used[id(better)] += take
            a.quantity -= take
            moved = Assignment(a.want_key, better, take)
            moved.alternatives = a.alternatives
            assignments.append(moved)
            if a.quantity <= 0:
                assignments.remove(a)
            changed = True

        if not changed:
            break

    # Merge assignments that ended up on the same listing.
    merged: dict[int, Assignment] = {}
    for a in assignments:
        if a.quantity <= 0:
            continue
        seen = merged.get(id(a.candidate))
        if seen is None:
            merged[id(a.candidate)] = a
        else:
            seen.quantity += a.quantity
    assignments[:] = list(merged.values())
    return moves


# What one more seller is worth: postage, another conversation, another parcel
# to wait for. The plan spends this much money to avoid a seller and no more --
# that is the whole meaning of "fewer sellers". Before this was a number, the
# plan took the seller who covered the most cards no matter the price, which is
# how a shop that stocks an entire list won it outright at three times the money.
SELLER_FEE_DEFAULT = 250

# Сколько продавцов пробовать при пересмотре набора -- со стороны и изнутри.
# Не ради точности, а ради времени: без потолка большой список считается
# секундами, а выигрыш дают почти всегда первые же кандидаты.
OUTSIDE_TRIES = 10
DROP_TRIES = 8


def _seller_picks(cands: list["Candidate"],
                  remaining: dict[str, int],
                  used: dict[int, int],
                  ceiling: dict[str, int] | None = None,
                  ) -> list[tuple["Candidate", str, int]]:
    """Everything still missing that this seller could supply, in one go.

    A seller often lists the same card several times (different printings), so
    all of their listings count. Within one card the order is the rule the whole
    program follows: a stated set, language and condition first, cheapest after.
    """
    limit = ceiling or {}
    mine: dict[str, list[Candidate]] = defaultdict(list)
    for c in cands:
        key = normalize_name(c.want)
        if remaining.get(key, 0) > 0 and c.certainty_rank <= limit.get(key, 2):
            mine[key].append(c)

    picks: list[tuple[Candidate, str, int]] = []
    for key, offers in mine.items():
        offers.sort(key=lambda c: (c.certainty_rank, c.price_rank))
        need = remaining[key]
        for c in offers:
            if need <= 0:
                break
            free = c.stock - used[id(c)]
            take = min(need, free)
            if take <= 0:
                continue
            need -= take
            picks.append((c, key, take))
    return picks


def _best_bundle(picks: list[tuple["Candidate", str, int]],
                 fee: int) -> tuple[list[tuple["Candidate", str, int]], float, int, int]:
    """Which part of a seller's stock is worth buying from them, and at what
    price per copy.

    A seller is not all or nothing. The shop that has the whole list also has
    the expensive half of it, and taking everything they offer is how a plan
    ends up paying 617 for a card the same plan shows at 450 elsewhere. So the
    listings are sorted by price and only the cheapest run counts: the point
    where the next card costs more than we are already paying per copy is where
    this seller stops being the answer.

    The fee, spread over the bundle, is what makes two cards at 10 roubles lose
    to twenty at 12. It is zero for a seller the plan already involves -- their
    parcel is coming anyway.
    """
    ordered = sorted(picks, key=lambda p: (p[0].price_rank, p[0].certainty_rank))
    best_ratio: float | None = None
    best_at = 0
    best_copies = 0
    best_uncertain = 0
    cost = copies = uncertain = 0
    for i, (cand, _key, take) in enumerate(ordered, 1):
        cost += take * cand.price_rank
        copies += take
        if cand.certainty != "exact":
            uncertain += 1
        ratio = (fee + cost) / copies
        if best_ratio is None or (ratio, -copies) < (best_ratio, -best_copies):
            best_ratio, best_at = ratio, i
            best_copies, best_uncertain = copies, uncertain
    return ordered[:best_at], (best_ratio or 0.0), best_copies, best_uncertain


def _merge_same_listing(assignments: list[Assignment]) -> None:
    """Two decisions about the same listing are one decision."""
    merged: dict[int, Assignment] = {}
    for a in assignments:
        if a.quantity <= 0:
            continue
        seen = merged.get(id(a.candidate))
        if seen is None:
            merged[id(a.candidate)] = a
        else:
            seen.quantity += a.quantity
    assignments[:] = list(merged.values())


def _plan_money(assignments: list[Assignment], seller_fee: int) -> int:
    """Во что обходится план: карты плюс плата за каждого продавца."""
    cards = sum(a.candidate.price_rank * a.quantity
                for a in assignments if a.quantity > 0)
    sellers = {seller_key_of(a.candidate) for a in assignments if a.quantity > 0}
    return cards + seller_fee * len(sellers)


def _fill_from(sellers: set[str],
               need: dict[str, int],
               per_card: dict[str, list["Candidate"]],
               ceiling: dict[str, int],
               locked: list[Assignment]) -> list[Assignment] | None:
    """Закрыть список силами только этих продавцов, дешевле некуда.

    Внутри набора задача простая: для каждой карты брать подряд самое дешёвое,
    пока не наберётся нужное. Плата за продавца тут уже не при чём -- набор
    задан. Возвращает None, если набором список не закрыть: половина плана
    хуже целого.
    """
    out: list[Assignment] = list(locked)
    used: dict[int, int] = defaultdict(int)
    for a in locked:
        used[id(a.candidate)] += a.quantity

    for key, want in need.items():
        if want <= 0:
            continue
        offers = [c for c in per_card.get(key, [])
                  if seller_key_of(c) in sellers
                  and c.certainty_rank <= ceiling.get(key, 2)]
        offers.sort(key=lambda c: (c.price_rank, c.certainty_rank))
        left = want
        for c in offers:
            if left <= 0:
                break
            free = c.stock - used[id(c)]
            take = min(left, free)
            if take <= 0:
                continue
            used[id(c)] += take
            left -= take
            a = Assignment(key, c, take)
            a.alternatives = per_card.get(key, [])
            out.append(a)
        if left > 0:
            return None
    return out


def _resettle(assignments: list[Assignment],
              per_card: dict[str, list["Candidate"]],
              ceiling: dict[str, int],
              seller_fee: int) -> list[Assignment]:
    """Пересмотреть НАБОР продавцов, а не перекладывать внутри него.

    Жадный проход выбирает продавца по цене за копию на текущем шаге и больше
    к этому выбору не возвращается. Дальше работает уже только внутри
    выбранных: `_improve` переносит карту к тому, кто дешевле и уже в плане,
    `_merge_sellers` убирает продавца, который дешевле собственной пересылки.
    Ни один из них не может сказать «а надо было с самого начала брать у
    другого».

    Отсюда расклад, на котором это поймали: у одного продавца карта A по 70, и
    план открывает его первым; у второго A по 90, зато B по 220 вместо 300.
    Весь список у второго стоит дешевле, но первый уже открыт, и план
    добирает B у него же -- переплата 180 ₽ при одном и том же числе
    продавцов.

    Здесь набор пересматривается целиком: тот же, без одного, с одним новым,
    и замена одного на другого. Шаг маленький и считается по той же мерке,
    что в докстринге build_plan, -- деньги плюс плата за продавца, -- поэтому
    план от него может только подешеветь. Закреплённое человеком не трогается
    вовсе.
    """
    live = [a for a in assignments if a.quantity > 0]
    if not live:
        return assignments, None

    locked = [a for a in live if a.pinned]
    free_asg = [a for a in live if not a.pinned]
    if not free_asg:
        return assignments, None

    need: dict[str, int] = defaultdict(int)
    for a in free_asg:
        need[a.want_key] += a.quantity

    current = {seller_key_of(a.candidate) for a in live}
    must = {seller_key_of(a.candidate) for a in locked}
    outside = {seller_key_of(c)
               for key in need
               for c in per_card.get(key, [])} - current

    best = list(live)
    start_cost = best_cost = _plan_money(best, seller_fee)
    start_sellers = len({seller_key_of(a.candidate) for a in live})

    # Шаг маленький -- «±один продавец», -- поэтому повторяем, пока план
    # дешевеет: там, где поменять надо двоих, это делается за два захода.
    # Потолок на случай, если округление заставит шаги ходить по кругу.
    for _round in range(6):
        moved = _resettle_once(best, need, per_card, ceiling, locked,
                               must, seller_fee, best_cost)
        if moved is None:
            break
        best, best_cost = moved

    if best_cost >= start_cost:
        return assignments, None
    # Перестроенный план надо объяснить тем же порядком, что и остальные
    # проходы: человек видел «итог 1360 у одного», а теперь видит «1180 у
    # одного» -- и должен понимать, откуда взялась разница.
    note = {
        "sellers_before": start_sellers,
        "sellers_after": len({seller_key_of(a.candidate) for a in best}),
        "saved": start_cost - best_cost,
    }
    return best, note


def _resettle_once(live: list[Assignment],
                   need: dict[str, int],
                   per_card: dict[str, list["Candidate"]],
                   ceiling: dict[str, int],
                   locked: list[Assignment],
                   must: set[str],
                   seller_fee: int,
                   best_cost: int):
    """Один шаг переселения: набор тот же, без одного, с одним или вместо одного."""
    current = {seller_key_of(a.candidate) for a in live if a.quantity > 0}

    # Перебор наборов стоит денег: на списке в 120 карт и 80 продавцах полный
    # круг «каждого внешнего против каждого внутреннего» -- это тысячи
    # заполнений и девять секунд. Поэтому и тех и других берём лучшими
    # горстями: внешних -- по тому, сколько нужных копий они вообще могут
    # закрыть (кто закрывает больше, тот и способен заменить собой другого),
    # внутренних -- начиная с тех, кто держит меньше всех (их проще убрать).
    reach: dict[str, int] = defaultdict(int)
    for key, want in need.items():
        for c in per_card.get(key, []):
            skey = seller_key_of(c)
            if skey not in current:
                reach[skey] += min(want, c.stock)
    outside = [skey for skey, _n in
               sorted(reach.items(), key=lambda kv: (-kv[1], kv[0]))][:OUTSIDE_TRIES]

    held: dict[str, int] = defaultdict(int)
    for a in live:
        if a.quantity > 0:
            held[seller_key_of(a.candidate)] += a.quantity
    droppable = [skey for skey in sorted(current - must,
                                         key=lambda k: (held[k], k))][:DROP_TRIES]

    best = None
    tries: list[set[str]] = []
    for t in outside:
        tries.append({t} | must)                       # один закрывает всё
        tries.append(current | {t})                    # добавить ещё одного
        for s in droppable:
            tries.append((current - {s}) | {t})        # поменять одного на другого
    for s in droppable:
        tries.append(current - {s})                    # обойтись без одного

    seen: set[frozenset[str]] = set()
    for sellers in tries:
        mark = frozenset(sellers)
        if not sellers or mark in seen:
            continue
        seen.add(mark)
        filled = _fill_from(sellers, need, per_card, ceiling, locked)
        if filled is None:
            continue
        cost = _plan_money(filled, seller_fee)
        if cost < best_cost:
            best, best_cost = filled, cost

    return None if best is None else (best, best_cost)


def _merge_sellers(assignments: list[Assignment],
                   seller_fee: int) -> list[dict[str, Any]]:
    """Pay a little more to deal with one seller less.

    `_improve` only ever moves a card to a cheaper listing, so it can leave a
    seller in the plan holding a single card that someone else in the plan has
    for five roubles more -- a whole separate parcel for the sake of five
    roubles. This drops such a seller: their lot goes to the others, and only
    while the extra money stays under what one seller is worth.

    A pinned card holds its seller in place: "buy it here" is an instruction,
    not a suggestion.
    """
    merges: list[dict[str, Any]] = []

    for _ in range(20):
        used: dict[int, int] = defaultdict(int)
        for a in assignments:
            used[id(a.candidate)] += a.quantity
        in_plan = {seller_key_of(a.candidate) for a in assignments if a.quantity > 0}
        if len(in_plan) < 2:
            break

        best: tuple[int, list[tuple[Assignment, Candidate, int]]] | None = None
        for skey in in_plan:
            mine = [a for a in assignments
                    if a.quantity > 0 and seller_key_of(a.candidate) == skey]
            if not mine or any(a.pinned for a in mine):
                continue

            extra = 0
            plan: list[tuple[Assignment, Candidate, int]] = []
            taken: dict[int, int] = defaultdict(int)
            covered = True
            for a in mine:
                alts = [alt for alt in a.alternatives
                        if seller_key_of(alt) not in (skey,)
                        and seller_key_of(alt) in in_plan
                        and alt.certainty_rank <= a.candidate.certainty_rank]
                alts.sort(key=lambda c: (c.price_rank, c.certainty_rank))
                need = a.quantity
                for alt in alts:
                    if need <= 0:
                        break
                    free = alt.stock - used[id(alt)] - taken[id(alt)]
                    take = min(need, free)
                    if take <= 0:
                        continue
                    need -= take
                    taken[id(alt)] += take
                    extra += (alt.price_rank - a.candidate.price_rank) * take
                    plan.append((a, alt, take))
                if need > 0:
                    covered = False
                    break
            if not covered or not plan:
                continue
            saving = seller_fee - extra
            if saving <= 0:
                continue
            if best is None or saving > best[0]:
                best = (saving, plan)

        if best is None:
            break

        for a, alt, take in best[1]:
            merges.append({
                "want": a.candidate.want,
                "quantity": take,
                "from_seller": a.candidate.offer.seller.name,
                "from_price": a.candidate.unit_price,
                "to_seller": alt.offer.seller.name,
                "to_price": alt.unit_price,
                "extra": (alt.unit_price - a.candidate.unit_price) * take,
            })
            a.quantity -= take
            moved = Assignment(a.want_key, alt, take)
            moved.alternatives = a.alternatives
            assignments.append(moved)
        assignments[:] = [a for a in assignments if a.quantity > 0]
        _merge_same_listing(assignments)

    return merges


def build_plan(
    wants: list[Want],
    candidates: list[Candidate],
    prefer: str = "sellers",
    pins: dict[str, str] | None = None,
    prefer_seller: str | None = None,
    seller_fee: int = SELLER_FEE_DEFAULT,
) -> dict[str, Any]:
    """Work out what to buy where.

    prefer="sellers": every seller costs `seller_fee` on top of their prices --
    postage, a conversation, a parcel to wait for -- and the plan repeatedly
    buys the bundle with the lowest cost per copy with that fee included. So
    one seller is dropped for another only when the money says so, and a shop
    that stocks the whole list no longer wins it at three times the price.

    prefer="price": take the cheapest copy of each card regardless of seller.

    `pins` maps a card name to an offer key the user chose by hand; that choice
    is honoured exactly and never second-guessed.

    `prefer_seller` gives one seller first refusal on everything they stock --
    "I would rather buy it all in this one shop".

    Whatever the strategy, the plan then goes through `_improve`, which stops it
    paying a shop 500 for a card that a seller already in the plan has at 400.
    """
    # Складываем, а не затираем: два желания с одним именем ("Fog" и "FOG")
    # схлопывались в одно, план покупал меньше, чем просили, и молчал об
    # этом -- `unfilled` оставался пустым.
    remaining: dict[str, int] = {}
    for w in wants:
        nkey = normalize_name(w.name)
        remaining[nkey] = remaining.get(nkey, 0) + w.quantity
    name_of = {normalize_name(w.name): w.name for w in wants}
    # Дубли отсеиваются и здесь, а не только при сборе. Запас считается по
    # объекту, и два объекта на одно объявление -- это удвоенный склад: из
    # строки на три копии план брал четыре и писал «всё закрыто». Сбор уже
    # дедуплицирует, но сюда приходят ещё и восстановленные из файла охоты, а
    # файл мог быть записан до этой починки.
    usable: list[Candidate] = []
    seen_offers: set[str] = set()
    for c in candidates:
        if c.rejected or c.refused or c.stock <= 0:
            continue
        if c.offer.key in seen_offers:
            continue
        seen_offers.add(c.offer.key)
        usable.append(c)

    # Everything anyone offers for each wanted card, cheapest-certain first.
    per_card: dict[str, list[Candidate]] = defaultdict(list)
    for c in usable:
        key = normalize_name(c.want)
        if key in remaining:
            per_card[key].append(c)
    for key in per_card:
        per_card[key].sort(key=lambda c: (c.certainty_rank, c.price_rank))

    # A guessed match never outranks a stated one. For each card the plan may
    # only stoop to a vaguer listing for the copies the clearer ones cannot
    # supply -- otherwise the cheapest-bundle rule below would quietly buy
    # "4 Fog" from a line that says nothing about set, language or condition.
    ceiling: dict[str, int] = {}
    for key, offers in per_card.items():
        need = remaining.get(key, 0)
        supply = 0
        rank = 2
        for c in sorted(offers, key=lambda c: c.certainty_rank):
            rank = c.certainty_rank
            supply += c.stock
            if supply >= need:
                break
        ceiling[key] = rank

    assignments: list[Assignment] = []
    used: dict[int, int] = defaultdict(int)

    def take_from(cand: Candidate, key: str, pinned: bool = False) -> int:
        free = cand.stock - used[id(cand)]
        take = min(remaining.get(key, 0), free)
        if take <= 0:
            return 0
        remaining[key] -= take
        used[id(cand)] += take
        a = Assignment(key, cand, take, pinned=pinned)
        a.alternatives = per_card.get(key, [])
        assignments.append(a)
        return take

    # 1. What the user pinned by hand wins outright.
    pinned_keys: dict[str, str] = {
        normalize_name(k or ""): v for k, v in (pins or {}).items() if v
    }
    # Закрепления, которые применить не удалось. Молчать о них нельзя: человек
    # нажал «беру здесь», видит на своём выборе замок -- а план покупает у
    # другого и дороже. Отменённое решение без единого слова -- худший вид
    # тихого вранья, и ровно против него написан весь остальной этот проход.
    ignored_pins: list[dict[str, str]] = []
    for key, offer_key in pinned_keys.items():
        chosen = next((c for c in per_card.get(key, [])
                       if c.offer.key == offer_key), None)
        if chosen is None:
            # Объявление либо отсеяно (моделью, фильтром, отказом), либо его
            # больше нет в выдаче. Скажем, что именно.
            gone = next((c for c in candidates if c.offer.key == offer_key), None)
            ignored_pins.append({
                "want": name_of.get(key, key),
                "offer_key": offer_key,
                "why": (gone.refused or gone.rejected
                        or "объявление больше не в выдаче") if gone
                       else "объявление больше не в выдаче",
            })
            continue
        take_from(chosen, key, pinned=True)
        # Одно объявление редко закрывает все копии, а выбран был продавец, а
        # не строка: остаток берётся у него же, если есть. Иначе нажатие
        # «беру у этого» на строке с одной копией не меняло ровно ничего --
        # три оставшиеся копии всё так же ехали из магазина.
        if remaining.get(key, 0) > 0:
            mine = [c for c in per_card.get(key, [])
                    if c is not chosen and seller_key_of(c) == seller_key_of(chosen)]
            mine.sort(key=lambda c: (c.certainty_rank, c.price_rank))
            for cand in mine:
                if remaining.get(key, 0) <= 0:
                    break
                take_from(cand, key, pinned=True)

    # 2. A seller the user wants to buy from gets first refusal. Their cards are
    #    pinned: "buy it all here" is an instruction, and the improvement pass
    #    would otherwise dismantle it card by card to save money the user has
    #    already said they do not want saved.
    if prefer_seller:
        for key, offers in per_card.items():
            if remaining.get(key, 0) <= 0:
                continue
            mine = [c for c in offers if seller_key_of(c) == prefer_seller]
            for cand in mine:
                if remaining.get(key, 0) <= 0:
                    break
                take_from(cand, key, pinned=True)

    # 3. The strategy fills whatever is still missing.
    if prefer == "price":
        for key, offers in per_card.items():
            # Price first (what the user asked for), certainty as the tie-break.
            for cand in sorted(offers, key=lambda c: (c.price_rank, c.certainty_rank)):
                if remaining.get(key, 0) <= 0:
                    break
                take_from(cand, key)
    else:
        by_seller: dict[str, list[Candidate]] = defaultdict(list)
        for c in usable:
            by_seller[seller_key_of(c)].append(c)
        # A seller already fixed by a pin costs nothing more to use again.
        opened: set[str] = {seller_key_of(a.candidate) for a in assignments}

        while any(v > 0 for v in remaining.values()):
            best_key: str | None = None
            best_metric: tuple[float, int, int] | None = None
            best_bundle: list[tuple[Candidate, str, int]] = []

            for skey, cands in by_seller.items():
                picks = _seller_picks(cands, remaining, used, ceiling)
                if not picks:
                    continue
                fee = 0 if skey in opened else seller_fee
                bundle, ratio, copies, uncertain = _best_bundle(picks, fee)
                metric = (ratio, -copies, uncertain)
                if best_metric is None or metric < best_metric:
                    best_metric, best_key, best_bundle = metric, skey, bundle

            if best_key is None:
                break
            for cand, key, _take in best_bundle:
                take_from(cand, key)
            opened.add(best_key)

    # 3b. Пересмотр набора продавцов. Шаги 3 и 4 работают внутри уже
    #     выбранных, а ошибиться можно самим выбором -- см. _resettle.
    resettled = None
    if prefer != "price":
        assignments, resettled = _resettle(
            assignments, per_card, ceiling, seller_fee)

    # 4. The pass that makes the plan honest about its own numbers.
    moves = _improve(assignments)
    # 5. And the pass that keeps the promise the fee makes: a seller worth less
    #    than their own postage is folded into the rest of the plan.
    #    "Cheapest, whoever it is" means exactly that, so this is skipped there.
    merges = [] if prefer == "price" else _merge_sellers(assignments, seller_fee)

    lots = _lots_from(assignments, name_of)
    lots.sort(key=lambda lot: (-lot.distinct_cards, lot.total))

    unfilled = [
        {"name": name_of.get(k, k), "still_missing": v}
        for k, v in remaining.items() if v > 0
    ]

    # Who else sells each wanted card, so the interface can offer a choice
    # instead of presenting one answer as if it were the only one.
    chosen: dict[str, set[str]] = defaultdict(set)
    for a in assignments:
        chosen[a.want_key].add(a.candidate.offer.key)
    in_plan = {seller_key_of(a.candidate) for a in assignments}

    # Сколько копий каждого объявления этот план уже забрал. Без этого
    # интерфейс предлагал «возьми дешевле вот здесь» у продавца, чью
    # единственную копию план уже взял: нужно четыре, одна взята дешевле у
    # него же, а строка дорогого продавца всё равно показывала зелёную кнопку
    # на него. Нажатие ничего не меняло -- брать было нечего.
    taken_per_offer: dict[str, int] = defaultdict(int)
    for a in assignments:
        taken_per_offer[a.candidate.offer.key] += a.quantity

    alternatives: dict[str, list[dict[str, Any]]] = {}
    for key, offers in per_card.items():
        rows = []
        for c in sorted(offers, key=lambda c: (c.price_rank, c.certainty_rank)):
            rows.append({
                "key": c.offer.key,
                "seller_name": c.offer.seller.name,
                "seller_kind": c.offer.seller.kind,
                "seller_city": c.offer.seller.city,
                "price": c.unit_price,
                "qty": c.stock,
                # Сколько ещё можно взять отсюда сверх того, что уже в плане.
                "free": max(0, c.stock - taken_per_offer.get(c.offer.key, 0)),
                "qty_in_line": c.qty_in_line,
                "qty_dispute": c.qty_dispute,
                "certainty": c.certainty,
                "line": c.offer.line,
                "set_code": c.parsed.set_code,
                "language": c.parsed.language,
                "condition": c.parsed.condition,
                "in_plan": seller_key_of(c) in in_plan,
                "chosen": c.offer.key in chosen.get(key, set()),
                "pinned": pinned_keys.get(key) == c.offer.key,
            })
        alternatives[name_of.get(key, key)] = rows

    # Who could take the whole order, for "I would rather buy it all in one place".
    coverage: list[dict[str, Any]] = []
    seller_names: dict[str, Any] = {}
    covers: dict[str, set[str]] = defaultdict(set)
    for c in usable:
        key = normalize_name(c.want)
        if key not in remaining:
            continue
        skey = seller_key_of(c)
        covers[skey].add(key)
        seller_names.setdefault(skey, c.offer.seller)
    for skey, keys in covers.items():
        seller = seller_names[skey]
        coverage.append({
            "key": skey,
            "name": seller.name,
            "kind": seller.kind,
            "cards": len(keys),
            "in_plan": skey in in_plan,
        })
    coverage.sort(key=lambda x: (-x["cards"], x["name"]))

    # Позиции, цену которых мы не знаем. В «Итого» они входили нулём: план
    # писал «итого 0 ₽» за две карты и ни слова о том, что цена неизвестна.
    # Это та же ошибка, против которой написан `price_rank`, только в выводе.
    unpriced = [
        {"want": item.want, "quantity": item.quantity,
         "seller": lot.seller_name}
        for lot in lots for item in lot.items if item.unit_price <= 0
    ]

    return {
        "lots": [lot.as_dict() for lot in lots],
        "unfilled": unfilled,
        "total": sum(lot.total for lot in lots),
        # Сколько из «итого» действительно посчитано. Совпадает с `total`,
        # пока все цены известны; когда нет -- разница и есть то, о чём надо
        # предупредить.
        "unpriced": unpriced,
        "unpriced_copies": sum(u["quantity"] for u in unpriced),
        "sellers": len(lots),
        "strategy": prefer,
        "moves": moves,
        "saved": sum(m["saved"] for m in moves),
        "merges": merges,
        "extra_paid": sum(m["extra"] for m in merges),
        # Пересмотр набора продавцов: что было, что стало и сколько это
        # сберегло. None, если пересматривать было нечего.
        "resettled": resettled,
        "seller_fee": seller_fee,
        "alternatives": alternatives,
        "coverage": coverage[:25],
        "prefer_seller": prefer_seller,
        # Только то, что действительно применилось: иначе интерфейс
        # рисует замок на выборе, который план отменил.
        "pins": {name_of.get(k, k): v for k, v in pinned_keys.items()
                 if not any(p["offer_key"] == v for p in ignored_pins)},
        "ignored_pins": ignored_pins,
    }
