"use strict";
// flux-os local dashboard. Plain DOM, no dependencies. Every value that comes from the server
// (model names, provider error messages) is inserted as text, never as HTML.

const REFRESH_MS = 5000;
const PROVIDER_ORDER = ["openai", "anthropic", "google", "groq", "mistral", "deepseek", "openrouter", "ollama"];
const PROVIDER_LABEL = {
  openai: "OpenAI", anthropic: "Anthropic", google: "Google Gemini", groq: "Groq", mistral: "Mistral",
  deepseek: "DeepSeek", openrouter: "OpenRouter", ollama: "Ollama",
};
const KEY_ENV = {
  openai: "OPENAI_API_KEY", anthropic: "ANTHROPIC_API_KEY", google: "GOOGLE_API_KEY", groq: "GROQ_API_KEY",
  mistral: "MISTRAL_API_KEY", deepseek: "DEEPSEEK_API_KEY", openrouter: "OPENROUTER_API_KEY",
};

const state = { status: null, usage: null, showTable: false, timer: null };

// ── small DOM helpers ───────────────────────────────────────────────────────
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") for (const [prop, value] of Object.entries(v)) el.style.setProperty(prop, value);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const SVGNS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
  for (const kid of kids.flat(Infinity)) if (kid != null) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}
const $ = (id) => document.getElementById(id);
function fill(id, rows) { $(id).replaceChildren(...rows); }

