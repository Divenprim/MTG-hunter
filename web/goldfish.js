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
  $("#gf-title").textContent = "Голдфишинг — " + deck.name;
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
    gfLoadPreflight();
  } catch (error) {
    $("#gf-engine-info").textContent = "Не удалось получить список движков";
  }
}

$("#gf-engine").addEventListener("change", () => {
  gfConfigureGames();
  gfEngineInfo();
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
  $("#gf-stats").innerHTML =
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

  $("#gf-stats").innerHTML = '<div class="statgrid">' +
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
  '<p class="meta">Есть что разыграть: ' + esc(turnRows) + "</p>" +
  '<div class="gfnote">Допущения расчёта: ' +
    (g.assumptions || []).map(esc).join("; ") + ".</div>";
}
