"use strict";

/* Плейтест: рука, поле, тапы, розыгрыши.

   Голдфишинг рядом отвечает на вопрос «как часто рука играбельна» -- это
   статистика по тысяче раздач. Здесь другое: одна партия, которую вы играете
   руками. Разложить землю, тапнуть её, разыграть заклинание, сбросить лишнее,
   взять карту, начать новый ход. Так проверяют не цифры, а замысел: сходится
   ли колода к четвёртому ходу и чем занят второй.

   Соперника нет и правил программа не знает: она не проверяет, хватает ли
   маны, и не считает урон. Это стол, а не судья -- всё, что можно сделать с
   картой, делает человек. Зато состояние честное: карта лежит ровно там, куда
   её положили, а «отменить» возвращает предыдущий ход мысли.

   Колода приходит перемешанной с сервера (/api/decks/{id}/deal): та же
   раздача, что и в голдфишинге, только целиком -- рука и библиотека по
   порядку. Дальше всё происходит в браузере и никуда не уходит. */

const PT_ZONES = {
  hand: "рука",
  field: "поле",
  grave: "кладбище",
  exile: "изгнание",
  library: "библиотека",
  command: "командная зона",
};

let ptState = null;
let ptHistory = [];
let ptUid = 0;
let ptPileOpen = null;
let ptOpening = 0;
let ptDragged = null;
let ptReturnFocus = null;
let ptTouch = null;
let ptSuppressClickUntil = 0;
let ptSelectionMode = false;
let ptSelected = new Set();
let ptPileQuery = "";
let ptPeek = 3;
let ptPileMode = "all";
const ptSessions = new Map();

function ptBox() { return $("#pt-body"); }

function ptSnapshot() {
  // Состояние маленькое -- десятки карт, -- поэтому «отменить» это просто
  // снимок целиком. Никаких обратных операций писать не нужно, и ни одна из
  // них не может разойтись с прямой.
  if (!ptState) return;
  ptHistory.push(JSON.stringify({
    zones: ptState.zones, turn: ptState.turn, life: ptState.life,
    played: ptState.played, hand_size: ptState.hand_size,
    choosingHand: ptState.choosingHand,
    selected: [...ptSelected],
    mana: ptState.mana,
  }));
  if (ptHistory.length > 60) ptHistory.shift();
}

function ptUndo() {
  const last = ptHistory.pop();
  if (!last) return toast("Отменять нечего", true);
  const back = JSON.parse(last);
  ptState.zones = back.zones;
  ptState.turn = back.turn;
  ptState.life = back.life;
  ptState.played = back.played;
  ptState.hand_size = back.hand_size;
  ptState.choosingHand = back.choosingHand;
  ptState.mana = back.mana;
  ptSelected = new Set(back.selected);
  ptRender();
}

function ptCard(entry) {
  return {
    uid: "c" + (++ptUid),
    name: entry.name,
    image_small: entry.image_small || null,
    image_normal: entry.image_normal || null,
    is_land: !!entry.is_land,
    cmc: entry.cmc || 0,
    type_line: entry.type_line || "",
    cardId: entry.card_id || null,
    face: 0,
    token: !!entry.token,
    tapped: false,
    counters: 0,
  };
}

