"use strict";

/* Dashboard Engine — buy-rule tester.
   Replays a typed buy rule on the frozen contest snapshot in data.js.
   Notebook conventions (backtest/favourite_backtest.ipynb):
   - paid (costs on): Kalshi quote + half spread (0.02 spread if missing),
     Polymarket recorded price + extra cents; paid capped at 1.
   - fee = rate * paid * (1 - paid); Polymarket fee only on days >= 2026-03-30.
   - all-in = paid + fee; bets with all-in >= 1 are skipped.
   - profit on stake S: S * (won / all-in - 1). Return = profit / staked. */

const MIDTERM = (typeof DASHBOARD_META !== "undefined" && DASHBOARD_META.midtermElectionKey) || "US-2026-11-03";
const POLY_FEE_FROM = "2026-03-30";
const BLOTTER_KEY = "dashboard-engine-blotter";
const $ = (id) => document.getElementById(id);

const BANDS = [
  [0, 5, "0–5"], [5, 10, "5–10"], [10, 20, "10–20"], [20, 30, "20–30"],
  [30, 40, "30–40"], [40, 50, "40–50"], [50, 70, "50–70"], [70, 85, "70–85"],
  [85, 90, "85–90"], [90, 95, "90–95"], [95, 98, "95–98"], [98, 100.01, "98+"],
];

/* ---------- helpers ---------- */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v, fallback) => {
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : fallback;
};
const pct = (x, digits = 1) => (x == null || !Number.isFinite(x) ? "—" : (100 * x).toFixed(digits) + "%");
const money = (x) => (x == null || !Number.isFinite(x) ? "—" :
  (x < 0 ? "-$" : "$") + Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 }));
