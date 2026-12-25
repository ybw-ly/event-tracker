"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));

const state = {
  domain: "all",
  hours: 168,
  country: "all",
  type: "all",
  confidence: 0,
  sourceType: "all",
  q: "",
  watchboard: "all",
  view: "digest",
  events: [],
  searchSignals: [],
  searchInfo: null,
  total: 0,
  offset: 0,
  meta: null,
  watchboards: [],
  sources: [],
  selected: null,
  selectedEvent: null,
  mapPoints: [],
  digest: null,
  expandedTopics: new Set(),
  translations: {},
  transPending: new Set(),
  articles: {},
  // 看板分类 tab（conflict/election/crime/logistics/equipment/other 填在 watchboards 里）
  wbCategory: "all",
  // 地图：底图图层 / 缩放级别 / 平移偏移 / 瓦片缓存与失败计数
  mapLayer: localStorage.getItem("et:maplayer") || "dark",
  mapZoom: 2,
  mapPan: { x: 0, y: 0 },
  mapTiles: new Map(),
  mapTilesFailed: 0,
  mapTilesBroken: false,
  autoQueued: new Set(),
  // 自动翻译：与新闻脉冲共用后端；只扫“视口内 + 非折叠”条目
  // 默认开启自动翻译（仅本机 Ollama）；用户显式关闭（写入 "0"）后才保持关闭
  autoTranslate: (function () { try { return localStorage.getItem("et:auto-translate") !== "0"; } catch (e) { return true; } })(),
  autoTranslateFailures: 0,
  autoTranslatePaused: false,
  autoTranslating: 0,
  autoTranslateQueue: [],
};

const PAGE = 80;
let searchTimer = null;
let pollTimer = null;
let eventsSeq = 0;
let scanTimer = null;
let pumpTimer = null;

/* --- 自动翻译（与新闻脉冲共用后端；并发 2，连败 2 暂停本会话） ---
   翻译请求打到本工具 /api/translate，服务端优先代理新闻脉冲的配置链与缓存。
   扫描策略（2026-11-27 修正过量翻译）：IntersectionObserver 只标“视口内”
   的翻译按钮；折叠区（.hidden）里的按钮永不参与；每次投喂上限 24 条。 */

const AUTO_MAX_QUEUE = 24;
const AUTO_DOM_TARGETS = ["#digest", "#timeline", "#detail"];
let autoObserver = null;
let domWatcher = null;
let attachTimer = null;
const visibleTransIds = new Set();

function renderAutoTranslateToggle() {
  const btn = $("#autoTranslateToggle");
  if (!btn) return;
  btn.classList.toggle("toggle-on", state.autoTranslate);
  btn.textContent = state.autoTranslate ? "自动翻译 · 开" : "自动翻译 · 关";
  btn.title = "滚动浏览时只翻译视野内的非中文摘要；本机 Ollama（qwen3:14b）自动翻译，可随时关闭";
}

function isFolded(el) {
  return Boolean(el && typeof el.closest === "function" && el.closest(".hidden"));
}

function scheduleAutoAttach(delay = 250) {
  if (!autoObserver) return;
  if (attachTimer) clearTimeout(attachTimer);
  attachTimer = setTimeout(attachAutoObserver, delay);
}

function attachAutoObserver() {
  if (!autoObserver) return;
  for (const btn of document.querySelectorAll("[data-translate-id]")) {
    if (btn.dataset.etObs === "1") continue;
    if (isFolded(btn)) continue;   // 折叠内的按钮不挂观察，展开时再挂
    btn.dataset.etObs = "1";
    autoObserver.observe(btn);
  }
}

function setupAutoTranslateObserver() {
  teardownAutoTranslateObserver();
  if (!state.autoTranslate || !("IntersectionObserver" in window)) return;
  autoObserver = new IntersectionObserver((entries) => {
    if (!state.autoTranslate) return;
    for (const entry of entries) {
      const id = entry.target && entry.target.dataset
        ? entry.target.dataset.translateId : null;
      if (!id) continue;
      if (entry.isIntersecting && !isFolded(entry.target)) visibleTransIds.add(id);
      else visibleTransIds.delete(id);
    }
    scheduleAutoScan(200);
  }, { rootMargin: "160px 0px" });
  // 视图切换（筛选/看板/翻页）的全量重渲染后重新挂载观察；
  // 翻译完成本身走就地更新，不会经过 MutationObserver。
  domWatcher = new MutationObserver(() => scheduleAutoAttach());
  for (const sel of AUTO_DOM_TARGETS) {
    const box = $(sel);
    if (box) domWatcher.observe(box, { childList: true, subtree: true });
  }
  attachAutoObserver();
  scheduleAutoScan(300);
}

function teardownAutoTranslateObserver() {
  if (autoObserver) { autoObserver.disconnect(); autoObserver = null; }
  if (domWatcher) { domWatcher.disconnect(); domWatcher = null; }
  if (attachTimer) { clearTimeout(attachTimer); attachTimer = null; }
  visibleTransIds.clear();
  for (const btn of document.querySelectorAll("[data-translate-id][data-et-obs]")) {
    delete btn.dataset.etObs;
  }
}

function scheduleAutoScan(delay = 400) {
  if (!state.autoTranslate) return;
  if (scanTimer) clearTimeout(scanTimer);
  scanTimer = setTimeout(kickAutoTranslate, delay);
}

function kickAutoTranslate() {
  if (!state.autoTranslate || state.autoTranslatePaused) return;
  if (!autoObserver) setupAutoTranslateObserver();
  const wanted = [];
  for (const btn of document.querySelectorAll("[data-translate-id]")) {
    const id = btn.dataset.translateId;
    if (!id || state.autoQueued.has(id)) continue;
    if (!visibleTransIds.has(id) || isFolded(btn)) continue;
    if (state.translations[id] || state.transPending.has(id)) continue;
    const ev = state.events.find(e => e.id === id) || findDigestEvent(id)
      || (state.selectedEvent && state.selectedEvent.id === id ? state.selectedEvent : null);
    const text = ev ? (ev.summary || "").trim() : "";
    if (!text || isMostlyChinese(text)) continue;
    wanted.push({ id, text });
  }
  const room = Math.max(0, AUTO_MAX_QUEUE - state.autoTranslateQueue.length);
  for (const job of wanted.slice(0, room)) {
    state.autoQueued.add(job.id);
    state.autoTranslateQueue.push(job);
  }
  pumpAutoTranslate();
}

async function pumpAutoTranslate() {
  if (!state.autoTranslate || state.autoTranslatePaused) return;
  if (state.autoTranslating >= 2 || !state.autoTranslateQueue.length) return;
  const job = state.autoTranslateQueue.shift();
  state.autoTranslating += 1;
  markPlacePending(job.id);
  try {
    await runAutoJob(job);
  } finally {
    state.autoTranslating -= 1;
    if (state.autoTranslateQueue.length) schedulePump();
  }
}

function schedulePump() {
  if (pumpTimer) clearTimeout(pumpTimer);
  pumpTimer = setTimeout(pumpAutoTranslate, 120);
}

async function runAutoJob(job) {
  try {
    const r = await api("/api/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: job.text.slice(0, 2000), target: "zh" }),
    });
    if (r && r.ok && r.translation && r.translation.trim() !== job.text.trim()) {
      state.translations[job.id] = r;
      state.autoTranslateFailures = 0;
      applyTranslationInPlace(job.id);
    } else {
      unmarkPlacePending(job.id);
    }
  } catch (err) {
    state.autoTranslateFailures += 1;
    unmarkPlacePending(job.id);
    if (state.autoTranslateFailures >= 2 && state.autoTranslate) {
      state.autoTranslatePaused = true;
      state.autoTranslateQueue = [];
      toast("自动翻译暂停：连续失败 2 次；可重开开关或稍后再试");
    }
    console.warn("auto-translate failed:", err && err.message);
  }
}

function setAutoTranslate(enabled, { persist = true } = {}) {
  state.autoTranslate = Boolean(enabled);
  if (persist) localStorage.setItem("et:auto-translate", state.autoTranslate ? "1" : "0");
  if (state.autoTranslate) {
    state.autoTranslateFailures = 0;
    state.autoTranslatePaused = false;
    setupAutoTranslateObserver();
  } else {
    teardownAutoTranslateObserver();
    state.autoTranslateQueue = [];
    state.autoQueued.clear();
  }
  renderAutoTranslateToggle();
}

/* --- 就地更新：不重绘视图，滚动/朗读位置零影响 ---
   mini-event 卡：用官方渲染函数 miniEventCard 生成同结构节点，整体替换该卡
   （浏览器只会 patch 这一个元素，不触碰其余 DOM，滚动保持）。
   详情页：标题/徽标/副标题三个元素原地改文本。 */

function transButtonsFor(id) {
  // 含“翻译中…”pending 徽标（data-tp），否则 mark→apply 间按钮已换皮会找不到
  return Array.from(document.querySelectorAll(
    `[data-translate-id="${id}"], [data-translate-signal="${id}"], [data-tp="${id}"]`,
  ));
}

function makeTransButton(id) {
  const b = document.createElement("button");
  b.className = "link trans-link";
  b.dataset.translateId = id;
  b.textContent = "翻译";
  return b;
}

function makeTransBadge(tr) {
  const badge = document.createElement("span");
  const label = (tr && tr.provider_label) || "";
  badge.className = "badge trans";
  badge.title = label;
  badge.textContent = `译 · ${label}`;
  return badge;
}

function markPlacePending(id) {
  for (const btn of transButtonsFor(id)) {
    const span = document.createElement("span");
    span.className = "badge ghost trans-pending";
    span.dataset.tp = id;
    span.textContent = "翻译中…";
    btn.replaceWith(span);
  }
}

function unmarkPlacePending(id) {
  // pending 徽标带 data-tp 精确归属；无标记的保守换成按钮（重复点无害）
  for (const pend of Array.from(document.querySelectorAll(".trans-pending"))) {
    if (pend.dataset.tp === id) {
      pend.replaceWith(makeTransButton(id));
    } else if (!pend.dataset.tp) {
      const host = pend.closest("[data-translate-id]");
      pend.replaceWith(makeTransButton(host ? host.dataset.translateId : id));
    }
  }
}

