"use strict";

/* Goldfishing.

   Two halves, because they answer different questions:

   * "does this deck function on turns 1-4" is a shuffling question, and a
     thousand simulated games answer it far better than dealing one hand.
     Computed on the server.
   * "what does a hand actually look like" wants a real hand you can stare at,
     draw from and mulligan. Done here.

   The simulation's assumptions are printed under the numbers on purpose: a
   simulation that hides them is worse than none. */

let gfDeck = null;
let gfHand = [];
let gfLibrary = [];
let gfHandSize = 7;
let gfEngines = [];
let gfRunId = null;
let gfPollTimer = null;
let gfPreflightToken = 0;

function openGoldfish(deck) {
  if (gfPollTimer) clearTimeout(gfPollTimer);
  gfPollTimer = null;
  gfRunId = null;
  gfDeck = deck;
  gfHand = [];
  gfLibrary = [];
  gfHandSize = 7;
  $("#gf-title").textContent = "Проверка колоды — " + deck.name;
  $("#gf-hand").innerHTML = "";
  $("#gf-stats").innerHTML = "";
  $("#gf-history").innerHTML = "";
  $("#gf-preflight").innerHTML = "";
  $("#gf-handinfo").textContent = "";
  $("#gf-run").disabled = false;
  $("#gf-cancel").hidden = true;
  $("#gf-overlay").hidden = false;
  gfLoadEngines();
  gfLoadHistory();
}

/* Рука сдана из прежней колоды. Сдавать её из новой молча -- честнее, чем
   оставить на экране карты, которых в колоде уже нет. */
function gfFollowDeck() {
  if ($("#gf-overlay").hidden) { gfDeck = null; return; }
  if (typeof bdDeck !== "undefined" && bdDeck) openGoldfish(bdDeck);
}

function gfClose() {
  if (gfPollTimer) clearTimeout(gfPollTimer);
  gfPollTimer = null;
  gfRunId = null;
  $("#gf-overlay").hidden = true;
  gfDeck = null;
}

$("#gf-close").addEventListener("click", gfClose);
$("#gf-overlay").addEventListener("click", (ev) => {
  if (ev.target === $("#gf-overlay")) gfClose();
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("#gf-overlay").hidden) gfClose();
});

/* ------------------------------------------------------------- the hand -- */

function gfRenderHand() {
  const lands = gfHand.filter((c) => c.is_land).length;
  $("#gf-handinfo").textContent = gfHand.length
    ? "в руке " + gfHand.length + " (земель " + lands + ") · в колоде " + gfLibrary.length
    : "";
  $("#gf-hand").innerHTML = gfHand.map((c) =>
    '<div class="card' + (c.is_land ? " land" : "") + '">' +
      (c.image_small
        ? '<img loading="lazy" src="' + esc(c.image_small) + '" alt="">'
        : '<img alt="">') +
      '<div class="cardname">' + esc(c.name) + "</div>" +
      '<div class="cardfoot"><span>' + esc(c.mana_cost || "") + "</span>" +
      "<span>" + (c.is_land ? "земля" : "МС " + c.cmc) + "</span></div>" +
    "</div>").join("");
}

async function gfDeal(handSize) {
  if (!gfDeck) return;
  try {
    const r = await api("/api/decks/" + gfDeck.id + "/deal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hand_size: handSize }),
    });
    gfHand = r.hand;
    gfLibrary = r.library;
    gfHandSize = handSize;
    gfRenderHand();
  } catch (e) {
    toast(e.message, true);
  }
}

$("#gf-deal").addEventListener("click", () => gfDeal(7));

$("#gf-draw").addEventListener("click", () => {
  if (!gfLibrary.length) return toast("Колода кончилась", true);
  gfHand.push(gfLibrary.shift());
  gfRenderHand();
});

$("#gf-mull").addEventListener("click", () => {
  // London mulligan: always draw seven, then put cards back. We deal the seven
  // and note how many would go to the bottom, which is the decision the player
  // makes -- so the hand shown is the raw seven.
  const next = Math.max(1, gfHandSize - 1);
  gfDeal(7).then(() => {
    gfHandSize = next;
    toast("Муллиган: раздали 7, на дно уйдёт " + (7 - next));
  });
});

/* ------------------------------------------------------------ statistics -- */