const moneyShort = (x) => {
  const a = Math.abs(x);
  return (x < 0 ? "-$" : "$") + (a >= 1000 ? (a / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(Math.round(a)));
};
let SELECTED_STATE = null, HOVER_STATE = null, lastMapBets = [];
/* Tile atlas — approximate state positions, one square per state. */
const STATE_ROWS = [
  ["AK", "", "", "", "", "", "", "", "", "", "ME"],
  ["WA", "ID", "MT", "ND", "MN", "WI", "MI", "", "NY", "VT", "NH"],
  ["OR", "NV", "WY", "SD", "IA", "IL", "IN", "OH", "PA", "MA", ""],
  ["CA", "UT", "CO", "NE", "MO", "KY", "WV", "VA", "NJ", "CT", "RI"],
  ["", "AZ", "NM", "KS", "AR", "TN", "NC", "SC", "MD", "DE", ""],
  ["HI", "", "", "OK", "LA", "MS", "AL", "GA", "", "DC", ""],
  ["", "", "", "TX", "", "", "", "FL", "", "", ""],
];
const ALL_STATES = STATE_ROWS.flat().filter(Boolean);
const dayOf = (c) => c.electionKey.slice(3); // US-YYYY-MM-DD -> YYYY-MM-DD
const groupOf = (c) => c.electionKey === MIDTERM ? "MIDTERMS 2026" : (c.kind === "general" ? "EARLIER GENERAL" : "EARLIER PRIMARY");
/* Selectable election groups (cohorts). Every contest belongs to exactly one. */
const COHORTS = [
  { id: "GEN24", label: "General 2024" },
  { id: "OGEN", label: "Other generals" },
  { id: "PRI", label: "Primaries" },
  { id: "MID26", label: "Midterms 2026" },
];
const ALL_COHORT_IDS = COHORTS.map((c) => c.id);
let SELECTED_COHORTS = new Set(ALL_COHORT_IDS);
function cohortOf(c) {
  if (c.electionKey === MIDTERM) return "MID26";
  if (dayOf(c) === "2024-11-05") return "GEN24";
  return c.kind === "general" ? "OGEN" : "PRI";
}
function legacyCohorts(r) {
  // Rules pinned before cohorts existed stored kind/period instead.
  if (Array.isArray(r.cohorts)) return r.cohorts.filter((x) => ALL_COHORT_IDS.includes(x));
  const kind = r.kind || "all", period = r.period || "all";
  if (period === "midterm") return ["MID26"];
  if (period === "earlier") return kind === "general" ? ["GEN24", "OGEN"] : kind === "primary" ? ["PRI"] : ["GEN24", "OGEN", "PRI"];
  return kind === "general" ? ["GEN24", "OGEN", "MID26"] : kind === "primary" ? ["PRI"] : [...ALL_COHORT_IDS];
}
const stretchChance = (p, b) => 1 / (1 + Math.pow((1 - p) / p, b));

/* ---------- rule state ---------- */
function readRule() {
  let lo = num($("lo").value, 50), hi = num($("hi").value, 100);
  if (lo > hi) [lo, hi] = [hi, lo];
  lo = Math.min(100, Math.max(0, lo)); hi = Math.min(100, Math.max(0, hi));
  const mode = $("stakeMode").value;
  const stakeVal = Math.max(0, num($("stakeVal").value, 100));
  const bankroll = Math.max(0, num($("bankroll").value, 10000));
  const bRaw = $("stretchB").value.trim();
  return {
    lo, hi, stakeMode: mode, stakeVal, bankroll,
    stake: mode === "pct" ? bankroll * stakeVal / 100 : stakeVal,
    platform: $("platform").value,
    cohorts: ALL_COHORT_IDS.filter((id) => SELECTED_COHORTS.has(id)),
    costs: $("costs").checked,
    kFee: Math.max(0, num($("kFee").value, 0.07)),
    pFee: Math.max(0, num($("pFee").value, 0.04)),
    polyCents: Math.max(0, num($("polyCents").value, 1)),
    b: bRaw === "" ? null : num(bRaw, null),
    marginCents: num($("marginCents").value, 0),
    state: SELECTED_STATE,
  };
}

function applyRule(r) {
  SELECTED_STATE = r.state || null;
  SELECTED_COHORTS = new Set(legacyCohorts(r));
  $("lo").value = r.lo; $("hi").value = r.hi;
  $("stakeMode").value = r.stakeMode; $("stakeVal").value = r.stakeVal; $("bankroll").value = r.bankroll;
  $("platform").value = r.platform;
  $("costs").checked = r.costs; $("kFee").value = r.kFee; $("pFee").value = r.pFee;
  $("polyCents").value = r.polyCents;
  $("stretchB").value = r.b == null ? "" : r.b; $("marginCents").value = r.marginCents;
  syncStakeLabel(); run();
}

function describe(r) {
  const plat = r.platform === "Both" ? "BOTH" : r.platform.toUpperCase();
  const cohorts = legacyCohorts(r);
  const groups = cohorts.length === ALL_COHORT_IDS.length ? "ALL" : cohorts.length ? cohorts.join("+") : "NONE";
  const stake = r.stakeMode === "pct" ? r.stakeVal + "%" : "$" + r.stakeVal;
  let s = `BUY ${plat} ${r.lo}-${r.hi} ${groups} ${stake} ${r.costs ? "COSTS" : "NOCOST"}`;
  if (r.b != null) s += ` B${r.b} M${r.marginCents}`;
  if (r.state) s += ` @${r.state}`;
  return s;
}

/* ---------- engine ---------- */
function buildBets(r, ignoreState = false) {
  const bets = [];
  for (const c of DASHBOARD_DATA) {
    if (!ignoreState && r.state && c.state !== r.state) continue;
    if (r.platform !== "Both" && c.platform !== r.platform) continue;
    if (!legacyCohorts(r).includes(cohortOf(c))) continue;

    const sides = [
      { cand: c.candidateA, p: c.pA, quote: c.priceA, spread: c.spreadA, won: c.aWon === 1 },
      { cand: c.candidateB, p: c.pB, quote: c.priceB, spread: c.spreadB, won: c.aWon === 0 },
    ].filter((s) => s.p != null);
    if (!sides.length) continue;
    const fav = sides.reduce((a, b) => (b.p > a.p ? b : a));

    const inWindow = sides.filter((s) => {
      const pc = 100 * s.p;
      return pc >= r.lo && (r.hi >= 100 ? pc <= 100 : pc < r.hi);
    });
    if (!inWindow.length) continue;
    const side = inWindow.length === 1 ? inWindow[0] : fav; // one bet per contest

    // Tradability is always judged at the costed price (as in the notebook:
    // bets whose all-in cost reaches $1 are left out), even when the rule
    // then prices the bet at the study's scaled price with costs off.
    const quote = side.quote != null ? side.quote : side.p;
    let costed, fee = 0;
    if (c.platform === "Kalshi") {
      const half = (side.spread != null ? side.spread : 0.02) / 2;
      costed = Math.min(quote + half, 1);
      fee = r.kFee * costed * (1 - costed);
    } else {
      costed = Math.min(quote + r.polyCents / 100, 1);
      if (dayOf(c) >= POLY_FEE_FROM) fee = r.pFee * costed * (1 - costed);
    }
    const costedAllIn = costed + fee;
    if (!(costedAllIn > 0) || costedAllIn >= 1) continue;
    // Costs off prices the same bets at the candidate's own quoted price with
    // no spread or fee — the notebook's "study's price, no costs" column,
    // which uses quote (not the scaled price).
    const allIn = r.costs ? costedAllIn : Math.min(quote, 1);

    if (r.b != null) {
      if (stretchChance(side.p, r.b) - side.p < r.marginCents / 100) continue;
    }

    const profit = r.stake * ((side.won ? 1 : 0) / allIn - 1);
    bets.push({
      day: dayOf(c), platform: c.platform, state: c.state || "—", title: c.title,
      cand: side.cand, kind: c.kind, group: groupOf(c), p: side.p, paid: allIn,
      won: side.won, profit,
    });
  }
  bets.sort((a, b) => a.day.localeCompare(b.day) || a.platform.localeCompare(b.platform) || b.p - a.p);
  return bets;
}

function summarise(bets, stake) {
  const n = bets.length;
  if (!n) return { n: 0, wins: 0, winRate: null, avgPrice: null, avgPaid: null, breakeven: null, profit: 0, staked: 0, ret: null };
  const wins = bets.reduce((a, b) => a + (b.won ? 1 : 0), 0);
  const profit = bets.reduce((a, b) => a + b.profit, 0);
  const staked = n * stake;
  return {
    n, wins, winRate: wins / n,
    avgPrice: bets.reduce((a, b) => a + b.p, 0) / n,
    avgPaid: bets.reduce((a, b) => a + b.paid, 0) / n,
    breakeven: n / bets.reduce((a, b) => a + 1 / b.paid, 0),
    profit, staked, ret: staked > 0 ? profit / staked : null,
  };
}

/* ---------- charts (hand-drawn SVG) ---------- */
function nightlySeries(bets) {
  const byDay = new Map();
  for (const b of bets) {
    if (!byDay.has(b.day)) byDay.set(b.day, { day: b.day, profit: 0, n: 0, cum: 0 });
    const d = byDay.get(b.day); d.profit += b.profit; d.n += 1;
  }
  const rows = [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day));
  let cum = 0;
  for (const d of rows) { cum += d.profit; d.cum = cum; }
  return rows;
}

