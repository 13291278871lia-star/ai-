/* ==========================================================================
   保險資訊與顧問知識庫 — 新聞要訊 / 客戶關注 / 香港 vs 內地 / 香港 vs 新加坡
   資料來源：assets/insurance-insights/*.json
   ========================================================================== */

const DATA_BASE = "/assets/insurance-insights/";
const TABS = [
  { id: "news", no: "01", title: "新聞要訊", desc: "AIA 動態、監管與市場消息，附來源及前線意義" },
  { id: "concerns", no: "02", title: "客戶關注", desc: "客戶最常問的問題與可用的解答框架" },
  { id: "mainland", no: "03", title: "香港 vs 內地", desc: "制度、產品、稅務與安全網的差異" },
  { id: "singapore", no: "04", title: "香港 vs 新加坡", desc: "兩個成熟市場的定位與保障安排" },
];

const state = {
  tab: "news",
  news: { region: "", category: "", query: "" },
  concerns: { category: "", query: "" },
  loaded: {},
};

function esc(value = "") {
  return String(value).replace(/[&<>'"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[c]));
}

function safeUrl(value = "") {
  return /^https?:\/\//i.test(value) ? esc(value) : "#";
}

function unique(values) {
  return [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b, "zh-Hant"));
}

function loadingBlock(label) {
  return `<div class="insights-loading"><span></span><p>正在載入${esc(label)}…</p></div>`;
}

function errorBlock(label, message) {
  return `<div class="insights-empty"><b>暫時未能載入${esc(label)}</b><p>${esc(message || "請確認平台已啟動，然後按「重新載入資料」。")}</p></div>`;
}

export function panel() {
  const tabs = TABS.map((tab) => `<button type="button" class="insights-tab ${tab.id === "news" ? "is-active" : ""}" data-insight-tab="${tab.id}"><span>${tab.no}</span><div><b>${tab.title}</b><small>${tab.desc}</small></div></button>`).join("");
  const panels = TABS.map((tab) => `<section class="insight-panel ${tab.id === "news" ? "is-active" : ""}" data-insight-panel="${tab.id}">${loadingBlock(tab.title)}</section>`).join("");
  return `<section class="page insights-hero"><div class="insights-hero-copy"><p class="eyebrow">保險資訊與顧問知識庫 · AIA 香港內部使用</p><h1>市場在變，<br>先看懂，再開口。</h1><p>把 AIA 動態、市場消息、客戶關注與市場對比放在同一個地方。本區以 AIA 香港的產品、指引及合規要求為最終依據；同業消息只作市場背景。</p></div><div class="insights-hero-side"><div><b>01</b><span>新聞要訊</span></div><div><b>02</b><span>客戶關注</span></div><div><b>03</b><span>市場對比</span></div><small>資料更新：<span id="insightsUpdatedAt">2026-12-04</span></small></div></section>
  <nav class="page insights-tabs" aria-label="保險資訊與顧問知識庫分類">${tabs}</nav>
  <div class="page insights-note"><b>使用原則</b><span>本區供 AIA 香港內部使用，不構成產品建議、法律或稅務意見。AIA 內容以公司最新批准文件為準；同業資料只作比較，不構成推薦。</span><button type="button" class="text-button" id="refreshInsights">重新載入資料</button></div>
  <div class="page insights-panels">${panels}</div>`;
}

function newsCard(item) {
  const search = [item.title, item.summary, item.impact, item.clientQuestion, item.region, item.category, item.sourceName].join(" ").toLowerCase();
  return `<article class="news-card" data-region="${esc(item.region)}" data-category="${esc(item.category)}" data-search="${esc(search)}"><div class="news-meta"><span class="news-date">${esc(item.date)}</span><span class="news-region">${esc(item.region)}</span><span class="news-category">${esc(item.category)}</span></div><h3>${esc(item.title)}</h3><p class="news-summary">${esc(item.summary)}</p><div class="news-insight"><div><span>前線意義</span><p>${esc(item.impact)}</p></div><div><span>客戶可能問</span><p class="news-question">${esc(item.clientQuestion)}</p></div></div><div class="news-footer"><a href="${safeUrl(item.sourceUrl)}" target="_blank" rel="noreferrer">來源：${esc(item.sourceName)} ↗</a><span>${item.verified ? "已核對" : "待核對"} · ${esc(item.sourceDate || item.date)}</span></div></article>`;
}

function renderNews(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const regions = unique(items.map((item) => item.region));
  const categories = unique(items.map((item) => item.category));
  const cards = items.map(newsCard).join("");
  return `<div class="insights-toolbar"><div class="insights-filters"><label><span>地區</span><select data-news-filter="region"><option value="">全部地區</option>${regions.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("")}</select></label><label><span>類別</span><select data-news-filter="category"><option value="">全部類別</option>${categories.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("")}</select></label><label class="insights-search"><span>搜尋</span><input type="search" data-news-filter="query" placeholder="輸入關鍵字，例如：分紅、稅務、理賠"></label></div><div class="insights-count" id="newsCount">${items.length} 則消息</div></div><div class="news-grid" id="newsGrid">${cards}</div>
  <details class="insights-guide"><summary><div><span>更新方法</span><h3>怎樣收集及加入新聞？</h3></div><small>每週 10 分鐘 · 人工覆核</small></summary><div class="insights-guide-body"><ol><li><b>先看 AIA 與官方來源：</b>先看 AIA 香港新聞稿及公司公告，再看保監局、金融監管總局、MAS／LIA；媒體只作線索。</li><li><b>只留 1–3 則：</b>優先選會影響客戶理解或銷售合規的消息，不要堆砌。</li><li><b>填五個欄位：</b>日期、地區、標題、事實摘要、前線意義；另加「客戶可能問」。</li><li><b>貼上原始連結：</b>連到官方或原文，不要只貼截圖或轉述。</li><li><b>人工覆核：</b>由持牌同事或主管確認沒有保證回報、跨境招攬或稅務結論，才可發佈。</li></ol><p>技術上，把內容加入 <code>assets/insurance-insights/news.json</code> 即可；亦可先執行 <code>python3 tools/collect-insurance-news.py</code> 產生草稿，再人工挑選及改寫。詳細步驟見 <code>保險情報-更新指南.md</code>。</p><div class="warning">不要把媒體標題直接當成事實；不要加入未經核實的數字、回報承諾或「政府全額保障」等說法。</div></div></details>`;
}

function concernCard(item) {
  const search = [item.question, item.worry, item.category, item.talk, (item.steps || []).map((step) => step.text).join(" ")].join(" ").toLowerCase();
  const steps = (item.steps || []).map((step, index) => `<article><span>${String(index + 1).padStart(2, "0")}</span><div><h4>${esc(step.label)}</h4><p>${esc(step.text)}</p></div></article>`).join("");
  const avoid = (item.avoid || []).map((text) => `<span>${esc(text)}</span>`).join("");
  const proof = (item.proof || []).map((link) => `<a href="${safeUrl(link.url)}" target="_blank" rel="noreferrer">${esc(link.label)} ↗</a>`).join("");
  return `<details class="concern-card" data-category="${esc(item.category)}" data-search="${esc(search)}"><summary><div class="concern-head"><span class="concern-category">${esc(item.category)}</span><h3>${esc(item.question)}</h3><p>${esc(item.worry)}</p></div><span class="concern-toggle">展開解答</span></summary><div class="concern-body"><div class="concern-steps">${steps}</div><div class="concern-talk"><div><span>可以這樣說</span><p>${esc(item.talk)}</p></div><button type="button" class="text-button" data-copy-talk>複製話術</button></div>${avoid ? `<div class="concern-avoid"><span>不要說</span><div>${avoid}</div></div>` : ""}${proof ? `<div class="concern-proof"><span>資料來源</span><div>${proof}</div></div>` : ""}</div></details>`;
}

function renderConcerns(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const categories = unique(items.map((item) => item.category));
  return `<div class="insights-toolbar"><div class="insights-filters"><label><span>類別</span><select data-concern-filter="category"><option value="">全部類別</option>${categories.map((value) => `<option value="${esc(value)}">${esc(value)}</option>`).join("")}</select></label><label class="insights-search"><span>搜尋</span><input type="search" data-concern-filter="query" placeholder="輸入客戶原話、產品或情境"></label></div><div class="insights-toolbar-actions"><button type="button" class="text-button" id="expandConcerns">全部展開</button><span class="insights-count" id="concernCount">${items.length} 個問題</span></div></div><div class="concern-list" id="concernList">${items.map(concernCard).join("")}</div><div class="insights-footnote">解答框架是「先同理 → 再澄清 → 後行動」。遇到個案、法律或稅務問題，請交由主管或專業顧問處理。</div>`;
}

function compareTable(groups) {
  return `<div class="compare-scroll"><table class="insight-compare-table"><thead><tr><th>比較項目</th><th>香港</th><th class="compare-other">其他市場</th><th>前線怎麼說</th></tr></thead><tbody>${(groups || []).map((group) => `<tr class="compare-group-row"><th colspan="4">${esc(group.label)}</th></tr>${(group.rows || []).map((row) => `<tr><td class="compare-topic">${esc(row.topic)}</td><td>${esc(row.hk)}</td><td class="compare-other">${esc(row.other)}</td><td class="compare-takeaway">${esc(row.takeaway)}</td></tr>`).join("")}`).join("")}</tbody></table></div>`;
}

function renderAia(data) {
  if (!data || !Array.isArray(data.points) || !data.points.length) return "";
  const points = data.points.map((point) => `<article class="aia-point"><span>${esc(point.label)}</span><p>${esc(point.text)}</p><small>${esc(point.source)}</small></article>`).join("");
  return `<section class="compare-block aia-position"><div class="compare-block-head"><div><span>${esc(data.eyebrow || "AIA 在香港的位置")}</span><h3>${esc(data.title || "")}</h3></div><small>AIA 香港</small></div><div class="aia-points">${points}</div><p class="aia-note">${esc(data.note || "")}</p></section>`;
}

function renderCompare(data, kind) {
  const aia = renderAia(data.aia);
  const verdicts = (data.verdicts || []).map((item) => `<article class="verdict-card"><span>${esc(item.label)}</span><div class="verdict-split"><div><small>香港</small><p>${esc(item.hk)}</p></div><div><small>${kind === "mainland" ? "內地" : "新加坡"}</small><p>${esc(item.other)}</p></div></div><em>${esc(item.note)}</em></article>`).join("");
  const advantages = (data.advantages || []).map((item) => `<article class="advantage-card"><h4>${esc(item.title)}</h4><p>${esc(item.text)}</p><small>${esc(item.source)}</small></article>`).join("");
  const cautions = (data.cautions || []).map((item) => `<li>${esc(item)}</li>`).join("");
  const sources = (data.sources || []).map((item) => `<li><a href="${safeUrl(item.url)}" target="_blank" rel="noreferrer">${esc(item.name)} ↗</a><span>${esc(item.date || "")}</span></li>`).join("");
  const otherLabel = kind === "mainland" ? "內地" : "新加坡";
  return `<section class="compare-intro"><div><p class="eyebrow">${esc(data.title)}</p><h2>${esc(data.subtitle)}</h2></div><span>資料更新：${esc(data.updatedAt)}</span></section>${aia}<div class="verdict-grid">${verdicts}</div><section class="compare-block"><div class="compare-block-head"><div><span>逐項對比</span><h3>把差異放回客戶情境</h3></div><small>香港 · ${otherLabel}</small></div>${compareTable(data.groups)}</section><section class="compare-block"><div class="compare-block-head"><div><span>香港的相對優勢</span><h3>可以講，但要講得準</h3></div></div><div class="advantage-grid">${advantages}</div></section><section class="compare-block compare-caution"><div><span>不要把優勢講成保證</span><h3>需要主動說明的限制</h3></div><ul>${cautions}</ul></section><section class="compare-sources"><div><span>資料來源</span><h3>引用前請核對日期及原文</h3></div><ul>${sources}</ul><p class="warning">${esc(data.disclaimer)}</p></section>`;
}

function applyNewsFilters() {
  const grid = document.querySelector("#newsGrid");
  if (!grid) return;
  const cards = [...grid.querySelectorAll(".news-card")];
  let visible = 0;
  cards.forEach((card) => {
    const matchRegion = !state.news.region || card.dataset.region === state.news.region;
    const matchCategory = !state.news.category || card.dataset.category === state.news.category;
    const matchQuery = !state.news.query || (card.dataset.search || "").includes(state.news.query);
    const show = matchRegion && matchCategory && matchQuery;
    card.hidden = !show;
    if (show) visible += 1;
  });
  const count = document.querySelector("#newsCount");
  if (count) count.textContent = `${visible} 則消息`;
}

function applyConcernFilters() {
  const list = document.querySelector("#concernList");
  if (!list) return;
  const cards = [...list.querySelectorAll(".concern-card")];
  let visible = 0;
  cards.forEach((card) => {
    const matchCategory = !state.concerns.category || card.dataset.category === state.concerns.category;
    const matchQuery = !state.concerns.query || (card.dataset.search || "").includes(state.concerns.query);
    const show = matchCategory && matchQuery;
    card.hidden = !show;
    if (show) visible += 1;
  });
  const count = document.querySelector("#concernCount");
  if (count) count.textContent = `${visible} 個問題`;
}

function setTab(id, scroll = false) {
  if (!TABS.some((tab) => tab.id === id)) return;
  state.tab = id;
  document.querySelectorAll("[data-insight-tab]").forEach((button) => button.classList.toggle("is-active", button.dataset.insightTab === id));
  document.querySelectorAll("[data-insight-panel]").forEach((panel) => panel.classList.toggle("is-active", panel.dataset.insightPanel === id));
  try { history.replaceState(null, "", `#${id}`); } catch (error) { /* ignore */ }
  if (scroll) document.querySelector(".insights-tabs")?.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function fetchJson(name) {
  const response = await fetch(`${DATA_BASE}${name}.json?ts=${Date.now()}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function loadOne(kind, name, render) {
  const target = document.querySelector(`[data-insight-panel="${kind}"]`);
  if (!target) return;
  target.innerHTML = loadingBlock(TABS.find((tab) => tab.id === kind)?.title || "資料");
  try {
    const data = await fetchJson(name);
    target.innerHTML = render(data);
    state.loaded[kind] = true;
    const updated = document.querySelector("#insightsUpdatedAt");
    if (updated && data.updatedAt) updated.textContent = data.updatedAt;
    if (kind === "news") applyNewsFilters();
    if (kind === "concerns") applyConcernFilters();
  } catch (error) {
    target.innerHTML = errorBlock(TABS.find((tab) => tab.id === kind)?.title || "資料", error.message);
  }
}

async function copyText(text, button, doneLabel = "已複製") {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    const original = button.textContent;
    button.textContent = doneLabel;
    window.setTimeout(() => { button.textContent = original; }, 1500);
  } catch (error) {
    button.textContent = "請手動選取";
  }
}

function bindPanelEvents() {
  document.querySelectorAll("[data-insight-tab]").forEach((button) => button.addEventListener("click", () => setTab(button.dataset.insightTab, true)));
  document.querySelector("#refreshInsights")?.addEventListener("click", () => loadInsights(true));
  const panels = document.querySelector(".insights-panels");
  if (!panels) return;
  panels.addEventListener("input", (event) => {
    const newsInput = event.target.closest("[data-news-filter]");
    if (newsInput) {
      const key = newsInput.dataset.newsFilter;
      state.news[key] = key === "query" ? newsInput.value.trim().toLowerCase() : newsInput.value;
      applyNewsFilters();
      return;
    }
    const concernInput = event.target.closest("[data-concern-filter]");
    if (concernInput) {
      const key = concernInput.dataset.concernFilter;
      state.concerns[key] = key === "query" ? concernInput.value.trim().toLowerCase() : concernInput.value;
      applyConcernFilters();
    }
  });
  panels.addEventListener("click", (event) => {
    const expand = event.target.closest("#expandConcerns");
    if (expand) {
      const cards = [...document.querySelectorAll("#concernList .concern-card:not([hidden])")];
      const shouldOpen = cards.some((card) => !card.open);
      cards.forEach((card) => { card.open = shouldOpen; });
      expand.textContent = shouldOpen ? "全部收起" : "全部展開";
      return;
    }
    const copy = event.target.closest("[data-copy-talk]");
    if (copy) copyText(copy.closest(".concern-talk")?.querySelector("p")?.innerText || "", copy);
  });
}

function loadInsights(force = false) {
  if (force) {
    Object.keys(state.loaded).forEach((key) => delete state.loaded[key]);
  }
  loadOne("news", "news", (data) => renderNews(data));
  loadOne("concerns", "concerns", (data) => renderConcerns(data));
  loadOne("mainland", "hk-mainland", (data) => renderCompare(data, "mainland"));
  loadOne("singapore", "hk-singapore", (data) => renderCompare(data, "singapore"));
}

export function bind() {
  if (!document.querySelector(".insights-panels")) return;
  const hash = (window.location.hash || "").replace("#", "");
  setTab(TABS.some((tab) => tab.id === hash) ? hash : state.tab, false);
  bindPanelEvents();
  loadInsights(false);
}