function gfEngineInfo() {
  const id = $("#gf-engine").value;
  const engine = gfEngines.find((item) => item.id === id);
  if (!engine) return;
  const update = engine.update || {};
  const updateText = update.update_available
    ? " · доступен Forge " + update.latest_version
    : (update.checked_at ? " · Forge актуален" : "");
  const detail = engine.available
    ? ((engine.rules_engine ? "Полный rules engine" : "Быстрая эвристика") +
      " · версия " + (engine.version || "—") +
      updateText +
      ((engine.limits || []).length ? " · " + engine.limits.join("; ") : ""))
    : (engine.reason || "движок недоступен");
  $("#gf-engine-info").textContent = detail;
}

function gfRenderModeGuide() {
  const selected = gfEngines.find((item) => item.id === $("#gf-engine").value);
  const forge = gfEngines.find((item) => item.id === "forge");
  if (selected && selected.rules_engine) {
    $("#gf-run").textContent = "Сыграть партии в Forge";
    $("#gf-mode-guide").innerHTML = '<div class="gf-mode-card rules"><b>Реальные партии по правилам</b>' +
      '<span>Forge разыгрывает карты, триггеры и стек против контрольной колоды. Это проверка того, ' +
      'запускается ли план вашей колоды — не прогноз винрейта в турнире.</span></div>';
    return;
  }
  $("#gf-run").textContent = "Проверить стартовые руки";
  const setup = forge && !forge.available
    ? '<div class="gf-setup"><b>Forge не установлен.</b> Для настоящих партий один раз запустите ' +
      '<code>engines\\forge\\install.ps1</code>. Пакет ставится внутрь MTG Hunter и приносит свою Java.</div>'
    : "";
  $("#gf-mode-guide").innerHTML = '<div class="gf-mode-card heuristic"><b>Быстрая проверка рук — без правил Magic</b>' +
    '<span>Режим только тасует колоду и считает земли и манакосты. Он не понимает Lotus Field, ' +
    'Hidden Strings, рампу, кантрипы и комбо.</span></div>' + setup;
}

function gfConfigureGames() {
  const engine = gfEngines.find((item) => item.id === $("#gf-engine").value);
  const rules = engine && engine.rules_engine;
  const choices = rules ? [1, 5, 10, 25, 50] : [200, 1000, 5000];
  const selected = rules ? (engine.recommended_games || 10) : 1000;
  $("#gf-games").innerHTML = choices.map((games) =>
    '<option value="' + games + '"' + (games === selected ? " selected" : "") + ">" +
    games + " " + (games === 1 ? "партия" : "партий") + "</option>"
  ).join("");
}

function gfRenderPreflight(preflight) {
  const deck = preflight.deck || {};
  const sections = deck.sections || {};
  const errors = preflight.errors || [];
  const warnings = preflight.warnings || [];
  const cls = errors.length ? " bad" : "";
  $("#gf-preflight").innerHTML = '<div class="gfnote' + cls + '"><b>' +
    (preflight.ready ? "Готово к Forge" : "Forge не запустится") + "</b> · " +
    esc(preflight.game_type || "—") + " · " + esc(deck.cards == null ? "—" : deck.cards) +
    " карт · соперник: " + esc(preflight.opponent || "—") +
    (sections.side ? " · сайдборд " + esc(sections.side) : "") +
    (errors.length ? "<ul><li>" + errors.map(esc).join("</li><li>") + "</li></ul>" : "") +
    (warnings.length ? "<ul><li>" + warnings.map(esc).join("</li><li>") + "</li></ul>" : "") +
    "</div>";
}

async function gfLoadPreflight() {
  if (!gfDeck) return;
  const engine = $("#gf-engine").value || "internal";
  const token = ++gfPreflightToken;
  if (engine === "internal") {
    $("#gf-preflight").innerHTML = "";
    $("#gf-run").disabled = false;
    return;
  }
  $("#gf-run").disabled = true;
  $("#gf-preflight").innerHTML = '<p class="meta spinner">проверяю колоду и Forge…</p>';
  try {
    const response = await api("/api/decks/" + gfDeck.id +
      "/simulations/preflight?engine=" + encodeURIComponent(engine));
    if (token !== gfPreflightToken || !gfDeck) return;
    gfRenderPreflight(response.preflight);
    $("#gf-run").disabled = !response.preflight.ready;
  } catch (error) {
    if (token !== gfPreflightToken) return;
    $("#gf-preflight").innerHTML = '<div class="gfnote bad">Проверка не выполнена: ' +
      esc(error.message) + "</div>";
    $("#gf-run").disabled = true;
  }
}

