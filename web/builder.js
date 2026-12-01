"use strict";

/* The deck builder.

   What makes it worth building rather than using Archidekt: it shows what the
   deck costs **in roubles on topdeck**, per card and in total, plus what you
   are still short. Nothing else does that for the Russian market.

   Prices are cached with a timestamp and refreshed only when asked -- every
   topdeck query is a deliberate 1.5s request, so a 100-card deck is about
   twenty seconds and must never happen silently on every edit.

   Loaded after app.js; uses its helpers. */

const BD_FORMATS = ["commander", "modern", "pioneer", "legacy", "vintage",
                    "standard", "pauper", "premodern", "brawl", "duel"];
const BD_SECTION_TITLES = {
  commander: "Командир", main: "Основная колода", side: "Сайдборд", maybe: "Под вопросом",
};

let bdDecks = [];
let bdDeck = null;

const rubShort = (n) => Number(n || 0).toLocaleString("ru") + " ₽";

/* ------------------------------------------------------------- deck list */

/* Список колод: поиск, порядок и группы.

   Ветки одного замысла -- это не разные колоды, и в общем списке они мешают:
   четыре строки «turbo fog», «turbo fog 2», «turbo fog (вариант)» выглядят как
   четыре разные колоды, хотя это одна. Поэтому колоды одного семейства
   сворачиваются в группу, а внутри неё лежат исполнения. Свёрнутость помнится
   между заходами -- иначе каждый раз пришлось бы закрывать заново. */

const BD_SORTS = {
  recent: null,                                   // порядок сервера: недавние
  name: (a, b) => a.name.localeCompare(b.name),
  size: (a, b) => b.cards - a.cards || a.name.localeCompare(b.name),
  format: (a, b) => (a.format || "").localeCompare(b.format || "")
    || a.name.localeCompare(b.name),
};

function bdCollapsed() {
  const saved = store.get("bdFamiliesClosed", []);
  return new Set(Array.isArray(saved) ? saved : []);
}

function bdDeckRow(deck, inGroup) {
  return '<div class="bddeck' + (bdDeck && deck.id === bdDeck.id ? " on" : "") +
    (inGroup ? " ingroup" : "") + '" data-id="' + esc(deck.id) + '">' +
    '<span class="nm">' + esc(deck.name) +
      (deck.assembled ? ' <span class="builtdot" title="колода собрана">●</span>' : "") +
    "</span>" +
    '<span class="fmt">' + esc(deck.format || "") + " · " + deck.cards + "</span>" +
  "</div>";
}

function bdRenderDeckList() {
  const needle = (($("#bd-decksearch") || {}).value || "").trim().toLowerCase();
  const sort = (($("#bd-decksort") || {}).value) || "recent";
  const closed = bdCollapsed();

  let decks = bdDecks.slice();
  if (needle) {
    decks = decks.filter((d) =>
      d.name.toLowerCase().indexOf(needle) >= 0 ||
      (d.family || "").toLowerCase().indexOf(needle) >= 0 ||
      (d.format || "").toLowerCase().indexOf(needle) >= 0);
  }
  if (BD_SORTS[sort]) decks.sort(BD_SORTS[sort]);

  // Семейство из двух и более исполнений становится группой; одиночки идут
  // строкой, как и раньше -- заворачивать одну колоду в папку незачем.
  const families = {};
  decks.forEach((d) => {
    const key = (d.family || "").trim();
    if (key) (families[key] = families[key] || []).push(d);
  });

  const html = [];
  const used = new Set();
  decks.forEach((deck) => {
    if (used.has(deck.id)) return;
    const key = (deck.family || "").trim();
    const group = key ? families[key] : null;
    if (!group || group.length < 2) {
      used.add(deck.id);
      html.push(bdDeckRow(deck, false));
      return;
    }
    group.forEach((d) => used.add(d.id));
    const shut = closed.has(key);
    const mine = bdDeck && group.some((d) => d.id === bdDeck.id);
    html.push(
      '<div class="bdfamily' + (shut ? " shut" : "") + '" data-family="' +
        esc(key) + '">' +
        '<div class="fhead"><span class="arrow">' + (shut ? "▸" : "▾") + "</span>" +
          "<b>" + esc(key) + "</b>" +
          '<span class="fmt">' + group.length + " исп." + (mine ? " · тут" : "") +
          "</span>" +
          // Вопросы ко всей группе -- спеки, руки, покупки на всех -- живут в
          // «Версиях», и попадать туда надо отсюда: семейство человек видит
          // здесь, а не на другой вкладке.
          '<button type="button" class="ghost tiny" data-famopen="' + esc(key) +
            '" title="Вся группа: спеки рядом, руки рядом, что докупить">' +
            "группа</button>" +
        "</div>" +
        (shut ? "" : group.map((d) => bdDeckRow(d, true)).join("")) +
      "</div>");
  });

  $("#bd-decks").innerHTML = html.join("") ||
    '<p class="meta">' + (needle ? "ничего не нашлось" : "пока нет колод") + "</p>";
}

$("#bd-decksearch").addEventListener("input", debounce(bdRenderDeckList, 150));
$("#bd-decksort").addEventListener("change", () => {
  store.set("bdDeckSort", $("#bd-decksort").value);
  bdRenderDeckList();
});
(function bdRestoreDeckSort() {
  const saved = store.get("bdDeckSort", "");
  if (saved) $("#bd-decksort").value = saved;
})();

async function bdLoadDecks() {
  try {
    const r = await api("/api/decks");
    bdDecks = r.decks || [];
    bdRenderDeckList();
    if (!bdDecks.length) {
      bdDeck = null;
      $("#bd-editor").hidden = true;
      bdShowEmpty();
    }
  } catch (e) { /* the panel stays empty */ }
}

/* Пустой экран билдера говорит разное в двух разных положениях: когда колод
   нет вовсе и когда колода просто не открыта. Раньше он говорил «создайте
   колоду в списке колод» в обоих -- в том числе сразу после удаления одной
   из девяти, и это читалось как «у вас ничего нет». */
function bdShowEmpty() {
  const box = $("#bd-empty-text");
  if (box) {
    box.textContent = bdDecks.length
      ? "Выберите колоду в списке — или заведите новую там же."
      : "Создайте колоду в списке колод — или влейте готовую по ссылке на " +
        "вкладке «Импорт колоды», а потом перенесите её сюда.";
  }
  $("#bd-empty").hidden = false;
}

let bdOpenRequest = 0;
async function bdOpen(deckId, track = true) {
  const ticket = ++bdOpenRequest;
  try {
    const r = await api("/api/decks/" + deckId);
    if (ticket !== bdOpenRequest) return;
    bdShow(r.deck);
    if (track && $("#panel-builder").classList.contains("active")) {
      appSetRoute("builder", "deck", r.deck.id);
    }
    return r.deck;
  } catch (e) {
    if (ticket === bdOpenRequest) toast(e.message, true);
  }
}

/* -------------------------------------------------------------- rendering */

/* Панели, которые считают что-то про колоду, живут дольше одного показа.

   Панель форматов раскрыта прямо в странице, предложка и комбо держат ответ в
   памяти, чтобы не спрашивать дважды, а голдфишинг -- сданную руку. Всё это
   привязано к колоде, и когда колода меняется, оно обязано смениться вместе с
   ней. Иначе выходит то, что и вышло: открыл «Форматы и доработку», выбрал в
   списке другую колоду -- а разбор остался от прежней и молчит об этом.

   Колода меняется не только мышью по списку: её меняет ответвление варианта,
   восстановление версии, применение модуля. Поэтому правило одно и живёт
   здесь, в единственном месте, через которое колода попадает на экран. */
function bdFollowDeck() {
  [
    typeof fmtFollowDeck === "function" ? fmtFollowDeck : null,
    typeof recFollowDeck === "function" ? recFollowDeck : null,
    typeof cbFollowDeck === "function" ? cbFollowDeck : null,
    typeof gfFollowDeck === "function" ? gfFollowDeck : null,
    typeof mbFollowDeck === "function" ? mbFollowDeck : null,
    typeof anFollowDeck === "function" ? anFollowDeck : null,
    typeof gapFollowDeck === "function" ? gapFollowDeck : null,
  ].forEach((follow) => { if (follow) follow(); });
}

/* Панели разбора делят один слот.

   Раньше каждая закрывала только себя, и они копились стопкой: нажал «Разбор
   колоды» -- видимо ничего не произошло, потому что панель открылась на три
   тысячи пикселей ниже, а страница осталась на месте. Человек жмёт ещё раз,
   ещё -- и получает простыню в семь с половиной тысяч пикселей, в которой не
   найти, что он открывал.

   Поэтому слот один: открытие новой закрывает прежнюю, кнопка подсвечивается,
   и страница прокручивается к заголовку. */
const BD_PANELS = {
  "#bd-formats": "formats",
  "#bd-manabase": "manabase",
  "#bd-analysis": "analysis",
  "#bd-gaps": "gaps",
};