function applyTranslationInPlace(id) {
  const tr = state.translations[id];
  if (!tr) return;
  const seen = new Set();
  for (const btn of transButtonsFor(id)) {
    const mini = btn.closest(".mini-event");
    if (mini && !seen.has(mini)) {
      seen.add(mini);
      replaceMiniWithTranslated(mini, id);
      continue;
    }
    const head = btn.closest(".detail-head");
    if (head && !seen.has(head)) {
      seen.add(head);
      applyDetailInPlace(head, id, tr);
      continue;
    }
    const sig = btn.closest(".signal-card");
    if (sig && !seen.has(sig)) {
      seen.add(sig);
      applySignalInPlace(sig, id, tr);
      continue;
    }
    if (!seen.has(btn)) {
      seen.add(btn);
      btn.replaceWith(makeTransBadge(tr));
    }
  }
}

/** 用官方渲染函数生成"已翻译"的迷你卡并原位替换（一个元素的替换不动滚动）。 */
function replaceMiniWithTranslated(oldCard, id) {
  const ev = state.events.find(e => e.id === id) || findDigestEvent(id)
    || (state.selectedEvent && state.selectedEvent.id === id ? state.selectedEvent : null);
  if (!ev) return;
  const html = miniEventCard(ev, domainColor(ev.domain));
  const tpl = document.createElement("template");
  tpl.innerHTML = html.trim();
  const fresh = tpl.content.firstElementChild;
  if (fresh && fresh.classList && fresh.classList.contains("mini-event")) {
    oldCard.replaceWith(fresh);
  }
}

function applyDetailInPlace(head, id, tr) {
  const summary = ((tr && tr.translation) || "").trim();
  const btn = head.querySelector(`[data-translate-id="${id}"]`);
  const pend = btn ? null : head.querySelector(".trans-pending");
  const h2 = head.querySelector("h2");
  const ev = state.selectedEvent;
  if (h2 && summary) {
    if (ev && ev.summary && !head.querySelector(".original-title")) {
      const origDiv = document.createElement("div");
      origDiv.className = "original-title";
      origDiv.textContent = ev.summary;
      h2.after(origDiv);
    }
    h2.textContent = summary;
  }
  if (btn) btn.replaceWith(makeTransBadge(tr));
  const sub = head.querySelector(".sub");
  if (sub && !sub.textContent.includes("译自")) {
    sub.textContent += ` · 译自 ${(tr && tr.provider_label) || ""}`;
  }
}

/** 原始信号卡：摘要行换译文 + 原文行；徽标替换 */
function applySignalInPlace(card, id, tr) {
  const summary = ((tr && tr.translation) || "").trim();
  const btn = card.querySelector(`[data-translate-signal="${id}"]`)
    || card.querySelector(".trans-pending");
  const box = card.querySelector(".event-summary");
  if (box && summary) {
    if (!card.querySelector(".event-original") && box.textContent
        && box.textContent.trim() !== "（无标题）") {
      const origLine = document.createElement("div");
      origLine.className = "event-original";
      origLine.textContent = box.textContent;
      box.after(origLine);
    }
    box.textContent = summary;
  }
  if (btn) btn.replaceWith(makeTransBadge(tr));
}

/* ------------------------------------------------------------------ utils */
async function api(path, opts = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), opts.timeout || 30000);
  const { timeout, ...fetchOpts } = opts;
  try {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(fetchOpts.headers || {}) },
      ...fetchOpts,
      signal: fetchOpts.signal || controller.signal,
    });
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = (await res.json()).error || msg; } catch (_) {}
      throw new Error(msg);
    }
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function domainMeta(id) {
  return (state.meta && state.meta.domains && state.meta.domains[id]) || { label: id, color: "#4da3ff", event_types: {} };
}
function domainLabel(id) { return domainMeta(id).label || id || "其他"; }
function domainColor(id) { return domainMeta(id).color || "#4da3ff"; }
function typeLabel(domain, type) {
  const t = domainMeta(domain).event_types && domainMeta(domain).event_types[type];
  return (t && t.label) || type || "其他";
}
function countryName(code) {
  const c = state.meta && state.meta.countries && state.meta.countries[code];
  return (c && c.name_zh) || code || "";
}
function tierLabel(t) {
  return (state.meta && state.meta.tier_labels && state.meta.tier_labels[t]) || t || "";
}

function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return String(iso);
  return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}
function fmtDate(iso) {
  if (!iso) return "未知日期";
  const d = new Date(iso);
  if (isNaN(d)) return String(iso).slice(0, 10);
  return d.toLocaleDateString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit", weekday: "short" });
}
function fmtDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return String(iso);
  return d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
}

function toast(msg, ms = 2600) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), ms);
}

function levelClass(level) {
  return ({ strong: "strong", medium: "medium", single: "single", social_only: "social_only",
            dataset: "dataset", official: "official" })[level] || "ghost";
}

function isGdeltEvent(e) {
  if (!e) return false;
  if (e.is_gdelt) return true;
  return (e.signals || []).some(s =>
    s.source_id === "gdelt-events" || s.publisher === "GDELT");
}

function isMostlyChinese(text) {
  const s = String(text || "");
  const cjk = (s.match(/[㐀-鿿]/g) || []).length;
  // A few CJK chars in an otherwise English GDELT summary ("交火/战斗")
  // should count as mixed: translating it would return the source unchanged.
  return cjk >= 3;
}

let shareSequence=0;
async function openEventShare(btn) {
  if (!window.ShareCard) { toast('分享卡片脚本未加载', true); return; }
  const id = btn && btn.dataset.shareId;
  if (!id) return;
  let ev = state.events.find(x => x.id === id) || findDigestEvent(id)
    || (state.selectedEvent && state.selectedEvent.id === id ? state.selectedEvent : null);
  if (!ev) { toast('未找到该事件数据', true); return; }
  const ticket=++shareSequence;
  if(!ev.signals?.some(s=>s.url)) {
    btn.setAttribute("aria-busy","true");
    try {
      const full=state.selectedEvent?.id===id && state.selectedEvent.signals?.length ?
        state.selectedEvent : await api("/api/events/"+encodeURIComponent(id),{timeout:3800});
      if(full?.id===id)ev={...ev,...full};
    } catch (_) {
      // A partial card still has a timestamp and title when details are unavailable.
    } finally {
      btn.removeAttribute("aria-busy");
    }
    if(ticket!==shareSequence||!btn.isConnected)return;
  }
  const tr = state.translations[id];
  const title = (tr && tr.translation) ? tr.translation : (ev.summary || '（无摘要）');
  const original = (tr && tr.translation) ? (ev.summary || '') : '';
  const sigs = ev.signals || [];
  const url = (sigs.find(s => s.url) || {}).url || '';
  const source = (ev.publishers && ev.publishers.length ? ev.publishers.join(' / ') : ((sigs[0] && (sigs[0].publisher || sigs[0].source_id)) || ''));
  window.ShareCard.open({
    site: '经纬 · 事件追踪 EVENT TRACKER', stamp: 'EVENT INTELLIGENCE · SHARE', accent: '#4da3ff',
    badge: [domainLabel(ev.domain), typeLabel(ev.domain, ev.event_type), countryName(ev.country)].filter(Boolean).join(' · '),
    title: title, original: original, summary: original ? '' : title,
    source: source, time: ev.occurred_at || '', tags: (ev.entities || []).slice(0, 4).map(x => x.name).filter(Boolean),
    url: url, note: '事件归类 / 机器译文仅供参考，请以原始来源为准',
  });
}

function eventBgTarget(btn) {
  if (!btn) return null;
  const id = btn.dataset.bgId;
  let panel = null;
  if (btn.id === "detail-bg-btn") panel = document.querySelector("#detail-bg");
  else {
    const host = btn.closest(".mini-event, .event");
    panel = host && host.querySelector(".event-bg");
  }
  return (id && panel) ? { id, panel, btn } : null;
}

function toggleEventBg(btn) {
  const t = eventBgTarget(btn);
  if (!t) return;
  const { id, panel } = t;
  if (panel.dataset.loaded === "1") {
    panel.hidden = !panel.hidden;
    btn.textContent = panel.hidden ? "背景介绍" : "收起背景";
    return;
  }
  if (btn.dataset.loading === "1") return;
  btn.dataset.loading = "1";
  btn.textContent = "生成中…";
  panel.hidden = false;
  panel.innerHTML = '<span class="bg-loading">正在用本机 Ollama 生成背景介绍…</span>';
  api("/api/background?id=" + encodeURIComponent(id)).then((r) => {
    if (r && r.ok && r.background) {
      panel.dataset.loaded = "1";
      panel.innerHTML = '<span class="bg-label">背景介绍</span>' + esc(r.background);
      btn.textContent = "收起背景";
    } else {
      panel.innerHTML = '<span class="bg-error">背景介绍生成失败：' + esc((r && r.error) || "未知错误") + '</span>';
      btn.textContent = "重试背景";
    }
  }).catch((err) => {
    panel.innerHTML = '<span class="bg-error">背景介绍生成失败：' + esc((err && err.message) || "网络错误") + '</span>';
    btn.textContent = "重试背景";
  }).finally(() => { btn.dataset.loading = "0"; });
}

async function translateOne(id, text) {
  if (!id || !text || state.translations[id] || state.transPending.has(id)) return;
  state.transPending.add(id);
  markPlacePending(id);   // 就地进入 pending，不重绘
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const r = await api("/api/translate", {
      method: "POST",
      body: JSON.stringify({ text, target: "zh" }),
      signal: controller.signal,
    });
    if (r && r.ok && r.translation && r.provider !== "none"
      && r.translation.trim() !== String(text).trim()) {
      state.translations[id] = r;
      applyTranslationInPlace(id);   // 就地展示译文
    } else {
      toast("翻译失败：" + ((r && r.error) || "未知错误"));
      unmarkPlacePending(id);
    }
  } catch (err) {
    if (err && err.name === "AbortError") {
      toast("翻译超时，已保留原文");
    } else {
      toast("翻译失败：" + err.message);
    }
    unmarkPlacePending(id);
  } finally {
    clearTimeout(timer);
    state.transPending.delete(id);
  }
}