async function gfLoadHistory() {
  if (!gfDeck) return;
  const deckId = gfDeck.id;
  try {
    const response = await api("/api/decks/" + deckId + "/simulations/history?limit=8");
    if (!gfDeck || gfDeck.id !== deckId) return;
    const runs = response.runs || [];
    if (!runs.length) {
      $("#gf-history").innerHTML = '<p class="meta">Сохранённых прогонов пока нет.</p>';
      return;
    }
    $("#gf-history").innerHTML = "<h3>Последние прогоны</h3>" +
      '<div class="statgrid">' + runs.map((run) => {
        const summary = run.summary || {};
        const outcome = summary.win_rate == null ? run.status : summary.win_rate + "% побед";
        const when = (run.finished_at || run.created_at || "").replace("T", " ").slice(0, 19);
        return '<div class="statbox"><h4>' + esc(run.engine) + " · " +
          esc(run.engine_version || "—") + '</h4><div class="statbig">' + esc(outcome) +
          '</div><div class="meta">' + esc(summary.games == null ? "—" : summary.games) +
          " партий · seed " + esc(summary.seed == null ? "—" : summary.seed) +
          "</div><div class=\"meta\">" + esc(when) + " · колода " + esc(run.deck_hash) +
          "</div>" + (summary.win_rate == null ? "" :
            '<button type="button" class="ghost gf-history-open" data-run-id="' +
              esc(run.id) + '">Открыть результат</button>') + "</div>";
      }).join("") + "</div>";
  } catch (error) {
    $("#gf-history").innerHTML = '<p class="meta">История недоступна: ' +
      esc(error.message) + "</p>";
  }
}

$("#gf-history").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-run-id]");
  if (!button || !gfDeck) return;
  button.disabled = true;
  try {
    const response = await api("/api/simulation-history/" + encodeURIComponent(button.dataset.runId));
    const run = response.run || {};
    if (!run.result) throw new Error("У сохранённого прогона нет результата");
    gfRenderSimulation(run.result);
    $("#gf-stats").scrollIntoView({behavior: "smooth", block: "start"});
  } catch (error) {
    toast("Не удалось открыть прогон: " + error.message, true);
  } finally {
    button.disabled = false;
  }
});

async function gfLoadEngines() {
  try {
    const response = await api("/api/simulation/engines");
    gfEngines = response.engines || [];
    $("#gf-engine").innerHTML = gfEngines.map((engine) =>
      '<option value="' + esc(engine.id) + '"' +
      (engine.available ? "" : " disabled") + ">" +
      esc(engine.title || engine.id) + (engine.available ? "" : " — не установлен") +
      "</option>"
    ).join("");
    const first = gfEngines.find((engine) => engine.available);
    if (first) $("#gf-engine").value = first.id;
    gfConfigureGames();
    gfEngineInfo();
    gfRenderModeGuide();
    gfLoadPreflight();
  } catch (error) {
    $("#gf-engine-info").textContent = "Не удалось получить список движков";
  }
}

$("#gf-engine").addEventListener("change", () => {
  gfConfigureGames();
  gfEngineInfo();
  gfRenderModeGuide();
  gfLoadPreflight();
});

$("#gf-check-update").addEventListener("click", async (event) => {
  event.currentTarget.disabled = true;
  try {
    const response = await api("/api/simulation/forge/check-update", {method: "POST"});
    const engine = gfEngines.find((item) => item.id === "forge");
    if (engine) engine.update = response.update;
    gfEngineInfo();
    toast(response.update.update_available
      ? "Доступен Forge " + response.update.latest_version
      : "Установлена актуальная версия Forge");
  } catch (error) {
    toast("Не удалось проверить Forge: " + error.message, true);
  } finally {
    event.currentTarget.disabled = false;
  }
});

