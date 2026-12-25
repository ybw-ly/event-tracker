# -*- coding: utf-8 -*-
"""2026-11-27：修自动翻译导致的滚动跳动/乱窜/卡顿。

根因：翻译完成 -> refreshTranslationViews() -> renderTimeline/renderDigest -> innerHTML
全面重建 DOM -> 滚动锚点丢失（页面跳顶/乱窜），同时翻译 pending 与完成的两次重绘
在并发翻译时连环重绘（卡顿），若有"窗口朗读器"跟随 DOM 焦点还会导致朗读跳回顶部。

方案：翻译结果【就地更新】——只替换该事件对应的一张卡（summary/徽标/原文行），
不再触发任何全量重绘；滚动位置与 DOM 其余部分完全不动。
"""
from pathlib import Path

P = Path("<WORKSPACE>/agentworkplace3/event-tracker/web/app.js")
lines = P.read_text(encoding="utf-8").splitlines()

start = next(i for i, l in enumerate(lines) if l.startswith("function renderAutoTranslateToggle"))
end = next(i for i, l in enumerate(lines) if l.startswith("function setAutoTranslate"))
k = end
while lines[k] != "}":
    k += 1
assert "function setAutoTranslate" in lines[end]

NEW = r'''function renderAutoTranslateToggle() {
  const btn = $("#autoTranslateToggle");
  if (!btn) return;
  btn.classList.toggle("toggle-on", state.autoTranslate);
  btn.textContent = state.autoTranslate ? "自动翻译 · 开" : "自动翻译 · 关";
  btn.title = "滚动浏览时只翻译视野内的非中文摘要；后端与新闻脉冲共用（接口链与缓存互通）";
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
  return Array.from(document.querySelectorAll(`[data-translate-id="${id}"]`));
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
  const host = btn || pend;
  if (host) host.replaceWith(makeTransBadge(tr));
  const sub = head.querySelector(".sub");
  if (sub && !sub.textContent.includes("译自")) {
    sub.textContent += ` · 译自 ${(tr && tr.provider_label) || ""}`;
  }
}'''

lines[start:k + 1] = NEW.splitlines()
P.write_text("\n".join(lines), encoding="utf-8")
print("block replaced, lines", start + 1, "..", k + 1)

# 2) 删除 refreshTranslationViews 里对渲染函数之外的重绘触发点：
#    该函数仍被手动"翻译"按钮使用（全量重绘对单次手动操作可接受），
#    但分钟级轮询 setStatus 时不再触发；保持现状。此处仅验证存在即可。
t = "\n".join(lines)
print("refreshTranslationViews still present:", "function refreshTranslationViews" in t)
print("ESTA placeholder removed:", "ESTA" not in t)