async function ptOpen(deckId, restart = false) {
  const id = deckId || (typeof bdDeck !== "undefined" && bdDeck ? bdDeck.id : null);
  if (!id) return toast("Сначала откройте колоду", true);
  if ($("#pt-overlay").hidden) ptReturnFocus = document.activeElement;
  $("#pt-overlay").hidden = false;
  $("#pt-close").focus();
  const opening = ++ptOpening;
  if (!restart && ptState?.deckId === id) {
    ptRender();
    return;
  }
  if (!restart && ptSessions.has(id)) {
    const saved = ptSessions.get(id);
    ptState = saved.state;
    ptHistory = saved.history;
    ptUid = saved.uid;
    ptSelected = saved.selected;
    ptSelectionMode = saved.selection;
    ptPileOpen = saved.pile;
    ptPileQuery = saved.query;
    ptPeek = saved.peek;
    ptPileMode = saved.mode;
    ptRender();
    return;
  }
  ptBox().innerHTML = '<p class="meta">тасую…</p>';
  try {
    const deck = (await api("/api/decks/" + id)).deck;
    const dealt = await post("/api/decks/" + id + "/deal", { hand_size: 7 });
    if (opening !== ptOpening) return;
    if (dealt.error) throw new Error(dealt.error);
    ptUid = 0;
    ptHistory = [];
    ptPileOpen = null;
    ptPileQuery = "";
    ptSelectionMode = false;
    ptSelected.clear();
    ptState = {
      deckId: id,
      name: deck.name,
      format: deck.format,
      turn: 1,
      life: (deck.format || "").toLowerCase() === "commander" ? 40 : 20,
      played: 0,
      hand_size: 7,
      choosingHand: false,
      mana: 0,
      zones: {
        hand: dealt.hand.map(ptCard),
        library: dealt.library.map(ptCard),
        field: [],
        grave: [],
        exile: [],
        // Командир начинает не в колоде, и в библиотеке его нет -- значит,
        // ему нужно своё место, иначе им просто нельзя сыграть.
        command: (deck.cards || [])
          .filter((c) => c.section === "commander")
          .flatMap((c) => Array.from({ length: c.quantity || 1 }, () => ptCard({
            name: (c.card || {}).name || c.name,
            image_small: (c.card || {}).image_small,
            image_normal: (c.card || {}).image_normal,
            type_line: (c.card || {}).type_line,
            card_id: ["modal_dfc", "transform", "reversible_card"].includes(c.card?.layout)
              ? c.card.id : null,
            cmc: (c.card || {}).cmc,
            is_land: (((c.card || {}).type_line) || "").toLowerCase().includes("land"),
          }))),
      },
    };
    ptRender();
  } catch (e) {
    if (opening !== ptOpening) return;
    ptBox().innerHTML = '<p class="bad">' + esc(e.message) + "</p>";
  }
}

function ptClose() {
  ptOpening++;
  ptClearDrag();
  ptTouch = null;
  if (ptState) ptSessions.set(ptState.deckId, {
    state: ptState, history: ptHistory, uid: ptUid, selected: ptSelected,
    selection: ptSelectionMode, pile: ptPileOpen, query: ptPileQuery, peek: ptPeek, mode: ptPileMode,
  });
  $("#pt-overlay").hidden = true;
  ptReturnFocus?.focus();
}

/* ------------------------------------------------------- действия с картой */

function ptFind(uid) {
  for (const zone of Object.keys(ptState.zones)) {
    const at = ptState.zones[zone].findIndex((c) => c.uid === uid);
    if (at >= 0) return { zone: zone, at: at, card: ptState.zones[zone][at] };
  }
  return null;
}

function ptMove(uid, to, opts) {
  ptMoveCards([uid], to, opts);
}

function ptMoveCards(ids, to, opts = {}) {
  if (!Object.hasOwn(ptState.zones, to)) return;
  if (ptState.choosingHand) return toast("Сначала оставьте стартовую руку", true);
  const found = ids.map(ptFind).filter(Boolean);
  if (!found.length || ids.includes(opts.before)) return;
  if (to !== "library" && !opts.before && found.every((row) => row.zone === to)) return;
  ptSnapshot();
  for (const row of found) {
    const source = ptState.zones[row.zone];
    source.splice(source.indexOf(row.card), 1);
    if (row.zone !== to) {
      row.card.tapped = !!opts.tapped;
      if (to !== "field") {
        row.card.counters = 0;
        row.card.face = 0;
        row.card.is_land = ptLandFace(row.card);
      }
      if (to === "field" && row.zone === "hand") ptState.played++;
    }
  }
  const destination = ptState.zones[to];
  const before = destination.findIndex((card) => card.uid === opts.before);
  const at = before >= 0 ? before : opts.top ? 0 : destination.length;
  destination.splice(at, 0, ...found.map((row) => row.card));
  ptSelected.clear();
  ptRender();
}

function ptTap(uid) {
  const found = ptFind(uid);
  if (!found || found.zone !== "field") return;
  ptSnapshot();
  found.card.tapped = !found.card.tapped;
  ptRender();
}

function ptCounter(uid, delta) {
  const found = ptFind(uid);
  if (!found) return;
  ptSnapshot();
  found.card.counters = Math.max(0, (found.card.counters || 0) + delta);
  ptRender();
}