async function gfPoll(runId) {
  if (!gfDeck || gfRunId !== runId) return;
  try {
    const response = await api("/api/simulations/" + encodeURIComponent(runId));
    const run = response.run;
    if (run.status === "completed") {
      gfRunId = null;
      $("#gf-cancel").hidden = true;
      $("#gf-run").disabled = false;
      gfRenderSimulation(run.result);
      setTimeout(gfLoadHistory, 300);
      return;
    }
    if (run.status === "failed" || run.status === "cancelled") {
      throw new Error(run.error || (run.status === "cancelled" ? "Расчёт отменён" : "Расчёт не выполнен"));
    }
    $("#gf-cancel").hidden = !run.cancellable;
    const live = run.progress || {};
    const completed = Number(live.completed || 0);
    const total = Number(live.games || run.request.games || 0);
    const progress = completed && total
      ? '<p><progress max="' + total + '" value="' + completed + '"></progress> ' +
        completed + ' / ' + total + ' · побед ' + Number(live.wins || 0) +
        ' · поражений ' + Number(live.losses || 0) +
        ' · ничьих ' + Number(live.draws || 0) + '</p>'
      : "";
    const state = run.status === "queued" ? "в очереди…" :
      (run.status === "cancelling" ? "останавливаю Forge…" : "Forge считает партии…");
    $("#gf-stats").innerHTML = '<p class="meta spinner">' + state + "</p>" + progress;
    gfPollTimer = setTimeout(() => gfPoll(runId), 700);
  } catch (error) {
    gfRunId = null;
    $("#gf-cancel").hidden = true;
    $("#gf-run").disabled = false;
    $("#gf-stats").innerHTML = "";
    toast(error.message, true);
  }
}

$("#gf-cancel").addEventListener("click", async () => {
  if (!gfRunId) return;
  try {
    const response = await api("/api/simulations/" + encodeURIComponent(gfRunId) + "/cancel", {
      method: "POST",
    });
    if (response.run.status === "cancelling") toast("Останавливаю расчёт…");
    else if (response.run.status !== "cancelled") toast("Forge ещё запускается — повторите отмену", true);
  } catch (error) {
    toast(error.message, true);
  }
});

$("#gf-run").addEventListener("click", async (ev) => {
  if (!gfDeck) return;
  ev.target.disabled = true;
  $("#gf-stats").innerHTML = '<p class="meta spinner">считаю…</p>';
  try {
    const engine = $("#gf-engine").value || "internal";
    const seedValue = $("#gf-seed").value.trim();
    const r = await api("/api/decks/" + gfDeck.id + "/simulations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        engine,
        games: parseInt($("#gf-games").value, 10),
        seed: seedValue === "" ? null : parseInt(seedValue, 10),
        background: engine !== "internal",
      }),
    });
    if (r.run) {
      gfRunId = r.run.id;
      gfPoll(gfRunId);
      return;
    }
    gfRenderSimulation(r.simulation);
  } catch (e) {
    $("#gf-stats").innerHTML = "";
    toast(e.message, true);
  } finally {
    if (!gfRunId) ev.target.disabled = false;
  }
});

function gfRenderWinCurve(turns) {
  const points = Object.keys(turns || {})
    .map((turn) => ({turn: Number(turn), rate: Number(turns[turn])}))
    .filter((point) => Number.isFinite(point.turn) && Number.isFinite(point.rate))
    .sort((left, right) => left.turn - right.turn);
  if (!points.length) return '<p class="meta">Движок не вернул распределение побед по ходам.</p>';
  const bars = points.map((point) => {
    const height = Math.max(2, Math.min(100, point.rate));
    return '<div class="gfcurve-col"><div class="gfcurve-bar" style="height:' + height +
      '%" title="К ходу ' + point.turn + ': ' + point.rate + '%"><span>' +
      esc(point.rate) + '%</span></div><em>' + esc(point.turn) + "</em></div>";
  }).join("");
  return '<section class="gfcurve-section"><h4>Кумулятивная вероятность победы по ходам</h4>' +
    '<div class="gfcurve" role="img" aria-label="Вероятность победы по ходам">' + bars +
    '</div><p class="meta">Высота столбца — доля всех партий, выигранных не позднее указанного хода.</p></section>';
}

