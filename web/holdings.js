"use strict";

/* Коллекция как учёт: что есть, что занято и что свободно.

   Список «сколько каких карт у меня» не отвечает на вопрос, ради которого его
   и ведут: можно ли собрать вот эту колоду прямо сейчас. Ответ зависит не
   только от коллекции, но и от того, что уже разобрано по собранным колодам --
   четыре Молнии, лежащие в собранной колоде, для остальных колод не
   существуют.

   Поэтому у колоды есть признак «собрана», а у каждой карты три числа: есть,
   занято, свободно. Считает всё сервер (app/holdings.py), здесь -- показ. */

let holdData = null;
let holdSort = store.get("coll.sort", "name");

/* Чего показывать -- и почему по умолчанию только своё.
   Таблица строится по объединению коллекции и колод, поэтому в ней есть и
   карты, которых на руках нет вовсе: у человека, проверявшего программу, это
   было 247 строк из 334. Учёт при этом отвечает на вопрос «что у меня
   есть», и начинать ответ с трёх сотен чужих карт -- значит отвечать не на
   него. Чужие никуда не деваются, они отдельным пунктом отбора и названы
   своим именем. */
let holdOnly = store.get("coll.only", "mine");
let holdView = store.get("coll.view", "tiles");

/* Список рисуется окном, а не целиком.
   На телефоне коллекция в 105 карт давала 40 740 px -- сорок восемь экранов
   пролистывания, и каждая плитка при этом полноразмерная картинка. Поэтому
   сперва показывается первое окно, а дальше -- по нажатию: «ещё» или «все».
   Строки дешевле плиток, и окно у них больше. */
const HOLD_STEP = { tiles: 48, rows: 120 };
let holdShown = 0;

function holdStep() {
  const step = HOLD_STEP[holdView] || 60;
  // На телефоне плитки идут по две в ряд и каждая -- во всю ширину: то же
  // окно даёт вдесятеро более длинную страницу, чем на столе. Поэтому там
  // окно вдвое меньше.
  const narrow = window.matchMedia
    && window.matchMedia("(max-width: 560px)").matches;
  return narrow ? Math.round(step / 2) : step;
}

/* Любая смена отбора начинает список сначала: иначе «показать ещё» помнит
   чужой список и выдаёт случайное число карт. */
function holdRenderFromTop() {
  holdShown = 0;
  holdRenderCards();
}

/* Отбор -- той же панелью и тем же языком, что в поиске.

   Первый заход был халтурой: свои кнопки на цвета, пару типов и редкость. А в
   поиске есть теги назначения («рампа»), подбор сетов, ключевые слова,
   исполнения, сила и защита, формат и дропы Secret Lair -- и всё это к
   коллекции применимо ровно так же. Два набора фильтров -- это две правды об
   одном вопросе: любой новый фильтр пришлось бы заводить дважды, а значит
   однажды он завёлся бы в одном месте.

   Поэтому панель одна на программу и переезжает сюда, а тут остаётся только
   запрос, который она собрала. Отбор считает сервер: он же разбирает
   поисковый язык, и у него под рукой ваши печати -- «что у меня из MH2» это
   вопрос про мою печать, а не про то, что у карты такая бывает. */
let holdQuery = store.get("coll.query", "");
let holdMatch = null;      // имена, подошедшие под запрос, или null

function holdFiltersOn() {
  return !!(holdQuery || "").trim();
}

