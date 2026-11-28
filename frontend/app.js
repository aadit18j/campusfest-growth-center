/* CampusFest Growth Center: single-page app (no build step). */
"use strict";

const S = { meta: null, asOf: null, page: "overview", charts: {}, session: null, busy: false, scenario: "base", tableName: "campaign_daily", tablePage: 0, tableQ: "" };
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const PAGES = { overview: "Command Center", campaigns: "Campaigns", diagnose: "Diagnose", plan: "Plan and Allocate", execution: "Execution", data: "Data" };
const COLORS = ["#3451d1", "#0ca678", "#f08c00", "#e03131", "#7048e8", "#1c7ed6", "#c2255c", "#5c940d"];

/* ------------------------------------------------------------------ utils */
async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && !(o.body instanceof FormData)) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(o.body); }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail || JSON.stringify(j); } catch (_) {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.json();
}
const q = (params) => "?" + Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = {
  int: (v) => (v === null || v === undefined || isNaN(v) ? "–" : Math.round(v).toLocaleString("en-IN")),
  inr: (v) => (v === null || v === undefined || isNaN(v) ? "–" : (v < 0 ? "-₹" : "₹") + Math.abs(Math.round(v)).toLocaleString("en-IN")),
  pct: (v, d = 0) => (v === null || v === undefined || isNaN(v) ? "–" : (v * 100).toFixed(d) + "%"),
  pts: (v) => (v === null || v === undefined ? "–" : (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + " pts"),
  date: (s) => { if (!s) return "–"; const d = new Date(String(s).slice(0, 10) + "T00:00:00"); return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }); },
  short: (s) => { if (!s) return "–"; const d = new Date(String(s).slice(0, 10) + "T00:00:00"); return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" }); },
};
const tagClass = (d) => String(d || "").replace(/\s+/g, "-");
function toast(msg, err = false) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), err ? 5000 : 2600);
}
function destroyCharts() { Object.values(S.charts).forEach((c) => c && c.destroy()); S.charts = {}; }
function chart(id, cfg) {
  const el = document.getElementById(id); if (!el) return;
  if (S.charts[id]) S.charts[id].destroy();
  S.charts[id] = new Chart(el, cfg); return S.charts[id];
}
function addDays(dateStr, n) { const d = new Date(dateStr + "T00:00:00"); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); }
function daysBetween(a, b) { return Math.round((new Date(b + "T00:00:00") - new Date(a + "T00:00:00")) / 86400000); }
const ownerName = (id) => (S.meta.owners.find((o) => o.owner_id === id) || {}).owner_name || id || "Unassigned";
const campName = (id) => (S.meta.campaigns.find((c) => c.campaign_id === id) || {}).campaign_name || id || "–";

if (window.Chart) {
  Chart.defaults.font.family = "Inter, system-ui, sans-serif";
  Chart.defaults.font.size = 11.5;
  Chart.defaults.color = "#64748b";
  Chart.defaults.plugins.legend.labels.boxWidth = 10;
  Chart.defaults.maintainAspectRatio = false;
}

/* ------------------------------------------------------------------ modal */
function openModal(html, wide = false) {
  const m = $("#modal"); m.className = "modal" + (wide ? " wide" : ""); m.innerHTML = html;
  $("#modal-backdrop").hidden = false;
  $$("[data-close]", m).forEach((b) => b.addEventListener("click", closeModal));
  return m;
}
function closeModal() { $("#modal-backdrop").hidden = true; $("#modal").innerHTML = ""; }
$("#modal-backdrop").addEventListener("click", (e) => { if (e.target.id === "modal-backdrop") closeModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

/* ------------------------------------------------------------------ time bar */
function initTimebar() {
  const start = S.meta.event.history_start.slice(0, 10), end = S.meta.latest_data_date;
  const span = daysBetween(start, end);
  const slider = $("#asof-slider"), date = $("#asof-date");
  slider.max = span; date.min = start; date.max = end;
  const set = (d, render = true) => { S.asOf = d; date.value = d; slider.value = daysBetween(start, d); if (render) route(); };
  slider.addEventListener("input", () => { date.value = addDays(start, +slider.value); });
  slider.addEventListener("change", () => set(addDays(start, +slider.value)));
  date.addEventListener("change", () => date.value && set(date.value));
  $("#btn-latest").addEventListener("click", () => set(end));
  let timer = null;
  $("#btn-play").addEventListener("click", () => {
    if (timer) { clearInterval(timer); timer = null; $("#btn-play").textContent = "▶"; return; }
    let d = daysBetween(start, S.asOf) >= span ? start : S.asOf;
    $("#btn-play").textContent = "❚❚";
    set(d);
    timer = setInterval(() => {
      d = addDays(d, 7);
      if (daysBetween(d, end) <= 0) { d = end; clearInterval(timer); timer = null; $("#btn-play").textContent = "▶"; }
      set(d);
    }, 1400);
  });
  set(S.asOf || end, false);
}

/* ------------------------------------------------------------------ router */
async function route() {
  const page = (location.hash.replace("#/", "") || "overview").split("?")[0];
  S.page = PAGES[page] ? page : "overview";
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === S.page));
  $("#page-title").textContent = PAGES[S.page];
  destroyCharts();
  const view = $("#view");
  view.innerHTML = '<div class="grid g-4"><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div></div>';
  try {
    await RENDER[S.page](view);
  } catch (e) {
    view.innerHTML = `<div class="card"><b>Could not load this view.</b><div class="note">${esc(e.message)}</div></div>`;
    console.error(e);
  }
  refreshPendingBadge();
}
window.addEventListener("hashchange", route);

async function setContext() {
  const ov = await api("/api/overview" + q({ as_of: S.asOf }));
  const ph = ov.phase;
  $("#phase-badge").className = "phase " + ph;
  $("#phase-badge").textContent = { pre_event: `Pre-event · ${ov.event.days_to_event} days to go`, event_live: "Event live", post_event: "Post-event" }[ph];
  $("#context-line").textContent = `${ov.event.name} · ${fmt.date(ov.event.starts_at)} to ${fmt.date(ov.event.ends_at)} · Data as of end of ${fmt.date(ov.as_of)} (IST) · Target: ${ov.targets.target_version}`;
  return ov;
}