function bdShowPanel(id) {
  Object.keys(BD_PANELS).forEach((other) => {
    const box = $(other);
    if (box && other !== id) box.hidden = true;
  });
  const panel = $(id);
  if (!panel) return null;
  panel.hidden = false;
  bdMarkPanelButtons();
  // Прокрутка после отрисовки: до неё у панели нулевая высота, и браузер
  // уводит не туда.
  requestAnimationFrame(() => {
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  return panel;
}

function bdHidePanel(id) {
  const panel = $(id);
  if (panel) panel.hidden = true;
  bdMarkPanelButtons();
}

/* Подсветка кнопки открытой панели: без неё нажатие выглядит как «ничего не
   произошло», даже когда панель честно открылась. */
function bdMarkPanelButtons() {
  Object.keys(BD_PANELS).forEach((id) => {
    const box = $(id);
    const btn = $('#bd-actions [data-act="' + BD_PANELS[id] + '"]');
    if (btn) btn.classList.toggle("on", !!(box && !box.hidden));
  });
}

/* Слепок состава: по нему видно, что колода не просто перерисовалась, а
   изменилась. Формат сюда же -- от него зависит весь разбор. */
function bdStampOf(deck) {
  return (deck.format || "") + "|" + (deck.cards || [])
    .map((c) => c.id + ":" + c.quantity + ":" + c.section).join(",");
}

let bdStamp = "";

/* Колода та же, но состав изменился: добавили карту, убрали копию, перенесли
   в сайдборд. Открытый разбор и открытое окно комбо обязаны это учесть -- иначе
   «мешает 4 копии» висит на карте, которой в колоде уже нет. Оба пересчёта
   идут по локальной базе и стоят миллисекунды. */
let bdFollowTimer = null;

function bdFollowChange() {
  // Одна правка колоды -- это часто несколько запросов подряд: замена карты
  // это «положить новую» плюс «убрать старую», а перенос десятка отмеченных --
  // десять. Пересчитывать разбор после каждого незачем: ждём, пока всё
  // уляжется.
  clearTimeout(bdFollowTimer);
  bdFollowTimer = setTimeout(() => {
    if (typeof fmtRefresh === "function") fmtRefresh();
    if (typeof cbRefresh === "function") cbRefresh();
    if (typeof mbRefresh === "function") mbRefresh();
  }, 150);
}

function bdShow(deck) {
  const switched = !bdDeck || bdDeck.id !== deck.id;
  const stamp = bdStampOf(deck);
  const changed = !switched && stamp !== bdStamp;
  bdStamp = stamp;
  bdDeck = deck;
  $("#bd-editor").hidden = false;
  $("#bd-empty").hidden = true;

  $("#bd-name").value = deck.name;
  $("#bd-format").innerHTML = BD_FORMATS
    .map((f) => '<option value="' + f + '"' +
      (f === deck.format ? " selected" : "") + ">" + f + "</option>").join("");

  /* Два числа считали разные множества и спорили на глазах: «60 карт · 75
     не хватает» -- при том что в колоде шестьдесят. Первое было про
     основную колоду, второе -- про все разделы сразу, вместе с сайдбордом и
     «под вопросом». Теперь сказано, что входит в каждое. */
  const playable = deck.stats ? deck.stats.copies : 0;
  const bySection = { side: 0, maybe: 0 };
  for (const card of deck.cards || []) {
    if (bySection[card.section] != null) bySection[card.section] += card.quantity || 0;
  }
  const extras = [];
  if (bySection.side) extras.push(bySection.side + " в сайдборде");
  if (bySection.maybe) extras.push(bySection.maybe + " под вопросом");
  const total = playable + bySection.side + bySection.maybe;
  $("#bd-count").textContent =
    playable + " карт в основной" +
    (extras.length ? " · " + extras.join(", ") : "") +
    (deck.missing_copies
      ? " · не хватает " + deck.missing_copies + " из " + total +
        (extras.length ? " шт. во всех разделах" : " шт.")
      : " · всё есть на руках");

  bdRenderPriceStatus();
  // Suggestions live in recommend.js, which loads after this file.
  if (typeof recSuggestHint === "function") recSuggestHint();
  bdRenderStats();
  bdRenderProblems();
  bdRenderCards();
  bdRenderVersions();
  bdRenderDeckList();
  if (switched) bdFollowDeck();
  else if (changed) bdFollowChange();
}

function bdRenderPriceStatus() {
  const deck = bdDeck;
  const total = deck.cards.length;
  const known = deck.priced_cards;
  const newest = deck.cards
    .map((c) => c.rub && c.rub.checked_at)
    .filter(Boolean)
    .sort()
    .pop();
  const bits = ["цены известны для " + known + " из " + total];
  if (deck.total_rub) bits.push("колода ≈ " + rubShort(deck.total_rub));
  if (deck.missing_rub) bits.push("докупить ≈ " + rubShort(deck.missing_rub));
  if (newest) bits.push("проверено " + newest.slice(0, 16));
  $("#bd-pricestat").textContent = bits.join(" · ");
}

function bdRenderStats() {
  const s = bdDeck.stats || {};
  const curve = s.curve || {};
  const max = Math.max(1, ...Object.values(curve));
  const curveHtml = [0, 1, 2, 3, 4, 5, 6, 7].map((mv) => {
    const n = curve[mv] || 0;
    return '<div class="bar" style="height:' + Math.round((n / max) * 100) + '%">' +
      (n ? "<span>" + n + "</span>" : "") +
      "<em>" + (mv === 7 ? "7+" : mv) + "</em></div>";
  }).join("");

  const colorTotal = Object.values(s.colors || {}).reduce((a, b) => a + b, 0) || 1;
  const colorBar = Object.keys(COLOR_HEX)
    .filter((ch) => (s.colors || {})[ch])
    .map((ch) => '<div style="width:' + ((s.colors[ch] / colorTotal) * 100).toFixed(1) +
      "%;background:" + COLOR_HEX[ch] + '"></div>').join("");

  const colors = Object.entries(s.colors || {})
    .map(([color, count]) => color + " " + count).join(" · ");
  const priced = Number(bdDeck.priced_cards || 0) > 0;

  $("#bd-stats").innerHTML = '<div class="statgrid">' +
    '<div class="statbox"><h4>Кривая маны (без земель)</h4><div class="curve">' +
      curveHtml + "</div></div>" +
    '<div class="statbox"><h4>Земель</h4><div class="statbig">' + (s.lands || 0) +
      '</div><div class="meta">средняя МС ' + (s.avg_mv == null ? "—" : s.avg_mv) +
      "</div></div>" +
    '<div class="statbox"><h4>Цвета</h4><div class="colorbar">' + colorBar +
      '</div><div class="colorlegend">' + esc(colors || "—") + "</div></div>" +
    '<div class="statbox"><h4>Цена на topdeck</h4><div class="statbig">' +
      (priced ? rubShort(bdDeck.total_rub) : "—") +
      '</div><div class="meta">' + (priced ? "оценка по известным ценам" : "цен пока нет") +
      (bdDeck.missing_rub ? " · докупить ≈ " + rubShort(bdDeck.missing_rub) : "") +
      "</div></div>" +
    '<div class="statbox"><h4>Оценка Scryfall</h4><div class="statbig">' +
      dollars(bdDeck.total_usd) + '</div><div class="meta">мировая, для сверки</div></div>' +
  "</div>";
}

function bdRenderProblems() {
  const problems = bdDeck.problems || [];
  if (!problems.length) {
    $("#bd-problems").innerHTML =
      '<div class="problems"><span class="ok">Правила формата соблюдены</span></div>';
    return;
  }
  const errors = problems.filter((p) => p.level === "error");
  const warns = problems.filter((p) => p.level !== "error");
  $("#bd-problems").innerHTML = '<div class="problems">' +
    errors.concat(warns).slice(0, 40).map((p) =>
      '<div class="problem ' + p.level + '">' + esc(p.text) + "</div>").join("") +
    (problems.length > 40
      ? '<div class="meta">…и ещё ' + (problems.length - 40) + "</div>" : "") +
    "</div>";
}

/* Командир назначается прямо у карты, которая уже в колоде.

   Раньше единственным способом было удалить карту и добавить заново, выбрав
   «в командиры» в выпадашке добавления, — то есть никак, если не знать этого
   заранее. Корона стоит у каждой карты, когда формат командирский. */
/* Где лежит карта: основная, сайдборд, «возможно». Раньше это меняли только
   выпадашкой при добавлении -- то есть карту приходилось удалять и заводить
   заново. А откладывать карту дальше сайдборда, в «возможно», надо ровно
   тогда, когда её уже не хочется видеть в списке: это и есть черновик мыслей о
   колоде, и путь к нему должен быть в один щелчок. */

/* Было «М», «С», «?» -- английские Main и Side, переписанные кириллицей,
   и вопросительный знак без подписи. Подпись была только в title, а на
   телефоне наведения нет. Три коротких слова читаются сразу. */
const BD_SECT_SHORT = { main: "осн", side: "сайд", maybe: "под?" };
const BD_SECT_WHY = {
  main: "основная колода",
  side: "сайдборд",
  maybe: "под вопросом — отложено из колоды",
};

function bdSectionSwitch(card) {
  return '<span class="sect">' +
    ["main", "side", "maybe"].map((s) =>
      '<button data-sect="' + s + '"' +
        (card.section === s ? ' class="on"' : "") +
        ' title="' + esc(BD_SECT_WHY[s]) + '"' +
        ' aria-label="' + esc(BD_SECT_WHY[s]) + '">' + BD_SECT_SHORT[s] +
        "</button>")
      .join("") +
  "</span>";
}

/* Отмеченные карты: убрать десяток по одной -- это десять подтверждений. */
let bdChosen = new Set();

function bdRenderBulk() {
  const box = $("#bd-bulk");
  box.hidden = bdChosen.size === 0;
  if (box.hidden) return;
  box.innerHTML =
    "<b>отмечено: " + bdChosen.size + "</b>" +
    '<button class="ghost" data-bulk="main">в основную</button>' +
    '<button class="ghost" data-bulk="side">в сайдборд</button>' +
    '<button class="ghost" data-bulk="maybe">в «возможно»</button>' +
    '<button class="ghost" data-bulk="delete">убрать из колоды</button>' +
    '<button class="ghost" data-bulk="clear">снять отметки</button>';
}

async function bdBulkAct(action) {
  if (!bdDeck || !bdChosen.size) return;
  const ids = Array.from(bdChosen);
  try {
    for (const id of ids) {
      if (action === "delete") {
        await api("/api/decks/" + bdDeck.id + "/cards/" + id, { method: "DELETE" });
      } else {
        await api("/api/decks/" + bdDeck.id + "/cards/" + id,
          bdBody("PATCH", { section: action }));
      }
    }
    bdChosen = new Set();
    const r = await api("/api/decks/" + bdDeck.id);
    if (r.deck) bdShow(r.deck);
    await bdLoadDecks();
    toast(action === "delete"
      ? "Убрано карт: " + ids.length
      : "Перенесено в «" + (BD_SECTION_TITLES[action] || action) + "»: " + ids.length);
  } catch (e) {
    toast(e.message, true);
  }
}

$("#bd-bulk").addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-bulk]");
  if (!btn) return;
  if (btn.dataset.bulk === "clear") {
    bdChosen = new Set();
    bdRenderCards();
    bdRenderBulk();
    return;
  }
  bdBulkAct(btn.dataset.bulk);
});