function ptLandFace(card) {
  return /\bland\b/i.test(card.type_line.split("//")[card.face] || "");
}

function ptFlip(uid) {
  const found = ptFind(uid);
  if (!found) return;
  ptSnapshot();
  found.card.face = found.card.face ? 0 : 1;
  found.card.is_land = ptLandFace(found.card);
  ptRender();
}

function ptAddToken() {
  if (ptState.choosingHand) return;
  const name = window.prompt("Имя жетона")?.trim();
  if (!name) return;
  ptSnapshot();
  ptState.zones.field.push(ptCard({name, type_line: "Creature", token: true}));
  ptRender();
}

/* --------------------------------------------------------------- действия */

function ptDraw(n) {
  if (ptState.choosingHand) return toast("Сначала оставьте стартовую руку", true);
  if (!ptState.zones.library.length) return toast("Библиотека кончилась", true);
  ptSnapshot();
  for (let i = 0; i < (n || 1) && ptState.zones.library.length; i++) {
    ptState.zones.hand.push(ptState.zones.library.shift());
  }
  ptRender();
}

function ptUntapAll() {
  ptSnapshot();
  ptState.zones.field.forEach((c) => { c.tapped = false; });
  ptRender();
}

function ptNewTurn() {
  if (ptState.choosingHand) return toast("Сначала оставьте стартовую руку", true);
  ptSnapshot();
  ptState.turn += 1;
  ptState.mana = 0;
  if (store.get("pt.untapOnTurn", true)) ptState.zones.field.forEach((c) => { c.tapped = false; });
  if (store.get("pt.drawOnTurn", true) && ptState.zones.library.length) {
    ptState.zones.hand.push(ptState.zones.library.shift());
  }
  ptRender();
}

function ptShuffle() {
  ptSnapshot();
  ptShuffleLibrary();
  ptRender();
  toast("Библиотека перемешана");
}

function ptShuffleLibrary() {
  const lib = ptState.zones.library;
  for (let i = lib.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [lib[i], lib[j]] = [lib[j], lib[i]];
  }
}

function ptMulligan() {
  if (!ptState.hand_size) return toast("Достигнут предел муллиганов", true);
  ptSnapshot();
  const lib = ptState.zones.library;
  lib.push(...ptState.zones.hand);
  ptState.zones.hand = [];
  ptShuffleLibrary();
  ptState.hand_size--;
  ptState.choosingHand = true;
  ptPileOpen = null;
  ptSelected.clear();
  for (let i = 0; i < 7 && lib.length; i++) ptState.zones.hand.push(lib.shift());
  ptRender();
}

function ptKeepHand() {
  const hand = ptState.zones.hand;
  const bottom = [...ptSelected].map((id) => hand.find((card) => card.uid === id)).filter(Boolean);
  if (!ptState.choosingHand || bottom.length !== Math.max(0, hand.length - ptState.hand_size)) return;
  ptSnapshot();
  ptState.zones.hand = hand.filter((card) => !ptSelected.has(card.uid));
  ptState.zones.library.push(...bottom);
  ptState.choosingHand = false;
  ptSelected.clear();
  ptRender();
}

async function ptRestart() {
  await ptOpen(ptState.deckId, true);
}

/* ------------------------------------------------------------- рисование */

function ptCardHtml(card, zone) {
  const menuable = zone !== "library" || ptPileOpen === "library";
  const name = card.name.split(" // ")[card.face] || card.name;
  const art = card.cardId && card.face
    ? "/api/card-image/" + encodeURIComponent(card.cardId) + "/small?face=" + card.face
    : card.image_small;
  return (
    '<div class="ptcard' + (card.tapped ? " tapped" : "") +
      (ptSelected.has(card.uid) ? " pt-selected" : "") +
      (card.is_land ? " land" : "") + '" data-uid="' + card.uid +
      '" data-zone="' + zone + '" draggable="true" title="' + esc(card.name) + '"' +
      (card.image_normal ? ' data-preview="' + esc(card.image_normal) + '"' : "") +
      ">" +
      (art
        ? '<img loading="lazy" draggable="false" src="' + esc(art) +
          '" alt="' + esc(name) + '">'
        : '<span class="ptnoart">' + (card.token ? "Жетон · " : "") + esc(name) + "</span>") +
      (card.counters
        ? '<span class="ptcounter">+' + card.counters + "</span>" : "") +
      '<button type="button" class="ptpick" data-pt-pick="' + card.uid +
        '" aria-pressed="' + ptSelected.has(card.uid) + '" aria-label="Выбрать ' +
        esc(card.name) + '">' + (ptSelected.has(card.uid) ? [...ptSelected].indexOf(card.uid) + 1 : "✓") +
        '</button>' +
      (menuable
        ? '<button type="button" class="dots ptmore" data-more="' + card.uid +
          '" title="Что сделать">…</button>'
        : "") +
    "</div>"
  );
}