function findDigestEvent(id) {
  if (!state.digest) return null;
  for (const t of state.digest.topics || []) {
    for (const list of [t.latest, t.important, t.rest]) {
      const hit = (list || []).find(e => e.id === id);
      if (hit) return hit;
    }
  }
  return state.events.find(e => e.id === id) || null;
}

/* ------------------------------------------------------------------ init */
async function init() {
  bindEvents();
  try {
    // A slow/failed optional endpoint (especially /api/sources while ingest is
    // running) must not blank the whole page.
    const [metaRes, wbRes] = await Promise.allSettled([
      api("/api/meta"), api("/api/watchboards"),
    ]);
    if (metaRes.status !== "fulfilled") throw metaRes.reason || new Error("meta failed");
    const meta = metaRes.value;
    state.meta = meta;
    state.watchboards = wbRes.status === "fulfilled" ? (wbRes.value.items || []) : [];
    state.sources = [];
    renderDomainTabs();
    renderCountries();
    renderTypeOptions();
    renderWatchboards();
    $("#sourceSummary").textContent = "读取中…";
    const params = new URLSearchParams(location.search);
    const initialView = params.get("view");
    if (["digest", "timeline", "map"].includes(initialView)) state.view = initialView;
    $$("#viewTabs button").forEach(b => b.classList.toggle("active", b.dataset.view === state.view));
    $("#digest").classList.toggle("hidden", state.view !== "digest");
    $("#timeline").classList.toggle("hidden", state.view !== "timeline");
    $("#mapWrap").classList.toggle("hidden", state.view !== "map");
    const main = Promise.all([loadStats(), loadEvents(), loadDigest()]);
    // Source counts can take many seconds. The reader does not depend on them.
    api("/api/sources").then(data => {
      state.sources = data.items || [];
      renderSourceHealth();
    }).catch(() => { $("#sourceSummary").textContent = "暂时不可用"; });
    await main;
    const eventId = params.get("event");
    if (eventId) selectEvent(eventId);
  } catch (err) {
    console.error(err);
    $("#resultMeta").textContent = "后端未就绪：" + err.message;
    toast("无法连接后端，请确认服务已启动");
  }
}

function bindEvents() {
  document.addEventListener("keydown", e => {
    if(e.defaultPrevented)return;
    if(e.key==="Escape" && !document.querySelector("dialog[open]"))$("#detail").classList.remove("open");
    if ((e.key===" " || e.key==="Enter") && e.target.matches(".mini-event[tabindex]")) {
      e.preventDefault();e.target.click();
    }
  });
  window.addEventListener("jw-theme",()=>{if(state.view==="map")drawMap();});
  $("#hours").addEventListener("change", (e) => { state.hours = Number(e.target.value); reload(); });
  $("#country").addEventListener("change", (e) => { state.country = e.target.value; reload(); });
  $("#eventType").addEventListener("change", (e) => { state.type = e.target.value; reload(); });
  $("#confidence").addEventListener("change", (e) => { state.confidence = Number(e.target.value); reload(); });
  $("#sourceType").addEventListener("change", (e) => { state.sourceType = e.target.value; reload(); });

  $("#search").addEventListener("input", (e) => {
    state.q = e.target.value.trim();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(reload, 350);
  });
  $("#search").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      clearTimeout(searchTimer);
      state.q = e.target.value.trim();
      reload();
    } else if (e.key === "Escape") {
      e.preventDefault();
      clearSearch();
    }
  });
  $("#clearSearch").addEventListener("click", clearSearch);
  $("#eventsOnly").addEventListener("change", reload);

  const setMobileFilters = (open) => {
    $(".sidebar").classList.toggle("mobile-open", open);
    $("#filterBackdrop").classList.toggle("hidden", !open);
    document.body.classList.toggle("filters-open", open);
    $("#filterToggle").setAttribute("aria-expanded", String(open));
  };
  $("#filterToggle").setAttribute("aria-expanded", "false");
  $("#filterToggle").addEventListener("click", () => {
    setMobileFilters(!$(".sidebar").classList.contains("mobile-open"));
  });
  $("#filterClose").addEventListener("click", () => setMobileFilters(false));
  $("#filterBackdrop").addEventListener("click", () => setMobileFilters(false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") setMobileFilters(false);
  });
  window.matchMedia("(min-width: 761px)").addEventListener("change", (e) => {
    if (e.matches) setMobileFilters(false);
  });

  $("#refreshBtn").addEventListener("click", refreshAll);
  $("#resetFilters").addEventListener("click", resetFilters);
  $("#saveWatchboard").addEventListener("click", saveWatchboard);
  $("#autoTranslateToggle").addEventListener("click", () => setAutoTranslate(!state.autoTranslate));
  renderAutoTranslateToggle();
  $("#loadMore").addEventListener("click", () => loadEvents(true));

  // 地图控件：图层切换 + 缩放按钮 + 滚轮 + 拖拽 + 窗口自适应
  renderMapTools();
  renderMapSources();
  const mapCanvas = $("#map");
  let suppressMapClick = false;
  let dragState = null;
  $("#mapTools").addEventListener("click", (e) => {
    const layerBtn = e.target.closest("button[data-layer]");
    if (layerBtn) {
      state.mapLayer = layerBtn.dataset.layer;
      localStorage.setItem("et:maplayer", state.mapLayer);
      state.mapTilesBroken = false;
      renderMapTools();
      drawMap();
      return;
    }
    const zoomBtn = e.target.closest("button[data-zoom]");
    if (zoomBtn) {
      const d = Number(zoomBtn.dataset.zoom);
      if (d === 0) resetMapView();
      else zoomMapAt(d, mapCanvas.clientWidth / 2, mapCanvas.clientHeight / 2);
    }
  });
  mapCanvas.addEventListener("wheel", onMapWheel, { passive: false });
  mapCanvas.addEventListener("mousedown", (e) => {
    dragState = { x: e.clientX, y: e.clientY, base: { x: state.mapPan.x, y: state.mapPan.y }, moved: 0 };
  });
  window.addEventListener("mousemove", (e) => {
    if (!dragState) return;
    const dx = e.clientX - dragState.x;
    const dy = e.clientY - dragState.y;
    dragState.moved = Math.max(dragState.moved, Math.abs(dx) + Math.abs(dy));
    if (dragState.moved > 4) {
      state.mapPan.x = dragState.base.x + dx;
      state.mapPan.y = dragState.base.y + dy;
      clampMapPan(mapCanvas.clientWidth, mapCanvas.clientHeight);
      scheduleRedraw();
    }
  });
  window.addEventListener("mouseup", () => {
    if (dragState && dragState.moved > 4) suppressMapClick = true;
    dragState = null;
  });
  mapCanvas.addEventListener("click", (e) => {
    if (suppressMapClick) { suppressMapClick = false; return; }
    onMapClick(e);
  });
  let mapResizeTimer = null;
  window.addEventListener("resize", () => {
    if (state.view !== "map") return;
    clearTimeout(mapResizeTimer);
    mapResizeTimer = setTimeout(drawMap, 120);
  });

  $("#viewTabs").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-view]");
    if (!btn) return;
    state.view = btn.dataset.view;
    $$("#viewTabs button").forEach(b => b.classList.toggle("active", b === btn));
    $("#digest").classList.toggle("hidden", state.view !== "digest");
    $("#timeline").classList.toggle("hidden", state.view !== "timeline");
    $("#mapWrap").classList.toggle("hidden", state.view !== "map");
    if (state.view === "digest") loadDigest();
    if (state.view === "timeline" || state.view === "map") renderResultMeta();
    if (state.view === "map") drawMap();
  });

  $("#timeline").addEventListener("click", (e) => {
    const sh = e.target.closest(".js-event-share");
    if (sh) { openEventShare(sh); return; }
    const bg = e.target.closest(".js-event-bg");
    if (bg) { toggleEventBg(bg); return; }
    const tb = e.target.closest("[data-translate-id]");
    if (tb) {
      const ev = state.events.find(x => x.id === tb.dataset.translateId);
      if (ev) translateOne(ev.id, ev.summary);
      return;
    }
    const sb = e.target.closest("[data-translate-signal]");
    if (sb) {
      const sig = (state.searchSignals || []).find(x => x.id === sb.dataset.translateSignal);
      if (sig) translateOne(sig.id, `${sig.title || ""}
${sig.snippet || ""}`);
      return;
    }
    const card = e.target.closest(".event[data-id]");
    if (card) selectEvent(card.dataset.id);
  });

  $("#digest").addEventListener("click", (e) => {
    const sh = e.target.closest(".js-event-share");
    if (sh) { openEventShare(sh); return; }
    const bg = e.target.closest(".js-event-bg");
    if (bg) { toggleEventBg(bg); return; }
    const tb = e.target.closest("[data-translate-id]");
    if (tb) {
      const ev = findDigestEvent(tb.dataset.translateId);
      if (ev) translateOne(ev.id, ev.summary);
      return;
    }
    const expand = e.target.closest("[data-expand-topic]");
    if (expand) {
      const id = expand.dataset.expandTopic;
      const rest = Array.from(document.querySelectorAll("[data-rest]"))
        .find(x => x.dataset.rest === id);
      if (rest) {
        const willExpand = rest.classList.contains("hidden");
        rest.classList.toggle("hidden");
        if (willExpand) state.expandedTopics.add(id);
        else state.expandedTopics.delete(id);
        expand.textContent = willExpand
          ? "收起" : `展开其余 ${expand.dataset.restCount} 条`;
        // 展开 → 新可视条目可进自动翻译；收起则不再观察（已在翻译的让它完成）
        if (willExpand) scheduleAutoAttach(50); else scheduleAutoScan(50);
      }
      return;
    }
    const card = e.target.closest(".mini-event[data-id]");
    if (card) selectEvent(card.dataset.id);
  });

  $("#detail").addEventListener("click", (e) => {
    if (e.target.closest("#closeDetail")) {
      $("#detail").classList.remove("open");
      return;
    }
    if (e.target.closest("#detail-bg-btn")) {
      toggleEventBg(e.target.closest("#detail-bg-btn"));
      return;
    }
    if (e.target.closest("#detail-share-btn")) {
      openEventShare(e.target.closest("#detail-share-btn"));
      return;
    }
    const tb = e.target.closest("[data-translate-id]");
    if (tb && state.selectedEvent) {
      translateOne(state.selectedEvent.id, state.selectedEvent.summary);
      return;
    }
    const link = e.target.closest("[data-event-id]");
    if (link) selectEvent(link.dataset.eventId);
  });

  $("#map").addEventListener("click", onMapClick);
  $("#map").addEventListener("mousemove", onMapMove);
  $("#map").addEventListener("mouseleave", () => $("#mapTip").classList.add("hidden"));

  window.addEventListener("resize", () => {
    if (state.view === "map") drawMap();
  });
}