/* Что можно сделать с картой -- в одном месте и из любого вида.

   Количество меняется прямо в меню и не закрывает его: убрать три копии из
   четырёх -- три нажатия подряд, а не три открытия меню. Остальное -- разовое,
   и после него меню закрывается. */

async function bdSetQuantity(card, next) {
  if (!bdDeck) return null;
  try {
    if (next < 1) {
      await api("/api/decks/" + bdDeck.id + "/cards/" + card.id, { method: "DELETE" });
    } else {
      await api("/api/decks/" + bdDeck.id + "/cards/" + card.id,
        bdBody("PATCH", { quantity: next }));
    }
    const r = await api("/api/decks/" + bdDeck.id);
    if (r.deck) bdShow(r.deck);
    await bdLoadDecks();
  } catch (e) {
    toast(e.message, true);
    return null;
  }
  return next < 1 ? null : next;
}

/* Настоящее имя карты, а не то, как её записали в колоде.

   В колоде имя лежит так, как его когда-то ввели: «Search for Azcanta /
   Azcanta, the Sunken Ruin» с одним слэшем, или только лицевая сторона. Для
   показа это неважно, а вот наружу -- в охоту, в буфер обмена -- должно
   уходить каноническое имя из базы: иначе одна и та же карта то ищется, то
   нет, и в списке охоты появляются два её написания. */
function bdRealName(card) {
  return (card.card && card.card.name) || card.name;
}

function bdCardMenu(card, x, y) {
  const name = (card.card && card.card.ru_name) || card.name;
  const real = bdRealName(card);
  const commander = (bdDeck.format || "") === "commander";
  let count = card.quantity;

  const items = [
    { counter: {
        value: count,
        label: "шт. в колоде",
        on: async (step) => {
          count = await bdSetQuantity(card, count + step);
          return count;
        },
      } },
    "-",
    { label: "В основную колоду", checked: card.section === "main",
      disabled: card.section === "main",
      on: () => bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
        bdBody("PATCH", { section: "main" }), "В основную: " + card.name) },
    { label: "В сайдборд", checked: card.section === "side",
      disabled: card.section === "side",
      on: () => bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
        bdBody("PATCH", { section: "side" }), "В сайдборд: " + card.name) },
    { label: "В «возможно»", hint: "отложить, не выбрасывая",
      checked: card.section === "maybe", disabled: card.section === "maybe",
      on: () => bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
        bdBody("PATCH", { section: "maybe" }), "В «возможно»: " + card.name) },
  ];

  if (commander) {
    items.push({
      label: card.section === "commander" ? "Вернуть в колоду" : "Сделать командиром",
      on: () => bdSetCommander(card),
    });
  }

  items.push("-");
  items.push({ label: "Открыть карту", hint: "печати, цены, обе стороны",
               on: () => bdOpenCard(card) });
  items.push({ label: "В охоту", hint: "докупить",
               on: () => {
                 addToHunt(real, Math.max(1, card.missing || card.quantity), card.missing > 0);
                 toast("В охоту: " + real);
               } });
  items.push({ label: "Скопировать имя",
               on: () => copyText(real, "Имя скопировано") });
  items.push("-");
  items.push({ label: "Убрать из колоды", danger: true,
               on: () => bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
                 { method: "DELETE" }, "Убрано: " + card.name) });

  showCardMenu(x, y, esc(name) + ' <span class="meta">' +
    esc(BD_SECTION_TITLES[card.section] || card.section) + "</span>", items);
}

/* Правой кнопкой -- по карте в любом виде. Обычное меню браузера тут не нужно:
   на карточке в нём нет ничего, кроме «сохранить картинку». */
$("#bd-cards").addEventListener("contextmenu", (ev) => {
  if (!bdDeck) return;
  const row = ev.target.closest(".bdrow, .gcard, .stackcard");
  if (!row) return;
  const card = bdDeck.cards.find((c) => c.id === row.dataset.card);
  if (!card) return;
  ev.preventDefault();
  bdCardMenu(card, ev.clientX, ev.clientY);
});

function bdCommanderButton(card) {
  if ((bdDeck.format || "") !== "commander") return "";
  const is = card.section === "commander";
  return '<button class="crown' + (is ? " on" : "") +
    '" data-commander="' + esc(card.id) + '" title="' +
    (is ? "командир колоды — нажмите, чтобы вернуть в колоду"
        : "сделать командиром") + '">' + (is ? "♛" : "♚") + "</button>";
}

function bdCardRow(card, compact) {
  const c = card.card;
  const rub = card.rub;
  const sub = c
    ? [c.ru_name, (c.type_line || "").split("—")[0].trim()].filter(Boolean).join(" · ")
    : "нет в базе";
  return (
    '<div class="bdrow' + (compact ? " compact" : "") + (c ? "" : " unknown") +
      (bdChosen.has(card.id) ? " chosen" : "") +
      '" data-card="' + esc(card.id) + '">' +
      '<input class="pick" type="checkbox" title="отметить для общего действия"' +
        (bdChosen.has(card.id) ? " checked" : "") + ">" +
      '<span class="qty">' +
        '<button data-step="-1" title="меньше">−</button>' +
        "<b>" + card.quantity + "</b>" +
        '<button data-step="1" title="больше">+</button>' +
      "</span>" +
      (c && c.image_small
        ? '<img loading="lazy" src="' + esc(c.image_small) + '" alt=""' +
          (c.image_normal ? ' data-preview="' + esc(c.image_normal) + '"' : "") + ">"
        : "<span></span>") +
      '<span class="nm">' + esc(card.name) +
        '<div class="sub">' + esc(sub) +
          (card.missing ? " · не хватает " + card.missing : "") + "</div></span>" +
      '<input class="cat" type="text" value="' + esc(card.category || "") +
        '" placeholder="категория">' +
      '<span class="rub">' + (rub
        ? "<b>от " + rubShort(rub.min) + "</b>" + wasPrice(rub) +
          "<small>медиана " + rubShort(rub.median) +
          " · " + rub.offers + " предл.</small>"
        : '<small>цена не запрошена</small>') + "</span>" +
      '<span class="usd">' + (card.unit_usd ? dollars(card.unit_usd) : "") + "</span>" +
      bdSectionSwitch(card) +
      bdCommanderButton(card) +
      '<button class="del" title="убрать">×</button>' +
    "</div>"
  );
}

/* ---------------------------------------------------- grouping the list -- */

/* A hundred-card list in one flat column is exactly the thing that was
   unusable. So the list is grouped along whichever axis you are thinking in --
   card type by default, because that is how a decklist is read -- and can be
   shown compactly or as images. */

const BD_TYPE_ORDER = [
  ["Существа", "creature"],
  ["Мироходцы", "planeswalker"],
  ["Мгновенные", "instant"],
  ["Волшебства", "sorcery"],
  ["Артефакты", "artifact"],
  ["Чары", "enchantment"],
  ["Битвы", "battle"],
  ["Земли", "land"],
];

const BD_COLOR_NAMES = {
  W: "Белые", U: "Синие", B: "Чёрные", R: "Красные", G: "Зелёные",
};

/* Keyword groups, in the order a deck cares about them. Categories describe
   what a card is FOR, so Wall of Omens is filed under "добор" -- but a
   defender-tribal deck wants to see it as a Defender, and that is this axis. */
const BD_KEYWORDS = [
  ["Дефендеры", "defender"],
  ["Мгновенная скорость", "flash"],
  ["Полёт", "flying"],
  ["Пробивной", "trample"],
  ["Смертельное касание", "deathtouch"],
  ["Связь с жизнью", "lifelink"],
  ["Бдительность", "vigilance"],
  ["Ускорение", "haste"],
  ["Угроза", "menace"],
  ["Первый удар", "first strike"],
  ["Неразрушимый", "indestructible"],
  ["Защита от порчи", "hexproof"],
];

function bdPrimaryType(card) {
  const line = ((card && card.type_line) || "").toLowerCase();
  // Land last-but-one and creature first: an "Artifact Creature" is a creature,
  // and a "Land Creature" (Dryad Arbor) is filed as a land.
  if (line.includes("land")) return "Земли";
  for (const [label, kind] of BD_TYPE_ORDER) {
    if (kind !== "land" && line.includes(kind)) return label;
  }
  return "Прочее";
}