function ptPile(zone) {
  const cards = ptState.zones[zone];
  const top = cards[cards.length - 1];
  return (
    '<div class="ptpile" data-pile="' + zone + '"' +
      (zone !== "library" ? ' data-pt-drop="' + zone + '"' : "") + '>' +
      '<div class="ptpilehead"><b>' + esc(PT_ZONES[zone]) + "</b>" +
        '<span class="meta">' + cards.length + "</span></div>" +
      (zone === "library" && cards.length
        ? '<div class="ptpileempty ptdeckback" draggable="true" data-pt-top ' +
          'title="Перетащите верхнюю карту">Верхняя карта</div>'
        : top && top.image_small
        ? '<img class="ptpiletop" src="' + esc(top.image_small) + '" alt=""' +
          (top.image_normal ? ' data-preview="' + esc(top.image_normal) + '"' : "") +
          ">"
        : '<div class="ptpileempty">пусто</div>') +
      '<button type="button" class="ghost tiny" data-open-pile="' + zone +
        '">посмотреть</button>' +
      (zone === "library" ? '<div class="ptdecktargets">' +
        '<span data-pt-drop="library" data-pt-position="top">Наверх</span>' +
        '<span data-pt-drop="library">Вниз</span></div>' : "") +
    "</div>"
  );
}

function ptRender() {
  if (!ptState) return;
  const z = ptState.zones;
  const lands = z.field.filter((c) => c.is_land);
  const rest = z.field.filter((c) => !c.is_land);
  const untapped = lands.filter((c) => !c.tapped).length;

  ptBox().innerHTML =
    '<div class="ptbar">' +
      "<b>" + esc(ptState.name) + "</b>" +
      '<span class="meta">' + esc(ptState.format || "") + "</span>" +
      '<span class="ptturn">ход <b>' + ptState.turn + "</b></span>" +
      '<span class="ptlife">жизни ' +
        '<button type="button" class="ghost tiny" data-life="-1">−</button>' +
        "<b>" + ptState.life + "</b>" +
        '<button type="button" class="ghost tiny" data-life="1">+</button>' +
      "</span>" +
      '<span class="meta">земель развёрнуто ' + untapped + " из " +
        lands.length + "</span>" +
      '<span class="ptlife">Мана <button type="button" class="ghost tiny" data-mana="-1" aria-label="Убрать ману">−</button>' +
        '<b>' + ptState.mana + '</b><button type="button" class="ghost tiny" data-mana="1" aria-label="Добавить ману">+</button></span>' +
      '<span style="flex:1"></span>' +
      '<button type="button" data-act="turn">Новый ход</button>' +
      '<button type="button" class="ghost" data-act="draw">Взять карту</button>' +
      '<button type="button" class="ghost" data-act="untap">Развернуть всё</button>' +
      '<button type="button" class="ghost" data-act="mulligan">Мулиган</button>' +
      '<button type="button" class="ghost" data-act="shuffle">Перемешать</button>' +
      '<button type="button" class="ghost" data-act="undo">Отменить</button>' +
      '<button type="button" class="ghost" data-act="restart">Заново</button>' +
      '<button type="button" class="ghost" data-act="select" aria-pressed="' +
        ptSelectionMode + '">Выбор карт</button>' +
      '<button type="button" class="ghost" data-act="token">Создать жетон</button>' +
    "</div>" +
    '<div class="row tight wrap meta"><span>В начале хода</span>' +
    '<label><input type="checkbox" data-pt-turn-option="untapOnTurn"' +
    (store.get("pt.untapOnTurn", true) ? " checked" : "") + '> развернуть карты</label>' +
    '<label><input type="checkbox" data-pt-turn-option="drawOnTurn"' +
    (store.get("pt.drawOnTurn", true) ? " checked" : "") + '> взять карту</label></div>' +
    ptSelectionControls() +

    '<div class="ptfield" data-pt-drop="field">' +
      '<div class="ptrow"><span class="ptlabel">не земли</span>' +
        '<div class="ptcards">' +
          (rest.length
            ? rest.map((c) => ptCardHtml(c, "field")).join("")
            : '<span class="meta">пусто — разыграйте карту из руки</span>') +
        "</div></div>" +
      '<div class="ptrow"><span class="ptlabel">земли</span>' +
        '<div class="ptcards">' +
          (lands.length
            ? lands.map((c) => ptCardHtml(c, "field")).join("")
            : '<span class="meta">пусто</span>') +
        "</div></div>" +
    "</div>" +

    '<div class="ptpiles">' +
      ptPile("library") + ptPile("grave") + ptPile("exile") +
      (z.command.length || ["commander", "brawl", "duel"].includes(ptState.format)
        ? ptPile("command") : "") +
    "</div>" +

    '<div class="pthand" data-pt-drop="hand"><span class="ptlabel">рука ' + z.hand.length +
      "</span>" +
      '<div class="ptcards">' +
        (z.hand.length
          ? z.hand.map((c) => ptCardHtml(c, "hand")).join("")
          : '<span class="meta">рука пуста</span>') +
      "</div>" +
    "</div>" +
    '<p class="meta">Перетащите карту в нужную зону. Ctrl+клик или режим «Выбор карт» ' +
      'позволяет перенести несколько карт за раз.</p>' +
    (ptPileOpen ? ptPileContents(ptPileOpen) : "");
}