function showSearchView() {
  state.view = "timeline";
  $$("#viewTabs button").forEach(b => b.classList.toggle("active", b.dataset.view === "timeline"));
  $("#digest").classList.add("hidden");
  $("#timeline").classList.remove("hidden");
  $("#mapWrap").classList.add("hidden");
}

function reload() {
  state.offset = 0;
  state.events = [];
  state.searchSignals = [];
  state.searchInfo = null;
  state.expandedTopics.clear();
  if (state.q) showSearchView();
  loadEvents(false);
  // Digest must not race with search and overwrite #resultMeta.
  if (!state.q) loadDigest();
  loadStats();
}

/* --- 滚动锚保护：全量重绘（搜索输入/切筛选/加载更多）时保持阅读位置 --- */

function captureScrollAnchor(scope) {
  const sel = scope === "digest"
    ? "#digest .digest-topic[data-topic]"
    : "#timeline .event[data-id], #timeline .event[data-signal-id]";
  for (const el of document.querySelectorAll(sel)) {
    const rect = el.getBoundingClientRect();
    if (rect.bottom > 8) {
      return { id: el.dataset.topic || el.dataset.id || el.dataset.signalId || "", top: rect.top };
    }
  }
  return null;
}

function restoreScrollAnchor(anchor, scope) {
  if (!anchor || !anchor.id) return;
  const sel = scope === "digest" ? "#digest .digest-topic" : "#timeline .event";
  for (const el of document.querySelectorAll(sel)) {
    if ((el.dataset.topic || el.dataset.id || el.dataset.signalId || "") === anchor.id) {
      const delta = el.getBoundingClientRect().top - anchor.top;
      if (Math.abs(delta) > 2) window.scrollBy(0, delta);
      return;
    }
  }
}

function renderTimelineStable() {
  const anchor = captureScrollAnchor();
  renderTimeline();
  if (anchor) restoreScrollAnchor(anchor);
  scheduleAutoAttach();   // 新 DOM 需要重新挂观察（自动翻译开时）
}

function renderDigestStable() {
  const anchor = captureScrollAnchor("digest");
  renderDigest(state.digest);
  if (anchor) restoreScrollAnchor(anchor, "digest");
  scheduleAutoAttach();
}

/* ------------------------------------------------------------------ tabs / filters */
function renderDomainTabs() {
  const tabs = $("#domainTabs");
  const items = [{ id: "all", label: "全部", color: "#8fa3bb" }]
    .concat(Object.values(state.meta.domains));
  tabs.innerHTML = items.map(d => `
    <button data-domain="${esc(d.id)}" class="${d.id === state.domain ? "active" : ""}">
      <span class="dot" style="background:${esc(d.color || "#8fa3bb")}"></span>${esc(d.label)}
    </button>`).join("");
  tabs.onclick = (e) => {
    const btn = e.target.closest("button[data-domain]");
    if (!btn) return;
    state.domain = btn.dataset.domain;
    state.type = "all";
    state.watchboard = "all";
    $$("#domainTabs button").forEach(b => b.classList.toggle("active", b === btn));
    $$("#watchboards button").forEach(b => b.classList.toggle("active", b.dataset.wb === "all"));
    renderTypeOptions();
    reload();
  };
}

function renderCountries() {
  const sel = $("#country");
  const entries = Object.entries(state.meta.countries || {})
    .sort((a, b) => (a[1].name_zh || a[0]).localeCompare(b[1].name_zh || b[0], "zh-CN"));
  sel.innerHTML = `<option value="all">全部</option>` + entries.map(([code, c]) =>
    `<option value="${esc(code)}">${esc(c.name_zh || code)}</option>`).join("");
}

function renderTypeOptions() {
  const sel = $("#eventType");
  const domains = state.domain === "all"
    ? Object.keys(state.meta.domains)
    : [state.domain];
  let html = `<option value="all">全部</option>`;
  for (const d of domains) {
    const dm = state.meta.domains[d];
    if (!dm) continue;
    html += `<optgroup label="${esc(dm.label)}">`;
    for (const [tid, t] of Object.entries(dm.event_types || {})) {
      html += `<option value="${esc(tid)}">${esc(t.label)}</option>`;
    }
    html += `</optgroup>`;
  }
  sel.innerHTML = html;
  sel.value = state.type;
}

const WEB_CATEGORIES = [
  { id: "all", label: "全部" },
  { id: "conflict", label: "冲突·对峙" },
  { id: "election", label: "大选·政治" },
  { id: "crime", label: "犯罪·治安" },
  { id: "logistics", label: "物流·航运" },
  { id: "equipment", label: "装备·科技" },
];

function renderWatchboards() {
  // 分类 tab：只显示有看板的类目
  const cats = new Set(state.watchboards.map(wb => wb.category || "other"));
  const catWrap = $("#wbCats");
  if (catWrap) {
    const chips = WEB_CATEGORIES.filter(c => c.id === "all" || cats.has(c.id)).map(c =>
      `<button data-wbc="${esc(c.id)}" class="${state.wbCategory === c.id ? "active" : ""}">${esc(c.label)}</button>`).join("");
    catWrap.innerHTML = chips;
    catWrap.onclick = (e) => {
      const btn = e.target.closest("button[data-wbc]");
      if (!btn) return;
      state.wbCategory = btn.dataset.wbc;
      renderWatchboards();
    };
  }
  const wrap = $("#watchboards");
  const visible = state.watchboards.filter(wb =>
    state.wbCategory === "all" || (wb.category || "other") === state.wbCategory);
  const all = `<button data-wb="all" class="${state.watchboard === "all" ? "active" : ""}">
      <span>全部事件</span><span class="count">all</span></button>`;
  const rows = visible.map(wb => `
    <button data-wb="${esc(wb.id)}" class="${state.watchboard === wb.id ? "active" : ""}">
      <span>${esc(wb.name)}</span>
      <span class="count">${esc(domainLabel(wb.domain))}</span>
    </button>`).join("");
  wrap.innerHTML = all + rows;
  wrap.onclick = (e) => {
    const btn = e.target.closest("button[data-wb]");
    if (!btn) return;
    state.watchboard = btn.dataset.wb;
    const wb = state.watchboards.find(x => x.id === state.watchboard);
    if (state.watchboard === "all") {
      state.domain = "all";
      $$("#domainTabs button").forEach(b => b.classList.toggle("active", b.dataset.domain === "all"));
      renderTypeOptions();
    } else if (wb && wb.domain) {
      state.domain = wb.domain;
      $("#domainTabs button").forEach(b => b.classList.toggle("active", b.dataset.domain === "all"));
      $$("#domainTabs button").forEach(b => b.classList.toggle("active", b.dataset.domain === wb.domain));
      renderTypeOptions();
    }
    state.type = "all";
    $$("#watchboards button").forEach(b => b.classList.toggle("active", b === btn));
    reload();
  };
}

function renderSourceHealth() {
  const wrap = $("#sourceHealth");
  const items = state.sources.slice().sort((a, b) => {
    const rank = { error: 0, rate_limited: 1, forbidden: 2, not_found: 3, fetching: 4, ok: 5, not_modified: 5 };
    return (rank[a.last_status] ?? 9) - (rank[b.last_status] ?? 9) || a.name.localeCompare(b.name);
  });
  if (!items.length) {
    $("#sourceSummary").textContent = "暂无数据";
    wrap.innerHTML = '<div class="hint">数据源列表暂时加载失败，点「同步」或刷新页面重试。</div>';
    return;
  }
  const ok = items.filter(s => ["ok", "not_modified"].includes(s.last_status)).length;
  const enabled = items.filter(s => s.enabled).length;
  $("#sourceSummary").textContent = `${ok}/${enabled} 正常`;
  wrap.innerHTML = items.map(s => `
    <div class="source-row" title="${esc(s.last_error || "")}">
      <i class="status ${esc(s.last_status === "not_modified" ? "ok" : s.last_status || "")}"></i>
      <span class="name">${esc(s.name)}</span>
      <span class="n">${s.signal_count || 0}</span>
    </div>`).join("");
}