/* ------------------------------------------------------------------ overview */
const RENDER = {};
RENDER.overview = async (view) => {
  const [ov, ts, al, fn] = await Promise.all([setContext(), api("/api/timeseries" + q({ as_of: S.asOf })), api("/api/alerts" + q({ as_of: S.asOf })), api("/api/funnel" + q({ as_of: S.asOf }))]);
  const k = ov.kpis, t = ov.targets, p = ov.projection, pr = ov.progress, ph = ov.phase;
  const visCard = ph === "post_event"
    ? kpi("Verified visitors", fmt.int(k.verified_unique_external_visitors), `Goal ${fmt.int(t.visitors_goal)} · ${fmt.pct(pr.visitors_pct)} · ${fmt.int(k.visitors_walk_in)} walk-ins`, pr.visitors_pct, null, pr.visitors_pct >= 1 ? "good" : "bad")
    : kpi("Projected visitors", fmt.int(p.projected_visitors), `Range ${fmt.int(p.low)} to ${fmt.int(p.high)} · goal ${fmt.int(t.visitors_goal)}${ph === "event_live" ? ` · ${fmt.int(k.verified_unique_external_visitors)} in so far` : ""}`, p.projected_visitors / t.visitors_goal, null, p.projected_visitors >= t.visitors_goal ? "good" : "bad", "assumption");
  view.innerHTML = `
    <div class="grid g-6">
      ${visCard}
      ${kpi("Registered people", fmt.int(k.registered_external_people), `Goal ${fmt.int(t.registration_goal)} · ${fmt.pct(pr.registration_pct)} with ${fmt.pct(pr.time_elapsed_pct)} of runway used`, pr.registration_pct, pr.time_elapsed_pct)}
      ${kpi("Identified people", fmt.int(k.identified_external_people), `Goal ${fmt.int(t.identified_goal)} · ${fmt.pct(pr.identified_pct)}`, pr.identified_pct, pr.time_elapsed_pct)}
      ${kpi("Spend vs budget", fmt.inr(k.spend_inr), `of ${fmt.inr(k.budget_inr)} approved · ${fmt.pct(k.budget_used_pct)}`, k.budget_used_pct, pr.time_elapsed_pct, k.budget_used_pct > 1 ? "bad" : null)}
      ${ph === "pre_event" ? kpi("Cost per registration", fmt.inr(k.cost_per_registration), `Net spend / registered people`) : kpi("Cost per verified visitor", fmt.inr(k.cost_per_verified_visitor), `Cost per registration ${fmt.inr(k.cost_per_registration)}`)}
      ${ph === "pre_event" ? kpi("Confirmed now", fmt.int(k.confirmed), `${fmt.int(k.status_counts.cancelled || 0)} cancelled · ${fmt.int(k.status_counts.waitlisted || 0)} waitlisted · ${fmt.int(k.status_counts.interested || 0)} pending`) : kpi("Show rate", fmt.pct(k.show_rate_of_confirmed), `of confirmed · ${fmt.pct(k.show_rate_of_registered)} of all registered`)}
    </div>
    <div class="grid g-21">
      <div class="card">
        <div class="card-head"><h3>Registrations against pace</h3><span class="card-sub">Cumulative registered people vs a linear path to the goal in effect</span></div>
        <div class="chart-box"><canvas id="c-pace"></canvas></div>
      </div>
      <div class="card">
        <div class="card-head"><h3>What needs attention</h3><span class="card-sub">${al.length} signals</span></div>
        <div class="alerts" id="alerts">${al.slice(0, 6).map(alertHtml).join("") || '<div class="empty">All guardrails are green.</div>'}</div>
      </div>
    </div>
    <div class="grid g-2">
      <div class="card"><div class="card-head"><h3>Growth funnel</h3><span class="card-sub">Reach to verified attendance</span></div>${funnelHtml(fn)}</div>
      <div class="card">
        <div class="card-head"><h3>${ph === "post_event" ? "Verified visitors by source" : "Projection build-up"}</h3><span class="tag ${ph === "post_event" ? "data" : "assumption"}">${ph === "post_event" ? "observed" : "uses assumptions"}</span></div>
        <div class="chart-box short"><canvas id="c-proj"></canvas></div>
        <div class="note" style="margin-top:8px">${esc(p.note || "")}</div>
      </div>
    </div>`;
  bindAlertButtons(view, al);
  const rows = ts.rows;
  chart("c-pace", {
    data: {
      labels: rows.map((r) => fmt.short(r.date)),
      datasets: [
        { type: "line", label: "Registered (cumulative)", data: rows.map((r) => r.cum_registrations), borderColor: "#3451d1", backgroundColor: "rgba(52,81,209,.08)", fill: true, pointRadius: 0, tension: 0.2, yAxisID: "y" },
        { type: "line", label: "Pace to goal", data: rows.map((r) => r.registration_pacing_target), borderColor: "#868e96", borderDash: [5, 4], pointRadius: 0, yAxisID: "y" },
        { type: "bar", label: "New registrations / day", data: rows.map((r) => r.registrations), backgroundColor: "rgba(12,166,120,.45)", yAxisID: "y1" },
      ],
    },
    options: { interaction: { mode: "index", intersect: false }, scales: { x: { ticks: { maxTicksLimit: 10 }, grid: { display: false } }, y: { beginAtZero: true, grid: { color: "#eef0f4" } }, y1: { position: "right", beginAtZero: true, grid: { display: false } } } },
  });
  if (ph === "post_event") {
    const camps = await api("/api/campaigns" + q({ as_of: S.asOf }));
    const labels = camps.map((c) => c.campaign_name).concat(["Walk-ins"]);
    chart("c-proj", { type: "bar", data: { labels, datasets: [{ label: "Verified visitors", data: camps.map((c) => c.attended).concat([k.visitors_walk_in]), backgroundColor: "#0ca678" }] }, options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { grid: { color: "#eef0f4" } }, y: { grid: { display: false } } } } });
  } else {
    const by = p.by_campaign || [];
    chart("c-proj", {
      type: "bar",
      data: { labels: by.map((b) => b.campaign_name), datasets: [
        { label: "From current registrations", data: by.map((b) => (b.confirmed_now + 0.85 * b.interested_now) * b.show_rate_used), backgroundColor: "#3451d1", stack: "s" },
        { label: "From run-rate registrations", data: by.map((b) => b.expected_registered_attendees - (b.confirmed_now + 0.85 * b.interested_now) * b.show_rate_used), backgroundColor: "#91a7ff", stack: "s" },
      ] },
      options: { indexAxis: "y", scales: { x: { stacked: true, grid: { color: "#eef0f4" } }, y: { stacked: true, grid: { display: false } } } },
    });
  }
};

function kpi(label, value, sub, ratio = null, tick = null, tone = null, badge = null) {
  const w = ratio === null || ratio === undefined || isNaN(ratio) ? null : Math.max(0, Math.min(1, ratio)) * 100;
  const color = tone === "good" ? "var(--good)" : tone === "bad" ? "var(--bad)" : "var(--primary)";
  return `<div class="card kpi"><div class="kpi-label">${esc(label)} ${badge ? `<span class="tag ${badge}" style="text-transform:none;letter-spacing:0">${badge}</span>` : ""}</div>
    <div class="kpi-value">${value}</div><div class="kpi-sub">${sub || ""}</div>
    ${w !== null ? `<div class="bar"><span style="width:${w}%;background:${color}"></span>${tick !== null && tick !== undefined ? `<i class="tick" style="left:${Math.min(1, tick) * 100}%" title="Time elapsed"></i>` : ""}</div>` : ""}</div>`;
}
function alertHtml(a, i) {
  return `<div class="alert ${a.severity}"><div class="alert-title"><span>${esc(a.title)}</span><span class="tag ${a.severity}">${a.severity}</span></div>
    <div class="alert-detail">${esc(a.detail)}</div>
    <div class="alert-actions"><button class="btn-soft tiny" data-task="${i}">Create task</button><button class="btn-ghost tiny" data-ask="${i}">Ask why</button></div></div>`;
}
function bindAlertButtons(root, al) {
  $$("[data-task]", root).forEach((b) => b.addEventListener("click", () => {
    const a = al[+b.dataset.task]; const c = S.meta.campaigns.find((x) => x.campaign_id === a.campaign_id);
    taskModal({ title: a.title.replace(/^(STOP|CHANGE|SCALE WITH FIX|SCALE): /, (m, d) => ({ STOP: "Stop or restructure ", CHANGE: "Fix ", SCALE: "Scale ", "SCALE WITH FIX": "Scale and fix " }[d])), description: a.detail, campaign_id: a.campaign_id, owner_id: c ? c.owner_id : "", due_date: addDays(S.asOf, 3), priority: a.severity === "high" ? "high" : "medium" });
  }));
  $$("[data-ask]", root).forEach((b) => b.addEventListener("click", () => { const a = al[+b.dataset.ask]; askCopilot(`${a.title}. ${a.detail} What is driving this and what should we do?`); }));
}
function funnelHtml(fn) {
  const st = fn.stages; const max = Math.max(...st.map((s) => s.value || 0), 1);
  return `<div class="funnel">${st.map((s) => {
    const w = s.unit === "events" ? Math.max(2, (s.value / max) * 100) : Math.max(2, (s.value / (st.find((x) => x.key === "identified").value || 1)) * 60);
    return `<div class="f-row"><div class="f-label">${esc(s.label)}</div><div class="f-bar ${s.unit}"><span style="width:${Math.min(100, w)}%"></span></div>
      <div class="f-val">${fmt.int(s.value)}<span class="f-conv">${s.conversion_from_previous !== null ? fmt.pct(s.conversion_from_previous, 1) + " of prev" : ""}</span></div></div>`;
  }).join("")}</div><div class="note" style="margin-top:10px">${esc(fn.note)} ${fn.walk_in_visitors ? `Plus ${fmt.int(fn.walk_in_visitors)} verified walk-ins with no registration.` : ""} Green bars are people (scaled to identified), blue bars are anonymous events.</div>`;
}