function bdGroupKey(row, mode) {
  const c = row.card;
  // Карта, которую ещё не раскладывали, лежит под именем своего типа, а не в
  // куче «без категории»: доска категорий с первой минуты выглядит как доска
  // по типам -- и её можно тащить. Одна общая куча выглядела так, будто
  // перетаскивание сломано: тащить было некуда.
  if (mode === "category") return row.category || bdPrimaryType(c);
  if (mode === "type") return bdPrimaryType(c);
  if (mode === "cmc") {
    if (!c) return "неизвестно";
    if ((c.type_line || "").toLowerCase().includes("land")) return "земли";
    const mv = Math.min(7, Math.floor(c.cmc || 0));
    return "МС " + (mv === 7 ? "7+" : mv);
  }
  if (mode === "color") {
    if (!c) return "неизвестно";
    const colors = c.colors || "";
    if (!colors) return "Бесцветные";
    if (colors.length > 1) return "Многоцветные";
    return BD_COLOR_NAMES[colors] || colors;
  }
  if (mode === "price") {
    const rub = row.rub && row.rub.min;
    if (!rub) return "цена неизвестна";
    if (rub < 100) return "до 100 ₽";
    if (rub < 500) return "100–500 ₽";
    if (rub < 2000) return "500–2 000 ₽";
    return "дороже 2 000 ₽";
  }
  if (mode === "rarity") return (c && c.rarity) || "неизвестно";
  if (mode === "keyword") {
    const words = new Set(
      ((c && c.keywords) || "").split(",").map((k) => k.trim().toLowerCase()).filter(Boolean)
    );
    for (const [label, kw] of BD_KEYWORDS) {
      if (words.has(kw)) return label;
    }
    return words.size ? "прочие ключевые слова" : "без ключевых слов";
  }
  return "";
}

/* Groups appear in a meaningful order, not alphabetically: mana value ascends,
   card types follow decklist convention, price buckets go cheap to dear. */
function bdGroupOrder(mode) {
  if (mode === "type") return BD_TYPE_ORDER.map(([label]) => label).concat(["Прочее"]);
  // Категории начинаются с типов, поэтому и порядок тот же; свои названия
  // встают после них по алфавиту.
  if (mode === "category") {
    return BD_TYPE_ORDER.map(([label]) => label).concat(["Прочее"]);
  }
  if (mode === "cmc") {
    return ["МС 0", "МС 1", "МС 2", "МС 3", "МС 4", "МС 5", "МС 6", "МС 7+",
            "земли", "неизвестно"];
  }
  if (mode === "color") {
    return ["Белые", "Синие", "Чёрные", "Красные", "Зелёные", "Многоцветные",
            "Бесцветные", "неизвестно"];
  }
  if (mode === "price") {
    return ["до 100 ₽", "100–500 ₽", "500–2 000 ₽", "дороже 2 000 ₽", "цена неизвестна"];
  }
  if (mode === "rarity") {
    return ["mythic", "rare", "uncommon", "common", "special", "bonus", "неизвестно"];
  }
  if (mode === "keyword") {
    return BD_KEYWORDS.map(([label]) => label)
      .concat(["прочие ключевые слова", "без ключевых слов"]);
  }
  return null;   // alphabetical
}

function bdSortRows(rows, mode) {
  const price = (r) => (r.rub && r.rub.min) || 0;
  if (mode === "cmc") {
    rows.sort((a, b) => ((a.card || {}).cmc || 0) - ((b.card || {}).cmc || 0) ||
      a.name.localeCompare(b.name));
  } else if (mode === "price_desc") {
    rows.sort((a, b) => price(b) - price(a) || a.name.localeCompare(b.name));
  } else if (mode === "missing") {
    rows.sort((a, b) => b.missing - a.missing || a.name.localeCompare(b.name));
  } else {
    rows.sort((a, b) => a.name.localeCompare(b.name));
  }
  return rows;
}

function bdGridCard(row) {
  const c = row.card;
  // Плитка шире, чем small (146 px), поэтому small тут мылит. normal — 488 px.
  const img = c && (c.image_normal || c.image_small);
  return '<div class="gcard' + (row.missing ? " need" : "") +
    '" data-card="' + esc(row.id) + '" title="' + esc(row.name) + '">' +
    (img
      ? '<img loading="lazy" src="' + esc(img) + '" alt=""' +
        (c.image_normal ? ' data-preview="' + esc(c.image_normal) + '"' : "") + ">"
      : '<img alt="">') +
    (row.section === "commander" ? '<span class="crownmark">♛</span>' : "") +
    '<span class="badge2">' + row.quantity + "×</span>" +
    '<button class="cardmore" data-more-card="' + esc(row.id) +
      '" title="Что сделать с картой">…</button>' +
    (row.rub ? '<span class="pricetag">от ' + rubShort(row.rub.min) + "</span>" : "") +
    "</div>";
}

function bdRenderCards() {
  // Отметки относятся к картам открытой колоды: те, что исчезли, забываем.
  const alive = new Set((bdDeck.cards || []).map((c) => c.id));
  bdChosen = new Set(Array.from(bdChosen).filter((id) => alive.has(id)));
  if (typeof bdRenderBulk === "function") bdRenderBulk();

  const mode = $("#bd-group").value;
  const sortMode = $("#bd-sortin").value;
  const view = $("#bd-view").value;
  const needle = ($("#bd-filter").value || "").trim().toLowerCase();

  const visible = bdDeck.cards.filter((row) => {
    if (!needle) return true;
    const hay = [row.name, row.category,
                 row.card && row.card.ru_name,
                 row.card && row.card.type_line].filter(Boolean).join(" ").toLowerCase();
    return hay.indexOf(needle) >= 0;
  });

  const bySection = {};
  visible.forEach((row) => {
    (bySection[row.section] = bySection[row.section] || []).push(row);
  });

  let html = "";
  ["commander", "main", "side", "maybe"].forEach((sec) => {
    const rows = bySection[sec];
    if (!rows || !rows.length) return;
    const copies = rows.reduce((n, r) => n + r.quantity, 0);
    html += '<div class="bdgroup" data-section="' + esc(sec) + '"><h4>' +
      esc(BD_SECTION_TITLES[sec] || sec) +
      " <span>— " + rows.length + " назв. / " + copies + " шт.</span></h4>";

    // Командир -- это одна карта (иногда две), и раскладывать её по колонкам
    // с заголовком «Существа» незачем: в стопочном виде она раздувалась на
    // пол-экрана. Показываем её просто картой, с кнопкой вернуть в колоду.
    if (sec === "commander") {
      html += '<div class="bdcommander">' + rows.map((row) =>
        '<div class="cmdcard">' + bdGridCard(row) +
          '<button class="ghost tiny" data-commander="' + esc(row.id) +
            '">вернуть в колоду</button>' +
        "</div>").join("") + "</div></div>";
      return;
    }

    if (mode === "none") {
      html += bdRenderRowSet(bdSortRows(rows.slice(), sortMode), view);
      html += "</div>";
      return;
    }

    const groups = {};
    rows.forEach((row) => {
      const key = bdGroupKey(row, mode);
      (groups[key] = groups[key] || []).push(row);
    });

    const order = bdGroupOrder(mode);
    const keys = order
      ? order.filter((k) => groups[k]).concat(
          Object.keys(groups).filter((k) => order.indexOf(k) < 0).sort())
      : Object.keys(groups).sort();

    if (view === "columns") {
      const byCategory = mode === "category";
      // Under grouping by category the columns are yours to arrange, so one
      // column can hold several categories; otherwise it is one each.
      const layout = byCategory ? bdColumnsOf(keys) : keys.map((k) => [k]);
      html += '<div class="bdcolumns' + (byCategory ? " draggable" : "") + '">' +
        layout.map((col) => col.length === 1
          ? bdColumn(col[0], groups[col[0]], sortMode)
          : '<div class="bdcolumn multi">' +
            col.map((key) => bdColumn(key, groups[key], sortMode)).join("") +
            "</div>").join("") +
        (byCategory
          ? '<div class="bdcolumn newcol" data-newgroup="1">' +
            '<div class="colhead"><b>+ новая категория</b>' +
            '<span class="meta">перетащите карту сюда</span></div>' +
            '<div class="bdstack empty"></div></div>'
          : "") +
      "</div>";
      // The note belongs above the columns, not stranded beside them.
      if (!byCategory) {
        html += '<p class="meta colhint">колонки здесь считаются из самих карт ' +
          "и перетаскиванием не меняются. " +
          '<button type="button" class="linkish" data-tocategory="1">разложить ' +
          "по категориям</button> — и карты можно будет таскать между " +
          "колонками</p>";
      }
      html += "</div>";
      return;
    }

    keys.forEach((key) => {
      const set = bdSortRows(groups[key].slice(), sortMode);
      const n = set.reduce((acc, r) => acc + r.quantity, 0);
      html += '<h4 style="border:0;margin:8px 0 2px;color:var(--text-dim)">' +
        esc(key) + " <span>(" + n + ")</span></h4>" +
        bdRenderRowSet(set, view);
    });
    html += "</div>";
  });

  bdRenderLayoutPanel();
  $("#bd-dock").classList.toggle(
    "nocmd", (bdDeck.format || "") !== "commander");
  $("#bd-cards").className = view === "columns"
    ? "ascolumns"
    : ((mode !== "none" && view === "compact") ? "bdcols" : "");
  $("#bd-cards").innerHTML = html ||
    (needle
      ? '<p class="meta">Под этот фильтр в колоде ничего не подходит.</p>'
      : '<p class="meta">Колода пуста. Добавьте карты через поле выше.</p>');
}

/* The view Archidekt is recognised by: one column per group, cards stacked so
   only each title bar shows, and you drag a card from column to column to file
   it. Reading a stack is faster than reading a list -- the art tells you what
   the card is before the name does -- and moving a card is a drag rather than
   typing into a field.

   Dragging only means something when the columns ARE the filing: with grouping
   by category, dropping a card into a column puts it in that category. Grouped
   by mana value or colour the columns are derived from the cards themselves and
   cannot be rearranged, so dragging is switched off and the header says why. */