function gfRenderGameRecords(result) {
  const records = Array.isArray(result.game_records) ? result.game_records : [];
  if (!records.length) {
    return '<section class="gf-games"><h4>Отдельные партии</h4>' +
      '<p class="meta">Движок вернул только общую статистику. Записей отдельных партий нет.</p></section>';
  }
  const shown = records.slice(0, 20);
  const labels = {win: "Победа", loss: "Поражение", draw: "Ничья", unknown: "Неизвестно"};
  const actionText = (action) => {
    const player = action.player ? action.player + ": " : "";
    if (action.type === "turn_began") return "Ход " + action.turn + " — " + (action.player || "—");
    if (action.type === "land_played") return player + "земля " + (action.card || "—");
    if (action.type === "spell_cast") return player + "разыграна " + (action.card || "—") +
      (action.targets ? " → " + action.targets : "");
    if (action.type === "ability_activated") return player + "способность " + (action.card || "—") +
      (action.targets ? " → " + action.targets : "");
    if (action.type === "spell_resolved") return "Разрешилась " + (action.card || "—");
    if (action.type === "spell_fizzled") return "Не разрешилась " + (action.card || "—");
    if (action.type === "ability_fizzled") return "Не сработала способность " + (action.card || "—");
    if (action.type === "player_damaged") return (action.player || "Игрок") +
      " получает " + action.amount + " урона от " + (action.source || "—");
    if (action.type === "life_changed") return (action.player || "Игрок") +
      ": жизни " + action.from + " → " + action.to;
    if (action.type === "game_finished") return "Игра завершена · победитель " + (action.winner || "—");
    return "";
  };
  const rows = shown.map((game, position) => {
    const outcome = String(game.outcome || "unknown").toLowerCase();
    const replay = game.replay || {};
    const actions = (Array.isArray(game.actions) ? game.actions : [])
      .map(actionText).filter(Boolean);
    const actionPreview = actions.length
      ? '<details class="gf-actions"><summary>' + actions.length +
        '</summary><ol>' + actions.slice(0, 80).map((line) => '<li>' + esc(line) + '</li>').join("") +
        '</ol>' + (actions.length > 80 ? '<p class="meta">Показаны первые 80 ключевых событий.</p>' : "") +
        '</details>'
      : '<span class="meta">—</span>';
    return '<tr class="' + esc(outcome) + '"><td>' + esc(game.index || position + 1) +
      '</td><td><b>' + esc(labels[outcome] || labels.unknown) + '</b></td><td>' +
      esc(game.turn == null ? "—" : game.turn) + '</td><td>' +
      esc(game.end_reason || "—") + '</td><td><code>' +
      esc(replay.seed == null ? result.seed == null ? "—" : result.seed : replay.seed) +
      '</code></td><td>' + actionPreview + '</td></tr>';
  }).join("");
  const omitted = records.length > shown.length
    ? '<p class="meta">Показаны первые ' + shown.length + ' из ' + records.length +
      '. Полный список доступен через API эксперимента.</p>' : "";
  const traced = records.filter((game) => game.trace_available).length;
  return '<details class="gf-games" open><summary>Отдельные партии — ' + records.length +
    '</summary><div class="gf-table-wrap"><table><thead><tr><th>№</th><th>Итог</th>' +
    '<th>Ход</th><th>Причина завершения</th><th>Seed</th><th>Ключевые события</th></tr></thead><tbody>' +
    rows + '</tbody></table></div>' + omitted +
    '<p class="meta"><b>Уровень данных:</b> итоги партий. Полная последовательность действий ' +
    (traced === records.length ? "доступна; внутренние рассуждения AI и пасы приоритета не записываются."
      : "пока не записывается Forge.") + '</p></details>';
}

