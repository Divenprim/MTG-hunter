"use strict";

const BAN_FORMATS = {
  standard: "Standard", pioneer: "Pioneer", modern: "Modern", pauper: "Pauper",
  legacy: "Legacy", vintage: "Vintage", commander: "Commander",
  historic: "Historic", alchemy: "Alchemy", timeless: "Timeless", brawl: "Brawl",
  competitivebrawl: "Competitive Brawl", standardbrawl: "Standard Brawl",
  paupercommander: "Pauper Commander", duel: "Duel Commander",
  penny: "Penny Dreadful", oldschool: "Old School", premodern: "Premodern",
  future: "Будущий Standard", oathbreaker: "Oathbreaker", predh: "PreDH",
  gladiator: "Gladiator", tlr: "Tiny Leaders Reborn",
};
let banData = null;
let banRequest = 0;
let banTimer;

function banRender() {
  if (!banData) return;
  const query = $("#ban-search").value.trim().toLowerCase();
  const filtered = banData.cards.filter((card) => card.name.toLowerCase().includes(query));
  const restricted = banData.format === "competitivebrawl"
    ? "Запрещены в качестве командира" : "Ограничены";
  const sections = [["banned", "Запрещены"], ["restricted", restricted]].map(([status, title]) => {
    const cards = filtered.filter((card) => card.status === status);
    if (!cards.length) return "";
    return "<section><h3>" + title + " · " + cards.length + '</h3><div class="ban-grid">' +
      cards.map((card) => {
        const content = (card.image ? '<img loading="lazy" decoding="async" src="' +
          esc(card.image) + '" alt="">' : "") + '<span>' + esc(card.name) + "</span>";
        return card.url ? '<a class="ban-card" href="' + esc(card.url) +
          '" target="_blank" rel="noopener noreferrer">' + content + "</a>" :
          '<button type="button" class="ban-card ghost" data-ban-card="' +
          esc(card.name) + '">' + content + "</button>";
      }).join("") + "</div></section>";
  });
  $("#ban-cards").innerHTML = sections.some(Boolean) ? sections.join("") :
    '<p class="meta">' + (query ? "Совпадений нет." : "В списке формата нет карт.") + "</p>";
}

async function banLoad() {
  const pane = $("#panel-banlists");
  if (!pane.classList.contains("active")) return;
  clearTimeout(banTimer);
  const picker = $("#ban-format");
  const fmt = picker.value;
  const seq = ++banRequest;
  if (banData?.format !== fmt) {
    banData = null;
    $("#ban-cards").textContent = "";
    $("#ban-status").textContent = "Загружаю список…";
  }
  try {
    const data = await api("/api/formats/banlist?format=" + encodeURIComponent(fmt));
    if (seq !== banRequest) return;
    if (picker.options.length !== data.formats.length) {
      picker.replaceChildren(...data.formats.sort((a, b) =>
        (BAN_FORMATS[a] || a).localeCompare(BAN_FORMATS[b] || b)).map(
        (format) => new Option(BAN_FORMATS[format] || format, format)));
      picker.value = fmt;
    }
    if (!banData || banData.checked_at !== data.checked_at || banData.source !== data.source) {
      banData = data;
      banRender();
    }
    const checked = data.checked_at ? new Date(data.checked_at).toLocaleString("ru-RU") : "";
    const source = data.source === "local" ? "Список из установленной базы карт." :
      "Scryfall · проверено " + checked + ".";
    $("#ban-status").textContent = source + (data.refreshing ? " Проверяю обновления…" :
      data.refresh_failed ? " Обновление недоступно. Показаны сохранённые данные." : "");
    banTimer = setTimeout(banLoad, data.refreshing ? 1600 : 15 * 60 * 1000);
  } catch (error) {
    if (seq !== banRequest) return;
    $("#ban-status").textContent = error.message;
    banTimer = setTimeout(banLoad, 60000);
  }
}

$("#ban-format").addEventListener("change", banLoad);
$("#ban-search").addEventListener("input", banRender);
$("#ban-cards").addEventListener("click", (event) => {
  const card = event.target.closest("[data-ban-card]");
  if (card) openCardByName(card.dataset.banCard);
});