function bdStackCard(row, index) {
  const c = row.card;
  // Колонка тянется по ширине окна и бывает шире 240 px: small (146 px) на
  // такой ширине заметно мылит, normal (488 px) — нет.
  const img = c && (c.image_normal || c.image_small);
  return (
    '<div class="stackcard' + (row.missing ? " need" : "") + '"' +
      ' data-card="' + esc(row.id) + '"' +
      ' style="z-index:' + (index + 1) + '"' +
      (c && c.image_normal ? ' data-preview="' + esc(c.image_normal) + '"' : "") +
      ' title="' + esc(row.name) + '">' +
      (img
        ? '<img loading="lazy" draggable="false" src="' + esc(img) +
          '" alt="' + esc(row.name) + '">'
        : '<div class="noart">' + esc(row.name) + "</div>") +
      (row.quantity > 1 ? '<span class="qty">' + row.quantity + "×</span>" : "") +
      (row.rub && row.rub.min
        ? '<span class="tag">' + rubShort(row.rub.min) + "</span>"
        : "") +
      // На планшете правой кнопки нет, а долгое нажатие занято перетаскиванием.
      '<button class="cardmore" data-more-card="' + esc(row.id) +
        '" title="Что сделать с картой">…</button>' +
    "</div>"
  );
}

function bdColumn(title, rows, sortMode) {
  const set = bdSortRows(rows.slice(), sortMode);
  const copies = set.reduce((n, r) => n + r.quantity, 0);
  const rub = set.reduce((n, r) => n + ((r.rub && r.rub.min) || 0) * r.quantity, 0);
  return (
    '<div class="bdcolumn" data-group="' + esc(title) + '">' +
      '<div class="colhead">' +
        '<b>' + esc(title) + "</b>" +
        '<span class="meta">' + copies + " шт." +
          (rub ? " · " + rubShort(rub) : "") + "</span>" +
      "</div>" +
      '<div class="bdstack">' +
        set.map(bdStackCard).join("") +
      "</div>" +
    "</div>"
  );
}

function bdRenderRowSet(rows, view) {
  if (view === "grid") {
    return '<div class="bdgrid">' + rows.map(bdGridCard).join("") + "</div>";
  }
  if (view === "text") {
    // Plain "N Name" lines, the format every deck site and shop understands.
    return '<pre class="bdtext">' + rows.map((row) =>
      esc(row.quantity + " " + row.name)).join("\n") + "</pre>";
  }
  return rows.map((row) => bdCardRow(row, view === "compact")).join("");
}

/* Ответвление и семейство живут рядом с версиями нарочно: это соседние ответы
   на один вопрос «что делать с новой идеей». Сохранить версию -- если идея
   заменяет прежнюю; ответвить -- если она живёт рядом с ней. */

$("#bd-branch").addEventListener("click", async () => {
  if (!bdDeck) return;
  const name = (window.prompt("Название нового исполнения",
    bdDeck.name + " (вариант)") || "").trim();
  if (!name) return;
  const r = await bdCall("/api/decks/" + bdDeck.id + "/branch",
    bdBody("POST", { name: name }), "Ответвлено: «" + name + "»");
  if (r && r.deck) bdOpen(r.deck.id);
});

$("#bd-family").addEventListener("change", async () => {
  if (!bdDeck) return;
  await bdCall("/api/decks/" + bdDeck.id,
    bdBody("PATCH", { family: $("#bd-family").value.trim() }),
    "Семейство записано");
});

function bdRenderVersions() {
  $("#bd-family").value = bdDeck.family || "";
  const versions = bdDeck.versions || [];
  $("#bd-versions").innerHTML = versions.length
    ? versions.map((v) =>
        '<div class="bdversion" data-version="' + esc(v.id) + '">' +
          '<span class="lbl">' + esc(v.label || "без метки") + "</span>" +
          '<span class="meta">' + esc(v.created) + "</span>" +
          '<button data-vact="restore">откатить</button>' +
          '<button data-vact="branch" class="ghost">ответвить отсюда</button>' +
          '<button data-vact="delete" class="ghost">×</button>' +
        "</div>").join("")
    : '<p class="meta">версий пока нет</p>';
}

/* ---------------------------------------------------------------- actions */

async function bdCall(path, options, okMsg) {
  try {
    const r = await api(path, options);
    if (r.deck) bdShow(r.deck);
    if (r.decks) { bdDecks = r.decks; bdRenderDeckList(); }
    await bdLoadDecks();
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    toast(e.message, true);
    return null;
  }
}

const bdBody = (method, body) => ({
  method: method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body || {}),
});

$("#bd-decks").addEventListener("click", (ev) => {
  const whole = ev.target.closest("[data-famopen]");
  if (whole) {
    showTab("family");
    if (typeof famOpen === "function") famOpen(whole.dataset.famopen);
    return;
  }

  const head = ev.target.closest(".fhead");
  if (head) {
    const key = head.closest(".bdfamily").dataset.family;
    const closed = bdCollapsed();
    if (closed.has(key)) closed.delete(key);
    else closed.add(key);
    store.set("bdFamiliesClosed", Array.from(closed));
    bdRenderDeckList();
    return;
  }
  const row = ev.target.closest(".bddeck");
  if (row) bdOpen(row.dataset.id);
});

$("#bd-newdeck-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const name = $("#bd-newdeck").value.trim();
  if (!name) return;
  const r = await bdCall("/api/decks",
    bdBody("POST", { name: name, format: $("#bd-newformat").value }), "Колода создана");
  if (r) $("#bd-newdeck").value = "";
});

$("#bd-name").addEventListener("change", () => {
  if (!bdDeck) return;
  bdCall("/api/decks/" + bdDeck.id, bdBody("PATCH", { name: $("#bd-name").value }));
});

$("#bd-format").addEventListener("change", () => {
  if (!bdDeck) return;
  bdCall("/api/decks/" + bdDeck.id, bdBody("PATCH", { format: $("#bd-format").value }),
    "Формат изменён — проверки пересчитаны");
});

$("#bd-delete").addEventListener("click", async () => {
  if (!bdDeck) return;
  if (!confirm("Удалить колоду «" + bdDeck.name + "»?")) return;
  // Capture the id BEFORE clearing state: reading it off the DOM afterwards
  // was a null dereference waiting to happen.
  const deckId = bdDeck.id;
  bdDeck = null;
  $("#bd-editor").hidden = true;
  await bdCall("/api/decks/" + deckId, { method: "DELETE" }, "Колода удалена");
  // Текст -- после удаления: список уже перечитан, и фраза будет та, что
  // соответствует положению дел, а не та, что было до.
  bdShowEmpty();
});

/* --------------------------------------------------------- add-card box -- */

let bdSuggestTicket = 0;

async function bdSuggest(text) {
  const ticket = ++bdSuggestTicket;
  if (!text) { $("#bd-suggest").innerHTML = ""; return; }
  try {
    const r = await api("/api/search?limit=12&q=" + encodeURIComponent(text));
    if (ticket !== bdSuggestTicket) return;
    $("#bd-suggest").innerHTML = (r.cards || []).map((c) =>
      '<div class="setrow" data-name="' + esc(c.name) + '">' +
        '<span class="code">' + esc((c.set_code || "").toUpperCase()) + "</span>" +
        '<span class="nm">' + esc(c.display_name || c.name) + "</span>" +
        '<span class="yr">' + esc(c.ru_name || "") + "</span>" +
        '<span class="cnt">' + esc(c.rarity || "") + "</span>" +
      "</div>").join("");
  } catch (e) { /* leave the previous suggestions */ }
}

$("#bd-add").addEventListener("input", debounce((ev) => {
  bdSuggest(ev.target.value.trim());
}, 250));

$("#bd-add").addEventListener("keydown", (ev) => {
  if (ev.key !== "Enter") return;
  ev.preventDefault();
  const first = $("#bd-suggest .setrow");
  if (first) bdAddCard(first.dataset.name);
});

$("#bd-suggest").addEventListener("click", (ev) => {
  const row = ev.target.closest(".setrow");
  if (row) bdAddCard(row.dataset.name);
});

/* Положить карту в открытую колоду, зная только имя.

   Так карта попадает в колоду отовсюду, где программа её предлагает: замена в
   «Форматах», добавка по теме, кусок комбо, окно карты. Раньше каждое такое
   предложение умело ровно одно -- отправить карту в охоту, -- то есть советы
   были, а положить посоветованное было некуда. */
async function bdAddByName(name, quantity, section) {
  if (!bdDeck) return toast("Сначала откройте колоду в билдере", true);
  const where = section || "main";
  const r = await bdCall("/api/decks/" + bdDeck.id + "/cards", bdBody("POST", {
    cards: [{ name: name, quantity: quantity || 1, section: where }],
  }), (quantity || 1) + "× «" + name + "» → " +
      (BD_SECTION_TITLES[where] || where));
  return r;
}

/* Меню карты, которой в колоде ещё нет: предложение из «Форматов» или из
   комбо. Отличается от меню карты колоды тем, что здесь нечего считать и
   некуда переносить -- зато есть куда положить. */
function bdSuggestMenu(name, x, y, extra) {
  const items = (extra || []).slice();
  if (items.length) items.push("-");
  items.push({ label: "Открыть карту", hint: "текст, печати, цены",
               on: () => openCardByName(name) });
  items.push("-");
  items.push({ label: "В основную колоду", hint: bdDeck ? "" : "нет открытой колоды",
               disabled: !bdDeck, on: () => bdAddByName(name, 1, "main") });
  items.push({ label: "В сайдборд", disabled: !bdDeck,
               on: () => bdAddByName(name, 1, "side") });
  items.push({ label: "В «возможно»", hint: "отложить, не покупая",
               disabled: !bdDeck, on: () => bdAddByName(name, 1, "maybe") });
  items.push("-");
  items.push({ label: "В избранное", on: async () => {
                 if (typeof addToFavourites !== "function") return;
                 await addToFavourites({ name: name }, 1, null);
               } });
  items.push({ label: "В охоту", hint: "докупить",
               on: () => addToHunt(name, 1) });
  items.push({ label: "Скопировать имя",
               on: () => copyText(name, "Имя скопировано") });
  showCardMenu(x, y, esc(name), items);
}