function mainChart(bets) {
  const rows = nightlySeries(bets);
  if (!rows.length) return `<div class="empty">No bets in this window — widen the price range.</div>`;
  const W = 920, H = 372, L = 10, R = 78, top = 16, plotH = 238, volTop = 282, volH = 52;
  const plotW = W - L - R;
  const vals = [0, ...rows.map((d) => d.cum)];
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 1) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.12; hi += pad; lo -= pad;
  const x = (i) => L + (rows.length === 1 ? plotW / 2 : i / (rows.length - 1) * plotW);
  const y = (v) => top + (hi - v) / (hi - lo) * plotH;
  const final = rows[rows.length - 1].cum;
  const col = final >= 0 ? "#93bd8f" : "#e07a52";
  const maxVol = Math.max(1, ...rows.map((d) => Math.abs(d.profit)));
  const barW = Math.max(2, Math.min(16, plotW / rows.length * 0.62));

  let out = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Cumulative profit chart">`;
  out += `<defs><linearGradient id="fillg" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="${col}" stop-opacity=".32"/><stop offset="1" stop-color="${col}" stop-opacity="0"/>
    </linearGradient></defs>`;
  for (let g = 0; g <= 4; g++) {
    const v = lo + (hi - lo) * g / 4, yy = y(v);
    out += `<line x1="${L}" y1="${yy}" x2="${L + plotW}" y2="${yy}" stroke="rgba(255,255,255,.07)"/>`;
    out += `<text x="${L + plotW + 8}" y="${yy + 3.5}" fill="#a7a79d" font-size="10.5">${money(v)}</text>`;
  }
  if (lo < 0 && hi > 0) out += `<line x1="${L}" y1="${y(0)}" x2="${L + plotW}" y2="${y(0)}" stroke="rgba(220,235,242,.35)" stroke-dasharray="3 4"/>`;
  // per-night bars (like volume)
  rows.forEach((d, i) => {
    const h = Math.max(1.5, Math.abs(d.profit) / maxVol * volH);
    out += `<rect x="${x(i) - barW / 2}" y="${volTop + volH - h}" width="${barW}" height="${h}" rx="1.5" fill="${d.profit >= 0 ? "#93bd8f" : "#e07a52"}" opacity=".75"><title>${esc(d.day)} · ${d.n} bets · ${money(d.profit)}</title></rect>`;
  });
  out += `<line x1="${L}" y1="${volTop + volH}" x2="${L + plotW}" y2="${volTop + volH}" stroke="rgba(255,255,255,.1)"/>`;
  // cumulative line + area
  const pts = rows.map((d, i) => `${x(i).toFixed(1)},${y(d.cum).toFixed(1)}`).join(" ");
  out += `<path d="M ${x(0)},${y(0)} L ${pts.replaceAll(" ", " L ")} L ${x(rows.length - 1)},${y(0)} Z" fill="url(#fillg)" stroke="none"/>`;
  out += `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2.2" stroke-linejoin="round"/>`;
  rows.forEach((d, i) => {
    out += `<circle cx="${x(i)}" cy="${y(d.cum)}" r="2.6" fill="#1c1c1a" stroke="${col}" stroke-width="1.6"><title>${esc(d.day)} · cumulative ${money(d.cum)}</title></circle>`;
  });
  const lx = x(rows.length - 1), ly = y(final);
  out += `<rect x="${lx + 8}" y="${Math.max(4, ly - 11)}" width="66" height="21" rx="5" fill="${col}"/>`;
  out += `<text x="${lx + 41}" y="${Math.max(4, ly - 11) + 14.5}" fill="#04160a" font-size="11.5" font-weight="700" text-anchor="middle">${money(final)}</text>`;
  const step = Math.max(1, Math.ceil(rows.length / 7));
  rows.forEach((d, i) => {
    if (i % step === 0 || i === rows.length - 1) {
      const anchor = i === 0 ? "start" : i === rows.length - 1 ? "end" : "middle";
      out += `<text x="${x(i)}" y="${H - 8}" fill="#55707e" font-size="10.5" text-anchor="${anchor}">${esc(d.day.slice(0, 7))}</text>`;
    }
  });
  return out + "</svg>";
}