function gfRenderDiagnostics(diagnostics) {
  if (!diagnostics || !diagnostics.games_analyzed) return "";
  const metrics = diagnostics.metrics || {};
  const lands = metrics.no_land_by_turn_2 || {};
  const spells = metrics.no_spell_by_turn_4 || {};
  const findings = (diagnostics.findings || []).map((item) =>
    '<li class="' + esc(item.severity || "info") + '"><b>' + esc(item.title) +
    '</b><span>' + esc(item.evidence || "") + '</span></li>'
  ).join("");
  const casts = (diagnostics.top_casts || []).slice(0, 8).map((item) =>
    '<li><b>' + esc(item.card) + '</b><span>' + esc(item.casts) +
    ' раз · в ' + esc(item.games) + ' партиях</span></li>'
  ).join("");
  const finishers = (diagnostics.winning_finishers || []).map((item) =>
    '<li><b>' + esc(item.card) + '</b><span>' + esc(item.wins) + ' побед</span></li>'
  ).join("");
  return '<section class="gf-diagnostics"><div class="gf-diag-head"><div><span>Диагностика по событиям</span>' +
    '<h4>' + diagnostics.games_analyzed + ' разобранных партий</h4></div><em>' +
    (diagnostics.sample_sufficient ? "первичная выборка" : "данных пока мало") + '</em></div>' +
    '<div class="gf-diag-metrics"><div><b>' + esc(lands.pct == null ? "—" : lands.pct + "%") +
    '</b><span>без земли к ходу 2<br>' + esc(lands.games || 0) + ' из ' + esc(lands.total || 0) +
    '</span></div><div><b>' + esc(spells.pct == null ? "—" : spells.pct + "%") +
    '</b><span>без заклинания к ходу 4<br>' + esc(spells.games || 0) + ' из ' +
    esc(spells.total || 0) + '</span></div><div><b>' +
    esc(metrics.median_first_spell_turn == null ? "—" : metrics.median_first_spell_turn) +
    '</b><span>медианный первый<br>розыгрыш</span></div></div>' +
    (findings ? '<ul class="gf-diag-findings">' + findings + '</ul>' : "") +
    '<div class="gf-diag-lists">' +
    (casts ? '<div><h5>Чаще всего разыгрывались</h5><ul>' + casts + '</ul></div>' : "") +
    (finishers ? '<div><h5>Последнее заклинание перед победой</h5><ul>' + finishers + '</ul></div>' : "") +
    '</div><p class="meta">Вывод построен по фактическим событиям. Он не знает внутренних причин выбора AI.</p></section>';
}

function gfRenderSimulation(simulation) {
  if (simulation.engine === "internal" && simulation.goldfish) {
    gfRenderStats(simulation.goldfish);
    return;
  }
  const result = simulation.simulation || {};
  const coverage = simulation.coverage || {};
  const turns = result.wins_by_turn || {};
  const unsupported = coverage.unsupported || [];
  const completed = result.games_completed == null ? result.games : result.games_completed;
  const duration = result.duration_ms == null ? "—" :
    (result.duration_ms < 1000 ? result.duration_ms + " мс" : (result.duration_ms / 1000).toFixed(1) + " с");
  const summary = result.win_rate == null ? "—" : result.win_rate + "%";
  const interval = result.win_rate_ci95 || {};
  const confidence = completed == null ? "" :
    (completed < 30 ? "техническая проверка, данных мало" :
      completed < 200 ? "предварительная оценка" : "статистическая серия");
  const gamesPerSecond = result.duration_ms && completed
    ? (completed * 1000 / result.duration_ms).toFixed(1) : "—";
  const rate = Number(result.win_rate);
  let verdictTitle = "Данных недостаточно";
  let verdictText = "Запустите хотя бы 30 партий для предварительной оценки, лучше 200 — для устойчивой.";
  let verdictClass = "warn";
  if (completed >= 30 && Number.isFinite(rate)) {
    if (rate >= 75) {
      verdictTitle = "План колоды запускается устойчиво";
      verdictText = "Против контрольной колоды без сопротивления колода завершает большинство партий. Дальше проверяйте скорость победы и матчи с взаимодействием.";
      verdictClass = "good";
    } else if (rate >= 45) {
      verdictTitle = "Колода срабатывает нестабильно";
      verdictText = "Даже без сопротивления заметная доля партий не заканчивается победой. Смотрите ход победы и повторите серию после правок.";
    } else {
      verdictTitle = "Колода часто не реализует план";
      verdictText = "Низкий результат против контрольной колоды указывает на проблемы самой сборки или решений AI. Это не турнирный винрейт.";
      verdictClass = "bad";
    }
  }
  $("#gf-stats").innerHTML =
    '<section class="gf-verdict ' + verdictClass + '"><div><span>Вывод</span><h3>' +
      esc(verdictTitle) + '</h3><p>' + esc(verdictText) + '</p></div><strong>' +
      esc(summary) + '<small>побед против ' + esc(result.opponent || "контрольной колоды") + '</small></strong></section>' +
    '<div class="statgrid"><div class="statbox"><h4>Движок</h4><div class="statbig">' +
      esc(simulation.engine_title || simulation.engine) +
      '</div><div class="meta">' + esc(simulation.engine_version || "—") + "</div></div>" +
    '<div class="statbox"><h4>Победы</h4><div class="statbig">' + esc(summary) +
      '</div><div class="meta">95% ДИ ' +
      esc(interval.lower == null ? "—" : interval.lower + "–" + interval.upper + "%") +
      " · " + esc(confidence) + "</div><div class=\"meta\">" +
      esc(result.wins == null ? "—" : result.wins) + " побед · " +
      esc(result.losses == null ? "—" : result.losses) + " поражений · " +
      esc(result.draws == null ? "—" : result.draws) + " ничьих · медианный ход " +
      esc(result.median_win_turn == null ? "—" : result.median_win_turn) + "</div></div>" +
    '<div class="statbox"><h4>Сыграно</h4><div class="statbig">' + esc(completed == null ? "—" : completed) +
      '</div><div class="meta">из ' + esc(result.games == null ? "—" : result.games) +
      " · " + esc(duration) + "</div></div>" +
    '<div class="statbox"><h4>Темп расчёта</h4><div class="statbig">' +
      esc(gamesPerSecond) + '</div><div class="meta">партий в секунду</div></div>' +
    '<div class="statbox"><h4>Покрытие</h4><div class="statbig">' +
      esc(coverage.supported_pct == null ? "—" : coverage.supported_pct + "%") +
      '</div><div class="meta">' + esc(coverage.supported == null ? "—" : coverage.supported) +
      " из " + esc(coverage.cards == null ? "—" : coverage.cards) + " экземпляров</div></div>" +
    '<div class="statbox"><h4>Повтор прогона</h4><div class="statbig">seed ' +
      esc(result.seed == null ? "—" : result.seed) + '</div><div class="meta">соперник: ' +
      esc(result.opponent || "—") + " · режим " + esc(result.game_type || "—") + "</div></div></div>" +
    gfRenderWinCurve(turns) +
    gfRenderDiagnostics(result.diagnostics) +
    gfRenderGameRecords(result) +
    '<div class="gf-next"><h4>Как читать результат</h4><ol>' +
      '<li><b>Победы</b> показывают, завершает ли колода свой план без нормального сопротивления.</li>' +
      '<li><b>Медианный ход</b> — типичная скорость только выигранных партий.</li>' +
      '<li><b>Кривая по ходам</b> показывает, когда накапливаются победы и где колода обычно тормозит.</li>' +
      '<li>Для сравнения двух версий используйте одинаковые число партий и seed.</li></ol></div>' +
    (unsupported.length ? '<div class="gfnote bad">Не поддержаны: ' +
      unsupported.map(esc).join(", ") + "</div>" : "") +
    ((simulation.warnings || []).length ? '<div class="gfnote"><b>Ограничения прогона:</b><ul><li>' +
      (simulation.warnings || []).map(esc).join("</li><li>") + "</li></ul></div>" : "");
}