function ptSelectionControls() {
  if (ptState.choosingHand) {
    const required = Math.max(0, ptState.zones.hand.length - ptState.hand_size);
    return '<div class="ptchoose"><span>Вниз библиотеки ' + ptSelected.size + ' из ' + required +
      '. Нажимайте карты в порядке укладки.</span> ' +
      '<button type="button" data-act="keep"' +
      (ptSelected.size === required ? "" : " disabled") + '>Оставить руку</button></div>';
  }
  if (!ptSelected.size && !ptSelectionMode) return "";
  return '<div class="ptchoose"><span>Выбрано: ' + ptSelected.size + '</span> ' +
    '<label>Переместить <select data-pt-destination><option value="">Куда?</option>' +
    Object.entries(PT_ZONES).filter(([id]) => id !== "library")
      .map(([id, name]) => '<option value="' + id + '">' + name + '</option>').join("") +
    '<option value="top">Наверх библиотеки</option><option value="bottom">Вниз библиотеки</option>' +
    '</select></label> <button type="button" data-act="move-selected"' +
    (ptSelected.size ? "" : " disabled") + '>Переместить</button></div>';
}

function ptPick(uid) {
  if (ptState.choosingHand && ptFind(uid)?.zone !== "hand") return;
  if (ptSelected.has(uid)) ptSelected.delete(uid);
  else ptSelected.add(uid);
  ptRender();
  ptBox().querySelector('[data-pt-pick="' + uid + '"]')?.focus({preventScroll: true});
}

/* ------------------------------------------------------------- управление */