function sparkline(bets) {
  const rows = nightlySeries(bets);
  if (!rows.length) return "";
  const W = 252, H = 46, vals = [0, ...rows.map((d) => d.cum)];
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 1) { hi += 1; lo -= 1; }
  const pts = rows.map((d, i) => `${(i / Math.max(1, rows.length - 1) * (W - 4) + 2).toFixed(1)},${(3 + (hi - d.cum) / (hi - lo) * (H - 8)).toFixed(1)}`).join(" ");
  const col = rows[rows.length - 1].cum >= 0 ? "#93bd8f" : "#e07a52";
  return `<svg viewBox="0 0 ${W} ${H}"><polyline points="2,${(3 + hi / (hi - lo) * (H - 8)).toFixed(1)} ${pts}" fill="none" stroke="${col}" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
}

function moversHTML(bets, stake) {
  const rows = BANDS.map(([lo, hi, label]) => {
    const part = bets.filter((b) => 100 * b.p >= lo && 100 * b.p < hi);
    const s = summarise(part, stake);
    return { lo, hi: Math.min(100, hi), label, n: part.length, ret: s.ret, profit: s.profit };
  }).filter((d) => d.n > 0);
  if (!rows.length) return `<div class="empty">No bets</div>`;
  const maxAbs = Math.max(0.01, ...rows.map((d) => Math.abs(d.ret || 0)));
  return rows.map((d) => {
    const pos = (d.ret || 0) >= 0, col = pos ? "#93bd8f" : "#e07a52";
    return `<button type="button" class="mover" data-lo="${d.lo}" data-hi="${d.hi}" title="Load ${d.lo}–${d.hi}% window">
      <span class="band">${esc(d.label)}%<span class="sub">${money(d.profit)}</span></span>
      <span class="n">${d.n}</span><span class="ret" style="color:${col}">${pos ? "▲" : "▼"} ${pct(Math.abs(d.ret))}</span>
      <span class="bar"><i style="width:${Math.round(Math.abs(d.ret || 0) / maxAbs * 100)}%;background:${col}"></i></span>
    </button>`;
  }).join("");
}

/* ---------- state atlas ---------- */
function stateAggregates(mapBets, stake) {
  const agg = new Map();
  for (const b of mapBets) {
    if (!ALL_STATES.includes(b.state)) continue;
    if (!agg.has(b.state)) agg.set(b.state, { state: b.state, n: 0, wins: 0, profit: 0 });
    const d = agg.get(b.state); d.n += 1; d.wins += b.won ? 1 : 0; d.profit += b.profit;
  }
  for (const d of agg.values()) d.ret = d.n && stake ? d.profit / (d.n * stake) : null;
  return agg;
}

function renderStateSide(mapBets, r) {
  const agg = stateAggregates(mapBets, r.stake);
  const ranked = [...agg.values()].sort((a, b) => Math.abs(b.profit) - Math.abs(a.profit));
  const focus = HOVER_STATE || SELECTED_STATE || (ranked[0] && ranked[0].state);
  const d = focus ? agg.get(focus) : null;
  if (!d) {
    $("stateInfo").innerHTML = `<div class="si-state">United States</div>
      <div class="si-stats">No state bets under this rule.</div>`;
  } else {
    const races = mapBets.filter((b) => b.state === focus)
      .sort((a, b) => Math.abs(b.profit) - Math.abs(a.profit)).slice(0, 6);
    $("stateInfo").innerHTML = `
      <div class="si-state">${esc(focus)}${SELECTED_STATE === focus ? ` <span style="font-size:11px;color:var(--amber);font-family:var(--mono)">● FILTERED</span>` : ""}</div>
      <div class="si-stats"><b>${d.n}</b> bets · won <b>${pct(d.n ? d.wins / d.n : null)}</b><br>
        P&amp;L <b class="${d.profit >= 0 ? "pos" : "neg"}">${money(d.profit)}</b> · return <b class="${(d.ret || 0) >= 0 ? "pos" : "neg"}">${pct(d.ret)}</b></div>
      ${races.map((b) => `<div class="si-race"><span class="who" title="${esc(b.title)}">${esc(b.cand)}</span>
        <span class="p ${b.profit >= 0 ? "pos" : "neg"}">${b.won ? "W" : "L"} ${money(b.profit)}</span></div>`).join("")}`;
  }
  const maxAbs = Math.max(1, ...ranked.map((x) => Math.abs(x.profit)));
  $("stateRank").innerHTML = ranked.slice(0, 8).map((x) => {
    const col = x.profit >= 0 ? "#93bd8f" : "#e07a52";
    return `<button type="button" class="rankrow" data-state="${esc(x.state)}" title="Filter to ${esc(x.state)}">
      <span class="rs">${esc(x.state)}</span>
      <span class="rb"><i style="width:${Math.round(Math.abs(x.profit) / maxAbs * 100)}%;background:${col}"></i></span>
      <span class="rp" style="color:${col}">${moneyShort(x.profit)}</span></button>`;
  }).join("");
  $("stateRank").querySelectorAll(".rankrow").forEach((el) => {
    el.addEventListener("click", () => toggleState(el.dataset.state));
    el.addEventListener("mouseenter", () => { HOVER_STATE = el.dataset.state; renderStateSide(lastMapBets, lastRule); });
    el.addEventListener("mouseleave", () => { HOVER_STATE = null; renderStateSide(lastMapBets, lastRule); });
  });
}

function toggleState(state) {
  SELECTED_STATE = SELECTED_STATE === state ? null : state;
  run();
}

function stateMapHTML(mapBets, r) {
  const agg = stateAggregates(mapBets, r.stake);
  const maxAbs = Math.max(1, ...[...agg.values()].map((x) => Math.abs(x.profit)));
  let out = "";
  STATE_ROWS.forEach((row, ri) => {
    row.forEach((st, ci) => {
      if (!st) { out += `<span></span>`; return; }
      const d = agg.get(st);
      if (!d) {
        out += `<span class="tile no-bets" style="grid-column:${ci + 1};grid-row:${ri + 1}">
          <span class="abbr">${st}</span><span class="tp">—</span></span>`;
        return;
      }
      const intensity = 0.14 + 0.72 * Math.sqrt(Math.abs(d.profit) / maxAbs);
      const bg = d.profit >= 0 ? `rgba(147,189,143,${intensity.toFixed(2)})` : `rgba(224,122,82,${intensity.toFixed(2)})`;
      out += `<button type="button" class="tile has-bets ${intensity > 0.52 ? "bright" : ""} ${SELECTED_STATE === st ? "selected" : ""}" data-state="${st}"
        style="grid-column:${ci + 1};grid-row:${ri + 1};background:${bg}"
        title="${st} · ${d.n} bets · ${money(d.profit)}">
        <span class="abbr">${st}</span><span class="tp">${moneyShort(d.profit)}</span></button>`;
    });
  });
  return out;
}

function renderStateMap(mapBets, r) {
  lastMapBets = mapBets;
  $("stateMap").innerHTML = stateMapHTML(mapBets, r);
  $("stateMap").querySelectorAll(".tile.has-bets").forEach((el) => {
    el.addEventListener("click", () => toggleState(el.dataset.state));
    el.addEventListener("mouseenter", () => { HOVER_STATE = el.dataset.state; renderStateSide(mapBets, r); });
    el.addEventListener("mouseleave", () => { HOVER_STATE = null; renderStateSide(mapBets, r); });
  });
  renderStateSide(mapBets, r);
}

function nightChart(bets) {
  const byNight = new Map();
  for (const b of bets) {
    const key = b.day + "|" + b.group;
    if (!byNight.has(key)) byNight.set(key, { day: b.day, group: b.group, profit: 0, n: 0 });
    const d = byNight.get(key); d.profit += b.profit; d.n += 1;
  }
  const rows = [...byNight.values()].sort((a, b) => a.day.localeCompare(b.day));
  if (!rows.length) return `<div class="empty">NO BETS IN WINDOW</div>`;
  const colours = { "EARLIER GENERAL": "#c2d0e0", "EARLIER PRIMARY": "#77828d", "MIDTERMS 2026": "#a9c6a4" };
  const W = 640, rowH = 18, H = rows.length * rowH + 8, mid = 310, scale = 180;
  const maxAbs = Math.max(1, ...rows.map((d) => Math.abs(d.profit)));
  let out = `<svg viewBox="0 0 ${W} ${H}" role="img">`;
  out += `<line x1="${mid}" y1="4" x2="${mid}" y2="${H - 4}" stroke="rgba(255,255,255,.18)"/>`;
  rows.forEach((d, i) => {
    const y = 4 + i * rowH, w = Math.min(scale, Math.abs(d.profit) / maxAbs * scale);
    const pos = d.profit >= 0, col = colours[d.group] || "#ffb224";
    out += `<text x="4" y="${y + 11}" fill="#a7a79d" font-size="10">${esc(d.day)} n=${d.n}</text>`;
    out += pos
      ? `<rect x="${mid}" y="${y + 2}" width="${w}" height="10" rx="2" fill="${col}"/>`
      : `<rect x="${mid - w}" y="${y + 2}" width="${w}" height="10" rx="2" fill="#e07a52"/>`;
    out += `<text x="510" y="${y + 11}" fill="${pos ? "#dcebf2" : "#e07a52"}" font-size="10">${money(d.profit)}</text>`;
  });
  return out + "</svg>";
}