function gfRenderStats(g) {
  const dist = g.land_distribution || {};
  const max = Math.max(1, ...Object.values(dist));
  const bars = Object.keys(dist).map((n) => {
    const count = dist[n];
    const pct = (100 * count / g.games).toFixed(0);
    const keepable = Number(n) >= 2 && Number(n) <= 5;
    return '<div class="b' + (keepable ? " good" : "") + '" style="height:' +
      Math.round((count / max) * 100) + '%">' +
      (count ? "<span>" + pct + "%</span>" : "") +
      "<em>" + n + "</em></div>";
  }).join("");

  const turns = g.playable_by_turn || {};
  const turnRows = Object.keys(turns)
    .map((t) => "ход " + t + " — " + turns[t] + "%")
    .join(" · ");

  const games = Math.max(1, Number(g.games || 1));
  const pct = (count) => Math.round(1000 * count / games) / 10;
  const screw = pct(Number(dist[0] || 0) + Number(dist[1] || 0));
  const flood = pct(Number(dist[6] || 0) + Number(dist[7] || 0));
  const landPct = g.library ? Math.round(1000 * g.lands_in_library / g.library) / 10 : 0;
  const reach3 = Number((g.reach_3_lands || {}).pct || 0);
  const reach4 = Number((g.reach_4_lands || {}).pct || 0);
  const firstPlayable = Number(turns[1] || 0);
  const findings = [];
  if (screw >= 15) findings.push('<li class="bad"><b>' + screw + '% рук с 0–1 землёй.</b> Высокий риск муллигана или пропуска ленддропа.</li>');
  else findings.push('<li class="good"><b>' + screw + '% рук с 0–1 землёй.</b> Риск мана-скрю по сырой семёрке умеренный.</li>');
  if (flood >= 12) findings.push('<li class="warn"><b>' + flood + '% рук с 6–7 землями.</b> Проверьте, не слишком ли часто рука ничего не делает.</li>');
  else findings.push('<li class="good"><b>' + flood + '% рук с 6–7 землями.</b> Тяжёлый флуд встречается нечасто.</li>');
  if (reach3 < 80) findings.push('<li class="bad"><b>Третья земля есть только в ' + reach3 + '% партий.</b> Без рампы колода часто не выйдет на три маны вовремя.</li>');
  else findings.push('<li class="good"><b>Третья земля есть в ' + reach3 + '% партий.</b> Базовые ленддропы выглядят надёжно.</li>');
  if (firstPlayable < 25) findings.push('<li class="warn"><b>На первом ходу есть заклинание лишь в ' + firstPlayable + '% партий.</b> Это нормально для медленной или комбо-колоды, но показывает пассивный старт.</li>');

  let verdict = "Мана-база выглядит ровно";
  let verdictClass = "good";
  if (screw >= 15 || reach3 < 80) {
    verdict = "Есть риск нехватки маны";
    verdictClass = "bad";
  } else if (flood >= 12 || reach4 < 65) {
    verdict = "Есть вопросы к темпу руки";
    verdictClass = "warn";
  }

  $("#gf-stats").innerHTML = '<section class="gf-verdict ' + verdictClass + '"><div><span>Вывод по стартовым рукам</span><h3>' +
    esc(verdict) + '</h3><p>' + esc(g.lands_in_library) + ' земель из ' + esc(g.library) +
    ' (' + esc(landPct) + '%). Это анализ перемешивания, а не симуляция карт.</p></div><strong>' +
    esc(g.keepable_pct) + '%<small>рук с 2–5 землями</small></strong></section>' +
  '<div class="gf-findings"><h4>Что обнаружено</h4><ul>' + findings.join("") + '</ul></div>' +
  '<div class="statgrid">' +
    '<div class="statbox"><h4>Играбельных рук</h4><div class="statbig">' +
      g.keepable_pct + '%</div><div class="meta">2–5 земель в семёрке</div></div>' +
    '<div class="statbox"><h4>Земель в руке</h4><div class="statbig">' +
      g.avg_lands_in_hand + '</div><div class="meta">в колоде ' + g.lands_in_library +
      " из " + g.library + "</div></div>" +
    '<div class="statbox"><h4>Распределение земель в семёрке</h4>' +
      '<div class="gfbar">' + bars + "</div></div>" +
    '<div class="statbox"><h4>3 земли к ходу</h4><div class="statbig">' +
      (g.reach_3_lands.avg_turn == null ? "—" : g.reach_3_lands.avg_turn) +
      '</div><div class="meta">успевает в ' + g.reach_3_lands.pct + '% партий</div></div>' +
    '<div class="statbox"><h4>4 земли к ходу</h4><div class="statbig">' +
      (g.reach_4_lands.avg_turn == null ? "—" : g.reach_4_lands.avg_turn) +
      '</div><div class="meta">успевает в ' + g.reach_4_lands.pct + '% партий</div></div>' +
    '<div class="statbox"><h4>Средняя МС в руке</h4><div class="statbig">' +
      (g.avg_hand_mv == null ? "—" : g.avg_hand_mv) +
      '</div><div class="meta">без земель</div></div>' +
  "</div>" +
  '<div class="gf-turns"><h4>Есть хотя бы одно заклинание по доступной мане</h4><p>' + esc(turnRows) + "</p></div>" +
  '<div class="gf-next"><h4>Что проверить дальше</h4><ol>' +
    '<li>Нажмите «Раздать руку» несколько раз и оцените не только земли, но и наличие ключевых карт.</li>' +
    '<li>Для рампы, кантрипов, MDFC и комбо переключитесь на Forge: этот быстрый режим их намеренно не моделирует.</li>' +
    '<li>После изменения списка повторите 1000 рук с тем же seed и сравните риски.</li></ol></div>' +
  '<div class="gfnote"><b>Допущения расчёта:</b> ' +
    (g.assumptions || []).map(esc).join("; ") + ".</div>";
}