function ptMenu(uid, x, y) {
  const found = ptFind(uid);
  if (!found) return;
  const card = found.card;
  const zone = found.zone;
  const items = [];

  if (zone === "hand") {
    items.push({ label: "Разыграть", on: () => ptMove(uid, "field") });
    items.push({ label: "Разыграть тапнутой",
                 on: () => ptMove(uid, "field", { tapped: true }) });
  }
  if (zone === "field") {
    items.push({ label: card.tapped ? "Развернуть" : "Тапнуть",
                 on: () => ptTap(uid) });
    items.push({ label: "Жетон +1", on: () => ptCounter(uid, 1) });
    if (card.counters) {
      items.push({ label: "Жетон −1", on: () => ptCounter(uid, -1) });
    }
    items.push({ label: "В руку", on: () => ptMove(uid, "hand") });
  }
  if (["hand", "field"].includes(zone) && card.cardId &&
      card.type_line.split("//").length === 2) {
    items.push({label: card.face ? "Показать лицевую сторону" : "Показать вторую сторону",
      on: () => ptFlip(uid)});
  }
  if (card.token) {
    items.push({label: "Убрать жетон со стола", on: () => {
      ptSnapshot();
      ptState.zones[zone].splice(found.at, 1);
      ptSelected.delete(uid);
      ptRender();
    }});
  }
  if (zone === "command") {
    items.push({ label: "Разыграть", on: () => ptMove(uid, "field") });
  }
  if (zone === "grave" || zone === "exile" || zone === "library") {
    items.push({ label: "В руку", on: () => ptMove(uid, "hand") });
    items.push({ label: "На поле", on: () => ptMove(uid, "field") });
  }

  items.push("-");
  if (zone !== "grave") {
    items.push({ label: "В кладбище", on: () => ptMove(uid, "grave") });
  }
  if (zone !== "exile") {
    items.push({ label: "Изгнать", on: () => ptMove(uid, "exile") });
  }
  items.push({ label: "Наверх колоды",
               on: () => ptMove(uid, "library", { top: true }) });
  items.push({ label: "Вниз колоды", on: () => ptMove(uid, "library") });
  items.push("-");
  items.push({ label: "Открыть карту", hint: "текст, печати, цены",
               on: () => openCardByName(card.name) });

  showCardMenu(x, y, esc(card.name) + ' <span class="meta">' +
    esc(PT_ZONES[zone]) + "</span>", items);
}

function ptPileContents(zone) {
  const cards = ptState.zones[zone];
  // Библиотеку показываем по порядку: это не подглядывание, а проверка --
  // «что придёт, если возьму три карты».
  return '<div class="ptlook"><div class="ptbar"><b>' + esc(PT_ZONES[zone]) +
      "</b><span class=\"meta\">" + cards.length + " карт" +
      (zone === "library" ? " — сверху вниз" : "") + "</span>" +
      '<span style="flex:1"></span>' +
      '<button type="button" class="ghost tiny" data-closelook="1">Закрыть</button>' +
    "</div>" + (zone === "library"
      ? '<div class="ptbar"><label>Режим <select data-pt-pile-mode>' +
        '<option value="all"' + (ptPileMode === "all" ? " selected" : "") + '>Поиск по библиотеке</option>' +
        '<option value="peek"' + (ptPileMode === "peek" ? " selected" : "") + '>Верхние карты</option></select></label>' +
        (ptPileMode === "peek" ? '<label>Сколько <input type="number" min="1" max="200" data-pt-peek value="' +
          ptPeek + '"></label>' : '<label>Имя <input type="search" data-pt-search value="' + esc(ptPileQuery) + '"></label>') +
        '</div>' : "") +
    '<div class="ptcards ptlook-cards">' + ptPileCards(zone) +
    "</div></div>";
}

function ptPileCards(zone) {
  let cards = ptState.zones[zone];
  if (zone === "library" && ptPileMode === "peek") cards = cards.slice(0, ptPeek);
  if (zone === "library" && ptPileMode === "all" && ptPileQuery) {
    cards = cards.filter((card) => card.name.toLowerCase().includes(ptPileQuery.toLowerCase()));
  }
  return cards.length ? cards.map((card) => ptCardHtml(card, zone)).join("")
    : '<span class="meta">Нет карт для показа</span>';
}

function ptShowPile(zone) {
  if (ptState.choosingHand) return toast("Сначала оставьте стартовую руку", true);
  ptPileOpen = zone;
  const existing = ptBox().querySelector(".ptlook");
  if (existing) existing.outerHTML = ptPileContents(zone);
  else ptBox().insertAdjacentHTML("beforeend", ptPileContents(zone));
  ptBox().querySelector(".ptlook").scrollIntoView({block: "nearest"});
}

function ptClearDrag() {
  ptDragged = null;
  const highlighted = ptBox().querySelector(".pt-drop-active");
  if (highlighted) highlighted.classList.remove("pt-drop-active");
}

function ptDragSource(target) {
  if (!ptState || ptState.choosingHand || target.closest("button")) return null;
  const card = target.closest(".ptcard");
  return card?.dataset.uid ||
    (target.closest("[data-pt-top]") ? ptState.zones.library[0]?.uid : null);
}