/* ---------- render ---------- */
function kpi(label, value, sub, cls) {
  return `<div class="kpi"><div class="k">${label}</div><div class="v ${cls || ""}">${value}</div><div class="s">${sub || ""}</div></div>`;
}

let lastBets = [], lastRule = null, lastSummary = null;

function run() {
  const r = readRule(); lastRule = r;
  $("stakeValLbl").textContent = r.stakeMode === "pct" ? "Stake % of bankroll" : "Stake $";
  const mapBets = buildBets(r, true);
  const bets = buildBets(r, false); lastBets = bets;
  const s = summarise(bets, r.stake); lastSummary = s;
  const cls = s.ret == null ? "" : s.ret >= 0 ? "pos" : "neg";
  $("kpis").innerHTML = [
    kpi("BETS", s.n, `${s.wins} won`),
    kpi("WIN RATE", pct(s.winRate), `break-even ${pct(s.breakeven)}`),
    kpi("AVG PRICE", pct(s.avgPrice), "scaled"),
    kpi("AVG PAID", pct(s.avgPaid), r.costs ? "all-in" : "no costs"),
    kpi("STAKED", money(s.staked), `${money(r.stake)} / bet`),
    kpi("RETURN", pct(s.ret), money(s.profit) + " profit", cls),
  ].join("");

  // account rail
  const equity = r.bankroll + s.profit;
  $("acctEquity").textContent = money(equity);
  const dEl = $("acctDelta");
  dEl.className = "delta " + (s.profit >= 0 ? "pos" : "neg");
  dEl.textContent = `${s.profit >= 0 ? "▲" : "▼"} ${money(s.profit)} (${pct(s.ret)} on stake) · all nights`;
  $("spark").innerHTML = sparkline(bets);
  $("ovBankroll").textContent = money(r.bankroll);
  $("ovStaked").textContent = money(s.staked);
  $("ovBets").textContent = s.n;
  $("ovWin").textContent = `${pct(s.winRate)} / ${pct(s.breakeven)}`;
  $("ovAvg").textContent = `${pct(s.avgPrice)} / ${pct(s.avgPaid)}`;

  // chart header
  $("ruleTitle").textContent = describe(r);
  const rd = $("ruleDelta");
  rd.className = "sym-delta " + cls;
  rd.textContent = s.ret == null ? "—" : `${s.ret >= 0 ? "▲" : "▼"} ${pct(Math.abs(s.ret))} · ${money(s.profit)}`;
  $("chartStats").innerHTML =
    `Bets <b>${s.n}</b> &nbsp; Win <b>${pct(s.winRate)}</b> &nbsp; Avg <b>${pct(s.avgPrice)}</b> &nbsp; ` +
    `Paid <b>${pct(s.avgPaid)}</b> &nbsp; Break-even <b>${pct(s.breakeven)}</b> &nbsp; Staked <b>${money(s.staked)}</b>`;
  renderChips();
  const cohortsNow = legacyCohorts(r).join(",");
  const presetNow = cohortsNow === ALL_COHORT_IDS.join(",") ? "all"
    : cohortsNow === "GEN24,OGEN,PRI" ? "earlier" : cohortsNow === "MID26" ? "midterm" : "";
  document.querySelectorAll(".range-btn").forEach((b) =>
    b.classList.toggle("active", b.dataset.preset === presetNow));

  $("mainChart").innerHTML = mainChart(bets);
  $("movers").innerHTML = moversHTML(bets, r.stake);
  $("movers").querySelectorAll(".mover").forEach((el) => {
    el.addEventListener("click", () => { $("lo").value = el.dataset.lo; $("hi").value = el.dataset.hi; run(); });
  });
  renderStateMap(mapBets, r);
  $("nightChart").innerHTML = nightChart(bets);
  $("tapeNote").textContent = `· ${bets.length} BETS · ${describe(r)}`;
  $("tapeBody").innerHTML = bets.map((b) => `<tr>
    <td>${esc(b.day)}</td><td>${esc(b.platform)}</td><td>${esc(b.state)}</td>
    <td class="ttl" title="${esc(b.title)}">${esc(b.title)}</td><td>${esc(b.cand)}</td>
    <td class="num">${pct(b.p)}</td><td class="num">${pct(b.paid)}</td>
    <td class="${b.won ? "w" : "l"}">${b.won ? "W" : "L"}</td>
    <td class="num ${b.profit >= 0 ? "pos" : "neg"}">${money(b.profit)}</td></tr>`).join("");
  $("ruleReadout").textContent = describe(r) +
    `\n=> ${s.n} bets · win ${pct(s.winRate)} · return ${pct(s.ret)} · ${money(s.profit)}`;
  if (document.activeElement !== $("cmd")) $("cmd").value = describe(r);
}