async function bdAddCard(name) {
  if (!bdDeck) return toast("Сначала выберите колоду", true);
  await bdCall("/api/decks/" + bdDeck.id + "/cards", bdBody("POST", {
    cards: [{
      name: name,
      quantity: 1,
      section: $("#bd-section").value,
      category: $("#bd-category").value.trim(),
    }],
  }));
  $("#bd-add").value = "";
  $("#bd-suggest").innerHTML = "";
  $("#bd-add").focus();
}

/* ------------------------------------------------------------ card rows -- */

/* Открыть карту колоды в общем окне карты. Вынесено, потому что теперь это
   делают и мышь, и клавиша Enter. */
/* Карты колоды в том порядке, в каком они в ней лежат: по ним и листаем. */
function bdStripFor(row) {
  const rows = (bdDeck && bdDeck.cards) || [];
  const at = rows.findIndex((r) => r.id === row.id);
  if (rows.length < 2 || at < 0) return null;
  return {
    total: rows.length,
    at: at,
    open: (i) => {
      const next = rows[i];
      if (next) bdOpenCard(next);
    },
  };
}

function bdOpenCard(row) {
  const card = row.card || {};
  openCard({
    id: "bd-" + row.id,
    name: card.name || row.name,
    oracle_id: card.oracle_id,
    image_normal: card.image_normal,
    image_small: card.image_small,
    ru_name: card.ru_name,
    flavor_name: card.flavor_name,
    type_line: card.type_line,
    mana_cost: card.mana_cost,
    prices: card.prices,
    legalities: card.legalities || {},
    faces: [],
  }, bdStripFor(row));
}

$("#bd-cards").addEventListener("click", (ev) => {
  if (!bdDeck) return;

  // Командир -- первым делом и по своему id: короной помечена карта в строке,
  // а «вернуть в колоду» стоит рядом с карточкой командира, а не внутри неё,
  // и поиском ближайшей строки такую кнопку не достать.
  if (ev.target.dataset && ev.target.dataset.tocategory) {
    $("#bd-group").value = "category";
    $("#bd-group").dispatchEvent(new Event("change"));
    return;
  }
  const crownId = ev.target.dataset && ev.target.dataset.commander;
  if (crownId) {
    const target = bdDeck.cards.find((c) => c.id === crownId);
    if (target) bdSetCommander(target);
    return;
  }

  const more = ev.target.closest("[data-more-card]");
  if (more) {
    const card = bdDeck.cards.find((c) => c.id === more.dataset.moreCard);
    if (card) {
      const box = more.getBoundingClientRect();
      bdCardMenu(card, box.left, box.bottom + 4);
    }
    return;
  }

  const row = ev.target.closest(".bdrow, .gcard, .stackcard");
  if (!row) return;
  const cardId = row.dataset.card;
  const card = bdDeck.cards.find((c) => c.id === cardId);
  if (!card) return;

  if (ev.target.classList.contains("pick")) {
    if (ev.target.checked) bdChosen.add(cardId);
    else bdChosen.delete(cardId);
    row.classList.toggle("chosen", ev.target.checked);
    bdRenderBulk();
    return;
  }

  const sect = ev.target.dataset && ev.target.dataset.sect;
  if (sect) {
    if (sect === card.section) return;
    bdCall("/api/decks/" + bdDeck.id + "/cards/" + cardId,
      bdBody("PATCH", { section: sect }),
      "В «" + (BD_SECTION_TITLES[sect] || sect) + "»: " + card.name);
    return;
  }

  if ((ev.target.tagName === "IMG" || row.classList.contains("gcard")
       || row.classList.contains("stackcard")) &&
      card.card && card.card.oracle_id) {
    bdOpenCard(card);
    return;
  }

  if (ev.target.classList.contains("del")) {
    bdCall("/api/decks/" + bdDeck.id + "/cards/" + cardId, { method: "DELETE" });
    return;
  }

  const step = ev.target.dataset && ev.target.dataset.step;
  if (step) {
    const next = card.quantity + parseInt(step, 10);
    if (next < 1) {
      bdCall("/api/decks/" + bdDeck.id + "/cards/" + cardId, { method: "DELETE" });
    } else {
      bdCall("/api/decks/" + bdDeck.id + "/cards/" + cardId,
        bdBody("PATCH", { quantity: next }));
    }
  }
});

async function bdSetCommander(card) {
  if (!bdDeck) return;
  const becoming = card.section !== "commander";
  const previous = becoming
    ? bdDeck.cards.filter((c) => c.section === "commander" && c.id !== card.id)
    : [];

  // Сначала снимаем прежнего, потом ставим нового: так колода ни на мгновение
  // не оказывается с двумя командирами.
  for (const old of previous) {
    await api("/api/decks/" + bdDeck.id + "/cards/" + old.id,
      bdBody("PATCH", { section: "main" }));
  }
  await bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
    bdBody("PATCH", { section: becoming ? "commander" : "main" }));

  if (!becoming) {
    toast("«" + card.name + "» вернулся в колоду");
  } else if (previous.length) {
    toast("Командир — «" + card.name + "», а «" + previous[0].name +
          "» вернулся в колоду");
  } else {
    toast("Командир — «" + card.name + "»");
  }
}

$("#bd-cards").addEventListener("change", (ev) => {
  if (!ev.target.classList.contains("cat") || !bdDeck) return;
  const row = ev.target.closest(".bdrow");
  bdCall("/api/decks/" + bdDeck.id + "/cards/" + row.dataset.card,
    bdBody("PATCH", { category: ev.target.value.trim() }));
});

/* --------------------------------------------------------- перетаскивание

   Карту можно перенести двумя способами сразу, и это одно движение: бросок в
   колонку меняет категорию, бросок в чужую секцию (или на полосу секций внизу
   экрана) переносит карту из сайдборда в основную колоду и обратно. Если
   бросили в колонку чужой секции -- меняется и то и другое.

   Механика -- в web/dragdrop.js: pointer events вместо HTML5 drag-and-drop,
   которого на айпаде просто нет. Полоса секций нужна ещё и потому, что бросать
   в секцию, которой в колоде пока нет (пустой сайдборд), было некуда. */

function bdDragGhost(el) {
  const img = el.querySelector("img");
  if (img && img.src) return '<img src="' + esc(img.src) + '" alt="">';
  const name = el.getAttribute("title") ||
    (el.querySelector(".nm") ? el.querySelector(".nm").textContent : "");
  return '<span>' + esc(name) + "</span>";
}

function bdSectionOf(target) {
  const zone = target.dataset && target.dataset.section
    ? target : target.closest("[data-section]");
  return zone ? zone.dataset.section : "";
}

async function bdDropCard(target, el) {
  if (!bdDeck || !el) return;
  const card = bdDeck.cards.find((c) => c.id === el.dataset.card);
  if (!card) return;

  const section = bdSectionOf(target);
  // Командир -- не просто секция: прежний обязан вернуться в колоду, и за это
  // отвечает своя функция, та же, что и у короны.
  if (section === "commander" && card.section !== "commander") {
    return bdSetCommander(card);
  }

  const patch = {};
  if (section && section !== card.section) patch.section = section;

  const col = target.classList.contains("bdcolumn")
    ? target : target.closest(".bdcolumn");
  if (col && $("#bd-group").value === "category") {
    let category = col.dataset.group || "";
    if (col.dataset.newgroup) {
      category = (window.prompt("Название новой категории") || "").trim();
      if (!category) return;
    }
    // "без категории" -- это имя пустоты, а не категория.
    if (category === "без категории") category = "";
    if ((card.category || "") !== category) patch.category = category;
  }

  if (!Object.keys(patch).length) return;
  const said = [];
  if (patch.section) {
    said.push("в «" + (BD_SECTION_TITLES[patch.section] || patch.section) + "»");
  }
  if (patch.category !== undefined) {
    said.push(patch.category ? "в категорию «" + patch.category + "»" : "без категории");
  }
  await bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
    bdBody("PATCH", patch), "Перенесено " + said.join(", "));
}

makeDraggable({
  root: $("#bd-cards"),
  handle: ".stackcard, .gcard, .bdrow",
  targets: ".bdcolumn, .bdgroup, .dockzone",
  ghost: bdDragGhost,
  accepts: (target, el) => {
    // Бросок туда же, откуда взяли, ничего не значит -- и подсвечивать его
    // как цель не надо.
    const col = target.classList.contains("bdcolumn")
      ? target : target.closest(".bdcolumn");
    const home = el.closest(".bdcolumn");
    return !(col && col === home) || bdSectionOf(target) !== bdSectionOf(el);
  },
  onDrop: bdDropCard,
});

makeDraggable({
  root: $("#bd-layout"),
  handle: ".lay-tile",
  targets: ".laycol",
  ghost: (el) => "<span>" + esc(el.textContent.trim()) + "</span>",
  onDrop: (col, tile) => {
    const cat = tile.dataset.cat;
    const target = parseInt(col.dataset.col, 10);
    const cols = bdLayoutFromPanel().map((c) => c.filter((k) => k !== cat));
    while (cols.length <= target) cols.push([]);
    cols[target].push(cat);
    bdSetLayout(cols.filter((c, i) => c.length || i <= target));
    bdRenderLayoutPanel();
    bdRenderCards();
  },
});