/* ------------------------------------------------------------------ campaigns */
RENDER.campaigns = async (view) => {
  const [ov, rows] = await Promise.all([setContext(), api("/api/campaigns" + q({ as_of: S.asOf }))]);
  const post = ov.phase !== "pre_event";
  view.innerHTML = `
    <div class="card">
      <div class="card-head"><h3>Campaign scorecard</h3><span class="card-sub">Decisions come from the guardrails (Plan and Allocate). Click a row for detail and controls.</span></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Campaign</th><th>Decision</th><th class="num">Spend vs plan</th><th class="num">Identified → Registered</th><th class="num">${post ? "Attended" : "Confirmed"}</th>
          <th class="num">Cost / reg<div style="text-transform:none;font-weight:500">all · last 14d</div></th><th class="num">${post ? "Cost / attendee" : "Brochure share"}</th><th class="num">${post ? "Show rate" : "Cancel rate"}</th><th class="num">CTR<div style="text-transform:none;font-weight:500">7d · launch</div></th><th>Biggest bottleneck</th></tr></thead>
        <tbody>${rows.map((r) => {
          const used = r.budget_used_pct; const trend = r.cpr_prev_14d && r.cpr_14d ? (r.cpr_14d > r.cpr_prev_14d ? "▲" : "▼") : "";
          return `<tr class="clickable" data-c="${r.campaign_id}">
            <td><div class="cell-strong">${esc(r.campaign_name)}</div><div class="muted" style="font-size:12px">${esc(r.owner_name)} · ${esc(r.mgmt_status)}</div></td>
            <td><span class="tag ${tagClass(r.decision)}">${esc(r.decision)}</span></td>
            <td class="num">${fmt.inr(r.spend_inr)}<br><span class="minibar ${used > 1 ? "over" : ""}"><span style="width:${Math.min(100, (used || 0) * 100)}%"></span></span><div class="muted" style="font-size:11.5px">of ${fmt.inr(r.planned_budget_inr)}</div></td>
            <td class="num">${fmt.int(r.identified)} → <b>${fmt.int(r.registered)}</b></td><td class="num">${fmt.int(post ? r.attended : r.confirmed)}</td>
            <td class="num">${fmt.inr(r.cost_per_registration)}<div class="muted" style="font-size:11.5px">${fmt.inr(r.cpr_14d)} <span title="vs previous 14 days">${trend}</span></div></td>
            <td class="num">${post ? fmt.inr(r.cost_per_attendee) : fmt.pct(r.brochure_share)}</td>
            <td class="num">${post ? fmt.pct(r.show_rate_confirmed) : fmt.pct(r.cancel_rate, 1)}</td>
            <td class="num">${fmt.pct(r.ctr_7d, 2)}<div class="muted" style="font-size:11.5px">${fmt.pct(r.ctr_launch, 2)}</div></td>
            <td style="font-size:12.5px;min-width:170px">${r.bottleneck ? `${esc(r.bottleneck.step)}<div class="muted">${fmt.pct(r.bottleneck.rate)} vs ${fmt.pct(r.bottleneck.portfolio_rate)} avg · ${fmt.int(r.bottleneck.people_lost_vs_average)} people</div>` : '<span class="muted">At or above average</span>'}</td></tr>`;
        }).join("")}</tbody></table></div>
    </div>
    <div class="grid g-2">
      <div class="card"><div class="card-head"><h3>Weekly registrations by campaign</h3></div><div class="chart-box"><canvas id="c-wreg"></canvas></div></div>
      <div class="card"><div class="card-head"><h3>Share of spend vs share of ${post ? "verified attendees" : "registrations"}</h3></div><div class="chart-box"><canvas id="c-share"></canvas></div></div>
    </div>`;
  $$("tr[data-c]", view).forEach((tr) => tr.addEventListener("click", () => campaignModal(tr.dataset.c)));
  const series = await Promise.all(rows.map((r) => api("/api/timeseries" + q({ as_of: S.asOf, campaign: r.campaign_id, freq: "W" }))));
  chart("c-wreg", { type: "line", data: { labels: series[0].rows.map((x) => fmt.short(x.date)), datasets: series.map((s, i) => ({ label: rows[i].campaign_name, data: s.rows.map((x) => x.registrations), borderColor: COLORS[i], backgroundColor: COLORS[i], pointRadius: 2, tension: 0.25 })) }, options: { interaction: { mode: "index", intersect: false }, scales: { y: { beginAtZero: true, grid: { color: "#eef0f4" } }, x: { grid: { display: false } } } } });
  const totAtt = rows.reduce((a, r) => a + (r.attended || 0), 0) || 1;
  chart("c-share", { type: "bar", data: { labels: rows.map((r) => r.campaign_name), datasets: [
    { label: "Share of spend", data: rows.map((r) => (r.share_of_spend || 0) * 100), backgroundColor: "#f08c00" },
    { label: post ? "Share of verified attendees" : "Share of registrations", data: rows.map((r) => (post ? (r.attended / totAtt) : r.share_of_registrations || 0) * 100), backgroundColor: "#0ca678" },
  ] }, options: { scales: { y: { ticks: { callback: (v) => v + "%" }, grid: { color: "#eef0f4" } }, x: { grid: { display: false } } } } });
};

async function campaignModal(cid) {
  const [rows, ts, fn, tasks] = await Promise.all([api("/api/campaigns" + q({ as_of: S.asOf })), api("/api/timeseries" + q({ as_of: S.asOf, campaign: cid, freq: "W" })), api("/api/funnel" + q({ as_of: S.asOf, campaign: cid })), api("/api/tasks" + q({ as_of: S.asOf, campaign: cid }))]);
  const r = rows.find((x) => x.campaign_id === cid);
  const meta = S.meta.campaigns.find((c) => c.campaign_id === cid);
  const m = openModal(`
    <div class="row"><h3 style="margin:0">${esc(r.campaign_name)}</h3><span class="tag ${tagClass(r.decision)}">${esc(r.decision)}</span><span class="spacer"></span><button class="btn-icon" data-close>✕</button></div>
    <div class="note" style="margin:4px 0 12px">${esc(meta.target_audience)} · Objective: ${esc(meta.objective)} · Owner ${esc(r.owner_name)}</div>
    <div class="callout">${r.reasons.map(esc).join("<br>")}</div>
    <div class="grid g-4" style="margin-top:14px">
      ${kpi("Spend", fmt.inr(r.spend_inr), `plan ${fmt.inr(r.planned_budget_inr)}`, r.budget_used_pct)}
      ${kpi("Registered", fmt.int(r.registered), `${fmt.pct(r.registration_rate_matured_21d)} of matured leads`)}
      ${kpi("Cost / registration", fmt.inr(r.cost_per_registration), `14d ${fmt.inr(r.cpr_14d)} · prev ${fmt.inr(r.cpr_prev_14d)}`)}
      ${kpi(r.attended ? "Cost / attendee" : "Brochure share", r.attended ? fmt.inr(r.cost_per_attendee) : fmt.pct(r.brochure_share), r.attended ? `show rate ${fmt.pct(r.show_rate_confirmed)} of confirmed` : "leading indicator of show-up")}
    </div>
    <div class="grid g-2" style="margin-top:14px">
      <div><div class="card-head"><h3>Weekly registrations and spend</h3></div><div class="chart-box short"><canvas id="m-reg"></canvas></div></div>
      <div><div class="card-head"><h3>Weekly CTR</h3></div><div class="chart-box short"><canvas id="m-ctr"></canvas></div></div>
    </div>
    <div class="grid g-2" style="margin-top:14px">
      <div><div class="card-head"><h3>Funnel</h3></div>${funnelHtml(fn)}</div>
      <div>
        <div class="card-head"><h3>Plan controls</h3><span class="tag assumption">management layer</span></div>
        <div class="form">
          <label class="f">Status<select id="pc-status">${["active", "paused", "stopped"].map((s) => `<option ${s === r.mgmt_status ? "selected" : ""}>${s}</option>`).join("")}</select></label>
          <label class="f">Planned budget (INR)<input id="pc-budget" type="number" step="500" value="${r.planned_budget_inr ?? ""}"></label>
          <label class="f full">Show-rate prior override (0 to 1, blank = global)<input id="pc-prior" type="number" step="0.01" min="0" max="1" placeholder="global prior"></label>
        </div>
        <div class="row" style="margin-top:10px"><button class="btn-primary small" id="pc-save">Save plan</button><button class="btn-soft small" id="pc-task">New task</button><button class="btn-ghost small" id="pc-ask">Ask the analyst</button></div>
        <div class="card-head" style="margin-top:16px"><h3>Tasks</h3><span class="card-sub">${tasks.length}</span></div>
        ${tasks.map((t) => `<div class="row" style="font-size:13px;margin-bottom:5px"><span class="tag ${t.status === "done" ? "good" : t.overdue ? "bad" : "hold"}">${t.status.replace("_", " ")}</span>${esc(t.title)}<span class="muted">· ${esc(t.owner_name || "")} · ${fmt.short(t.due_date)}</span></div>`).join("") || '<div class="note">No tasks yet.</div>'}
      </div>
    </div>`, true);
  const rows2 = ts.rows;
  chart("m-reg", { data: { labels: rows2.map((x) => fmt.short(x.date)), datasets: [
    { type: "bar", label: "Registrations", data: rows2.map((x) => x.registrations), backgroundColor: "rgba(12,166,120,.6)", yAxisID: "y" },
    { type: "line", label: "Spend (INR)", data: rows2.map((x) => x.marketing_spend_inr), borderColor: "#f08c00", pointRadius: 2, yAxisID: "y1" },
  ] }, options: { scales: { y: { beginAtZero: true }, y1: { position: "right", beginAtZero: true, grid: { display: false } }, x: { grid: { display: false } } } } });
  chart("m-ctr", { type: "line", data: { labels: rows2.map((x) => fmt.short(x.date)), datasets: [{ label: "CTR", data: rows2.map((x) => (x.ctr ? x.ctr * 100 : null)), borderColor: "#3451d1", pointRadius: 2, spanGaps: true }] }, options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { callback: (v) => v + "%" } }, x: { grid: { display: false } } } } });
  $("#pc-save", m).addEventListener("click", async () => {
    const body = { mgmt_status: $("#pc-status", m).value };
    if ($("#pc-budget", m).value !== "") body.planned_budget_inr = +$("#pc-budget", m).value;
    if ($("#pc-prior", m).value !== "") body.show_rate_prior = +$("#pc-prior", m).value;
    try { await api(`/api/campaign_plan/${cid}`, { method: "PATCH", body }); toast("Plan saved. Analytics updated."); closeModal(); route(); } catch (e) { toast(e.message, true); }
  });
  $("#pc-task", m).addEventListener("click", () => taskModal({ campaign_id: cid, owner_id: meta.owner_id, due_date: addDays(S.asOf, 3) }));
  $("#pc-ask", m).addEventListener("click", () => { closeModal(); askCopilot(`Give me a diagnosis of ${r.campaign_name}: what is working, what is not, and what should we do next?`); });
}