function holdNorm(name) {
  return (name || "").trim().toLowerCase()
    .replace(/[\u2019`]/g, "'").replace(/\s+/g, " ");
}

/* Запрос уходит на сервер, оттуда приходит список подошедших имён. Пока он не
   вернулся, на экране остаётся прежняя выдача: мигать пустотой незачем. */
async function holdApplyQuery(query) {
  holdQuery = (query || "").trim();
  store.set("coll.query", holdQuery);
  if ($("#coll-q")) $("#coll-q").value = holdQuery;
  if (!holdQuery) {
    holdMatch = null;
    if (holdData) holdRenderFromTop();
    return;
  }
  try {
    const r = await api("/api/collection/match?q=" + encodeURIComponent(holdQuery));
    holdMatch = new Set(r.names || []);
  } catch (e) {
    holdMatch = null;
    toast(e.message, true);
  }
  if (holdData) holdRenderFromTop();
}

async function holdLoad() {
  try {
    holdData = await api("/api/holdings");
  } catch (e) {
    $("#coll-list").innerHTML = '<p class="bad">' + esc(e.message) + "</p>";
    return;
  }
  holdRenderSummary();
  holdRenderWorth();
  holdLoadWatch();
  holdLoadMoves();
  if (holdQuery && !holdMatch) {
    holdApplyQuery(holdQuery);
    return;
  }
  holdRenderCards();
  holdRenderDecks();
  holdRenderConflicts();
}

/* Во сколько всё это оценивается -- и как менялось.

   Долларовая цена есть в локальной базе почти у каждой карты, поэтому она
   считается по всей коллекции сразу и ничего не качает. Рублёвая известна
   только по тем картам, цену которых спрашивали у topdeck, -- и написано, по
   скольким именно: оценка, выданная за полную, была бы враньём.

   Какая именно печать лежит у вас, программа не знает (коллекция ведётся по
   именам), поэтому берётся самая дешёвая -- это нижняя граница. */
function holdRenderWorth() {
  const t = holdData.totals;
  const box = $("#coll-worth");
  if (!t.copies) { box.hidden = true; return; }
  box.hidden = false;

  const hist = (holdData.history || []).filter((h) => h.usd > 0);
  const first = hist[0];
  const last = hist[hist.length - 1];
  const grew = first && last && hist.length > 1 ? last.usd - first.usd : 0;
  const usds = hist.map((h) => h.usd).filter((v) => v != null);
  const low = usds.length ? Math.min.apply(null, usds) : 0;
  const high = usds.length ? Math.max.apply(null, usds) : 0;
  const swing = high - low;

  box.innerHTML =
    '<div class="worthnums">' +
      '<div class="worthbox"><span class="meta">' +
        (t.copies_blind ? "оценка, не меньше" : "оценка") + "</span>" +
        "<b>" + dollars(t.usd) + "</b>" +
        '<span class="meta">' +
          (t.copies_exact
            ? t.copies_exact + " шт. посчитано по своей печати"
            : "") +
          (t.copies_exact && t.copies_blind ? ", " : "") +
          (t.copies_blind
            ? t.copies_blind + " шт. — по самой дешёвой: печать у них " +
              "неизвестна"
            : "") +
          "</span></div>" +
      '<div class="worthbox"><span class="meta">в рублях, по известным</span>' +
        "<b>" + rub(t.rub) + "</b>" +
        '<span class="meta">цена спрошена у topdeck для ' + t.rub_known +
          " из " + t.cards + " назв. коллекции</span>" +
        holdPriceAge(t) +
        holdWatchSwitch() +
      "</div>" +
      '<div class="worthbox"><span class="meta">в коллекции</span>' +
        "<b>" + t.copies.toLocaleString("ru") + " шт.</b>" +
        '<span class="meta">' + t.cards.toLocaleString("ru") +
          " назв., свободно " + t.free + "</span></div>" +
    "</div>" +
    (hist.length > 1
      ? '<div class="worthchart' + (hist.length > 6 ? " many" : "") + '">' +
        holdChart(hist) + "</div>" +
        '<p class="meta">Оценка записывается раз в день, когда вы открываете ' +
        "учёт. За " + hist.length + " дн. " +
        (grew >= 0 ? "прибавилось " : "убавилось ") +
        dollars(Math.abs(grew)) +
        // Разница считается между первым и последним днём, а на картинке
        // горб: «прибавилось $0.03» при оси от $131 до $141 выглядело
        // опечаткой. Размах объясняет горб, не меняя смысла числа.
        (swing > Math.abs(grew) * 3 + 1
          ? "; по дороге оценка ходила от " + dollars(low) + " до " +
            dollars(high)
          : "") + ".</p>"
      : '<p class="meta">История наберётся сама: оценка записывается раз в ' +
        "день, когда вы сюда заходите.</p>");
}

/* Что цены сделали с прошлого раза.

   Замеры в этой программе копятся сами: каждый ответ topdeck записывается,
   рядом с нынешней ценой остаётся прошлая. Видно это было до сих пор только
   в окне одной карты -- «70 ₽ (было 90)», -- то есть чтобы заметить, что
   карта подешевела, надо было угадать, в какое окно заглянуть.

   Здесь то же самое показано одним списком по всем ценам сразу, и вперёд
   поставлено подешевевшее: ради него и смотрят. Наружу при этом не уходит
   ни одного запроса -- всё уже записано. */
let holdMoves = null;

async function holdLoadMoves() {
  try {
    holdMoves = await api("/api/prices/moves");
  } catch (e) {
    holdMoves = null;
  }
  holdRenderMoves();
}

function holdMoveRow(m) {
  const sign = m.move < 0 ? "good" : "bad";
  return '<div class="moverow">' +
    '<span class="nm" data-card="' + esc(m.display_name || m.name_norm) + '">' +
      esc(m.display_name || m.name_norm) + "</span>" +
    '<span class="' + sign + '">' + (m.move < 0 ? "−" : "+") +
      rub(Math.abs(m.move)) + "</span>" +
    '<span class="meta">' + rub(m.prev_rub_min) + " → " + rub(m.rub_min) +
      " · " + (m.percent > 0 ? "+" : "") + m.percent + "%</span>" +
    "</div>";
}

function holdRenderMoves() {
  const box = $("#coll-moves");
  if (!box) return;
  const d = holdMoves && holdMoves.digest;
  if (!d || (!d.cheaper && !d.dearer && !d.hits)) {
    // Молчание тут честнее пустой рамки: пока цену спросили один раз,
    // сравнивать не с чем, и это не новость, а начало счёта.
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const goals = holdMoves.goals || {};
  box.innerHTML =
    '<div class="flabel">Что изменилось в ценах</div>' +
    '<p class="meta">С прошлого замера подешевело ' + d.cheaper +
      " назв., подорожало " + d.dearer +
      ((holdMoves.prices || {}).newest
        ? "; последняя проверка любой цены — " +
          dateRu(holdMoves.prices.newest) + ", " +
          agoRu(holdMoves.prices.newest)
        : "") +
      ". Считается по уже записанному — наружу ничего не спрашивается.</p>" +
    (d.hits
      ? '<div class="goalhit"><b>Дождались: ' + d.hits + "</b> " +
        d.hit.map((g) =>
          '<span class="chip good" data-card="' + esc(g.name) + '">' +
          esc(g.name) + " — " + rub(g.rub) + " при вашей цене " +
          rub(g.target) + "</span>").join("") + "</div>"
      : (goals.goals
          ? '<p class="meta">Цена назначена у ' + goals.goals +
            " назв. избранного" + (goals.near && goals.near.length
              ? "; ближе всего — " + esc(goals.near[0].name) + ", " +
                rub(goals.near[0].over) + " сверх вашей цены"
              : "") + ".</p>"
          : '<p class="meta">В избранном можно назвать цену, по которой вы ' +
            "готовы карту взять, — и дальше следить за ней будет программа.</p>")) +
    '<div class="movecols">' +
      (d.down.length
        ? "<div><h4>Подешевело</h4>" + d.down.map(holdMoveRow).join("") + "</div>"
        : "") +
      (d.up.length
        ? "<div><h4>Подорожало</h4>" + d.up.map(holdMoveRow).join("") + "</div>"
        : "") +
    "</div>";
}

/* Клик по имени в этом блоке открывает карту -- так же, как везде. */
$("#coll-moves").addEventListener("click", (ev) => {
  const card = ev.target.closest("[data-card]");
  if (card && typeof openCardByName === "function") {
    openCardByName(card.dataset.card);
  }
});

/* Дополнение цен понемногу.

   Спросить цену у topdeck -- это запрос на карту. Для колоды нажать кнопку не
   жалко, для коллекции в две тысячи -- это сорок минут стука в чужой сервер,
   и так не делают. Поэтому здесь выключатель: раз в полминуты уходит запрос
   на горстку карт, и цены набираются сами, пока программа открыта.

   Пока выключено -- наружу не уходит ничего. */
let holdWatch = null;

/* Когда эти цены спрашивали.

   Сумма в рублях -- это снимок, и до сих пор он выдавался за настоящее
   время: «в рублях, по известным -- 38 400 ₽». На живых данных самой
   свежей цене было десять дней, самой старой -- полтора месяца, и ни то ни
   другое на экране не стояло. Теперь стоит: число и его возраст рядом.

   Если замеры заметно разъехались по времени, сказано и это -- иначе
   «цены на 19 октября» выглядит обещанием, что все они оттуда. */
const PRICE_AGE_OLD = 7;

function holdPriceAge(t) {
  if (!t.rub_checked) return "";
  const days = daysSince(t.rub_checked);
  const spread = daysSince(t.rub_checked_oldest);
  const mixed = spread !== null && days !== null && spread - days >= 14
    ? ", самым старым — с " + dateRu(t.rub_checked_oldest)
    : "";
  const stale = days !== null && days >= PRICE_AGE_OLD
    && !(holdWatch && holdWatch.running)
    ? " · цены успели устареть — включите дополнение ниже, и они подтянутся " +
      "сами"
    : "";
  // «Эта сумма» -- не лишнее слово: ниже, в списке изменений, стоит своя
  // дата, и она другая. Там счёт идёт по всем записанным ценам, включая
  // карты колод, здесь -- только по коллекции, и без указания, о чём речь,
  // две даты рядом читаются как противоречие.
  return '<span class="meta">эта сумма — по замерам на ' +
    dateRu(t.rub_checked) + ", " + agoRu(t.rub_checked) + mixed + stale +
    "</span>";
}

/* Чего именно ждёт очередь -- по ступеням, словами.

   Число слева («осталось 288») само по себе ничего не говорит: за ним могут
   стоять четыре разные нужды, и человек по-разному отнесётся к «цены вообще
   нет» и к «цена есть, но неизвестно, к чему она относится». Ступени названы
   поимённо и в том же порядке, в каком очередь их и разбирает.

   Область шире коллекции -- в неё входят и карты колод, которых у человека
   нет: когда-то эти два числа спорили на экране (197 против 87), и теперь
   сказано прямо. */
function holdWatchWaiting(w, left, mins) {
  if (!left) return "все цены на месте, каждая с разбором по версиям";
  const parts = [];
  if (w.unknown) {
    parts.push("не спрошено " + w.unknown + " назв. — коллекция и карты колод");
  }
  if (w.unsplit) {
    parts.push("у " + w.unsplit + " цена записана одним числом, без разбора " +
               "на фойл и состояние");
  }
  if (w.stale) parts.push("устарело " + w.stale);
  if (w.thin) {
    parts.push("у " + w.thin + " замеров меньше трёх — пока не из чего " +
               "строить коридор цены");
  }
  if (!parts.length) parts.push("осталось " + left + " назв.");
  return parts.join("; ") + " — " + mins + " мин работы";
}

function holdWatchSwitch() {
  const w = holdWatch;
  if (!w) return "";
  const left = w.left || 0;
  const mins = Math.max(1, Math.round(left / (w.batch || 6) * (w.pause || 30) / 60));
  return (
    '<label class="inline watchbox" title="Раз в полминуты — запрос на ' +
        'горстку карт. Пока выключено, наружу не уходит ничего.">' +
      '<input type="checkbox" id="coll-watch"' + (w.running ? " checked" : "") +
        "> дополнять цены понемногу</label>" +
    '<span class="meta">' +
      (w.running
        ? "идёт: спрошено " + (w.done || 0) + ", осталось " + left +
          (left ? " (около " + mins + " мин)" : "") +
          (w.current ? " · сейчас: " + esc(w.current) : "")
        : holdWatchWaiting(w, left, mins)) +
      (w.last_error ? " · последняя ошибка: " + esc(w.last_error) : "") +
    "</span>"
  );
}

async function holdLoadWatch() {
  try {
    holdWatch = await api("/api/prices/auto");
  } catch (e) {
    holdWatch = null;
  }
  if (holdData) holdRenderWorth();
}

/* Пока дополнение идёт, состояние обновляется само -- иначе непонятно, работает
   ли оно вообще. Раз в полминуты, то есть не чаще, чем оно само шевелится. */
let holdWatchTimer = null;

function holdWatchWatching(on) {
  clearInterval(holdWatchTimer);
  holdWatchTimer = on ? setInterval(() => {
    if ($("#panel-collection").classList.contains("active")) holdLoadWatch();
  }, 30000) : null;
}

/* График без библиотек: точек мало, а рисовать их куда-то надо. */
function holdChart(hist) {
  const w = 560;
  const h = 120;
  const pad = 6;
  const vals = hist.map((p) => p.usd);
  let low = Math.min.apply(null, vals);
  let high = Math.max.apply(null, vals);
  // Пока коллекция не менялась, низ и верх совпадают, и линия ложится ровно
  // на нижний край -- выглядит как обрыв. Раздвигаем на десятую часть, тогда
  // ровная линия идёт посередине, как ей и положено.
  if (high - low < 0.01) {
    const pad2 = Math.max(0.5, high * 0.1);
    low -= pad2;
    high += pad2;
  }
  const span = high - low || 1;
  const x = (i) => pad + (w - pad * 2) * (hist.length === 1 ? 0.5 : i / (hist.length - 1));
  const y = (v) => h - pad - (h - pad * 2) * ((v - low) / span);
  const line = hist.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " +
    y(p.usd).toFixed(1)).join(" ");
  const area = line + " L" + x(hist.length - 1).toFixed(1) + " " + (h - pad) +
    " L" + x(0).toFixed(1) + " " + (h - pad) + " Z";
  return (
    '<svg viewBox="0 0 ' + w + " " + h + '" preserveAspectRatio="none" ' +
        'role="img" aria-label="стоимость коллекции по дням">' +
      '<path class="wortharea" d="' + area + '"></path>' +
      '<path class="worthline" d="' + line + '"></path>' +
      hist.map((p, i) =>
        '<circle class="worthdot" cx="' + x(i).toFixed(1) + '" cy="' +
        y(p.usd).toFixed(1) + '" r="2.5"><title>' + esc(p.at) + ": " +
        dollars(p.usd) + "</title></circle>").join("") +
    "</svg>" +
    '<div class="worthaxis"><span>' + esc(hist[0].at) + "</span>" +
      "<span>" + dollars(Math.min.apply(null, vals)) + " — " +
        dollars(Math.max.apply(null, vals)) + "</span>" +
      "<span>" + esc(hist[hist.length - 1].at) + "</span></div>"
  );
}

function holdRenderSummary() {
  const t = holdData.totals;
  $("#coll-summary").innerHTML =
    "в коллекции <b>" + t.copies.toLocaleString("ru") + "</b> шт. (" +
    t.cards.toLocaleString("ru") + " назв.) · занято собранными колодами <b>" +
    t.committed + "</b> · свободно <b>" + t.free + "</b> · колод " + t.decks +
    ", из них собрано " + t.assembled +
    (t.rows > t.cards
      ? ' · <span class="meta">в таблице ещё ' + (t.rows - t.cards) +
        " назв. из колод, которых на руках нет</span>"
      : "");
}

/* ------------------------------------------------------------- все карты */

function holdDeckChips(card) {
  return card.decks.map((d) =>
    '<span class="deckchip' + (d.assembled ? " built" : "") +
      '" data-open="' + esc(d.deck_id) + '" title="' +
      (d.assembled ? "Колода собрана: эти карты заняты"
                   : "Колода на бумаге: карты не заняты") + '">' +
      esc(d.deck) + " <b>" + d.quantity + "</b></span>").join("");
}

function holdVisible() {
  const needle = ($("#coll-filter").value || "").trim().toLowerCase();
  return (holdData.cards || []).filter((c) => {
    if (holdOnly === "mine" && c.owned <= 0) return false;
    if (holdOnly === "free" && c.free <= 0) return false;
    if (holdOnly === "committed" && c.committed <= 0) return false;
    if (holdOnly === "missing" && !(c.listed > c.owned)) return false;
    if (holdMatch && !holdMatch.has(holdNorm(c.name))) return false;
    if (!needle) return true;
    if (c.name.toLowerCase().indexOf(needle) >= 0) return true;
    if ((c.ru_name || "").toLowerCase().indexOf(needle) >= 0) return true;
    if ((c.type_line || "").toLowerCase().indexOf(needle) >= 0) return true;
    return c.decks.some((d) => d.deck.toLowerCase().indexOf(needle) >= 0);
  });
}

const RARITY_ORDER = { common: 1, uncommon: 2, rare: 3, mythic: 4, special: 5,
                       bonus: 5 };
const RARITY_WORD = { common: "обычная", uncommon: "необычная", rare: "редкая",
                      mythic: "мифическая", special: "особая", bonus: "бонусная" };

/* Плитка -- это сама карта.

   Первая попытка была «картинка сбоку, числа рядом», и она выглядела грустно:
   карта размером с ноготь, а половину плитки занимал текст, который и так
   написан на карте. Поэтому теперь картинка занимает плитку целиком, а
   программа дописывает поверх только то, чего на карте нет: сколько её у вас,
   сколько занято собранными колодами и почём она.

   Счётчик -- в левом верхнем углу, на «шапке» карты, где у самой карты нет
   ничего важного. Он же и есть ручка: при наведении (или нажатии пальцем) из
   него разворачивается подробность -- где именно и сколько занято. */
function holdMark(c) {
  if (!c.owned) return '<span class="holdmark wanted">0</span>';
  const cls = c.free < 0 ? " short" : (c.committed ? " partly" : "");
  return (
    '<span class="holdmark' + cls + '">' +
      "<b>" + c.owned + "</b>" +
      (c.committed ? "<i>" + c.committed + "</i>" : "") +
    "</span>"
  );
}

function holdWhere(c) {
  const lines = (c.decks || []).map((d) =>
    '<div class="holdwhererow' + (d.assembled ? " built" : "") + '">' +
      '<span class="n">' + d.quantity + "</span>" +
      "<span>" + esc(d.deck) + "</span>" +
      '<span class="meta">' + (d.assembled ? "собрана" : "на бумаге") + "</span>" +
    "</div>").join("");
  return (
    '<div class="holdinfo">' +
      "<b>" + esc(c.ru_name || c.name) + "</b>" +
      '<div class="holdinfonums">' +
        "<span>есть <b>" + c.owned + "</b></span>" +
        "<span>занято <b>" + (c.committed || 0) + "</b></span>" +
        '<span>свободно <b class="' +
          (c.free < 0 ? "bad" : (c.free ? "good" : "")) + '">' + c.free +
          "</b></span>" +
      "</div>" +
      (lines
        ? '<div class="holdwhere">' + lines + "</div>"
        : '<p class="meta">Ни в одной колоде не числится.</p>') +
      (c.listed > c.owned
        ? '<p class="meta">Колодам нужно ' + c.listed + " — не хватает " +
          (c.listed - c.owned) + ".</p>"
        : "") +
      '<p class="meta">' +
        esc((c.set_code || "").toUpperCase()) +
        (c.collector_number ? " #" + esc(c.collector_number) : "") +
        (c.rarity ? " · " + esc(RARITY_WORD[c.rarity] || c.rarity) : "") +
      "</p>" +
    "</div>"
  );
}

function holdTile(c) {
  const money = [];
  if (c.usd != null) money.push(dollars(c.usd));
  if (c.price) money.push(rub(c.price));
  return (
    '<div class="holdcard' + (c.owned ? "" : " ghostly") + '"' +
        ' data-card="' + esc(c.name) + '">' +
      // Плиток на экране под три сотни, и каждая -- полноразмерная картинка.
      // Просить их все разом невежливо и к тому же бесполезно: часть запросов
      // чужой сервер просто сбрасывает. Низкий приоритет и ленивая загрузка
      // растягивают это во времени.
      (c.image_normal || c.image_small
        ? '<img loading="lazy" decoding="async" fetchpriority="low" src="' +
          esc(c.image_normal || c.image_small) +
          '" alt="' + esc(c.ru_name || c.name) + '">'
        : '<span class="holdnoart">' + esc(c.ru_name || c.name) + "</span>") +
      // Имя -- всегда, а не только когда картинки нет вовсе. Картинок на
      // экране под три сотни, они грузятся лениво и с низким приоритетом,
      // поэтому добрая половина плиток какое-то время стоит чёрными
      // прямоугольниками с количеством в углу: что за карта -- не узнать.
      // Имя в alt для этого не годится: его не видно.
      '<span class="holdname">' + esc(c.ru_name || c.name) + "</span>" +
      holdMark(c) +
      holdWhere(c) +
      (money.length
        ? '<span class="holdprice">' + money.join(" · ") + "</span>"
        : "") +
    "</div>"
  );
}

function holdRenderCards() {
  const rows = holdVisible();
  const num = (v) => (v == null ? -1 : v);
  const order = {
    name: (a, b) => a.name.localeCompare(b.name),
    owned: (a, b) => b.owned - a.owned || a.name.localeCompare(b.name),
    free: (a, b) => b.free - a.free || a.name.localeCompare(b.name),
    listed: (a, b) => b.listed - a.listed || a.name.localeCompare(b.name),
    price: (a, b) => b.price - a.price || a.name.localeCompare(b.name),
    usd: (a, b) => num(b.usd) - num(a.usd) || a.name.localeCompare(b.name),
    // Стопка из четырёх копеечных карт может стоить дороже одной дорогой:
    // это другой вопрос, чем «какая карта дороже», и своя сортировка.
    worth: (a, b) => num(b.usd_total) - num(a.usd_total)
      || a.name.localeCompare(b.name),
    rarity: (a, b) => (RARITY_ORDER[b.rarity] || 0) - (RARITY_ORDER[a.rarity] || 0)
      || a.name.localeCompare(b.name),
    set: (a, b) => (a.set_code || "я").localeCompare(b.set_code || "я")
      || Number(a.collector_number || 0) - Number(b.collector_number || 0)
      || a.name.localeCompare(b.name),
  };
  rows.sort(order[holdSort] || order.name);

  const head =
    '<div class="holdrow head">' +
      "<span>карта</span>" +
      '<span class="num" title="Сколько копий у вас на руках">есть</span>' +
      '<span class="num" title="Сколько из них лежит в собранных колодах — ' +
        'другим колодам они не достанутся">занято</span>' +
      '<span class="num" title="Есть минус занято: столько можно положить в ' +
        'новую колоду прямо сейчас">свободно</span>' +
      '<span title="В каких колодах карта числится; выделенные — собранные">' +
        "в колодах</span>" +
      '<span class="num" title="Доллары — из местной базы, рубли — если цену ' +
        'спрашивали у topdeck">цена</span>' +
    "</div>";

  if (!holdShown) holdShown = holdStep();
  const shown = rows.slice(0, holdShown);
  const left = rows.length - shown.length;
  const more = left > 0
    ? '<div class="holdmore">' +
        '<button type="button" class="ghost" data-more="step">Показать ещё ' +
          Math.min(holdStep(), left) + "</button>" +
        '<button type="button" class="ghost" data-more="all">Показать все ' +
          rows.length + "</button>" +
        '<span class="meta">осталось ' + left + "</span>" +
      "</div>"
    : "";

  // Сколько показано и из чего выбрано -- всегда, а не только под отбором.
  // Числа в учёте расходятся легко: на руках 87 назв., а строк 334, и разницу
  // надо называть вслух, а не оставлять человеку сводить её самому.
  const all = holdData.cards || [];
  const mine = all.filter((c) => c.owned > 0).length;
  const empty = !mine && holdOnly === "mine"
    ? '<p class="meta">В коллекции пока нет карт. Добавьте список во вкладке «Список текстом» или отсканируйте карты.</p>'
    : '<p class="meta">Ничего не подходит под фильтр.</p>';
  const strangers = all.length - mine;
  const scope = holdOnly === "mine" ? "из " + mine + " на руках"
    : holdOnly === "all" ? "из " + all.length + " в таблице"
    : "из " + all.length;
  $("#coll-found").innerHTML =
    "показано <b>" + shown.length + "</b> " + scope +
    (holdFiltersOn() ? " · под отбор подходит " + rows.length : "") +
    (holdOnly === "mine" && strangers
      ? ' · <button type="button" class="linkish" data-only="all">' +
        "ещё " + strangers + " назв. нужны колодам, но их нет</button>"
      : "") +
    (holdOnly !== "mine"
      ? ' · <button type="button" class="linkish" data-only="mine">' +
        "только мои</button>"
      : "");
  $("#coll-filters-toggle").classList.toggle("on", holdFiltersOn());
  // Строка столбцов прилипает под счётчик, а его высота зависит от ширины
  // экрана: на телефоне он переносится в две строки.
  document.documentElement.style.setProperty(
    "--collcount-h",
    Math.round($("#coll-found").getBoundingClientRect().height) + "px");

  if (holdView === "tiles") {
    $("#coll-list").innerHTML =
      '<div class="holdcards">' + shown.map(holdTile).join("") + "</div>" +
      (shown.length ? "" : empty) + more;
    return;
  }

  $("#coll-list").innerHTML = head + (shown.map((c) => {
    const freeClass = c.free < 0 ? " short" : (c.free > 0 ? " spare" : "");
    // Подписи столбцов нужны не только шапке: на узком экране строка
    // разворачивается в карточку, и тогда подпись встаёт рядом со значением.
    return '<div class="holdrow" data-card="' + esc(c.name) + '"' +
        (c.image_normal ? ' data-preview="' + esc(c.image_normal) + '"' : "") + ">" +
      '<span class="nm">' +
        (c.image_small
          ? '<img class="holdmini" loading="lazy" src="' + esc(c.image_small) +
            '" alt="">'
          : "") +
        "<span>" + esc(c.ru_name || c.name) +
        (c.set_code
          ? ' <span class="meta">' + esc(c.set_code.toUpperCase()) + "</span>"
          : "") + "</span></span>" +
      '<span class="num" data-label="есть">' + c.owned + "</span>" +
      '<span class="num" data-label="занято">' + (c.committed || "") + "</span>" +
      '<span class="num' + freeClass + '" data-label="свободно">' + c.free +
        "</span>" +
      '<span data-label="в колодах">' + holdDeckChips(c) + "</span>" +
      '<span class="num" data-label="цена">' +
        (c.usd != null ? dollars(c.usd) : "") +
        (c.price ? '<span class="rubprice">' + rub(c.price) + "</span>" : "") +
        "</span>" +
    "</div>";
  }).join("") || empty) + more;
}

/* -------------------------------------------------------------- по колодам */

function holdRenderDecks() {
  const decks = (holdData.decks || []).slice()
    .sort((a, b) => (b.assembled ? 1 : 0) - (a.assembled ? 1 : 0)
      || a.missing - b.missing || a.name.localeCompare(b.name));

  $("#coll-decks").innerHTML = decks.map((d) =>
    '<div class="deckcard">' +
      '<div class="head">' +
        "<b>" + esc(d.name) + "</b>" +
        '<span class="meta">' + esc(d.format || "") + " · " + d.copies +
          " шт. / " + d.distinct + " назв.</span>" +
        (d.ready
          ? '<span class="chip ok">хватает на сборку</span>'
          : '<span class="chip">не хватает ' + d.missing + " шт." +
            (d.missing_rub ? " — " + rub(d.missing_rub) : "") + "</span>") +
        '<span class="grow-right"></span>' +
        '<label class="builtbox" title="Собрана — её карты заняты и другим ' +
          'колодам не достанутся">' +
          '<input type="checkbox" data-built="' + esc(d.id) + '"' +
          (d.assembled ? " checked" : "") + "> собрана</label>" +
        '<button type="button" class="ghost tiny" data-open="' + esc(d.id) +
          '">открыть</button>' +
        (d.missing
          ? '<button type="button" class="ghost tiny" data-hunt="' + esc(d.id) +
            '">недостающее в охоту</button>'
          : "") +
      "</div>" +
      (d.short && d.short.length
        ? '<div class="short">' + d.short.slice(0, 12).map((s) =>
            "<div>не хватает <b>" + s.lack + "</b> × " + esc(s.name) +
            (s.price ? " · " + rub(s.price * s.lack) : "") + "</div>").join("") +
          (d.short.length > 12
            ? '<div class="meta">…и ещё ' + (d.short.length - 12) + "</div>"
            : "") +
          "</div>"
        : "") +
    "</div>").join("") ||
    '<p class="meta">Колод пока нет — они создаются в билдере.</p>';
}

/* ---------------------------------------------------------- несоответствия */

function holdRenderConflicts() {
  const rows = holdData.conflicts || [];
  $("#coll-conflicts").innerHTML = rows.length
    ? '<p class="meta">Собранные колоды претендуют на карты, которых столько ' +
      "нет. Либо одна из колод собрана только на бумаге, либо коллекция " +
      "неполная.</p>" +
      rows.map((c) =>
        '<div class="conflict"><b>' + esc(c.name) + "</b> — " +
          (c.owned
            ? "в собранных колодах " + c.committed + " шт., а есть " + c.owned
            : "в собранных колодах " + c.committed + " шт., а в коллекции нет вовсе") +
          "<div>" + c.decks.map((d) =>
            '<span class="deckchip built" data-open="' + esc(d.deck_id) + '">' +
            esc(d.deck) + " <b>" + d.quantity + "</b></span>").join("") +
          "</div>" +
        "</div>").join("")
    : (holdData.decks || []).some((deck) => deck.assembled)
      ? '<p class="good">Несоответствий нет: собранные колоды укладываются в коллекцию.</p>'
      : '<p class="meta">Пока ни одна колода не отмечена как собранная.</p>';
}

/* ------------------------------------------------------------- управление */

$("#coll-tabs").addEventListener("click", (ev) => {
  const tab = ev.target.closest("[data-coll]");
  if (!tab) return;
  const name = tab.dataset.coll;
  $$("#coll-tabs .subtab").forEach((t) =>
    t.classList.toggle("active", t === tab));
  ["cards", "decks", "buy", "conflicts", "text"].forEach((key) => {
    $("#coll-" + key).hidden = key !== name;
  });
  // Список покупок считается по запросу: он перебирает все колоды, и делать
  // это при каждом открытии «Коллекции» незачем.
  if (name === "buy" && typeof buyLoad === "function" && !buyData) buyLoad();
});

$("#coll-refresh").addEventListener("click", holdLoad);

/* Выключатель живёт внутри перерисовываемой сводки, поэтому слушаем панель
   целиком, а не сам флажок. */
$("#coll-worth").addEventListener("change", async (ev) => {
  if (ev.target.id !== "coll-watch") return;
  const on = ev.target.checked;
  try {
    holdWatch = await post("/api/prices/auto", { on: on });
    holdWatchWatching(on);
    holdRenderWorth();
    toast(on
      ? "Цены будут дополняться понемногу — первый запрос через полминуты"
      : "Дополнение цен выключено");
  } catch (e) {
    toast(e.message, true);
    ev.target.checked = !on;
  }
});
$("#coll-filter").addEventListener("input", debounce(holdRenderFromTop, 200));

function holdSetOnly(value) {
  holdOnly = value;
  store.set("coll.only", holdOnly);
  $("#coll-only").value = holdOnly;
  holdRenderFromTop();
}

$("#coll-only").addEventListener("change", (ev) => holdSetOnly(ev.target.value));
$("#coll-sort").addEventListener("change", (ev) => {
  holdSort = ev.target.value;
  store.set("coll.sort", holdSort);
  holdRenderFromTop();
});

/* «Ещё» и «все» живут внутри перерисовываемого списка, переключатели охвата --
   внутри строки счётчика, поэтому слушаются их хозяева, а не они сами. */
$("#coll-list").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-more]");
  if (!btn) return;
  const rows = holdVisible().length;
  holdShown = btn.dataset.more === "all" ? rows : holdShown + holdStep();
  holdRenderCards();
  // Нажатая кнопка уезжает вниз вместе с новыми карточками, и место, где
  // человек читал, остаётся на экране само собой -- доращиваем снизу.
});

$("#coll-found").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-only]");
  if (btn) holdSetOnly(btn.dataset.only);
});

/* «Наверх» -- только когда до верха действительно далеко, и только на учёте:
   на остальных вкладках списки короче экрана-двух. */
const holdTopBtn = $("#coll-top");
if (holdTopBtn) {
  holdTopBtn.addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  window.addEventListener("scroll", () => {
    const here = $("#panel-collection").classList.contains("active");
    holdTopBtn.hidden = !here || window.scrollY < 1200;
  }, { passive: true });
}

/* Вид -- вопрос задачи, а не вкуса: плитками ищут карту глазами, строками
   считают числа. Поэтому оба, и выбор запоминается. */
function holdSetView(view) {
  holdView = view;
  store.set("coll.view", view);
  $$("#coll-view button").forEach((b) =>
    b.classList.toggle("on", b.dataset.view === view));
  if (holdData) holdRenderFromTop();
}

$("#coll-view").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-view]");
  if (btn) holdSetView(btn.dataset.view);
});

/* Подробность разворачивается наведением -- это делают стили. Пальцем навести
   нельзя, поэтому по нажатию на счётчик она открывается и закрывается. */
$("#coll-list").addEventListener("click", (ev) => {
  const mark = ev.target.closest(".holdmark");
  if (mark) {
    const card = mark.closest(".holdcard");
    const was = card.classList.contains("open");
    $$("#coll-list .holdcard.open").forEach((c) => c.classList.remove("open"));
    card.classList.toggle("open", !was);
    ev.stopPropagation();
    return;
  }
  // Нажатие по самой карте открывает её так же, как в поиске.
  const tile = ev.target.closest("#coll-list [data-card]");
  if (tile && typeof openCardByName === "function") {
    openCardByName(tile.dataset.card);
  }
});

/* --------------------------------------------------------------- отбор */

/* Кнопка зовёт сюда ту же панель, что и в поиске: она одна на программу и
   физически переезжает в ту вкладку, где её позвали. */
$("#coll-filters-toggle").addEventListener("click", (ev) => {
  const panel = $("#filters-panel");
  const mine = $("#coll-filters-host").contains(panel);
  if (!mine && typeof moveFilterPanel === "function") {
    moveFilterPanel("collection");
  }
  panel.hidden = mine ? !panel.hidden : false;
  ev.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
});

/* Запрос можно и написать руками -- язык тот же, что в поиске. */
$("#coll-q").addEventListener("input", debounce(() => {
  holdApplyQuery($("#coll-q").value);
}, 300));
$("#coll-q").addEventListener("keydown", (ev) => {
  if (ev.key !== "Enter") return;
  ev.preventDefault();
  holdApplyQuery($("#coll-q").value);
});

/* Выгрузка. Список текстом -- ровно в том виде, в каком коллекция вводится:
   его можно вернуть обратно без правки. CSV -- для таблицы, там ещё и цены. */
async function holdExport(kind) {
  try {
    const r = await api("/api/collection/export?kind=" + kind);
    if (kind === "csv") {
      const blob = new Blob(["\ufeff" + r.text],
                            { type: "text/csv;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "коллекция.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      toast("Выгружено: " + r.cards + " назв., " + r.copies + " шт.");
      return;
    }
    await copyText(r.text);
    toast("Скопировано: " + r.cards + " назв., " + r.copies + " шт.");
  } catch (e) {
    toast(e.message, true);
  }
}

$("#coll-copy").addEventListener("click", () => holdExport("text"));
$("#coll-csv").addEventListener("click", () => holdExport("csv"));
holdSetView(holdView);
if ($("#coll-only")) $("#coll-only").value = holdOnly;
if ($("#coll-q")) $("#coll-q").value = holdQuery;

/* Одна обработка на все три вкладки: имена кнопок совпадают нарочно -- «эта
   колода» значит одно и то же, откуда бы на неё ни нажали. */
document.addEventListener("click", async (ev) => {
  const open = ev.target.closest("#panel-collection [data-open]");
  if (open) {
    showTab("builder");
    if (typeof bdOpen === "function") bdOpen(open.dataset.open);
    return;
  }

  const hunt = ev.target.closest("#panel-collection [data-hunt]");
  if (hunt) {
    const deck = (holdData.decks || []).find((d) => d.id === hunt.dataset.hunt);
    if (!deck || !deck.short) return;
    huntTake(deck.short.map((s) => ({ name: s.name, quantity: s.lack })),
             "Перенос нехватки из колоды «" + deck.name + "».", true);
    showTab("hunt");
    toast("В охоту: " + deck.short.length + " назв.");
    return;
  }

  const built = ev.target.closest("#panel-collection [data-built]");
  if (built) {
    try {
      await api("/api/decks/" + built.dataset.built, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ assembled: built.checked }),
      });
      await holdLoad();
      toast(built.checked
        ? "Колода отмечена собранной: её карты заняты"
        : "Колода снова на бумаге: её карты свободны");
    } catch (e) {
      toast(e.message, true);
      built.checked = !built.checked;
    }
  }
});

/* ------------------------------------------------- перенос на другое место

   Программа локальная, и данные лежат на том компьютере, где её запустили.
   Второй компьютер, ноутбук в поездке, переезд на новую машину -- и всё
   набирается заново. Копировать user.sqlite можно, но это «всё или ничего»:
   он затирает и заказы, и историю цен той стороны.

   Поэтому файл переноса: коллекция по печатям, колоды со всем их устройством
   и избранное папками. На той стороне человек выбирает, добавить к своему или
   заменить своё -- и перед записью снимается снимок, как и у любой правки. */

function transferSave() {
  // Отдаёт сервер, с именем и датой в заголовке: браузер просто сохраняет.
  window.location.href = "/api/transfer/export";
  toast("Файл переноса сохраняется");
}

async function transferLoad(file) {
  if (!file) return;
  const text = await file.text();
  const replace = confirm(
    "Заменить своё принесённым?\n\n" +
    "ОК — заменить: колоды с теми же именами и вся коллекция станут такими, " +
    "как в файле.\n" +
    "Отмена — добавить: коллекция сложится, новые колоды добавятся, свои " +
    "останутся нетронутыми.");
  try {
    const r = await post("/api/transfer/import",
                         { text: text, mode: replace ? "replace" : "merge" });
    const d = r.decks || {};
    toast("Перенесено: карт в коллекции " + (r.collection || {}).rows +
          ", колод " + ((d.added || 0) + (d.replaced || 0)) +
          (d.skipped ? " (пропущено своих: " + d.skipped + ")" : ""));
    if (typeof holdLoad === "function") holdLoad();
    if (typeof bdLoadDecks === "function") bdLoadDecks();
    if (typeof favLoad === "function") favLoad();
    refreshStatus();
  } catch (e) {
    toast("Перенос не вышел: " + e.message, true);
  }
}

/* Кнопки стоят в двух местах -- в «Коллекции» и в билдере, -- но делают одно
   и то же и живут одним кодом: два обработчика на одно действие разъезжаются
   при первой же правке. */
for (const id of ["#transfer-save", "#transfer-save-bd"]) {
  const button = $(id);
  if (button) button.addEventListener("click", transferSave);
}
for (const id of ["#transfer-load", "#transfer-load-bd"]) {
  const input = $(id);
  if (!input) continue;
  input.addEventListener("change", (ev) => {
    const file = ev.target.files && ev.target.files[0];
    transferLoad(file);
    // Сбрасываем выбор: иначе тот же файл второй раз не выберется.
    ev.target.value = "";
  });
}