/* -------------------------------------------------------------- prices -- */

async function bdRefreshPrices(onlyMissing) {
  if (!bdDeck) return;
  const btn = onlyMissing ? $("#bd-prices-missing") : $("#bd-prices");
  const count = onlyMissing
    ? bdDeck.cards.filter((c) => !c.rub).length
    : bdDeck.cards.length;
  if (!count) return toast("Нечего обновлять", true);

  btn.disabled = true;
  const started = Date.now();
  const tick = setInterval(() => {
    $("#bd-pricestat").textContent =
      "спрашиваю topdeck про " + count + " карт… " +
      Math.round((Date.now() - started) / 1000) + " с";
  }, 500);
  try {
    const r = await api("/api/decks/" + bdDeck.id + "/prices",
      bdBody("POST", { only_missing: !!onlyMissing }));
    clearInterval(tick);
    if (r.deck) bdShow(r.deck);
    const rep = r.report || {};
    if (rep.error) toast(rep.error, true);
    else {
      toast("Цены обновлены: " + rep.updated + " из " + rep.total +
        (rep.not_found && rep.not_found.length
          ? ", не найдено " + rep.not_found.length : ""));
    }
  } catch (e) {
    clearInterval(tick);
    toast(e.message, true);
  } finally {
    clearInterval(tick);
    btn.disabled = false;
  }
}

$("#bd-prices").addEventListener("click", () => bdRefreshPrices(false));
$("#bd-prices-missing").addEventListener("click", () => bdRefreshPrices(true));

/* ------------------------------------------------------------- versions -- */

$("#bd-save-version").addEventListener("click", async () => {
  if (!bdDeck) return;
  await bdCall("/api/decks/" + bdDeck.id + "/versions",
    bdBody("POST", { label: $("#bd-version-label").value.trim() }), "Версия сохранена");
  $("#bd-version-label").value = "";
});

$("#bd-versions").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-vact]");
  if (!btn || !bdDeck) return;
  const row = btn.closest(".bdversion");
  const vid = row.dataset.version;
  if (btn.dataset.vact === "restore") {
    if (!confirm("Откатить колоду к этой версии? Текущее состояние сохранится отдельной версией.")) return;
    await bdCall("/api/decks/" + bdDeck.id + "/versions/" + vid + "/restore",
      { method: "POST" }, "Откатано");
  } else if (btn.dataset.vact === "branch") {
    // Из точки истории -- в отдельное исполнение: «а если бы мы пошли отсюда».
    const name = (window.prompt("Название нового исполнения",
      bdDeck.name + " (от версии)") || "").trim();
    if (!name) return;
    const r = await bdCall("/api/decks/" + bdDeck.id + "/branch",
      bdBody("POST", { name: name, version_id: vid }), "Ответвлено: «" + name + "»");
    if (r && r.deck) bdOpen(r.deck.id);
  } else {
    await bdCall("/api/decks/" + bdDeck.id + "/versions/" + vid,
      { method: "DELETE" }, "Версия удалена");
  }
});

/* --------------------------------------------------------------- import -- */

$("#bd-import").addEventListener("click", async () => {
  if (!bdDeck) return;
  const url = $("#bd-import-url").value.trim();
  const text = $("#bd-import-text").value.trim();
  if (!url && !text) return toast("Дайте ссылку или список", true);
  const r = await bdCall("/api/decks/" + bdDeck.id + "/import",
    bdBody("POST", url ? { url: url } : { text: text }));
  if (r) {
    $("#bd-import-url").value = "";
    $("#bd-import-text").value = "";
    toast("Влито позиций: " + r.added);
  }
});

/* -------------------------------------------------------------- actions -- */

function bdMissingCards() {
  return bdDeck.cards
    .filter((c) => c.missing > 0 && c.section !== "maybe")
    .map((c) => ({ name: (c.card && c.card.name) || c.name, quantity: c.missing }));
}

$("#bd-actions").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button");
  if (!btn || !bdDeck) return;
  const act = btn.dataset.act;

  if (act === "hunt") {
    const cards = bdMissingCards();
    if (!cards.length) return toast("Всё уже есть в коллекции", true);
    const added = huntTake(cards,
             "Перенос нехватки из колоды «" + bdDeck.name + "».", true);
    showTab("hunt");
    toast("Добавлено в Охоту: " + added + " назв.");
    return;
  }

  if (act === "fav") {
    const cards = bdMissingCards();
    if (!cards.length) return toast("Всё уже есть в коллекции", true);
    try {
      const r = await api("/api/favourites/cards/bulk",
        bdBody("POST", { cards: cards, folder_name: bdDeck.name }));
      favDoc = r.favourites;
      favCurrent = r.report.folder_id;
      renderFavourites();
      if (typeof renderDeckFolderOptions === "function") renderDeckFolderOptions();
      toast("В «" + r.report.folder_name + "»: " + r.report.added);
    } catch (e) {
      toast(e.message, true);
    }
    return;
  }

  if (act === "file") {
    // Одна колода файлом: другому человеку её принимать тем же «Принять
    // перенос», что и всё остальное -- один формат, один читатель.
    window.location.href = "/api/decks/" + bdDeck.id + "/file";
    toast("Файл колоды сохраняется");
    return;
  }
  if (act === "export") {
    const secs = { commander: "Commander", main: "Deck", side: "Sideboard", maybe: "Maybeboard" };
    const out = [];
    Object.keys(secs).forEach((sec) => {
      const rows = bdDeck.cards.filter((c) => c.section === sec);
      if (!rows.length) return;
      out.push(secs[sec]);
      rows.forEach((c) => out.push(c.quantity + " " + ((c.card && c.card.name) || c.name)));
      out.push("");
    });
    copyText(out.join("\n"), "Колода скопирована");
    return;
  }

  if (act === "autocat") {
    await bdAutoCategorise();
    return;
  }

  if (act === "manabase") {
    if (typeof mbOpen === "function") mbOpen();
    return;
  }

  if (act === "analysis") {
    if (typeof anOpen === "function") anOpen();
    return;
  }

  if (act === "gaps") {
    if (typeof gapOpen === "function") gapOpen();
    return;
  }

  if (act === "playtest") {
    if (typeof ptOpen === "function") ptOpen(bdDeck.id);
    return;
  }

  if (act === "goldfish") {
    if (typeof openGoldfish === "function") openGoldfish(bdDeck);
    else toast("Голдфишинг пока не подключён", true);
    return;
  }

  if (act === "recommend") {
    if (typeof recOpen === "function") recOpen();
    else toast("Предложка пока не подключена", true);
    return;
  }

  if (act === "combos") {
    if (typeof cbOpen === "function") cbOpen();
    else toast("Комбо пока не подключены", true);
    return;
  }

  if (act === "formats") {
    if (typeof fmtOpen === "function") fmtOpen();
    else toast("Форматы пока не подключены", true);
  }
});

/* Auto-categorise using the functional tags: exactly the data the theme
   search already uses, so `otag:ramp` in the filter panel and "рампа" as a
   deck category mean the same thing. Decided server-side. */