function ptDropTarget(target) {
  const area = target?.closest("[data-pt-drop]");
  const card = target?.closest(".ptcard");
  const anchor = card?.dataset.zone === area?.dataset.ptDrop ? card : null;
  return {area, anchor};
}

function ptHighlightDrop(target) {
  const {area, anchor} = ptDropTarget(target);
  const highlight = anchor || area;
  const previous = ptBox().querySelector(".pt-drop-active");
  if (previous !== highlight) previous?.classList.remove("pt-drop-active");
  highlight?.classList.add("pt-drop-active");
  return area;
}

function ptDrop(uid, target) {
  const {area, anchor} = ptDropTarget(target);
  ptClearDrag();
  if (!area) return;
  const ids = ptSelected.has(uid) ? [...ptSelected] : [uid];
  ptMoveCards(ids, area.dataset.ptDrop, {
    top: area.dataset.ptPosition === "top",
    before: anchor?.dataset.uid,
  });
}

const ptOverlay = $("#pt-overlay");
ptOverlay.addEventListener("dragstart", (ev) => {
  const uid = ptDragSource(ev.target);
  if (!uid || !ev.dataTransfer) { ev.preventDefault(); return; }
  ptDragged = uid;
  ev.dataTransfer.setData("text/plain", "MTG Hunter playtest");
  ev.dataTransfer.effectAllowed = "move";
});

ptOverlay.addEventListener("dragover", (ev) => {
  if (!ptDragged) return;
  if (!ptHighlightDrop(ev.target)) return;
  ev.preventDefault();
  ev.dataTransfer.dropEffect = "move";
});

ptOverlay.addEventListener("drop", (ev) => {
  if (!ptDragged) return;
  ev.preventDefault();
  ptDrop(ptDragged, ev.target);
});

ptOverlay.addEventListener("dragend", ptClearDrag);
ptOverlay.addEventListener("pointerdown", (ev) => {
  if (ev.pointerType === "mouse" || !ev.isPrimary) return;
  const uid = ptDragSource(ev.target);
  if (!uid) return;
  ptTouch = {id: ev.pointerId, uid, x: ev.clientX, y: ev.clientY, moved: false};
});
ptOverlay.addEventListener("pointermove", (ev) => {
  if (ptTouch?.id !== ev.pointerId) return;
  if (!ptTouch.moved && Math.hypot(ev.clientX - ptTouch.x, ev.clientY - ptTouch.y) < 9) return;
  if (!ptTouch.moved && ptOverlay.hasPointerCapture(ev.pointerId) === false) {
    ptOverlay.setPointerCapture(ev.pointerId);
  }
  ptTouch.moved = true;
  const dialog = $("#pt-modal");
  const bounds = dialog.getBoundingClientRect();
  if (ev.clientY > bounds.bottom - 34) dialog.scrollTop += 18;
  if (ev.clientY < bounds.top + 34) dialog.scrollTop -= 18;
  ptHighlightDrop(document.elementFromPoint(ev.clientX, ev.clientY));
});
ptOverlay.addEventListener("pointerup", (ev) => {
  if (ptTouch?.id !== ev.pointerId) return;
  const gesture = ptTouch;
  ptTouch = null;
  if (!gesture.moved) return;
  ptSuppressClickUntil = Date.now() + 350;
  ptDrop(gesture.uid, document.elementFromPoint(ev.clientX, ev.clientY));
});
ptOverlay.addEventListener("pointercancel", (ev) => {
  if (ptTouch?.id !== ev.pointerId) return;
  ptTouch = null;
  ptClearDrag();
});

ptOverlay.addEventListener("input", (ev) => {
  if (ev.target.matches("[data-pt-search]")) ptPileQuery = ev.target.value;
  else if (ev.target.matches("[data-pt-peek]")) ptPeek = Math.max(1, Math.min(200, Number(ev.target.value) || 1));
  else return;
  ptBox().querySelector(".ptlook-cards").innerHTML = ptPileCards("library");
});
ptOverlay.addEventListener("change", (ev) => {
  if (ev.target.matches("[data-pt-turn-option]")) {
    store.set("pt." + ev.target.dataset.ptTurnOption, ev.target.checked);
    return;
  }
  if (!ev.target.matches("[data-pt-pile-mode]")) return;
  ptPileMode = ev.target.value;
  ptShowPile("library");
});