/* ---------- command parsing ---------- */
function parseCommand(text) {
  const r = readRule();
  const tokens = text.toUpperCase().replace(/,/g, " ").split(/\s+/).filter(Boolean);
  let cohortTokens = null; // cohort words accumulate: GEN24 PRI = those two groups
  const addCohorts = (...ids) => { cohortTokens = cohortTokens || []; for (const id of ids) if (!cohortTokens.includes(id)) cohortTokens.push(id); };
  for (const t of tokens) {
    const range = t.match(/^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$/);
    const plus = t.match(/^(\d+(?:\.\d+)?)\+$/);
    if (range) { r.lo = +range[1]; r.hi = +range[2]; continue; }
    if (plus) { r.lo = +plus[1]; r.hi = 100; continue; }
    if (t === "KALSHI" || t === "KSH") r.platform = "Kalshi";
    else if (t === "POLYMARKET" || t === "POLY") r.platform = "Polymarket";
    else if (t === "BOTH") r.platform = "Both";
    else if (t === "GEN24") addCohorts("GEN24");
    else if (t === "OGEN" || t === "OTHERGEN" || t === "OTHER") addCohorts("OGEN");
    else if (t === "GEN" || t === "GENERAL" || t === "GENERALS") addCohorts("GEN24", "OGEN", "MID26");
    else if (t === "PRI" || t === "PRIMARY" || t === "PRIMARIES") addCohorts("PRI");
    else if (t === "EARLIER" || t === "EAR") addCohorts("GEN24", "OGEN", "PRI");
    else if (t === "MIDTERM" || t === "MIDTERMS" || t === "MID" || t === "MID26") addCohorts("MID26");
    else if (t === "COSTS") r.costs = true;
    else if (t === "NOCOST" || t === "NOCOSTS") r.costs = false;
    else if (/^\$\d/.test(t)) { r.stakeMode = "fixed"; r.stakeVal = num(t.slice(1), r.stakeVal); }
    else if (/^\d+(?:\.\d+)?%$/.test(t)) { r.stakeMode = "pct"; r.stakeVal = num(t.slice(0, -1), r.stakeVal); }
    else if (/^@[A-Z]{2}$/.test(t)) r.state = t.slice(1);
    else if (/^B-?\d/.test(t)) r.b = num(t.slice(1), null);
    else if (/^M\d/.test(t)) r.marginCents = num(t.slice(1), 0);
    else if (t === "ALL") addCohorts(...ALL_COHORT_IDS);
  }
  if (cohortTokens) r.cohorts = ALL_COHORT_IDS.filter((id) => cohortTokens.includes(id));
  r.stake = r.stakeMode === "pct" ? r.bankroll * r.stakeVal / 100 : r.stakeVal;
  return r;
}