async function bdAutoCategorise() {
  if (!bdDeck) return;
  const btn = $('#bd-actions button[data-act="autocat"]');
  btn.disabled = true;
  try {
    const r = await api("/api/decks/" + bdDeck.id + "/autocategory", { method: "POST" });
    if (r.deck) bdShow(r.deck);
    toast("Разложено: " + r.assigned + " карт");
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

/* The statistics block is 250px tall, and above the card list. Coming to a
   deck you saw almost no cards until you scrolled -- which defeats the point of
   a denser list. So it folds away, and the choice sticks. */

function bdApplyStats(show) {
  $("#bd-stats").hidden = !show;
  $("#bd-stats-toggle").setAttribute("aria-expanded", show ? "true" : "false");
  $("#bd-stats-toggle").classList.toggle("on", show);
  store.set("bdStats", !!show);
}

$("#bd-stats-toggle").addEventListener("click", () => {
  bdApplyStats($("#bd-stats").hidden);
});

bdApplyStats(store.get("bdStats", true));

/* ----------------------------------------------------------- row density

   Same control as in the card search, applied to the deck: how many cards you
   can take in without scrolling. The detailed view of a 100-card commander
   deck was four screens tall. */

const BD_DENSITIES = ["tight", "snug", "roomy"];

function bdApplyDensity(mode) {
  const use = BD_DENSITIES.indexOf(mode) >= 0 ? mode : "snug";
  document.body.dataset.bddensity = use;
  $$("#bd-density button").forEach((b) => {
    b.classList.toggle("on", b.dataset.bddensity === use);
  });
  store.set("bdDensity", use);
}

$("#bd-density").addEventListener("click", (ev) => {
  const mode = ev.target.dataset && ev.target.dataset.bddensity;
  if (mode) bdApplyDensity(mode);
});

bdApplyDensity(store.get("bdDensity", "snug"));

/* ------------------------------------------------- раскладка колонок (стопки)

   В стопочном виде колонка — это не одна категория: колонок может быть меньше,
   чем категорий, и вы сами решаете, что с чем стоит рядом. Плитки категорий
   перетаскиваются между колонками, колонки добавляются и убираются, раскладка
   запоминается для этой колоды в этом браузере.

   Работает только при группировке по категориям: в остальных случаях колонки
   считаются из самих карт, и раскладывать там нечего. */

function bdLayoutKey() {
  return bdDeck ? "bdLayout." + bdDeck.id : null;
}

function bdGetLayout() {
  const key = bdLayoutKey();
  if (!key) return null;
  const saved = store.get(key, null);
  return Array.isArray(saved) && saved.length ? saved : null;
}

function bdSetLayout(columns) {
  const key = bdLayoutKey();
  if (!key) return;
  if (columns) store.set(key, columns);
  else store.set(key, null);
}

/* Categories arranged into columns: the saved layout first, then anything new
   the deck has grown since -- a category must never vanish because the layout
   predates it. */
function bdColumnsOf(keys, keepEmpty) {
  const saved = bdGetLayout();
  if (!saved) return keys.map((k) => [k]);

  const known = new Set(keys);
  const columns = saved.map((col) => col.filter((k) => known.has(k)));
  const placed = new Set(columns.flat());
  const extra = keys.filter((k) => !placed.has(k));
  if (extra.length) columns.push(extra);
  // The arranging panel keeps empty columns -- they are what you drag into.
  // The deck itself drops them, so an empty column leaves no gap.
  return keepEmpty ? columns : columns.filter((col) => col.length);
}

function bdLayoutTile(name, count) {
  return '<span class="lay-tile" data-cat="' + esc(name) + '">' +
    esc(name) + '<span class="meta">' + count + "</span></span>";
}

function bdRenderLayoutPanel() {
  const box = $("#bd-layout");
  if (!bdDeck || $("#bd-view").value !== "columns"
      || $("#bd-group").value !== "category") {
    box.hidden = true;
    $("#bd-layout-btn").hidden = true;
    return;
  }
  $("#bd-layout-btn").hidden = false;
  if (box.hidden) return;

  // How many cards sit in each category, so the tiles are informative.
  const counts = {};
  (bdDeck.cards || []).forEach((row) => {
    const key = row.category || "без категории";
    counts[key] = (counts[key] || 0) + row.quantity;
  });
  const keys = Object.keys(counts).sort();
  const columns = bdColumnsOf(keys, true);

  box.innerHTML =
    '<div class="row tight wrap">' +
      "<b>Колонки</b>" +
      '<span class="meta">перетащите категорию в другую колонку</span>' +
      '<span style="flex:1"></span>' +
      '<button class="ghost tiny" id="bd-layout-add">+ колонка</button>' +
      '<button class="ghost tiny" id="bd-layout-reset">по одной на колонку</button>' +
      '<button class="ghost tiny" id="bd-layout-close">свернуть</button>' +
    "</div>" +
    '<div class="laycols">' +
      columns.map((col, i) =>
        '<div class="laycol" data-col="' + i + '">' +
          '<div class="layhead">колонка ' + (i + 1) +
            (columns.length > 1
              ? '<button class="laydrop" data-dropcol="' + i + '" title="Убрать колонку">×</button>'
              : "") +
          "</div>" +
          col.map((k) => bdLayoutTile(k, counts[k] || 0)).join("") +
        "</div>").join("") +
    "</div>";
}

function bdLayoutFromPanel() {
  return $$("#bd-layout .laycol").map((col) =>
    $$(".lay-tile", col).map((t) => t.dataset.cat));
}

$("#bd-layout-btn").addEventListener("click", () => {
  const box = $("#bd-layout");
  box.hidden = !box.hidden;
  bdRenderLayoutPanel();
});

$("#bd-layout").addEventListener("click", (ev) => {
  if (ev.target.id === "bd-layout-close") {
    $("#bd-layout").hidden = true;
    return;
  }
  if (ev.target.id === "bd-layout-add") {
    // An empty column is a legitimate saved state: it is the drop target.
    bdSetLayout(bdLayoutFromPanel().concat([[]]));
    bdRenderLayoutPanel();
    bdRenderCards();
    return;
  }
  if (ev.target.id === "bd-layout-reset") {
    bdSetLayout(null);
    bdRenderLayoutPanel();
    bdRenderCards();
    return;
  }
  const drop = ev.target.dataset && ev.target.dataset.dropcol;
  if (drop !== undefined) {
    // Removing a column keeps its categories: they move to the first one.
    const cols = bdLayoutFromPanel();
    const gone = cols.splice(parseInt(drop, 10), 1)[0] || [];
    if (!cols.length) cols.push([]);
    cols[0] = cols[0].concat(gone);
    bdSetLayout(cols);
    bdRenderLayoutPanel();
    bdRenderCards();
  }
});

/* ------------------------------------------------------- view controls */

["#bd-group", "#bd-sortin", "#bd-view"].forEach((sel) => {
  $(sel).addEventListener("change", () => {
    store.set("bdView", {
      group: $("#bd-group").value,
      sort: $("#bd-sortin").value,
      view: $("#bd-view").value,
    });
    if (bdDeck) bdRenderCards();
  });
});

$("#bd-filter").addEventListener("input", debounce(() => {
  if (bdDeck) bdRenderCards();
}, 200));

// Restore how you last liked to look at a deck.
(function bdRestoreView() {
  const saved = store.get("bdView", null);
  if (!saved) return;
  if (saved.group) $("#bd-group").value = saved.group;
  if (saved.sort) $("#bd-sortin").value = saved.sort;
  if (saved.view) $("#bd-view").value = saved.view;
})();

bdLoadDecks();

/* ------------------------------------------------------- клавиши в билдере ---

   В поиске стрелки есть давно, а колоду приходилось править мышью. Курсор
   ходит по картам в том порядке, в котором они на экране, поэтому одно и то же
   поведение годится и для стопок, и для картинок, и для таблицы: элементы
   несут data-card в любом виде.

   ← → прыгают в соседнюю группу (колонку или заголовок), а не на пять карт
   вперёд: в стопочном виде это то, что человек и имеет в виду. */

let bdCursor = -1;

function bdCardEls() {
  return $$("#bd-cards [data-card]");
}

/* Пометка и снятие -- общие с поиском (cursorMark/cursorClear в app.js):
   код был написан дважды и расходился только классом и контейнером. */
function bdClearCursor() {
  cursorClear($$("#bd-cards .kcursor"), "kcursor");
  bdCursor = -1;
}

function bdMarkCursor(index) {
  const at = cursorMark(bdCardEls(), index, "kcursor", true);
  if (at >= 0) bdCursor = at;
}

function bdCursorCard() {
  const els = bdCardEls();
  const el = els[bdCursor];
  if (!el || !bdDeck) return null;
  return bdDeck.cards.find((c) => c.id === el.dataset.card) || null;
}

/* Соседняя группа: колонка в стопочном виде, иначе блок группы. */
function bdGroupJump(step) {
  const els = bdCardEls();
  const current = els[bdCursor];
  if (!current) return 0;
  const box = current.closest(".bdcolumn, .bdgroup");
  if (!box) return Math.max(0, Math.min(bdCursor + step * 5, els.length - 1));
  const boxes = $$("#bd-cards .bdcolumn, #bd-cards .bdgroup");
  const at = boxes.indexOf(box);
  const next = boxes[at + step];
  if (!next) return bdCursor;
  const first = next.querySelector("[data-card]");
  return first ? els.indexOf(first) : bdCursor;
}

async function bdQuantity(card, step) {
  const next = card.quantity + step;
  if (next < 1) {
    await bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id, { method: "DELETE" });
  } else {
    await bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id,
      bdBody("PATCH", { quantity: next }));
  }
}

function bdKeys(ev) {
  const els = bdCardEls();
  if (!els.length) return false;

  if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
    ev.preventDefault();
    bdMarkCursor(bdCursor < 0 ? 0 : bdCursor + (ev.key === "ArrowDown" ? 1 : -1));
    return true;
  }
  if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
    ev.preventDefault();
    if (bdCursor < 0) { bdMarkCursor(0); return true; }
    bdMarkCursor(bdGroupJump(ev.key === "ArrowRight" ? 1 : -1));
    return true;
  }
  if (ev.key === "Home" || ev.key === "End") {
    ev.preventDefault();
    bdMarkCursor(ev.key === "Home" ? 0 : els.length - 1);
    return true;
  }

  if (bdCursor < 0) return false;
  const card = bdCursorCard();
  if (!card) return false;

  if (ev.key === "+" || ev.key === "=" || ev.key === "-" || ev.key === "_") {
    ev.preventDefault();
    const at = bdCursor;
    bdQuantity(card, (ev.key === "-" || ev.key === "_") ? -1 : 1).then(() => {
      // Список перерисован — курсор надо поставить туда же.
      bdMarkCursor(at);
    });
    return true;
  }
  if (ev.key === "Delete" || ev.key === "Backspace") {
    ev.preventDefault();
    const at = bdCursor;
    bdCall("/api/decks/" + bdDeck.id + "/cards/" + card.id, { method: "DELETE" })
      .then(() => bdMarkCursor(at));
    return true;
  }
  if (ev.key === "Enter") {
    ev.preventDefault();
    if (card.card && card.card.oracle_id) bdOpenCard(card);
    return true;
  }
  if (ev.key === "Escape") {
    bdClearCursor();
    if (typeof hidePreview === "function") hidePreview();
    return true;
  }
  return false;
}

document.addEventListener("keydown", (ev) => {
  if (!bdDeck) return;
  const panel = $("#panel-builder");
  if (!panel || !panel.classList.contains("active")) return;
  if (!$("#rec-overlay").hidden || !$("#overlay").hidden) return;

  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (typing) {
    // Из фильтра по колоде ↓ уводит к картам: как из строки поиска в сетку.
    if (ev.key === "ArrowDown" && document.activeElement.id === "bd-filter") {
      ev.preventDefault();
      document.activeElement.blur();
      bdMarkCursor(0);
    }
    return;
  }

  // «/» в билдере — это фильтр по колоде, а не строка поиска карт.
  if (ev.key === "/") {
    ev.preventDefault();
    ev.stopPropagation();
    $("#bd-filter").focus();
    $("#bd-filter").select();
    return;
  }
  bdKeys(ev);
}, true);