$("#pt-overlay").addEventListener("click", (ev) => {
  if (Date.now() < ptSuppressClickUntil) return;
  if (ev.target === $("#pt-overlay")) { ptClose(); return; }
  if (!ptState) return;
  const t = ev.target;
  const pick = t.closest("[data-pt-pick]");
  if (pick) return ptPick(pick.dataset.ptPick);

  if (t.dataset.closelook) {
    ptPileOpen = null;
    const look = t.closest(".ptlook");
    if (look) look.remove();
    return;
  }

  const more = t.closest("[data-more]");
  if (more) {
    const box = more.getBoundingClientRect();
    ptMenu(more.dataset.more, box.left, box.bottom + 4);
    return;
  }

  const pile = t.closest("[data-open-pile]");
  if (pile) { ptShowPile(pile.dataset.openPile); return; }

  if (t.dataset.life) {
    ptSnapshot();
    ptState.life += parseInt(t.dataset.life, 10);
    ptRender();
    return;
  }
  if (t.dataset.mana) {
    ptSnapshot();
    ptState.mana = Math.max(0, ptState.mana + Number(t.dataset.mana));
    return ptRender();
  }

  const act = t.dataset.act;
  if (act === "turn") return ptNewTurn();
  if (act === "draw") return ptDraw(1);
  if (act === "untap") return ptUntapAll();
  if (act === "mulligan") return ptMulligan();
  if (act === "shuffle") return ptShuffle();
  if (act === "undo") return ptUndo();
  if (act === "restart") return ptRestart();
  if (act === "keep") return ptKeepHand();
  if (act === "token") return ptAddToken();
  if (act === "select") {
    if (ptState.choosingHand) return;
    ptSelectionMode = !ptSelectionMode;
    if (!ptSelectionMode) ptSelected.clear();
    return ptRender();
  }
  if (act === "move-selected") {
    const to = ptBox().querySelector("[data-pt-destination]").value;
    if (!to) return;
    return ptMoveCards([...ptSelected], ["top", "bottom"].includes(to) ? "library" : to,
      {top: to === "top"});
  }

  const card = t.closest(".ptcard");
  if (!card) return;
  if (ptState.choosingHand || ptSelectionMode || ev.ctrlKey || ev.metaKey) {
    return ptPick(card.dataset.uid);
  }
  // Нажатие по карте -- самое частое действие в зоне, и оно должно быть одним
  // нажатием: на поле это тап, в руке -- розыгрыш.
  if (card.dataset.zone === "field") ptTap(card.dataset.uid);
  else if (card.dataset.zone === "hand") ptMove(card.dataset.uid, "field");
});

$("#pt-overlay").addEventListener("contextmenu", (ev) => {
  const card = ev.target.closest(".ptcard");
  if (!card || !ptState) return;
  ev.preventDefault();
  ptMenu(card.dataset.uid, ev.clientX, ev.clientY);
});

document.addEventListener("keydown", (ev) => {
  if ($("#pt-overlay").hidden || !ptState) return;
  if (ev.key === "Tab" && $("#pt-modal").contains(document.activeElement)) {
    const buttons = [...$("#pt-modal").querySelectorAll('button:not(:disabled), input, select')]
      .filter((element) => element.getClientRects().length);
    const end = ev.shiftKey ? buttons[0] : buttons.at(-1);
    if (document.activeElement === end) {
      ev.preventDefault();
      (ev.shiftKey ? buttons.at(-1) : buttons[0])?.focus();
    }
    return;
  }
  if (ev.target.matches("input, textarea, select")) return;
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const keys = {
    Escape: ptClose, d: () => ptDraw(1), в: () => ptDraw(1),
    u: ptUntapAll, г: ptUntapAll,
    n: ptNewTurn, т: ptNewTurn,
    m: ptMulligan, ь: ptMulligan,
    z: ptUndo, я: ptUndo,
  };
  const run = keys[ev.key] || keys[(ev.key || "").toLowerCase()];
  if (run) { ev.preventDefault(); run(); }
});

$("#pt-close").addEventListener("click", ptClose);