/* ---------- blotter ---------- */
function loadBlotter() {
  try { return JSON.parse(localStorage.getItem(BLOTTER_KEY) || "[]"); } catch { return []; }
}
function saveBlotter(items) {
  try { localStorage.setItem(BLOTTER_KEY, JSON.stringify(items)); } catch { /* private mode */ }
}
function pinCurrent() {
  if (!lastRule || !lastSummary) run();
  const items = loadBlotter();
  items.unshift({
    id: Date.now(), rule: { ...lastRule }, desc: describe(lastRule),
    n: lastSummary.n, winRate: lastSummary.winRate, ret: lastSummary.ret, profit: lastSummary.profit,
  });
  saveBlotter(items.slice(0, 30));
  renderBlotter();
}
function renderBlotter() {
  const items = loadBlotter();
  if (!items.length) {
    $("blotter").innerHTML = `<div class="empty">No positions yet.<br>Type a rule and press Enter.</div>`;
    return;
  }
  $("blotter").innerHTML = items.map((it) => `
    <button type="button" class="position" data-id="${it.id}" title="Click to reload this rule">
      <span class="rule">${esc(it.desc)}<span class="sub">win ${pct(it.winRate)} · ${money(it.profit)}</span></span>
      <span class="n">${it.n}</span>
      <span class="r ${(it.ret || 0) >= 0 ? "pos" : "neg"}">${(it.ret || 0) >= 0 ? "▲" : "▼"} ${pct(Math.abs(it.ret))}</span>
      <span class="del" data-del="${it.id}" title="Remove">×</span>
    </button>`).join("");
  $("blotter").querySelectorAll(".position").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.dataset.del) return;
      const it = loadBlotter().find((x) => String(x.id) === el.dataset.id);
      if (it) applyRule(it.rule);
    });
  });
  $("blotter").querySelectorAll("[data-del]").forEach((btn) => {
    btn.addEventListener("click", () => {
      saveBlotter(loadBlotter().filter((x) => String(x.id) !== btn.dataset.del));
      renderBlotter();
    });
  });
}