/* ------------------------------------------------------------------ data */
async function loadStats() {
  try {
    const s = await api("/api/stats?hours=24");
    const cells = [
      ["近 24h 事件", s.recent_events, "accent", ""],
      ["强证据", s.strong_events, "good", ""],
      ["仅社交信号", s.social_only_events, "warn", ""],
      ["数据源正常", `${s.sources_ok}/${s.sources_enabled}`, "", ""],
      ["事件总数", s.total_events, "", ""],
      ["信号总数", s.total_signals, "", ""],
    ];
    $("#stats").innerHTML = cells.map(([k, v, cls]) => `
      <div class="stat ${cls}"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join("");
  } catch (err) {
    console.error(err);
  }
}

async function loadEvents(append = false) {
  const seq = ++eventsSeq;
  if (!append) state.offset = 0;
  if (!state.q) {
    state.searchSignals = [];
    state.searchInfo = null;
  }
  const params = new URLSearchParams({
    hours: String(state.hours),
    domain: state.domain,
    type: state.type,
    country: state.country,
    min_confidence: String(state.confidence),
    source_type: state.sourceType,
    limit: String(PAGE),
    offset: String(state.offset),
  });
  if (state.q) params.set("q", state.q);
  if (state.watchboard && state.watchboard !== "all") params.set("watchboard", state.watchboard);
  try {
    if (state.q) {
      showSearchView();
      $("#resultMeta").textContent = "搜索中…";
      $("#empty").classList.add("hidden");
      const sp = new URLSearchParams({
        q: state.q,
        hours: String(Math.max(state.hours, 720)),
        limit: "50",
      });
      if (state.domain !== "all") sp.set("domain", state.domain);
      if (state.type !== "all") sp.set("type", state.type);
      if (state.country !== "all") sp.set("country", state.country);
      if (state.sourceType !== "all") sp.set("source_type", state.sourceType);
      if ($("#eventsOnly").checked) sp.set("events_only", "1");
      const found = await api("/api/search?" + sp.toString());
      if (seq !== eventsSeq) return;
      state.events = found.events || [];
      state.searchSignals = found.signals || [];
      state.searchInfo = {
        terms: found.terms || [],
        groups: found.groups || [],
        counts: found.counts || {},
      };
      state.total = state.events.length + state.searchSignals.length;
      state.offset = state.events.length;
      renderTimelineStable();
      renderResultMeta();
      $("#loadMore").classList.add("hidden");
      const empty = $("#empty");
      empty.classList.toggle("hidden", state.total > 0);
      $("#empty h3").textContent = `没有找到「${state.q}」`;
      $("#empty p").textContent = "本地信源里没有匹配内容。可以换成更短的关键词，或放宽时间范围、切换领域后再试。";
      $("#clearSearch").classList.toggle("hidden", !state.q);
      return;
    }
    const data = await api("/api/events?" + params.toString());
    if (seq !== eventsSeq) return;
    const items = data.items || [];
    state.events = append ? state.events.concat(items) : items;
    state.total = data.total || state.events.length;
    state.offset = state.events.length;
    renderTimelineStable();
    renderResultMeta();
    if (state.view === "map") drawMap();
    $("#loadMore").classList.toggle("hidden", state.events.length >= state.total);
    $("#empty").classList.toggle("hidden", state.events.length > 0);
    $("#empty h3").textContent = "没有匹配的事件";
    $("#empty p").textContent = "试试放宽时间范围、切换领域，或点右上角「同步」抓取最新数据。";
    $("#clearSearch").classList.add("hidden");
  } catch (err) {
    if (seq !== eventsSeq) return;
    console.error(err);
    $("#resultMeta").textContent = "加载失败：" + err.message;
    toast("加载事件失败");
  }
}

function renderResultMeta() {
  if (state.view === "digest") return;
  const parts = [];
  if (state.q) {
    parts.push(`搜索：${state.events.length} 个事件 · ${state.searchSignals.length} 条原始信号`);
    parts.push(`近 ${Math.max(state.hours, 720) / 24} 天`);
    $("#resultMeta").textContent = parts.join(" · ");
    return;
  }
  if (state.watchboard !== "all") {
    const wb = state.watchboards.find(x => x.id === state.watchboard);
    if (wb) parts.push(`专题：${wb.name}`);
  }
  parts.push(`${state.events.length} / ${state.total} 条`);
  parts.push(`近 ${state.hours >= 720 ? state.hours / 24 + " 天" : state.hours + " 小时"}`);
  $("#resultMeta").textContent = parts.join(" · ");
}

/* ------------------------------------------------------------------ digest */
async function loadDigest() {
  const params = new URLSearchParams({ hours: String(state.hours) });
  if (state.domain !== "all") params.set("domain", state.domain);
  if (state.type !== "all") params.set("type", state.type);
  if (state.country !== "all") params.set("country", state.country);
  if (state.confidence) params.set("min_confidence", String(state.confidence));
  if (state.sourceType !== "all") params.set("source_type", state.sourceType);
  if (state.q) params.set("q", state.q);
  if (state.watchboard !== "all") params.set("watchboard", state.watchboard);
  try {
    const data = await api("/api/digest?" + params.toString());
    state.digest = data;
    renderDigestStable();
    scheduleAutoScan();
    if (state.view === "digest") {
      const span = state.hours >= 720 ? `${state.hours / 24} 天` : `${state.hours} 小时`;
      $("#resultMeta").textContent = `汇总 · 近 ${span} · ${(data.topics || []).length} 个专题`;
    }
  } catch (err) {
    console.error(err);
    $("#digest").innerHTML = `<div class="digest-empty">汇总加载失败：${esc(err.message)}</div>`;
  }
}

function renderDigest(data) {
  const wrap = $("#digest");
  const topics = (data && data.topics) || [];
  if (!topics.length) {
    wrap.innerHTML = `<div class="digest-empty"><h3>没有匹配的汇总</h3><p>试试放宽时间范围或切换领域。</p></div>`;
    return;
  }
  wrap.innerHTML = topics.map(t => {
    const color = t.domain ? domainColor(t.domain) : "#8fa3bb";
    const latest = (t.latest || []).map(e => miniEventCard(e, color)).join("");
    const important = (t.important || []).map(e => miniEventCard(e, color)).join("");
    const rest = (t.rest || []).map(e => miniEventCard(e, color)).join("");
    const expanded = state.expandedTopics.has(t.id);
    const expand = t.rest_count > 0
      ? `<button class="btn tiny" data-expand-topic="${esc(t.id)}" data-rest-count="${t.rest_count}">${expanded ? "收起" : `展开其余 ${t.rest_count} 条`}</button>`
      : "";
    const more = t.rest_count > (t.rest || []).length
      ? `<div class="digest-more">另有 ${t.rest_count - (t.rest || []).length} 条未显示；切到时间线并选择该专题可查看全部。</div>`
      : "";
    return `
      <section class="digest-topic" data-topic="${esc(t.id)}">
        <header class="digest-head">
          <div class="digest-title">
            <span class="dot" style="background:${esc(color)}"></span>
            <h3>${esc(t.name)}</h3>
            <span class="hint">${t.total} 条</span>
          </div>
          ${expand}
        </header>
        <div class="digest-cols">
          <div class="digest-col"><h4>最新</h4>${latest || `<div class="digest-more">暂无</div>`}</div>
          <div class="digest-col"><h4>最重要</h4>${important || `<div class="digest-more">暂无</div>`}</div>
        </div>
        <div class="digest-rest ${expanded ? "" : "hidden"}" data-rest="${esc(t.id)}">${rest}${more}</div>
      </section>`;
  }).join("");
}

function miniEventCard(e, color) {
  const c = e.corroboration || {};
  const tr = state.translations[e.id];
  const summary = (tr && tr.translation) ? tr.translation : (e.summary || "");
  const original = (tr && tr.translation) ? e.summary : "";
  const pending = state.transPending.has(e.id);
  const trans = tr
    ? `<span class="badge trans" title="${esc(tr.provider_label || "")}">译 · ${esc(tr.provider_label || "")}</span>`
    : (pending
        ? `<span class="badge ghost trans-pending">翻译中…</span>`
        : (!isMostlyChinese(e.summary)
            ? `<button class="link trans-link" data-translate-id="${esc(e.id)}">翻译</button>`
            : ""));
  const gdeltBadge = isGdeltEvent(e)
    ? `<span class="badge warn" title="GDELT 的 actor 与事件类型由机器编码，可能误判；请点开原文核对">GDELT 机器编码</span>`
    : "";
  return `
    <div tabindex="0" role="article" class="mini-event ${state.selected === e.id ? "selected" : ""}" data-id="${esc(e.id)}">
      <div class="mini-top">
        <span class="mini-time">${esc(fmtTime(e.occurred_at))}</span>
        <span class="mini-type" style="color:${esc(color)}">${esc(typeLabel(e.domain, e.event_type))}</span>
        <span class="badge ${levelClass(c.level)}">${esc(e.confidence_label || "未评级")}</span>
        ${gdeltBadge}
      </div>
      <div class="mini-actions">
        ${trans}
        <button class="link js-event-bg" type="button" data-bg-id="${esc(e.id)}" title="用本机 Ollama 生成背景介绍">背景介绍</button>
        <button class="link js-event-share" type="button" data-share-id="${esc(e.id)}" title="生成分享卡片">分享卡片</button>
      </div>
      <div class="mini-summary">${esc(summary || "（无摘要）")}</div>
      ${original ? `<div class="mini-original">${esc(original)}</div>` : ""}
      <div class="event-bg" data-bg-panel="${esc(e.id)}" hidden></div>
    </div>`;
}

/* ------------------------------------------------------------------ timeline */
function renderTimeline() {
  const wrap = $("#timeline");
  const signals = state.searchSignals || [];
  if (!state.events.length && !signals.length) {
    wrap.innerHTML = "";
    return;
  }
  let html = "";
  if (state.q && state.searchInfo) {
    const labels = (state.searchInfo.groups || []).map(g => g.label).filter(Boolean).join(" + ");
    html += `<div class="search-note">多语言搜索：${esc(labels || state.q)} · ${state.events.length} 个事件 · ${signals.length} 条原始信号</div>`;
  }
  if (state.events.length) {
    const groups = new Map();
    for (const e of state.events) {
      const key = (e.occurred_at || "").slice(0, 10) || "unknown";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(e);
    }
    for (const [day, items] of groups) {
      html += `<div class="day-label">${esc(fmtDate(items[0].occurred_at))}<span>${items.length} 条</span></div>`;
      html += items.map(eventCard).join("");
    }
  }
  if (signals.length) {
    html += `<div class="day-label">原始信号<span>${signals.length} 条</span></div>`;
    html += signals.map(signalCard).join("");
  }
  wrap.innerHTML = html;
}

function signalCard(s) {
  const tr = state.translations[s.id];
  const title = (tr && tr.translation) ? tr.translation : (s.title || "");
  const original = (tr && tr.translation) ? (s.title || "") : "";
  const pending = state.transPending.has(s.id);
  const trans = tr
    ? `<span class="badge trans" title="${esc(tr.provider_label || "")}">译 · ${esc(tr.provider_label || "")}</span>`
    : (pending
        ? `<span class="badge ghost trans-pending">翻译中…</span>`
        : (!isMostlyChinese(s.title)
            ? `<button class="link trans-link" data-translate-signal="${esc(s.id)}">翻译</button>`
            : ""));
  const href = /^https?:\/\//i.test(s.url || "") ? s.url : "";
  const link = href ? `<a class="link" href="${esc(href)}" target="_blank" rel="noopener">打开原文</a>` : "";
  const related = s.event_id ? `<span class="badge ghost">已归入事件</span>` : `<span class="badge ghost">未归入事件</span>`;
  return `
  <article class="event signal-card" data-signal-id="${esc(s.id)}">
    <div class="event-top">
      <span class="event-time">${esc(fmtTime(s.published_at))}</span>
      <span class="event-type">原始信号</span>
      <span class="event-place">${esc(s.source_name || s.publisher || s.source_id || "")}</span>
    </div>
    <div class="event-summary">${esc(title || "（无标题）")}</div>
    ${original ? `<div class="event-original">${esc(original)}</div>` : ""}
    ${s.snippet ? `<div class="signal-snippet">${esc(s.snippet)}</div>` : ""}
    <div class="event-foot">${trans}${related}${link}</div>
  </article>`;
}

function eventCard(e) {
  const color = domainColor(e.domain);
  const c = e.corroboration || {};
  const tr = state.translations[e.id];
  const summary = (tr && tr.translation) ? tr.translation : (e.summary || "");
  const original = (tr && tr.translation) ? e.summary : "";
  const entities = (e.entities || []).filter(x => ["actor", "equipment", "vessel"].includes(x.type)).slice(0, 4);
  const chips = entities.map(x => `<span class="chip"><span class="kind">${esc(x.type)}</span>${esc(x.name)}</span>`).join("");
  const cname = countryName(e.country);
  const place = [e.city && e.city !== cname ? e.city : "", cname].filter(Boolean).join(" · ");
  const langs = (c.languages || []).slice(0, 3).join("/");
  const pending = state.transPending.has(e.id);
  const transBadge = tr
    ? `<span class="badge trans" title="${esc(tr.provider_label || "")}">译 · ${esc(tr.provider_label || "")}</span>`
    : (pending
        ? `<span class="badge ghost trans-pending">翻译中…</span>`
        : (!isMostlyChinese(e.summary)
            ? `<button class="link trans-link" data-translate-id="${esc(e.id)}" title="只翻译这一条">翻译</button>`
            : ""));
  const gdeltBadge = isGdeltEvent(e)
    ? `<span class="badge warn" title="GDELT 的 actor 与事件类型由机器编码，可能误判；请点开原文核对">GDELT 机器编码</span>`
    : "";
  const badges = [
    gdeltBadge,
    transBadge,
    `<span class="badge ${levelClass(c.level)}">${esc(e.confidence_label || "未评级")}</span>`,
    c.independent_sources != null ? `<span class="badge ghost">${c.independent_sources} 独立来源</span>` : "",
    (c.countries || []).length ? `<span class="badge ghost">${c.countries.length} 国</span>` : "",
    langs ? `<span class="badge ghost">${esc(langs)}</span>` : "",
    c.social_signals ? `<span class="badge ghost">社交 ${c.social_signals}</span>` : "",
  ].join("");
  return `
  <article class="event ${state.selected === e.id ? "selected" : ""}" data-id="${esc(e.id)}" style="--c:${esc(color)}">
    <div class="event-top">
      <span class="event-time">${esc(fmtTime(e.occurred_at))}</span>
      <span class="event-type">${esc(typeLabel(e.domain, e.event_type))}</span>
      ${state.domain === "all" ? `<span class="badge ghost">${esc(domainLabel(e.domain))}</span>` : ""}
      ${place ? `<span class="event-place">${esc(place)}</span>` : ""}
    </div>
    <div class="event-summary">${esc(summary || "（无摘要）")}</div>
    ${original ? `<div class="event-original">${esc(original)}</div>` : ""}
    <div class="event-bg" data-bg-panel="${esc(e.id)}" hidden></div>
    <div class="event-foot">${badges}${chips}<button class="link js-event-bg" type="button" data-bg-id="${esc(e.id)}" title="用本机 Ollama 生成背景介绍">背景介绍</button><button class="link js-event-share" type="button" data-share-id="${esc(e.id)}" title="生成分享卡片">分享卡片</button></div>
  </article>`;
}

/* ------------------------------------------------------------------ detail */
async function selectEvent(id) {
  state.selected = id;
  $$(".event").forEach(el => el.classList.toggle("selected", el.dataset.id === id));
  $$(".mini-event").forEach(el => el.classList.toggle("selected", el.dataset.id === id));
  const detail = $("#detail");
  detail.classList.add("open");
  detail.setAttribute("aria-busy","true");
  try {
    const ev = await api("/api/events/" + encodeURIComponent(id));
    if(state.selected !== id)return;
    state.selectedEvent = ev;
    renderDetail(ev);
    detail.removeAttribute("aria-busy");
    detail.scrollTop=0;
    if (matchMedia("(max-width:1160px)").matches) $("#closeDetail")?.focus({preventScroll:true});
  } catch (err) {
    console.error(err);
    detail.removeAttribute("aria-busy");
    detail.classList.remove("open");
    toast("加载事件详情失败");
  }
}

function renderDetail(ev) {
  const color = domainColor(ev.domain);
  const c = ev.corroboration || {};
  const tr = state.translations[ev.id];
  const title = (tr && tr.translation) ? tr.translation : (ev.summary || "（无摘要）");
  const gdelt = isGdeltEvent(ev);
  const translateBtn = state.transPending.has(ev.id)
    ? `<span class="badge ghost trans-pending">翻译中…</span>`
    : ((!tr && !isMostlyChinese(ev.summary))
        ? `<button class="link" data-translate-id="${esc(ev.id)}">翻译</button>` : "");
  const sigs = (ev.signals || []).slice().sort((a, b) => String(b.published_at).localeCompare(String(a.published_at)));
  const entGroups = {};
  for (const x of ev.entities || []) {
    const role = x.role || "mentioned";
    (entGroups[role] = entGroups[role] || []).push(x);
  }
  const roleNames = { actor: "行为体", target: "目标", subject: "主体", asset: "资产", location: "地点/提及", mentioned: "提及" };
  const entityHtml = Object.entries(entGroups).map(([role, items]) => `
    <div class="entity-group">
      <div class="role">${esc(roleNames[role] || role)}</div>
      <div class="chips">${items.map(x => `<span class="chip"><span class="kind">${esc(x.type)}</span>${esc(x.name)}</span>`).join("")}</div>
    </div>`).join("") || `<div class="entity-group"><div class="role">未识别到实体</div></div>`;

  const evidenceHtml = sigs.map(s => {
    const url = s.url ? `<a class="link" href="${esc(s.url)}" target="_blank" rel="noreferrer noopener">${esc(s.url)}</a>` : "";
    return `<div class="ev">
      <div class="top">
        <span class="pub">${esc(s.publisher || s.source_id || "未知来源")}</span>
        <span class="when">${esc(fmtDateTime(s.published_at))}</span>
        <span class="badge ghost">${esc(tierLabel(s.source_tier))}</span>
        ${s.language ? `<span class="badge ghost">${esc(s.language)}</span>` : ""}
      </div>
      <div class="title">${esc(s.title || "")}</div>
      ${url}
      ${s.quote ? `<div class="quote">“${esc(s.quote)}”</div>` : ""}
    </div>`;
  }).join("") || `<div class="ev">暂无来源</div>`;

  const notes = (c.notes || []).map(n => `<li>${esc(n)}</li>`).join("");
  const mag = ev.magnitude && Object.keys(ev.magnitude).length
    ? `<div class="detail-section"><h3>量化指标</h3><dl class="kv">${Object.entries(ev.magnitude).map(([k, v]) =>
        `<dt>${esc(k)}</dt><dd>${esc(typeof v === "object" ? JSON.stringify(v) : v)}</dd>`).join("")}</dl></div>`
    : "";
  const members = (ev.cluster_members || []).length
    ? `<div class="detail-section"><h3>同簇事件</h3>${ev.cluster_members.map(m =>
        `<div class="ev" data-event-id="${esc(m.id)}" style="cursor:pointer"><div class="top"><span class="when">${esc(fmtDateTime(m.occurred_at))}</span><span class="badge ghost">${esc(m.confidence_label || "")}</span></div><div class="title">${esc(m.summary || "")}</div></div>`).join("")}</div>`
    : "";

  $("#detail").innerHTML = `
    <div class="detail-head">
      <div class="kicker">
        <span class="badge" style="color:${esc(color)};border-color:${esc(color)}55">${esc(domainLabel(ev.domain))}</span>
        <span class="badge ghost">${esc(typeLabel(ev.domain, ev.event_type))}</span>
        <span class="badge ${levelClass(c.level)}">${esc(ev.confidence_label || "未评级")}</span>
        ${gdelt ? `<span class="badge warn" title="GDELT 的 actor 与事件类型由机器编码，可能误判">GDELT 机器编码</span>` : ""}
        ${translateBtn}
        <button class="link" type="button" id="detail-bg-btn" data-bg-id="${esc(ev.id)}" title="用本机 Ollama 生成背景介绍">背景介绍</button>
        <button class="link" type="button" id="detail-share-btn" data-share-id="${esc(ev.id)}" title="生成分享卡片">分享卡片</button>
        <button class="link" id="closeDetail" style="margin-left:auto">关闭</button>
      </div>
      <h2>${esc(title)}</h2>
      ${tr && tr.translation ? `<div class="original-title">${esc(ev.summary)}</div>` : ""}
      <div class="event-bg" id="detail-bg" hidden></div>
      <div class="sub">${esc(fmtDateTime(ev.occurred_at))} · ${esc([ev.city && ev.city !== countryName(ev.country) ? ev.city : "", countryName(ev.country)].filter(Boolean).join(" · ") || "地点未知")} · 置信 ${esc(ev.confidence)}${tr ? ` · 译自 ${esc(tr.provider_label || "")}` : ""}</div>
      ${gdelt ? `<div class="machine-note">⚠ GDELT 机器编码：actor 与事件类型可能误判，下方摘要不是确认事实。已抓取原文标题/首段供对照。</div>` : ""}
    </div>

    ${gdelt ? `<div class="detail-section" id="articleCompare">
      <h3>原文对照</h3>
      <div class="article-compare"><div class="article-loading">正在抓取原文…</div></div>
    </div>` : ""}

    <div class="detail-section">
      <h3>证据强度</h3>
      <div class="conf-bar"><i style="width:${Math.max(4, Math.round((ev.confidence || 0) * 100))}%"></i></div>
      <div class="corr-grid">
        <div class="corr-cell"><div class="n">${esc(c.independent_sources ?? 0)}</div><div class="k">独立来源</div></div>
        <div class="corr-cell"><div class="n">${esc(c.media_signals ?? 0)}</div><div class="k">媒体/官方信号</div></div>
        <div class="corr-cell"><div class="n">${esc(c.social_signals ?? 0)}</div><div class="k">社交信号</div></div>
        <div class="corr-cell"><div class="n">${esc((c.countries || []).length)}</div><div class="k">信源国家</div></div>
        <div class="corr-cell"><div class="n">${esc((c.languages || []).length)}</div><div class="k">原始语种</div></div>
        <div class="corr-cell"><div class="n">${esc(c.syndication_collapsed ?? 0)}</div><div class="k">同稿折叠</div></div>
      </div>
      ${notes ? `<ul class="notes">${notes}</ul>` : ""}
    </div>

    <div class="detail-section">
      <h3>实体</h3>
      ${entityHtml}
    </div>

    ${mag}

    <div class="detail-section">
      <h3>证据链（${sigs.length}）</h3>
      <div class="evidence">${evidenceHtml}</div>
    </div>

    ${members}

    <details class="raw">
      <summary class="link">查看原始 JSON</summary>
      <pre>${esc(JSON.stringify(ev, null, 2))}</pre>
    </details>`;
  if (gdelt) loadArticleForEvent(ev);
}

async function loadArticleForEvent(ev) {
  const sig = (ev.signals || []).find(s =>
    s.source_id === "gdelt-events" || s.publisher === "GDELT");
  const url = sig && sig.url;
  const box = $("#articleCompare .article-compare");
  if (!box) return;
  if (!url) {
    box.innerHTML = `<div class="article-error">这条 GDELT 事件没有原文链接。</div>`;
    return;
  }
  const cacheKey = ev.id + "|" + url;
  if (state.articles[cacheKey]) {
    renderArticleCompare(ev, state.articles[cacheKey], url);
    return;
  }
  try {
    const data = await api("/api/article?url=" + encodeURIComponent(url));
    state.articles[cacheKey] = data;
    if (state.selectedEvent && state.selectedEvent.id === ev.id) {
      renderArticleCompare(ev, data, url);
    }
  } catch (err) {
    if (state.selectedEvent && state.selectedEvent.id === ev.id) {
      box.innerHTML = `<div class="article-error">原文抓取失败：${esc(err.message)}<br><a href="${esc(url)}" target="_blank" rel="noreferrer noopener">打开原文</a></div>`;
    }
  }
}

function renderArticleCompare(ev, data, url) {
  const box = $("#articleCompare .article-compare");
  if (!box) return;
  const link = data.url || url;
  if (!data.ok) {
    box.innerHTML = `<div class="article-error">原文抓取失败：${esc(data.error || "未知错误")}<br><a href="${esc(link)}" target="_blank" rel="noreferrer noopener">打开原文</a></div>`;
    return;
  }
  box.innerHTML = `
    <div class="article-row">
      <div class="article-label">GDELT 摘要（机器编码）</div>
      <div class="article-text machine">${esc(ev.summary || "")}</div>
    </div>
    <div class="article-row">
      <div class="article-label">原文标题</div>
      <div class="article-title">${esc(data.title || "（未提取到标题）")}</div>
    </div>
    <div class="article-row">
      <div class="article-label">原文首段</div>
      <div class="article-text">${esc(data.excerpt || "（未提取到首段）")}</div>
    </div>
    <div class="article-foot">
      <a href="${esc(link)}" target="_blank" rel="noreferrer noopener">打开原文</a>
      <span>${data.cached ? "缓存" : "刚抓取"} · ${esc(fmtDateTime(data.fetched_at))}</span>
    </div>`;
}

/* ------------------------------------------------------------------ map */
let geoCache = null;
let mapSize = { w: 0, h: 0 };

async function ensureGeo() {
  if (geoCache) return geoCache;
  const res = await fetch("/countries.geojson");
  geoCache = await res.json();
  return geoCache;
}

/* --- 地图底图：可切换瓦片层 + Web Mercator 投影，与瓦片对齐 ---
   图层失败自动降级矢量地图；拖拽平移、滚轮/按钮缩放。 */
const WEB_MERC_MAX = 85.0511287798066;

const MAP_LAYERS = {
  dark: {
    name: "暗色",
    url: "https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png",
    attr: "© OpenStreetMap contributors © CARTO",
  },
  satellite: {
    name: "卫星",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attr: "Esri, Maxar, Earthstar Geographics",
  },
  streets: {
    name: "路网",
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attr: "© OpenStreetMap contributors",
  },
  terrain: {
    name: "地形",
    url: "https://tile.opentopomap.org/{z}/{x}/{y}.png",
    attr: "© OpenStreetMap © OpenTopoMap (CC-BY-SA)",
  },
  none: { name: "矢量", url: null, attr: "" },
};

const MAP_SOURCES_LINKS = [
  ["战争研究所 ISW 战况评估图 (understandingwar.org)", "https://www.understandingwar.org/", "每日更新战线与评估的权威开源战情分析"],
  ["DeepStateUA 实时战线图 (deepstatemap.live)", "https://deepstatemap.live/", "烏东战线态势图，社区实时维护"],
  ["LiveUAMap 全球情报地图", "https://liveuamap.com/", "按地区浏览滚动的开源情报事件点"],
  ["ACLED 冲突事件数据浏览器", "https://acleddata.com/explorer/", "全球武装冲突事件数据库与仪表盘"],
  ["OCHA HDX 人道主义数据平台", "https://data.humdata.org/", "边界的地理数据包（人口/难氏/冲突）"],
  ["ReliefWeb 危机热点地图", "https://reliefweb.int/", "联合国人道事务紧急响应信息与地图"],
  ["PortWatch 咽喉要道可视化", "https://portwatch.imf.org/", "IMF 港口流量/咽喉阻断监测（本工具已接入数据）"],
  ["GDELT Project 浏览器", "https://api.gdeltproject.org/", "全球新闻事件数据库原始查询界面"],
  ["SeaLight 南海 AIS 监测", "https://sealight.secureopenroom.com/", "南海船舶踪迹与卫星证据"],
];

function mapWorldSize() {
  return 256 * Math.pow(2, state.mapZoom);
}

function mapScale(w, h) {
  return Math.min(w, h) / mapWorldSize();
}

function worldXY(lon, lat) {
  const W = mapWorldSize();
  const x = ((lon + 180) / 360) * W;
  const clamped = Math.max(-WEB_MERC_MAX, Math.min(WEB_MERC_MAX, lat));
  const s = Math.sin((clamped * Math.PI) / 180);
  const y = (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * W;
  return [x, y];
}

function project(lon, lat, w, h) {
  const W = mapWorldSize();
  const k = mapScale(w, h);
  const [wx, wy] = worldXY(lon, lat);
  return [
    w / 2 + (wx - W / 2) * k + state.mapPan.x,
    h / 2 + (wy - W / 2) * k + state.mapPan.y,
  ];
}

async function drawMap() {
  const canvas = $("#map");
  if (!canvas || state.view !== "map") return;
  let geo;
  try { geo = await ensureGeo(); } catch (_) { return; }
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(320, rect.width);
  const h = Math.max(240, rect.height);
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  mapSize = { w, h };

  ctx.clearRect(0, 0, w, h);
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  const light = document.documentElement.dataset.theme === "light";
  bg.addColorStop(0, light ? "#e0ecec" : "#181f26");
  bg.addColorStop(1, light ? "#d5e4e6" : "#161d22");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // 底图：瓦片层（可选），失败时自动退回矢量模式
  const layerDef = MAP_LAYERS[state.mapLayer] || MAP_LAYERS.none;
  const tilesOk = layerDef.url && !state.mapTilesBroken;
  if (tilesOk) drawTiles(ctx, w, h);

  // graticule
  ctx.strokeStyle = "rgba(90, 130, 170, .07)";
  ctx.lineWidth = 1;
  for (let lon = -180; lon <= 180; lon += 30) {
    const x = project(lon, 0, w, h)[0];
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
  }
  for (let lat = -60; lat <= 60; lat += 30) {
    const y = project(0, lat, w, h)[1];
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }

  // land：矢量模式填充，瓦片模式只描海岸线
  if (tilesOk) {
    ctx.strokeStyle = light ? "rgba(52,65,75,.30)" : "rgba(220,235,255,.30)";
    ctx.lineWidth = 0.6;
  } else {
    ctx.fillStyle = light ? "#f6f5ef" : "#283138";
    ctx.strokeStyle = light ? "#a2b1ae" : "#434c52";
    ctx.lineWidth = 0.6;
  }
  for (const feature of (geo.features || [])) {
    const geom = feature.geometry;
    if (!geom) continue;
    if (geom.type === "Polygon") drawPolygon(ctx, geom.coordinates, w, h, tilesOk);
    else if (geom.type === "MultiPolygon") {
      for (const poly of geom.coordinates) drawPolygon(ctx, poly, w, h, tilesOk);
    }
  }
  if (tilesOk) ctx.strokeStyle = "rgba(255,255,255,.35)";

  // points
  state.mapPoints = [];
  for (const e of state.events) {
    if (e.lat == null || e.lon == null) continue;
    const [x, y] = project(Number(e.lon), Number(e.lat), w, h);
    if (x < -20 || x > w + 20 || y < -20 || y > h + 20) continue;
    const color = domainColor(e.domain);
    const social = (e.corroboration || {}).social_only;
    const r = 3 + (Number(e.confidence) || 0) * 4;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    if (social) {
      ctx.strokeStyle = color; ctx.lineWidth = 1.6; ctx.stroke();
    } else {
      ctx.fillStyle = color; ctx.globalAlpha = 0.78; ctx.fill(); ctx.globalAlpha = 1;
      ctx.strokeStyle = "rgba(255,255,255,.35)"; ctx.lineWidth = 0.6; ctx.stroke();
    }
    state.mapPoints.push({ x, y, e });
  }

  $("#mapLegend").innerHTML = Object.values(state.meta.domains)
    .map(d => `<span><i style="background:${esc(d.color)}"></i>${esc(d.label)}</span>`).join("");
  const attrEl = $("#mapAttr");
  if (attrEl) attrEl.textContent = tilesOk ? layerDef.attr : "";
}

function drawPolygon(ctx, rings, w, h, strokeOnly) {
  ctx.beginPath();
  for (const ring of rings) {
    ring.forEach(([lon, lat], i) => {
      const [x, y] = project(lon, lat, w, h);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.closePath();
  }
  if (!strokeOnly) ctx.fill();
  ctx.stroke();
}

function drawTiles(ctx, w, h) {
  const k = mapScale(w, h);
  const z = state.mapZoom;
  const W = mapWorldSize();
  // 可视世界像素范围
  const sx0 = (0 - w / 2 - state.mapPan.x) / k + W / 2;
  const sx1 = (w - w / 2 - state.mapPan.x) / k + W / 2;
  const sy0 = (0 - h / 2 - state.mapPan.y) / k + W / 2;
  const sy1 = (h - h / 2 - state.mapPan.y) / k + W / 2;
  const tx0 = Math.max(0, Math.floor(sx0 / 256));
  const tx1 = Math.min(W / 256 - 1, Math.floor(sx1 / 256));
  const ty0 = Math.max(0, Math.floor(sy0 / 256));
  const ty1 = Math.min(W / 256 - 1, Math.floor(sy1 / 256));
  const layerDef = MAP_LAYERS[state.mapLayer];
  let misses = 0;
  let pending = 0;
  for (let tx = tx0; tx <= tx1; tx++) {
    for (let ty = ty0; ty <= ty1; ty++) {
      const url = layerDef.url
        .replace("{z}", String(z)).replace("{x}", String(tx)).replace("{y}", String(ty));
      const dx = (tx * 256 - W / 2) * k + w / 2 + state.mapPan.x;
      const dy = (ty * 256 - W / 2) * k + h / 2 + state.mapPan.y;
      const sz = 256 * k;
      let cached = state.mapTiles.get(url);
      if (!cached || cached.failed) {
        if (cached && cached.failed) { misses += 1; continue; }
        const img = new Image();
        let entry = { img, ok: false, failed: false };
        state.mapTiles.set(url, entry);
        pending += 1;
        img.onload = () => { entry.ok = true; scheduleRedraw(); };
        img.onerror = () => { entry.failed = true; scheduleRedraw(); };
        img.src = url;
        continue;
      }
      if (cached.ok) ctx.drawImage(cached.img, dx, dy, sz, sz);
      else pending += 1;
    }
  }
  // 瓦片大面积失败（离线 / 被墙）→ 自动回退矢量层
  if (pending === 0 && (misses > 6 || misses > Math.max(1, (tx1 - tx0 + 1) * (ty1 - ty0 + 1) * 0.5))) {
    state.mapTilesBroken = true;
    toast("底图不可用（离线或网络拒绝），已切回矢量地图");
    drawMap();
    return;
  }
}

let redrawScheduled = false;
function scheduleRedraw() {
  if (redrawScheduled) return;
  redrawScheduled = true;
  requestAnimationFrame(() => {
    redrawScheduled = false;
    if (state.view === "map") drawMap();
  });
}

function renderMapTools() {
  const wrap = $("#mapTools");
  if (!wrap) return;
  const chips = Object.entries(MAP_LAYERS).map(([key, def]) =>
    `<button data-layer="${key}" class="${state.mapLayer === key ? "active" : ""}">${esc(def.name)}</button>`).join("");
  wrap.innerHTML = chips
    + `<span class="zoomer">
        <button data-zoom="-1" title="缩小">−</button>
        <button data-zoom="1" title="放大">+</button>
        <button data-zoom="0" title="重置视图">⌂</button>
      </span>`;
}

function renderMapSources() {
  const wrap = $("#mapSources");
  if (!wrap) return;
  const rows = MAP_SOURCES_LINKS.map(([name, url, why]) =>
    `<li><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>
     <small>${esc(why)}</small></li>`).join("");
  wrap.innerHTML = `
    <summary title="点击展开">地图源</summary>
    <p class="ms-hint">地图页右下角可切换底图（暗色/卫星/路网/地形/矢量）。
    以下外部地图适合更深入的分析，点击在新标签页打开：</p>
    <ul>${rows}</ul>`;
}

function onMapWheel(evt) {
  evt.preventDefault();
  const canvas = $("#map");
  const rect = canvas.getBoundingClientRect();
  const mx = evt.clientX - rect.left;
  const my = evt.clientY - rect.top;
  zoomMapAt(evt.deltaY < 0 ? 1 : -1, mx, my);
}

function zoomMapAt(dir, mx, my) {
  const canvas = $("#map");
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const k = mapScale(w, h);
  const W = mapWorldSize();
  // 光标处的世界坐标（缩放前后不变）
  const wx = (mx - w / 2 - state.mapPan.x) / k + W / 2;
  const wy = (my - h / 2 - state.mapPan.y) / k + W / 2;
  const nz = Math.max(1, Math.min(7, state.mapZoom + dir));
  if (nz === state.mapZoom) return;
  state.mapZoom = nz;
  const W2 = mapWorldSize();
  const k2 = mapScale(w, h);
  state.mapPan.x = mx - w / 2 - (wx - W2 / 2) * k2;
  state.mapPan.y = my - h / 2 - (wy - W2 / 2) * k2;
  clampMapPan(w, h);
  drawMap();
}

function clampMapPan(w, h) {
  const k = mapScale(w, h);
  const vw = mapWorldSize() * k;
  const limX = Math.max(0, (vw - w) / 2);
  const limY = Math.max(0, (vw - h) / 2);
  state.mapPan.x = Math.max(-limX, Math.min(limX, state.mapPan.x));
  state.mapPan.y = Math.max(-limY, Math.min(limY, state.mapPan.y));
  if (vw <= w) state.mapPan.x = (w - vw) / 2;
  if (vw <= h) state.mapPan.y = (h - vw) / 2;
}

function resetMapView() {
  state.mapZoom = 2;
  state.mapPan = { x: 0, y: 0 };
  drawMap();
}

function nearestPoint(evt) {
  const canvas = $("#map");
  const rect = canvas.getBoundingClientRect();
  const mx = evt.clientX - rect.left;
  const my = evt.clientY - rect.top;
  let best = null, bestD = 100;
  for (const p of state.mapPoints) {
    const d = (p.x - mx) ** 2 + (p.y - my) ** 2;
    if (d < bestD) { bestD = d; best = p; }
  }
  return bestD <= 81 ? best : null;
}

function onMapMove(evt) {
  const hit = nearestPoint(evt);
  const tip = $("#mapTip");
  if (!hit) { tip.classList.add("hidden"); return; }
  const e = hit.e;
  const rect = $("#map").getBoundingClientRect();
  const cname = countryName(e.country);
  const place = [e.city && e.city !== cname ? e.city : "", cname].filter(Boolean).join(" · ");
  tip.innerHTML = `<strong style="color:${esc(domainColor(e.domain))}">${esc(typeLabel(e.domain, e.event_type))}</strong><br>${esc(e.summary || "")}<br><span style="color:#7f90a5">${esc(place)}</span>`;
  tip.style.left = Math.min(evt.clientX - rect.left + 12, rect.width - 290) + "px";
  tip.style.top = Math.min(evt.clientY - rect.top + 12, rect.height - 90) + "px";
  tip.classList.remove("hidden");
}

function onMapClick(evt) {
  const hit = nearestPoint(evt);
  if (hit) selectEvent(hit.e.id);
}

/* ------------------------------------------------------------------ actions */
function clearSearch() {
  clearTimeout(searchTimer);
  state.q = "";
  $("#search").value = "";
  reload();
}

function resetFilters() {
  state.domain = "all";
  state.type = "all";
  state.country = "all";
  state.confidence = 0;
  state.sourceType = "all";
  state.q = "";
  state.watchboard = "all";
  state.hours = 168;
  $("#search").value = "";
  $("#hours").value = "168";
  $("#country").value = "all";
  $("#eventType").value = "all";
  $("#confidence").value = "0";
  $("#sourceType").value = "all";
  $$("#domainTabs button").forEach(b => b.classList.toggle("active", b.dataset.domain === "all"));
  $$("#watchboards button").forEach(b => b.classList.toggle("active", b.dataset.wb === "all"));
  renderTypeOptions();
  reload();
}

async function saveWatchboard() {
  const name = window.prompt("专题名称", state.q || "新追踪专题");
  if (!name) return;
  const definition = {
    countries: state.country !== "all" ? [state.country] : [],
    event_types: state.type !== "all" ? [state.type] : [],
    keywords: state.q ? [state.q] : [],
    min_confidence: state.confidence,
  };
  try {
    await api("/api/watchboards", {
      method: "POST",
      body: JSON.stringify({ name, domain: state.domain === "all" ? null : state.domain, definition }),
    });
    state.watchboards = (await api("/api/watchboards")).items || [];
    renderWatchboards();
    toast("专题已保存");
  } catch (err) {
    toast("保存失败：" + err.message);
  }
}

async function refreshAll() {
  try {
    await api("/api/refresh", { method: "POST", body: JSON.stringify({ force: true }) });
    toast("已开始同步全部数据源…");
    clearInterval(pollTimer);
    const started = Date.now();
    pollTimer = setInterval(async () => {
      try {
        const st = await api("/api/status");
        if (!st.ingest || !st.ingest.running) {
          clearInterval(pollTimer);
          state.sources = (await api("/api/sources")).items || [];
          renderSourceHealth();
          await loadStats();
          await loadEvents(false);
          await loadDigest();
          toast("同步完成");
        } else if (Date.now() - started > 180000) {
          clearInterval(pollTimer);
          toast("同步仍在后台进行，可稍后刷新");
        }
      } catch (_) { /* keep polling */ }
    }, 3500);
  } catch (err) {
    toast("同步失败：" + err.message);
  }
}

document.addEventListener("DOMContentLoaded", init);