/* ------------------------------------------------------------------ diagnose */
RENDER.diagnose = async (view) => {
  const [ov, rows, dr] = await Promise.all([setContext(), api("/api/campaigns" + q({ as_of: S.asOf })), api("/api/drivers" + q({ as_of: S.asOf }))]);
  const post = ov.phase !== "pre_event";
  const series = await Promise.all(rows.map((r) => api("/api/timeseries" + q({ as_of: S.asOf, campaign: r.campaign_id, freq: "W" }))));
  const cols = [
    ["CTR", (r) => r.ctr, 2], ["Identified to registered (21d matured)", (r) => r.registration_rate_matured_21d, 0], ["Registered to confirmed", (r) => r.confirm_rate, 0],
    ["Brochure share", (r) => r.brochure_share, 0], ["Cancel rate", (r) => r.cancel_rate, 1, true],
  ];
  if (post) cols.push(["Confirmed to attended", (r) => r.show_rate_confirmed, 0]);
  const avg = cols.map(([, f]) => { const v = rows.map(f).filter((x) => x !== null && x !== undefined); return v.reduce((a, b) => a + b, 0) / (v.length || 1); });
  const heatColor = (v, a, inverse) => {
    if (v === null || v === undefined) return "#fff";
    let rel = (v - a) / (a || 1); if (inverse) rel = -rel; rel = Math.max(-0.5, Math.min(0.5, rel));
    return rel >= 0 ? `rgba(12,166,120,${0.08 + rel * 1.2})` : `rgba(224,49,49,${0.08 - rel * 1.2})`;
  };
  view.innerHTML = `
    <div class="grid g-2">
      <div class="card"><div class="card-head"><h3>Efficiency map</h3><span class="card-sub">${post ? "Paid channels buy registrations; partnerships buy attendees" : "Cheap registrations are not the goal; committed registrants are"}</span></div>
        <div class="chart-box tall"><canvas id="c-scatter"></canvas></div><div class="note">x: cost per registration · y: ${post ? "show rate of registered people" : "share of registrants who downloaded the brochure (leading indicator of show-up)"} · bubble: spend</div></div>
      <div class="card"><div class="card-head"><h3>Bottleneck heatmap</h3><span class="card-sub">Green above, red below the campaign average</span></div>
        <div class="table-wrap"><table class="heat"><thead><tr><th style="text-align:left">Campaign</th>${cols.map((c) => `<th style="white-space:normal">${c[0]}</th>`).join("")}</tr></thead>
        <tbody>${rows.map((r) => `<tr><td style="text-align:left" class="cell-strong">${esc(r.campaign_name)}</td>${cols.map(([, f, d, inv], i) => `<td style="background:${heatColor(f(r), avg[i], inv)}">${fmt.pct(f(r), d)}</td>`).join("")}</tr>`).join("")}
        <tr><td style="text-align:left" class="muted">Average</td>${avg.map((a, i) => `<td class="muted">${fmt.pct(a, cols[i][2])}</td>`).join("")}</tr></tbody></table></div>
        <div class="note" style="margin-top:8px">Read across a row to find where a campaign leaks people. Biggest losses vs average: ${rows.filter((r) => r.bottleneck).sort((a, b) => b.bottleneck.people_lost_vs_average - a.bottleneck.people_lost_vs_average).slice(0, 3).map((r) => `${esc(r.campaign_name)} at ${esc(r.bottleneck.step.toLowerCase())} (${fmt.int(r.bottleneck.people_lost_vs_average)} people)`).join("; ") || "none"}.</div>
      </div>
    </div>
    <div class="grid g-2">
      <div class="card"><div class="card-head"><h3>Creative fatigue monitor</h3><span class="card-sub">Weekly CTR by campaign</span></div><div class="chart-box"><canvas id="c-ctr"></canvas></div></div>
      <div class="card"><div class="card-head"><h3>Weekly cost per registration</h3><span class="card-sub">Spend posts in lumps, so read the trend, not single weeks</span></div><div class="chart-box"><canvas id="c-cpr"></canvas></div></div>
    </div>
    <div class="card" id="drivers"></div>`;
  chart("c-scatter", { type: "bubble", data: { datasets: rows.map((r, i) => ({ label: r.campaign_name, backgroundColor: COLORS[i] + "b3", borderColor: COLORS[i], data: [{ x: r.cost_per_registration, y: ((post ? r.show_rate_registered : r.brochure_share) || 0) * 100, r: 5 + Math.sqrt(r.spend_inr || 0) / 22 }] })) },
    options: { scales: { x: { title: { display: true, text: "Cost per registration (INR)" }, grid: { color: "#eef0f4" } }, y: { title: { display: true, text: post ? "Show rate of registered (%)" : "Brochure share (%)" }, grid: { color: "#eef0f4" } } }, plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ₹${Math.round(c.raw.x)} per reg, ${c.raw.y.toFixed(0)}%` } } } } });
  const labels = series[0].rows.map((x) => fmt.short(x.date));
  chart("c-ctr", { type: "line", data: { labels, datasets: series.map((s, i) => ({ label: rows[i].campaign_name, data: s.rows.map((x) => (x.ctr ? +(x.ctr * 100).toFixed(2) : null)), borderColor: COLORS[i], backgroundColor: COLORS[i], pointRadius: 2, spanGaps: true, tension: 0.2 })) }, options: { interaction: { mode: "index", intersect: false }, scales: { y: { ticks: { callback: (v) => v + "%" }, grid: { color: "#eef0f4" } }, x: { grid: { display: false } } } } });
  chart("c-cpr", { type: "line", data: { labels, datasets: series.map((s, i) => ({ label: rows[i].campaign_name, data: s.rows.map((x) => (x.cost_per_registration && x.cost_per_registration > 0 ? Math.round(x.cost_per_registration) : null)), borderColor: COLORS[i], backgroundColor: COLORS[i], pointRadius: 2, spanGaps: true, tension: 0.2 })) }, options: { interaction: { mode: "index", intersect: false }, scales: { y: { beginAtZero: true, grid: { color: "#eef0f4" } }, x: { grid: { display: false } } } } });
  const D = $("#drivers");
  if (!dr.available) {
    D.innerHTML = `<div class="card-head"><h3>Show-up drivers</h3><span class="tag info">after the event</span></div><div class="callout">${esc(dr.reason)}</div>`;
  } else {
    D.innerHTML = `<div class="card-head"><h3>Show-up drivers among confirmed registrants</h3><span class="card-sub">Baseline show rate ${fmt.pct(dr.baseline_show_rate_confirmed, 1)} of ${fmt.int(dr.n_confirmed)} confirmed</span></div>
      <div class="grid g-3">
        <div><div class="note" style="margin-bottom:6px">Attendance with vs without each signal</div><div class="chart-box short"><canvas id="c-drv"></canvas></div></div>
        <div><div class="note" style="margin-bottom:6px">By registration lead time (days before event)</div><div class="chart-box short"><canvas id="c-lead"></canvas></div></div>
        <div><div class="note" style="margin-bottom:6px">Attendance model (logistic regression) · cross-validated AUC <b>${dr.model.available ? dr.model.cv_auc.toFixed(2) : "–"}</b></div>
          <table><thead><tr><th>Feature</th><th class="num">Odds ratio</th></tr></thead><tbody>${(dr.model.odds_ratios || []).slice(0, 8).map((o) => `<tr><td>${esc(o.feature.replace(/^campaign_/, "").replace(/_/g, " ").replace(/^(C0\d)$/, (m) => campName(m)))}</td><td class="num">${o.odds_ratio.toFixed(2)}</td></tr>`).join("")}</tbody></table></div>
      </div><div class="note" style="margin-top:8px">${esc(dr.caveat)} Nurture emails show almost no lift, which is why the plan replaces them with commitment devices and WhatsApp reminders.</div>`;
    chart("c-drv", { type: "bar", data: { labels: dr.signals.map((s) => s.signal), datasets: [{ label: "With signal", data: dr.signals.map((s) => s.with_signal_rate * 100), backgroundColor: "#0ca678" }, { label: "Without", data: dr.signals.map((s) => s.without_signal_rate * 100), backgroundColor: "#ced4da" }] }, options: { indexAxis: "y", scales: { x: { min: 50, max: 100, ticks: { callback: (v) => v + "%" } }, y: { grid: { display: false } } } } });
    chart("c-lead", { type: "bar", data: { labels: dr.by_lead_time_days.map((b) => b.bucket), datasets: [{ label: "Show rate", data: dr.by_lead_time_days.map((b) => b.show_rate * 100), backgroundColor: "#3451d1" }] }, options: { plugins: { legend: { display: false } }, scales: { y: { min: 50, max: 100, ticks: { callback: (v) => v + "%" } }, x: { grid: { display: false } } } } });
  }
};

/* ------------------------------------------------------------------ plan */
RENDER.plan = async (view) => {
  const [ov, sc, opt, asm, gr] = await Promise.all([setContext(), api("/api/plan" + q({ scenario: S.scenario })), api("/api/optimise" + q({ as_of: S.asOf })), api("/api/assumptions"), api("/api/guardrails")]);
  const camps = S.meta.campaigns;
  const cap = sc.capacity;
  view.innerHTML = `
    <div class="card">
      <div class="card-head"><h3>Next edition target model</h3><div class="row"><span class="card-sub">Built on 2025 verified outcomes plus labelled assumptions</span>
        <div class="seg" id="seg-scn"><button data-s="base" class="${S.scenario === "base" ? "on" : ""}">Base case</button><button data-s="stretch" class="${S.scenario === "stretch" ? "on" : ""}">Stretch</button></div></div></div>
      <div class="grid g-4">
        ${kpi("Target verified visitors", fmt.int(sc.target_verified_visitors), `vs ${fmt.int(sc.baseline)} repeating the 2025 playbook`)}
        ${kpi("Registrations needed", fmt.int(sc.funnel.registered), `show rate ${fmt.pct(sc.funnel.show_rate_registered)} of registered`)}
        ${kpi("Cost per verified visitor", fmt.inr(sc.cost_per_verified_visitor), `budget ${fmt.inr(sc.params.budget_inr)} · 2025: ₹134`)}
        ${kpi("Venue utilisation (avg day)", fmt.pct(cap.utilisation), `${fmt.int(cap.avg_visits_per_day)} visits/day · peak hour ${fmt.int(cap.peak_hour_admissions)} admissions`, cap.utilisation, null, cap.utilisation > 0.85 ? "bad" : null, "assumption")}
      </div>
      <div class="grid" style="margin-top:14px;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr)">
        <div><div class="card-head"><h3>Bet-by-bet waterfall</h3><span class="card-sub">verified visitors</span></div><div class="chart-box tall"><canvas id="c-water"></canvas></div></div>
        <div><div class="card-head"><h3>Funnel by audience segment</h3></div><div class="table-wrap"><table class="compact">
          <thead><tr><th>Segment</th><th class="num">Spend</th><th class="num">Identified</th><th class="num">Registered</th><th class="num">Show</th><th class="num">Attend</th><th class="num">₹ / att.</th></tr></thead>
          <tbody>${sc.by_segment.slice().sort((a, b) => b.attendees - a.attendees).map((r) => `<tr><td style="min-width:200px"><div class="cell-strong">${esc(r.segment)}</div><div class="muted" style="font-size:11px">${esc(r.segment_size)}</div></td><td class="num">${fmt.inr(r.spend_inr)}</td><td class="num">${fmt.int(r.identified)}</td><td class="num">${fmt.int(r.registered)}</td><td class="num">${fmt.pct(r.show_rate)}</td><td class="num">${fmt.int(r.attendees)}</td><td class="num">${fmt.inr(r.cost_per_attendee)}</td></tr>`).join("")}</tbody></table></div>
          <div class="note" style="margin-top:6px">Segment sizes are planning assumptions. Squad Pass, sponsor and walk-in volumes sit outside the paid segments.</div></div>
      </div>
    </div>
    <div class="grid g-21">
      <div class="card">
        <div class="card-head"><h3>Budget optimiser</h3><div class="row"><label class="note">Total budget</label><input class="inline-input" id="opt-budget" type="number" step="5000" value="${opt.total_budget_inr}"><button class="btn-soft small" id="opt-run">Recompute</button><button class="btn-primary small" id="opt-apply">Apply as planned budgets</button></div></div>
        <div class="table-wrap" id="opt-table"></div>
        <div class="note" style="margin-top:6px">${esc(opt.method)} <span class="tag assumption">${esc(opt.assumption_flag)}</span></div>
      </div>
      <div class="card">
        <div class="card-head"><h3>What-if: move budget</h3></div>
        <div class="form">
          <label class="f">From<select id="sim-from">${camps.map((c) => `<option value="${c.campaign_id}" ${c.campaign_id === "C02" ? "selected" : ""}>${esc(c.campaign_name)}</option>`).join("")}</select></label>
          <label class="f">To<select id="sim-to">${camps.map((c) => `<option value="${c.campaign_id}" ${c.campaign_id === "C04" ? "selected" : ""}>${esc(c.campaign_name)}</option>`).join("")}</select></label>
          <label class="f full">Amount (INR)<input id="sim-amt" type="number" step="1000" value="30000"></label>
        </div>
        <div class="row" style="margin-top:10px"><button class="btn-primary small" id="sim-run">Simulate</button></div>
        <div id="sim-out" style="margin-top:12px"></div>
      </div>
    </div>
    <div class="grid g-2">
      <div class="card"><div class="card-head"><h3>Assumptions</h3><span class="tag assumption">drive projections</span></div>${kvTable(asm, "assumptions", true)}</div>
      <div class="card"><div class="card-head"><h3>Guardrails: scale, change, stop thresholds</h3></div>${kvTable(gr, "guardrails", false)}</div>
    </div>`;
  $$("#seg-scn button", view).forEach((b) => b.addEventListener("click", () => { S.scenario = b.dataset.s; route(); }));
  // waterfall as floating bars
  let run = 0; const labels = [], data = [], colors = [];
  sc.waterfall.forEach((w) => {
    if (w.value !== null && w.delta === null && labels.length === 0) { labels.push(w.step); data.push([0, w.value]); colors.push("#868e96"); run = w.value; }
    else if (w.delta !== null) { labels.push(w.step); data.push([run, run + w.delta]); colors.push("#0ca678"); run += w.delta; }
    else { labels.push(w.step); data.push([0, w.value]); colors.push("#3451d1"); }
  });
  const SHORT = { "2025 playbook, same budget": ["2025", "playbook"], "Pay for turnout, not registrations": ["Pay for", "turnout"], "Turnout Engine": ["Turnout", "Engine"], "Squad Pass": ["Squad", "Pass"], "Sponsor Reach": ["Sponsor", "Reach"], "Live Capacity Release": ["Capacity", "Release"], "Target": ["Target"] };
  chart("c-water", { type: "bar", data: { labels: labels.map((l) => SHORT[l] || l), datasets: [{ data, backgroundColor: colors, borderRadius: 4 }] },
    options: { plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => { const [a, b] = c.raw; return a === 0 ? fmt.int(b) + " visitors" : "+" + fmt.int(b - a) + " visitors"; } } } }, scales: { y: { beginAtZero: true, grid: { color: "#eef0f4" } }, x: { grid: { display: false }, ticks: { font: { size: 10.5 }, maxRotation: 0, minRotation: 0, autoSkip: false } } } } });
  const drawOpt = (o) => {
    $("#opt-table").innerHTML = `<table><thead><tr><th>Campaign</th><th class="num">Current</th><th class="num">Recommended</th><th class="num">Change</th><th class="num">Expected attendees</th><th class="num">Marginal ₹ / attendee</th></tr></thead><tbody>
      ${o.allocation.map((a) => `<tr><td>${esc(a.campaign_name)}</td><td class="num">${fmt.inr(a.current_spend_inr)}</td><td class="num cell-strong">${fmt.inr(a.recommended_spend_inr)}</td><td class="num" style="color:${a.change_inr >= 0 ? "var(--good)" : "var(--bad)"}">${a.change_inr > 0 ? "+" : ""}${fmt.inr(a.change_inr)}</td><td class="num">${fmt.int(a.expected_attendees_current_mix)} → ${fmt.int(a.expected_attendees_recommended)}</td><td class="num">${fmt.inr(a.marginal_cost_per_attendee)}</td></tr>`).join("")}
      <tr><td class="cell-strong">Total</td><td></td><td class="num cell-strong">${fmt.inr(o.total_budget_inr)}</td><td></td><td class="num cell-strong">${fmt.int(o.expected_attendees_current_mix)} → ${fmt.int(o.expected_attendees_recommended)} (+${fmt.int(o.uplift)})</td><td></td></tr></tbody></table>`;
    S.lastOpt = o;
  };
  drawOpt(opt);
  $("#opt-run").addEventListener("click", async () => drawOpt(await api("/api/optimise" + q({ as_of: S.asOf, budget: $("#opt-budget").value }))));
  $("#opt-apply").addEventListener("click", async () => {
    if (!confirm("Set every campaign's planned budget to the recommended amount? This updates the plan and the budget-vs-plan analytics.")) return;
    for (const a of S.lastOpt.allocation) await api(`/api/campaign_plan/${a.campaign_id}`, { method: "PATCH", body: { planned_budget_inr: a.recommended_spend_inr } });
    toast("Planned budgets updated."); route();
  });
  $("#sim-run").addEventListener("click", async () => {
    const r = await api("/api/simulate", { method: "POST", body: { as_of: S.asOf, moves: [{ from: $("#sim-from").value, to: $("#sim-to").value, amount_inr: +$("#sim-amt").value }] } });
    $("#sim-out").innerHTML = `<div class="kpi-value" style="font-size:22px;color:${r.net_attendee_change >= 0 ? "var(--good)" : "var(--bad)"}">${r.net_attendee_change >= 0 ? "+" : ""}${fmt.int(r.net_attendee_change)} expected attendees</div>
      ${r.changes.map((c) => `<div class="note">${esc(c.campaign_name)}: ${fmt.inr(c.spend_before)} → ${fmt.inr(c.spend_after)}, ${fmt.int(c.attendees_before)} → ${fmt.int(c.attendees_after)}</div>`).join("")}<div class="note" style="margin-top:6px">${esc(r.assumption_flag)}</div>`;
  });
  bindKv(view);
};
function kvTable(rows, table, showBasis) {
  return `<div class="table-wrap"><table><thead><tr><th>Setting</th><th class="num">Value</th>${showBasis ? "<th>Basis</th>" : ""}<th></th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td><div>${esc(r.label)}</div><div class="muted" style="font-size:11.5px">${esc(r.description || "")}</div></td><td class="num"><input class="inline-input" data-kv="${table}" data-key="${esc(r.key)}" type="number" step="any" value="${r.value}"></td>${showBasis ? `<td><span class="tag ${r.basis === "external benchmark" ? "info" : "assumption"}">${esc(r.basis)}</span></td>` : ""}<td><button class="btn-ghost tiny" data-save="${table}:${esc(r.key)}">Save</button></td></tr>`).join("")}</tbody></table></div>`;
}
function bindKv(root) {
  $$("[data-save]", root).forEach((b) => b.addEventListener("click", async () => {
    const [table, key] = b.dataset.save.split(":");
    const inp = $(`[data-kv="${table}"][data-key="${key}"]`, root);
    try { await api(`/api/kv/${table}/${key}`, { method: "PATCH", body: { value: +inp.value } }); toast("Saved. Decisions and projections recalculated."); route(); } catch (e) { toast(e.message, true); }
  }));
}

/* ------------------------------------------------------------------ execution */
RENDER.execution = async (view) => {
  await setContext();
  const f = S.taskFilter || { owner: "", campaign: "" };
  const [tasks, pend, audit] = await Promise.all([api("/api/tasks" + q({ as_of: S.asOf, owner: f.owner, campaign: f.campaign })), api("/api/actions"), api("/api/audit?limit=40")]);
  const cols = [["todo", "To do"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];
  view.innerHTML = `
    <div class="card"><div class="row">
      <label class="note">Owner</label><select id="f-owner" class="inline-input" style="width:170px"><option value="">All owners</option>${S.meta.owners.map((o) => `<option value="${o.owner_id}" ${f.owner === o.owner_id ? "selected" : ""}>${esc(o.owner_name)}</option>`).join("")}</select>
      <label class="note">Campaign</label><select id="f-camp" class="inline-input" style="width:190px"><option value="">All campaigns</option>${S.meta.campaigns.map((c) => `<option value="${c.campaign_id}" ${f.campaign === c.campaign_id ? "selected" : ""}>${esc(c.campaign_name)}</option>`).join("")}</select>
      <span class="spacer"></span><span class="note">${tasks.filter((t) => t.overdue).length} overdue as of ${fmt.date(S.asOf)}</span>
      <button class="btn-primary small" id="new-task">New task</button></div></div>
    ${pend.length ? `<div class="card"><div class="card-head"><h3>AI proposals awaiting your confirmation</h3><span class="card-sub">${pend.length}</span></div>${pend.map((p) => `<div class="proposal"><div class="p-sum">${esc(p.summary)}</div><div class="note">${esc(p.rationale || "")}</div><div class="p-actions"><button class="btn-primary tiny" data-confirm="${p.action_id}">Confirm</button><button class="btn-ghost tiny" data-reject="${p.action_id}">Reject</button></div></div>`).join("")}</div>` : ""}
    <div class="kanban">${cols.map(([k, label]) => {
      const items = tasks.filter((t) => t.status === k);
      return `<div class="col" data-col="${k}"><div class="col-head"><span>${label}</span><span class="muted">${items.length}</span></div>
        ${items.map((t) => `<div class="tcard ${t.overdue ? "overdue" : ""}" draggable="true" data-id="${t.task_id}">
          <div class="tcard-title">${esc(t.title)}</div>${t.description ? `<div class="tcard-desc">${esc(t.description.slice(0, 140))}${t.description.length > 140 ? "..." : ""}</div>` : ""}
          <div class="tcard-meta"><span class="tag ${t.priority}">${t.priority}</span>${t.overdue ? '<span class="tag bad">overdue</span>' : ""}<span>${esc(t.owner_name || "Unassigned")}</span><span>· ${fmt.short(t.due_date)}</span>${t.campaign_name ? `<span>· ${esc(t.campaign_name)}</span>` : ""}${String(t.source).includes("ai") ? '<span class="tag info">AI</span>' : ""}</div></div>`).join("")}</div>`;
    }).join("")}</div>
    <div class="card"><div class="card-head"><h3>Activity log</h3><span class="card-sub">Every change to data, plans and tasks</span></div>
      <div class="table-wrap" style="max-height:300px"><table><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Entity</th><th>Detail</th></tr></thead><tbody>
      ${audit.map((a) => `<tr><td class="mono">${esc(a.ts)}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td>${esc(a.entity)} ${esc(a.entity_id)}</td><td class="mono" style="max-width:520px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(a.detail)}</td></tr>`).join("")}</tbody></table></div></div>`;
  $("#f-owner").addEventListener("change", (e) => { S.taskFilter = { ...f, owner: e.target.value }; route(); });
  $("#f-camp").addEventListener("change", (e) => { S.taskFilter = { ...f, campaign: e.target.value }; route(); });
  $("#new-task").addEventListener("click", () => taskModal({ due_date: addDays(S.asOf, 3) }));
  $$(".tcard", view).forEach((c) => {
    c.addEventListener("click", () => taskModal(tasks.find((t) => t.task_id === +c.dataset.id)));
    c.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", c.dataset.id));
  });
  $$(".col", view).forEach((col) => {
    col.addEventListener("dragover", (e) => { e.preventDefault(); col.classList.add("drag"); });
    col.addEventListener("dragleave", () => col.classList.remove("drag"));
    col.addEventListener("drop", async (e) => {
      e.preventDefault(); col.classList.remove("drag");
      const id = e.dataTransfer.getData("text/plain");
      try { await api(`/api/tasks/${id}`, { method: "PATCH", body: { status: col.dataset.col } }); route(); } catch (err) { toast(err.message, true); }
    });
  });
  bindProposalButtons(view);
};
function taskModal(t = {}) {
  const isNew = !t.task_id;
  const m = openModal(`<h3>${isNew ? "New task" : "Edit task #" + t.task_id}</h3>
    <div class="form">
      <label class="f full">Title<input id="t-title" value="${esc(t.title || "")}"></label>
      <label class="f full">Description<textarea id="t-desc" rows="3">${esc(t.description || "")}</textarea></label>
      <label class="f">Campaign<select id="t-camp"><option value="">None</option>${S.meta.campaigns.map((c) => `<option value="${c.campaign_id}" ${t.campaign_id === c.campaign_id ? "selected" : ""}>${esc(c.campaign_name)}</option>`).join("")}</select></label>
      <label class="f">Owner<select id="t-owner"><option value="">Unassigned</option>${S.meta.owners.map((o) => `<option value="${o.owner_id}" ${t.owner_id === o.owner_id ? "selected" : ""}>${esc(o.owner_name)}</option>`).join("")}</select></label>
      <label class="f">Due date<input id="t-due" type="date" value="${esc((t.due_date || "").slice(0, 10))}"></label>
      <label class="f">Priority<select id="t-pri">${["low", "medium", "high"].map((p) => `<option ${p === (t.priority || "medium") ? "selected" : ""}>${p}</option>`).join("")}</select></label>
      <label class="f">Status<select id="t-status">${["todo", "in_progress", "blocked", "done"].map((s) => `<option value="${s}" ${s === (t.status || "todo") ? "selected" : ""}>${s.replace("_", " ")}</option>`).join("")}</select></label>
      ${t.linked_insight ? `<div class="full callout">Created from AI insight: ${esc(t.linked_insight)}</div>` : ""}
    </div>
    <div class="modal-foot">${!isNew ? '<button class="btn-danger" id="t-del">Delete</button><span class="spacer"></span>' : ""}<button class="btn-ghost" data-close>Cancel</button><button class="btn-primary" id="t-save">${isNew ? "Create task" : "Save"}</button></div>`);
  $("#t-save", m).addEventListener("click", async () => {
    const body = { title: $("#t-title", m).value.trim(), description: $("#t-desc", m).value, campaign_id: $("#t-camp", m).value || null, owner_id: $("#t-owner", m).value || null, due_date: $("#t-due", m).value || null, priority: $("#t-pri", m).value, status: $("#t-status", m).value };
    if (!body.title) return toast("Title is required", true);
    try {
      if (isNew) await api("/api/tasks", { method: "POST", body }); else await api(`/api/tasks/${t.task_id}`, { method: "PATCH", body });
      toast(isNew ? "Task created" : "Task saved"); closeModal(); route();
    } catch (e) { toast(e.message, true); }
  });
  if (!isNew) $("#t-del", m).addEventListener("click", async () => { if (!confirm("Delete this task?")) return; await api(`/api/tasks/${t.task_id}`, { method: "DELETE" }); closeModal(); toast("Task deleted"); route(); });
}

/* ------------------------------------------------------------------ data */
RENDER.data = async (view) => {
  await setContext();
  const [tables, meta] = await Promise.all([api("/api/tables"), api("/api/meta")]);
  S.tables = tables;
  const rep = meta.import_report || { tables: {} };
  view.innerHTML = `
    <div class="grid g-2">
      <div class="card"><div class="card-head"><h3>Data quality on import</h3><span class="card-sub">${esc(rep.file || "")} · ${esc(rep.imported_at || "")}</span></div>
        <table class="compact"><thead><tr><th>Table</th><th class="num">Rows in file</th><th class="num">Duplicates removed</th><th class="num">Loaded</th></tr></thead><tbody>
        ${Object.entries(rep.tables || {}).map(([t, r]) => `<tr><td class="mono">${t}</td><td class="num">${fmt.int(r.rows_in_file)}</td><td class="num" style="color:${r.exact_duplicates_removed ? "var(--warn)" : "inherit"}">${fmt.int(r.exact_duplicates_removed + r.conflicting_ids_resolved)}</td><td class="num">${fmt.int(r.rows_loaded)}</td></tr>`).join("")}</tbody></table>
        <div class="note" style="margin-top:8px">Import retries repeat rows with the same stable ID; they are kept once. Internal, staff and test people stay in the data but never count toward goals.</div>
        <div class="row" style="margin-top:12px"><input type="file" id="imp-file" accept=".xlsx" style="font-size:12px"><button class="btn-soft small" id="imp-go">Import workbook</button><button class="btn-danger small" id="reset">Reset to original data</button></div>
      </div>
      <div class="card"><div class="card-head"><h3>Quick records</h3><span class="card-sub">Day-to-day data changes; every view and the AI update immediately</span></div>
        <div class="grid g-2">
          <div><div class="cell-strong" style="margin-bottom:6px">Log campaign spend and activity</div><div class="form">
            <label class="f">Campaign<select id="qs-c">${S.meta.campaigns.map((c) => `<option value="${c.campaign_id}">${esc(c.campaign_name)}</option>`).join("")}</select></label>
            <label class="f">Date<input id="qs-d" type="date" value="${S.asOf}"></label>
            <label class="f">Spend (INR, negative = credit)<input id="qs-s" type="number" value="5000"></label>
            <label class="f">Impressions<input id="qs-i" type="number" value="0"></label>
            <label class="f">Clicks<input id="qs-k" type="number" value="0"></label>
            <label class="f">Landing sessions<input id="qs-l" type="number" value="0"></label></div>
            <button class="btn-primary small" id="qs-go" style="margin-top:8px">Add spend record</button></div>
          <div><div class="cell-strong" style="margin-bottom:6px">Change a registration status</div><div class="form">
            <label class="f">Registration ID<input id="qr-id" placeholder="e.g. R0001"></label>
            <label class="f">New status<select id="qr-s"><option>confirmed</option><option>cancelled</option><option>waitlisted</option><option>interested</option></select></label>
            <label class="f full">Effective at<input id="qr-t" type="datetime-local" value="${S.asOf}T12:00"></label></div>
            <button class="btn-primary small" id="qr-go" style="margin-top:8px">Append status version</button>
            <div class="cell-strong" style="margin:14px 0 6px">Record a check-in</div><div class="form">
            <label class="f">Person ID<input id="qc-p" placeholder="e.g. E0001"></label>
            <label class="f">Time<input id="qc-t" type="datetime-local" value="2025-04-12T12:00"></label>
            <label class="f">Result<select id="qc-r"><option>admitted</option><option>denied</option><option>pending</option></select></label>
            <label class="f">Verification<select id="qc-v"><option>verified</option><option>unverified</option></select></label></div>
            <button class="btn-primary small" id="qc-go" style="margin-top:8px">Add check-in</button></div>
        </div>
      </div>
    </div>
    <div class="card"><div class="card-head"><h3>Table editor</h3><div class="row">
      <select id="tb-name" class="inline-input" style="width:200px">${tables.map((t) => `<option ${t.table === S.tableName ? "selected" : ""}>${t.table}</option>`).join("")}</select>
      <input id="tb-q" class="inline-input" style="width:200px" placeholder="Search any column" value="${esc(S.tableQ)}"><button class="btn-ghost small" id="tb-search">Search</button><button class="btn-soft small" id="tb-add">Add row</button></div></div>
      <div id="tb-body"></div></div>`;
  $("#imp-go").addEventListener("click", async () => {
    const f = $("#imp-file").files[0]; if (!f) return toast("Choose an .xlsx file first", true);
    const fd = new FormData(); fd.append("file", f);
    try { await api("/api/import", { method: "POST", body: fd }); toast("Workbook imported"); S.meta = await api("/api/meta"); route(); } catch (e) { toast(e.message, true); }
  });
  $("#reset").addEventListener("click", async () => { if (!confirm("Reset all data, tasks, plans and chats to the original dataset?")) return; await api("/api/reset", { method: "POST" }); S.meta = await api("/api/meta"); localStorage.removeItem("cf_session"); S.session = null; $("#chat").innerHTML = ""; toast("Reset to original data"); route(); });
  $("#qs-go").addEventListener("click", () => quick("/api/quick/spend", { campaign_id: $("#qs-c").value, activity_date: $("#qs-d").value, marketing_spend_inr: +$("#qs-s").value, impressions: +$("#qs-i").value, clicks: +$("#qs-k").value, landing_page_sessions: +$("#qs-l").value }));
  $("#qr-go").addEventListener("click", () => quick("/api/quick/status", { registration_id: $("#qr-id").value.trim(), status: $("#qr-s").value, effective_at: $("#qr-t").value }));
  $("#qc-go").addEventListener("click", () => quick("/api/quick/checkin", { person_id: $("#qc-p").value.trim(), occurred_at: $("#qc-t").value, result: $("#qc-r").value, verification: $("#qc-v").value }));
  $("#tb-name").addEventListener("change", (e) => { S.tableName = e.target.value; S.tablePage = 0; S.tableQ = ""; $("#tb-q").value = ""; drawTable(); });
  $("#tb-search").addEventListener("click", () => { S.tableQ = $("#tb-q").value; S.tablePage = 0; drawTable(); });
  $("#tb-q").addEventListener("keydown", (e) => { if (e.key === "Enter") { S.tableQ = e.target.value; S.tablePage = 0; drawTable(); } });
  $("#tb-add").addEventListener("click", () => rowModal(null));
  drawTable();
};
async function quick(path, body) {
  try { const r = await api(path, { method: "POST", body }); toast(`Saved ${Object.values(r.row || {})[0] || ""}. Analytics updated.`); route(); } catch (e) { toast(e.message, true); }
}
async function drawTable() {
  const per = 25;
  const d = await api(`/api/table/${S.tableName}` + q({ q: S.tableQ, limit: per, offset: S.tablePage * per }));
  const pages = Math.max(1, Math.ceil(d.total / per));
  $("#tb-body").innerHTML = `<div class="table-wrap" style="max-height:520px"><table><thead><tr>${d.columns.map((c) => `<th>${c}</th>`).join("")}<th></th></tr></thead><tbody>
    ${d.rows.map((r) => `<tr>${d.columns.map((c) => `<td class="${typeof r[c] === "number" ? "num" : ""}" style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(r[c])}</td>`).join("")}<td style="white-space:nowrap"><button class="btn-ghost tiny" data-edit="${r._rowid}">Edit</button> <button class="btn-danger tiny" data-del="${r._rowid}">Delete</button></td></tr>`).join("")}</tbody></table></div>
    <div class="row" style="margin-top:10px"><span class="note">${fmt.int(d.total)} rows · page ${S.tablePage + 1} of ${pages}</span><span class="spacer"></span><button class="btn-ghost small" id="tb-prev" ${S.tablePage === 0 ? "disabled" : ""}>Previous</button><button class="btn-ghost small" id="tb-next" ${S.tablePage + 1 >= pages ? "disabled" : ""}>Next</button></div>`;
  $("#tb-prev").addEventListener("click", () => { S.tablePage--; drawTable(); });
  $("#tb-next").addEventListener("click", () => { S.tablePage++; drawTable(); });
  $$("[data-edit]").forEach((b) => b.addEventListener("click", () => rowModal(d.rows.find((r) => r._rowid === +b.dataset.edit))));
  $$("[data-del]").forEach((b) => b.addEventListener("click", async () => { if (!confirm("Delete this row? It is logged in the activity log.")) return; try { await api(`/api/table/${S.tableName}/${b.dataset.del}`, { method: "DELETE" }); toast("Row deleted. Analytics updated."); drawTable(); } catch (e) { toast(e.message, true); } }));
}
function rowModal(row) {
  const t = S.tables.find((x) => x.table === S.tableName);
  const m = openModal(`<h3>${row ? "Edit row" : "Add row"} · ${t.table}</h3><div class="form">
    ${t.columns.map((c) => t.enums[c] ? `<label class="f">${c}<select data-col="${c}"><option value=""></option>${t.enums[c].map((v) => `<option ${row && row[c] === v ? "selected" : ""}>${v}</option>`).join("")}</select></label>`
      : `<label class="f">${c}<input data-col="${c}" value="${esc(row ? row[c] ?? "" : "")}" ${row && c === t.primary_key ? "readonly" : ""} placeholder="${c === t.primary_key ? "auto if blank" : c.endsWith("_at") ? "YYYY-MM-DD HH:MM:SS" : ""}"></label>`).join("")}
    </div><div class="note" style="margin-top:8px">Names linked to IDs (campaign, owner, person) are filled in automatically.</div>
    <div class="modal-foot"><button class="btn-ghost" data-close>Cancel</button><button class="btn-primary" id="row-save">Save</button></div>`, true);
  $("#row-save", m).addEventListener("click", async () => {
    const body = {}; $$("[data-col]", m).forEach((i) => { if (!row || String(row[i.dataset.col] ?? "") !== i.value) body[i.dataset.col] = i.value; });
    try {
      if (row) await api(`/api/table/${t.table}/${row._rowid}`, { method: "PATCH", body }); else await api(`/api/table/${t.table}`, { method: "POST", body });
      toast("Saved. Analytics updated."); closeModal(); drawTable();
    } catch (e) { toast(e.message, true); }
  });
}

/* ------------------------------------------------------------------ copilot */
const SUGGEST = {
  pre_event: ["Are we on track to hit the visitor goal?", "Which campaign is underperforming and why?", "Where should we move budget for more attendees?", "Create tasks for the top 3 fixes", "What is the venue capacity?"],
  event_live: ["How many verified visitors so far?", "Which campaigns are driving check-ins today?", "What is the venue capacity?"],
  post_event: ["Why did we miss the visitor goal?", "Compare Paid Social and Student Referrals on cost per attendee", "Which signals predict no-shows?", "Create tasks to fix show-up for next edition", "What share of attendees were women?"],
};
function openCopilot(open = true) {
  $("#copilot").classList.toggle("open", open); document.body.classList.toggle("copilot-open", open);
  $("#copilot").setAttribute("aria-hidden", String(!open));
  if (open) { renderSuggestions(); setTimeout(() => $("#chat-input").focus(), 200); if (!S.chatLoaded) loadChat(); }
}
async function renderSuggestions() {
  const ph = $("#phase-badge").className.replace("phase ", "") || "post_event";
  $("#suggestions").innerHTML = (SUGGEST[ph] || SUGGEST.post_event).map((s) => `<button class="chip">${esc(s)}</button>`).join("");
  $$("#suggestions .chip").forEach((c) => c.addEventListener("click", () => sendChat(c.textContent)));
}
async function ensureSession() {
  if (S.session) return S.session;
  S.session = localStorage.getItem("cf_session");
  if (!S.session) { S.session = (await api("/api/chat/session", { method: "POST" })).session_id; localStorage.setItem("cf_session", S.session); }
  return S.session;
}
async function loadChat() {
  S.chatLoaded = true;
  const sid = localStorage.getItem("cf_session");
  if (!sid) return renderChat([]);
  S.session = sid;
  try { renderChat(await api(`/api/chat/${sid}`)); } catch (_) { renderChat([]); }
}
function md(text) {
  const html = window.marked ? marked.parse(text || "", { breaks: true }) : esc(text).replace(/\n/g, "<br>");
  return window.DOMPurify ? DOMPurify.sanitize(html) : html;
}
function renderChat(msgs) {
  const box = $("#chat");
  if (!msgs.length) {
    box.innerHTML = `<div class="msg assistant"><p><b>Hi, I am the Growth Analyst.</b> I answer from the live campaign data at the selected date, show my working, and turn decisions into tasks once you confirm.</p><p class="note">Try a question below, change the date to replay the campaign, or edit data and ask again.</p></div>`;
    return;
  }
  box.innerHTML = msgs.map(msgHtml).join("");
  bindProposalButtons(box);
  box.scrollTop = box.scrollHeight;
}
function msgHtml(m) {
  if (m.role === "user") return `<div class="msg user">${esc(m.content)}<div class="msg-meta" style="color:#dbe4ff">as of ${esc(m.as_of || "")}</div></div>`;
  const trace = m.trace && m.trace.length ? `<details class="trace"><summary>Used ${m.trace.length} tool call${m.trace.length > 1 ? "s" : ""}: ${[...new Set(m.trace.map((t) => t.tool))].join(", ")}</summary>${m.trace.map((t) => `<div><b>${esc(t.tool)}</b> <span class="mono">${esc(JSON.stringify(t.input))}</span><pre>${esc(t.output_preview)}</pre></div>`).join("")}</details>` : "";
  const acts = (m.actions || []).map((a) => `<div class="proposal" id="prop-${a.action_id}"><div class="p-sum">${esc(a.summary)}</div>
    <div class="p-actions">${a.status === "pending" ? `<button class="btn-primary tiny" data-confirm="${a.action_id}">Confirm</button><button class="btn-ghost tiny" data-reject="${a.action_id}">Reject</button>` : `<span class="tag ${a.status === "confirmed" ? "good" : "hold"}">${esc(a.status)}</span><span class="note">${esc(a.result || "")}</span>`}</div></div>`).join("");
  return `<div class="msg assistant">${md(m.content)}${acts}${trace}<div class="msg-meta">${m.provider && m.provider.model ? esc(m.provider.model) + " · " : ""}as of ${esc(m.as_of || "")}</div></div>`;
}
function bindProposalButtons(root) {
  $$("[data-confirm]", root).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { const r = await api(`/api/actions/${b.dataset.confirm}/confirm`, { method: "POST" }); toast(r.result || "Confirmed"); await refreshAfterAction(); } catch (e) { toast(e.message, true); b.disabled = false; }
  }));
  $$("[data-reject]", root).forEach((b) => b.addEventListener("click", async () => { await api(`/api/actions/${b.dataset.reject}/reject`, { method: "POST" }); toast("Proposal rejected"); await refreshAfterAction(); }));
}
async function refreshAfterAction() {
  if (S.session) { try { renderChat(await api(`/api/chat/${S.session}`)); } catch (_) {} }
  route();
}
async function sendChat(text) {
  text = (text || "").trim(); if (!text || S.busy) return;
  openCopilot(true);
  S.busy = true; $("#chat-send").disabled = true; $("#chat-input").value = "";
  const box = $("#chat");
  if (box.querySelector(".msg.assistant") && box.children.length === 1 && !box.querySelector(".proposal")) box.innerHTML = "";
  box.insertAdjacentHTML("beforeend", `<div class="msg user">${esc(text)}</div><div class="typing" id="typing"><span class="dot"></span><span class="dot"></span><span class="dot"></span> Analysing live data...</div>`);
  box.scrollTop = box.scrollHeight;
  try {
    const sid = await ensureSession();
    await api(`/api/chat/${sid}`, { method: "POST", body: { message: text, as_of: S.asOf } });
    renderChat(await api(`/api/chat/${sid}`));
    refreshPendingBadge();
  } catch (e) {
    $("#typing") && $("#typing").remove();
    box.insertAdjacentHTML("beforeend", `<div class="msg assistant">Request failed: ${esc(e.message)}</div>`);
  } finally { S.busy = false; $("#chat-send").disabled = false; }
}
function askCopilot(text) { openCopilot(true); sendChat(text); }
async function refreshPendingBadge() {
  try { const p = await api("/api/actions"); const b = $("#nav-pending"); b.hidden = !p.length; b.textContent = p.length; } catch (_) {}
}
function providerChip() {
  const p = S.meta.provider;
  $("#provider-chip").textContent = p.configured ? `AI: ${p.model}` : "AI: no key set";
  $("#copilot-sub").textContent = p.configured ? `Answers from live data · ${p.model}` : "Model not connected. Open Settings to add a key.";
}
function settingsModal() {
  const p = S.meta.provider;
  const m = openModal(`<h3>Settings</h3>
    <div class="callout">AI copilot: <b>${p.configured ? esc(p.provider + " · " + p.model) : "not connected"}</b>. ${p.key_managed_by_server ? "The key for this deployment is managed on the server, so nothing needs to be set here." : "Keys are best set as environment variables on the server (ANTHROPIC_API_KEY or GEMINI_API_KEY). A key pasted here stays in server memory only until restart."}</div>
    ${p.key_managed_by_server ? "" : `<div class="form" style="margin-top:12px"><label class="f">Provider<select id="k-p"><option value="anthropic">Anthropic (Claude)</option><option value="gemini">Google Gemini</option></select></label>
    <label class="f">API key<input id="k-v" type="password" autocomplete="off"></label></div>`}
    <div class="modal-foot"><button class="btn-ghost" data-close>Close</button>${p.key_managed_by_server ? "" : '<button class="btn-primary" id="k-save">Connect</button>'}</div>`);
  if (p.key_managed_by_server) return;
  $("#k-save", m).addEventListener("click", async () => {
    try { S.meta.provider = await api("/api/settings/key", { method: "POST", body: { provider: $("#k-p", m).value, key: $("#k-v", m).value } }); providerChip(); toast("AI connected"); closeModal(); } catch (e) { toast(e.message, true); }
  });
}

/* ------------------------------------------------------------------ boot */
(async function boot() {
  try {
    S.meta = await api("/api/meta");
  } catch (e) { $("#view").innerHTML = `<div class="card">Server not reachable: ${esc(e.message)}</div>`; return; }
  S.asOf = S.meta.latest_data_date;
  initTimebar(); providerChip();
  $("#btn-copilot").addEventListener("click", () => openCopilot(!$("#copilot").classList.contains("open")));
  $("#btn-closecopilot").addEventListener("click", () => openCopilot(false));
  $("#btn-settings").addEventListener("click", settingsModal);
  $("#btn-newchat").addEventListener("click", async () => { localStorage.removeItem("cf_session"); S.session = null; renderChat([]); });
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); sendChat($("#chat-input").value); });
  $("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat($("#chat-input").value); } });
  route();
})();