/* ---------- wiring ---------- */
function syncStakeLabel() {
  $("stakeValLbl").textContent = $("stakeMode").value === "pct" ? "Stake % of bankroll" : "Stake $";
}
const DEFAULTS = { lo: 50, hi: 100, stakeMode: "fixed", stakeVal: 100, bankroll: 10000,
  platform: "Both", cohorts: [...ALL_COHORT_IDS], costs: true, kFee: 0.07, pFee: 0.04,
  polyCents: 1, b: null, marginCents: 0, state: null };

["lo", "hi", "stakeMode", "stakeVal", "bankroll", "platform",
 "costs", "kFee", "pFee", "polyCents", "stretchB", "marginCents"]
  .forEach((id) => { $(id).addEventListener("input", run); $(id).addEventListener("change", run); });

function renderChips() {
  document.querySelectorAll("#cohorts .chip").forEach((chip) => {
    chip.classList.toggle("on", SELECTED_COHORTS.has(chip.dataset.cohort));
  });
}
document.querySelectorAll("#cohorts .chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    const id = chip.dataset.cohort;
    if (SELECTED_COHORTS.has(id)) SELECTED_COHORTS.delete(id); else SELECTED_COHORTS.add(id);
    run();
  });
});
$("allCohorts").addEventListener("click", () => { SELECTED_COHORTS = new Set(ALL_COHORT_IDS); run(); });
$("noCohorts").addEventListener("click", () => { SELECTED_COHORTS = new Set(); run(); });

const PRESETS = { all: ALL_COHORT_IDS, earlier: ["GEN24", "OGEN", "PRI"], midterm: ["MID26"] };
document.querySelectorAll(".range-btn").forEach((b) => {
  b.addEventListener("click", () => { SELECTED_COHORTS = new Set(PRESETS[b.dataset.preset]); run(); });
});
$("clearState").addEventListener("click", () => { SELECTED_STATE = null; run(); });
$("navPin").addEventListener("click", pinCurrent);
$("pinBtn").addEventListener("click", pinCurrent);
$("runBtn").addEventListener("click", () => { applyRule(parseCommand($("cmd").value)); pinCurrent(); });
$("resetBtn").addEventListener("click", () => applyRule({ ...DEFAULTS }));
$("clearBlotter").addEventListener("click", () => { saveBlotter([]); renderBlotter(); });
$("cmd").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); applyRule(parseCommand($("cmd").value)); pinCurrent(); }
});
document.addEventListener("keydown", (e) => {
  const tag = (document.activeElement || {}).tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
  if (e.key === "1") { $("platform").value = "Kalshi"; run(); }
  if (e.key === "2") { $("platform").value = "Polymarket"; run(); }
  if (e.key === "3") { $("platform").value = "Both"; run(); }
  if (e.key === "Escape") applyRule({ ...DEFAULTS });
});

/* ---------- boot ---------- */
if (typeof DASHBOARD_DATA !== "undefined") {
  const counts = {};
  for (const c of DASHBOARD_DATA) counts[cohortOf(c)] = (counts[cohortOf(c)] || 0) + 1;
  document.querySelectorAll("[data-count]").forEach((el) => { el.textContent = counts[el.dataset.count] ?? 0; });
}
$("metaRows").textContent = typeof DASHBOARD_DATA !== "undefined" ? DASHBOARD_DATA.length : 0;
$("metaRecorded").textContent = typeof DASHBOARD_META !== "undefined"
  ? (DASHBOARD_META.lastRecorded || DASHBOARD_META.frozenAt || "—").slice(0, 10) : "—";
$("footSrc").textContent = typeof DASHBOARD_META !== "undefined" ? DASHBOARD_META.source : "contest_prices.csv";
$("footRows").textContent = typeof DASHBOARD_DATA !== "undefined" ? DASHBOARD_DATA.length : 0;
function tick() { $("clock").textContent = new Date().toLocaleTimeString("en-GB"); }
tick(); setInterval(tick, 1000);
renderBlotter();
run();