const ICONS = {
  check: "M3.5 8.5l3 3 6-7",
  warn: "M8 2.5l6 11H2l6-11zM8 6.5v3.2M8 11.7v.1",
  x: "M4 4l8 8M12 4l-8 8",
  dash: "M4 8h8",
};
function icon(name) {
  return s("svg", { viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, s("path", { d: ICONS[name] }));
}
function statusLabel(kind, text) {
  const ic = { good: "check", warn: "warn", bad: "x" }[kind];
  return h("span", { class: `status ${kind}` }, icon(ic), text);
}

// ── formatting ──────────────────────────────────────────────────────────────
function money(v, precise) {
  v = Number(v || 0);
  if (v === 0) return "$0.00";
  if (precise || Math.abs(v) < 0.01) return "$" + (Math.abs(v) < 0.0001 ? v.toPrecision(2) : v.toFixed(4));
  return "$" + v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function num(v) { return Number(v || 0).toLocaleString(); }
function tokens(v) {
  v = Number(v || 0);
  if (v >= 1e6) return (v / 1e6).toFixed(v >= 1e7 ? 0 : 1) + "M";
  if (v >= 1e4) return Math.round(v / 1e3) + "k";
  return v.toLocaleString();
}
function ms(v) { v = Number(v || 0); return v >= 1000 ? (v / 1000).toFixed(v >= 10000 ? 0 : 1) + " s" : Math.round(v) + " ms"; }
function clock(ts) { return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
function ago(ts) {
  const d = Math.max(0, Date.now() / 1000 - ts);
  if (d < 60) return Math.round(d) + "s ago";
  if (d < 3600) return Math.round(d / 60) + "m ago";
  if (d < 86400) return Math.round(d / 3600) + "h ago";
  return new Date(ts * 1000).toLocaleDateString();
}
function pName(p) { return PROVIDER_LABEL[p] || p || "unknown"; }
function pColor(p) { return PROVIDER_ORDER.includes(p) ? `var(--p-${p})` : "var(--p-other)"; }
function swatch(p) { return h("span", { class: "sw", style: { background: pColor(p) } }); }

// ── API ─────────────────────────────────────────────────────────────────────
function key() { return sessionStorage.getItem("flux-key") || ""; }
async function api(path, opts = {}) {
  const headers = { "content-type": "application/json" };
  if (key()) headers.authorization = "Bearer " + key();
  const r = await fetch(path, { ...opts, headers });
  if (r.status === 401) { const e = new Error("unauthorized"); e.auth = true; throw e; }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((body.error && body.error.message) || `HTTP ${r.status}`);
  return body;
}

async function refresh() {
  try {
    const [status, usage] = await Promise.all([api("/v1/flux/status"), api("/v1/flux/usage")]);
    state.status = status; state.usage = usage;
    $("keybar").hidden = true;
    render();
    $("updated").textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  } catch (e) {
    if (e.auth) { $("keybar").hidden = false; $("top-status").textContent = "Waiting for the API key"; }
    else { $("top-status").replaceChildren(statusLabel("bad", "Can't reach the router"), " " + e.message); }
  }
}

// ── render ──────────────────────────────────────────────────────────────────
function render() {
  const { status, usage } = state;
  $("ver").textContent = "v" + status.version;
  const withKey = status.providers.filter((p) => p.has_key && p.in_auto);
  const active = withKey.filter((p) => !p.paused);
  const total = status.providers.filter((p) => p.in_auto).length;
  $("top-status").replaceChildren(
    active.length
      ? h("span", {}, "Routing across ", h("b", {}, `${active.length} of ${total}`), " providers · ", h("b", {}, num(status.routable_models)), " models · default mode ", h("b", {}, status.default_mode))
      : statusLabel("bad", "No provider is available: add an API key to .env or resume a paused provider"),
  );
  renderOverview(status, usage);
  renderProviders(status, usage);
  renderDaily(usage);
  renderRecent(usage);
  renderErrors(usage);
  renderModels(usage);
  const since = new Date(usage.since * 1000);
  $("foot-since").textContent = usage.persisted
    ? `Spend history kept in FLUX_OS_USAGE_FILE since ${since.toLocaleDateString()}.`
    : `Spend history since the router started (${since.toLocaleString()}). Set FLUX_OS_USAGE_FILE to keep it across restarts.`;
}

function budget() {
  const local = localStorage.getItem("flux-budget");
  if (local !== null && local !== "") return Number(local);
  return state.status.monthly_budget;
}

function renderOverview(status, usage) {
  const m = usage.totals.month, t = usage.totals.today;
  $("month-spend").textContent = money(m.spend);
  const b = budget();
  const bar = $("budget-bar"), fillEl = $("budget-fill"), proj = $("budget-proj");
  bar.classList.remove("warn", "over");
  if (b && b > 0) {
    const used = m.spend / b, projected = usage.projected_month_spend / b;
    fillEl.style.width = Math.min(100, used * 100) + "%";
    proj.style.display = "block";
    proj.style.left = `calc(${Math.min(100, projected * 100)}% - 1px)`;
    let label;
    if (used >= 1) { bar.classList.add("over"); label = statusLabel("bad", "Over budget"); }
    else if (projected > 1) { bar.classList.add("warn"); label = statusLabel("warn", "Projected to go over"); }
    else label = statusLabel("good", "On track");
    $("budget-text").replaceChildren(label, `${Math.round(used * 100)}% of ${money(b)} used · on pace for ${money(usage.projected_month_spend)} by month end`);
    if (document.activeElement !== $("budget-input")) $("budget-input").value = b;
  } else {
    fillEl.style.width = "0"; proj.style.display = "none";
    $("budget-text").replaceChildren(`No budget set · on pace for ${money(usage.projected_month_spend)} this month`);
  }
  $("t-today").textContent = money(t.spend);
  $("t-today-sub").textContent = `${num(t.requests)} requests · ${tokens(t.input_tokens + t.output_tokens)} tokens`;
  $("t-req").textContent = num(m.requests);
  $("t-req-sub").textContent = `${tokens(m.input_tokens)} tokens in · ${tokens(m.output_tokens)} out`;
  $("t-err").textContent = num(m.errors);
  const rate = m.requests ? (m.errors / m.requests) * 100 : 0;
  $("t-err-sub").replaceChildren(
    m.errors === 0 ? statusLabel("good", "None this month")
      : rate >= 5 ? statusLabel("bad", `${rate.toFixed(1)}% of requests`)
        : statusLabel("warn", `${rate.toFixed(1)}% of requests`),
  );
  $("t-rr").textContent = num(m.reroutes);
}

function renderProviders(status, usage) {
  const spendTotal = Object.values(usage.providers).reduce((a, p) => a + p.spend, 0);
  const sorted = [...status.providers].sort((a, b) => {
    const ia = PROVIDER_ORDER.indexOf(a.name), ib = PROVIDER_ORDER.indexOf(b.name);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  const rows = sorted.map((p) => {
    const u = usage.providers[p.name] || { requests: 0, spend: 0, input_tokens: 0, output_tokens: 0 };
    const routable = p.models.filter((m) => m.routable).length;
    const off = !p.has_key || p.paused;
    const cooling = p.models.filter((m) => m.cooling_s);
    const nameCell = h("td", {},
      h("span", { class: "prov" }, swatch(p.name), pName(p.name)),
      h("span", { class: "prov-sub" },
        !p.in_auto ? "pin only (provider/model)" : `${routable} of ${p.models.length} models routable`),
    );
    const keyCell = h("td", {}, p.has_key
      ? h("span", { class: "keystate yes" }, icon("check"), "Set")
      : h("span", { class: "keystate no", title: KEY_ENV[p.name] ? `Add ${KEY_ENV[p.name]} to .env` : "" }, icon("dash"), "Not set"));
    let routing;
    if (!p.has_key) routing = h("td", { class: "muted" }, "Skipped, no key");
    else {
      const input = h("input", { type: "checkbox", checked: !p.paused, "aria-label": `Route to ${pName(p.name)}` });
      input.addEventListener("change", () => togglePause(p.name, !input.checked, input));
      routing = h("td", {}, h("label", { class: "switch" }, input, h("span", { class: "track" }), p.paused ? "Paused" : "Active"));
    }
    return h("tr", { class: off ? "off" : "" },
      nameCell, keyCell, routing,
      h("td", {}, healthStrip(usage.health[p.name] || []), cooling.length ? h("span", { class: "cooling" }, `Rate-limited: ${cooling.map((m) => `${m.id} (${m.cooling_s}s)`).join(", ")}`) : null),
      h("td", { class: "num" }, num(u.requests)),
      h("td", { class: "num" }, `${tokens(u.input_tokens)} / ${tokens(u.output_tokens)}`),
      h("td", { class: "num" }, money(u.spend)),
      h("td", { class: "share-col" }, shareBar(p.name, spendTotal ? u.spend / spendTotal : 0)),
    );
  });
  fill("providers", rows);
}

function healthStrip(calls) {
  const cells = [];
  for (let i = 0; i < 20 - calls.length; i++) cells.push(h("span", { class: "cell" }));
  for (const c of calls) cells.push(h("span", { class: `cell ${c.ok ? "ok" : "err"}`, title: `${clock(c.ts)}: ${c.ok ? "ok" : "HTTP " + (c.status ?? "error")}` }));
  const ok = calls.filter((c) => c.ok).length;
  let text, cls = "health-text";
  if (!calls.length) text = "No calls yet";
  else {
    text = `${ok} of ${calls.length} ok`;
    const lastBad = calls.slice(-3).every((c) => !c.ok);
    if (lastBad) { cls += " bad"; text = `Failing · ${text}`; }
    else if (ok < calls.length) cls += " warn";
  }
  return h("div", { class: "health" }, h("span", { class: "cells", "aria-hidden": "true" }, cells), h("span", { class: cls }, text));
}

function shareBar(p, frac) {
  if (!frac) return h("span", { class: "muted" }, "–");
  return h("div", { class: "share" }, h("span", { class: "bar", style: { width: `${Math.max(2, frac * 100)}px`, background: pColor(p) } }), h("span", { class: "pct" }, `${Math.round(frac * 100)}%`));
}

async function togglePause(name, paused, input) {
  input.disabled = true;
  try { await api(`/v1/flux/providers/${encodeURIComponent(name)}`, { method: "POST", body: JSON.stringify({ paused }) }); }
  catch (e) { input.checked = !paused; alert(e.message); }
  await refresh();
}

// ── daily stacked bars ───────────────────────────────────────────────────────
function renderDaily(usage) {
  const days = usage.daily;
  const provs = PROVIDER_ORDER.filter((p) => days.some((d) => d.by_provider[p]))
    .concat([...new Set(days.flatMap((d) => Object.keys(d.by_provider)))].filter((p) => !PROVIDER_ORDER.includes(p)));
  fill("legend", provs.map((p) => h("span", {}, swatch(p), pName(p))));
  $("legend").hidden = provs.length < 2;
  const chart = $("chart"), table = $("daily-table");
  chart.hidden = state.showTable; table.hidden = !state.showTable;
  $("daily-toggle").textContent = state.showTable ? "Show chart" : "Show table";
  const totals = days.map((d) => Object.values(d.by_provider).reduce((a, b) => a + b, 0));
  if (state.showTable) {
    table.replaceChildren(
      h("thead", {}, h("tr", {}, h("th", {}, "Day"), provs.map((p) => h("th", { class: "num" }, pName(p))), h("th", { class: "num" }, "Total"))),
      h("tbody", {}, days.slice().reverse().map((d, i) => h("tr", {},
        h("td", {}, d.day), provs.map((p) => h("td", { class: "num" }, d.by_provider[p] ? money(d.by_provider[p], true) : "–")),
        h("td", { class: "num" }, money(totals[days.length - 1 - i], true))))),
    );
    return;
  }
  const W = chart.clientWidth || 900, H = 220, padL = 52, padB = 22, padT = 8;
  const max = Math.max(...totals, 0);
  const niceMax = max ? niceCeil(max) : 1;
  const plotW = W - padL, plotH = H - padB - padT;
  const slot = plotW / days.length, barW = Math.min(36, slot * 0.62);
  const y = (v) => padT + plotH - (v / niceMax) * plotH;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Daily spend by provider, last 14 days" });
  for (let i = 0; i <= 4; i++) {
    const v = (niceMax / 4) * i, yy = y(v);
    svg.append(s("line", { class: i ? "gridline" : "baseline", x1: padL, x2: W, y1: yy, y2: yy }));
    svg.append(s("text", { class: "tick", x: padL - 8, y: yy + 4, "text-anchor": "end" }, max ? money(v, v < 1) : i ? "" : "$0"));
  }
  days.forEach((d, i) => {
    const x = padL + slot * i + (slot - barW) / 2;
    const hit = s("rect", { class: "hit", x: padL + slot * i + 1, y: padT, width: slot - 2, height: plotH, rx: 3 });
    svg.append(hit);
    let acc = 0;
    const segs = provs.filter((p) => d.by_provider[p] > 0);
    segs.forEach((p, k) => {
      const v = d.by_provider[p];
      const y0 = y(acc), y1 = y(acc + v);
      const top = k === segs.length - 1;
      const hgt = Math.max(1, y0 - y1 - (k ? 2 : 0)); // 2px surface gap between stacked segments
      svg.append(top ? s("path", { d: roundTop(x, y1, barW, hgt, Math.min(4, hgt)), fill: pColor(p), "pointer-events": "none" })
        : s("rect", { x, y: y1, width: barW, height: hgt, fill: pColor(p), "pointer-events": "none" }));
      acc += v;
    });
    const label = new Date(d.day + "T12:00:00");
    if (i % (days.length > 10 ? 2 : 1) === 0 || i === days.length - 1)
      svg.append(s("text", { class: "tick", x: padL + slot * i + slot / 2, y: H - 6, "text-anchor": "middle" }, label.toLocaleDateString([], { month: "short", day: "numeric" })));
    hit.addEventListener("mousemove", (ev) => showTip(ev, d, totals[i], provs, hit));
    hit.addEventListener("mouseleave", () => { $("tooltip").hidden = true; hit.classList.remove("on"); });
  });
  chart.replaceChildren(svg);
  $("daily-note").textContent = max ? "Last 14 days, by provider." : "Last 14 days, by provider. No spend yet.";
}
function roundTop(x, y, w, h, r) {
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}
function niceCeil(v) {
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}
function showTip(ev, d, total, provs, hit) {
  hit.classList.add("on");
  const tip = $("tooltip");
  const date = new Date(d.day + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  tip.replaceChildren(
    h("div", { class: "tt-head" }, `${date} · ${money(total, total < 1)}`),
    ...provs.filter((p) => d.by_provider[p]).reverse().map((p) => h("div", { class: "tt-row" }, h("span", {}, swatch(p), pName(p)), h("b", {}, money(d.by_provider[p], true)))),
  );
  if (!total) tip.append(h("div", { class: "muted" }, "No spend"));
  tip.hidden = false;
  const wrap = $("chart").getBoundingClientRect();
  const left = ev.clientX - wrap.left + 14;
  tip.style.left = Math.min(left, wrap.width - tip.offsetWidth - 4) + "px";
  tip.style.top = ev.clientY - wrap.top + 30 + "px";
}

// ── recent requests & errors ────────────────────────────────────────────────
function renderRecent(usage) {
  if (!usage.recent.length) return fill("recent", [h("tr", { class: "empty" }, h("td", { colspan: 5 }, "No requests yet. Point a client at this router and they show up here."))]);
  fill("recent", usage.recent.slice(0, 15).map((e) => {
    const hops = (e.attempts || []).map((a, i, all) => {
      const ok = a.status === 200;
      const hop = h("span", { class: `hop ${ok ? "" : "failed"}`, title: a.error || "" }, a.model || "?", ok ? null : h("span", { class: "code" }, a.status || "err"));
      return i < all.length - 1 ? [hop, h("span", { class: "arrow" }, "→")] : hop;
    });
    const path = h("div", { class: "path" }, hops.length ? hops : h("span", { class: "muted" }, "not routed"),
      e.mode ? h("span", { class: "tag" }, e.mode) : null, e.estimated ? h("span", { class: "tag", title: "Streamed without usage: tokens estimated" }, "est.") : null);
    return h("tr", { class: e.ok ? "" : "failed" },
      h("td", { title: new Date(e.ts * 1000).toLocaleString() }, clock(e.ts)),
      h("td", {}, path, !e.ok && e.error ? h("span", { class: "err-msg", title: e.error }, e.error) : null),
      h("td", { class: "num" }, e.ok ? `${tokens(e.input_tokens)} / ${tokens(e.output_tokens)}` : "–"),
      h("td", { class: "num" }, e.ok ? (e.priced ? money(e.cost_usd, true) : "unpriced") : "–"),
      h("td", { class: "num" }, ms(e.latency_ms)),
    );
  }));
}

function renderErrors(usage) {
  if (!usage.failures.length) return fill("errors", [h("tr", { class: "empty" }, h("td", { colspan: 4 }, "No errors."))]);
  fill("errors", usage.failures.slice(0, 15).map((f) => h("tr", {},
    h("td", { title: new Date(f.ts * 1000).toLocaleString() }, ago(f.ts)),
    h("td", {}, h("span", { class: "prov" }, swatch(f.provider), f.model || "?"), h("span", { class: "err-msg", title: f.error }, f.error)),
    h("td", { class: "num" }, f.status || "–"),
    h("td", {}, f.recovered
      ? h("span", { class: "outcome good" }, icon("check"), "Recovered")
      : h("span", { class: "outcome bad" }, icon("x"), "Request failed")),
  )));
}

function renderModels(usage) {
  const entries = Object.entries(usage.models);
  if (!entries.length) return fill("models", [h("tr", { class: "empty" }, h("td", { colspan: 7 }, "No requests this month."))]);
  fill("models", entries.map(([id, m]) => h("tr", {},
    h("td", {}, id),
    h("td", {}, h("span", { class: "prov" }, swatch(m.provider), pName(m.provider))),
    h("td", { class: "num" }, num(m.requests)),
    h("td", { class: "num" }, m.errors ? num(m.errors) : "–"),
    h("td", { class: "num" }, `${tokens(m.input_tokens)} / ${tokens(m.output_tokens)}`),
    h("td", { class: "num" }, ms(m.avg_latency_ms)),
    h("td", { class: "num" }, money(m.spend, m.spend < 1)),
  )));
}

// ── route preview ───────────────────────────────────────────────────────────
async function preview(ev) {
  ev.preventDefault();
  const out = $("pv-result");
  const names = $("pv-tools").value.split(",").map((x) => x.trim()).filter(Boolean);
  const body = {
    model: $("pv-mode").value,
    messages: [{ role: "user", content: $("pv-prompt").value || "hi" }],
  };
  if (names.length) body.tools = names.map((n) => ({ type: "function", function: { name: n, parameters: { type: "object", properties: {} } } }));
  try {
    const d = await api("/v1/route", { method: "POST", body: JSON.stringify(body) });
    const a = d.analysis || {};
    const kv = (k, v) => h("div", {}, h("span", { class: "k" }, k), h("span", { class: "v" }, v));
    out.replaceChildren(
      h("div", { class: "pv-pick" },
        kv("Would go to", h("span", { class: "prov" }, swatch(d.provider), d.model)),
        kv("Task", `${a.task || "?"}, complexity ${a.complexity ?? "?"}`),
        kv("Quality bar", String(d.quality_bar)),
        kv("Estimated cost", money(d.estimated_cost_usd, true)),
        d.signals && d.signals.length ? kv("Signals", d.signals.join(", ")) : null,
      ),
      h("div", { class: "chain" }, h("span", { class: "muted" }, "If it fails, then:"),
        (d.fallbacks || []).slice(0, 6).map((m) => h("span", { class: "step" }, m)),
        (d.fallbacks || []).length > 6 ? h("span", { class: "muted" }, `+${d.fallbacks.length - 6} more`) : null,
        !(d.fallbacks || []).length ? h("span", { class: "muted" }, "no other model can take it") : null),
    );
  } catch (e) {
    const denied = state.status
      ? "Route preview needs FLUX_OS_API_KEY. The key entered here is the admin key, which doesn't open the model API."
      : "Enter the key first.";
    out.replaceChildren(h("div", { class: "pv-error" }, icon("x"), e.auth ? denied : e.message));
  }
}

// ── wiring ──────────────────────────────────────────────────────────────────
$("keyform").addEventListener("submit", (ev) => {
  ev.preventDefault();
  sessionStorage.setItem("flux-key", $("keyinput").value.trim());
  $("keyinput").value = "";
  refresh();
});
$("budget-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const v = $("budget-input").value.trim().replace(/^\$/, "");
  if (v === "" || Number(v) > 0) localStorage.setItem("flux-budget", v);
  if (state.usage) render();
});
$("daily-toggle").addEventListener("click", () => { state.showTable = !state.showTable; if (state.usage) renderDaily(state.usage); });
$("preview-form").addEventListener("submit", preview);
$("live").addEventListener("change", () => schedule());
window.addEventListener("resize", () => { if (state.usage && !state.showTable) renderDaily(state.usage); });
function schedule() {
  clearInterval(state.timer);
  if ($("live").checked) state.timer = setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
}
refresh();
schedule();
