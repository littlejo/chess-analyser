"use strict";

const TC_LABELS = { all: "All", bullet: "Bullet", blitz: "Blitz", rapid: "Rapid", classical: "Classical", daily: "Daily" };
const SOURCE_LABELS = { all: "All", chesscom: "chess.com", lichess: "lichess" };
const PROFILE_URLS = { chesscom: (u) => `https://www.chess.com/member/${u}`, lichess: (u) => `https://lichess.org/@/${u}` };
const PHASE_LABELS = { opening: "Opening", middlegame: "Middlegame", endgame: "Endgame" };
const TERMINATION_LABELS = { checkmate: "Checkmate", resign: "Resignation", timeout: "Time", abandoned: "Abandoned", draw: "Draw", other: "Other" };
const RESULT_LABELS = { win: "Win", draw: "Draw", loss: "Loss" };

let DATA = null;
const charts = {};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x, digits = 0) => (x === null || x === undefined ? "–" : `${x.toFixed(digits)}%`);
const num = (x, digits = 1) => (x === null || x === undefined ? "–" : x.toFixed(digits));
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function tile(label, value, sub = "") {
  return `<div class="tile"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
}

function wdlBar(r) {
  if (!r.games) return "";
  const w = (100 * r.wins) / r.games, d = (100 * r.draws) / r.games, l = (100 * r.losses) / r.games;
  return `<div class="wdl" title="${r.wins} wins, ${r.draws} draws, ${r.losses} losses">` +
    (w ? `<span class="w" style="width:${w}%"></span>` : "") +
    (d ? `<span class="d" style="width:${d}%"></span>` : "") +
    (l ? `<span class="l" style="width:${l}%"></span>` : "") + `</div>`;
}

function chartDefaults() {
  Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = cssVar("--ink-2");
  Chart.defaults.borderColor = cssVar("--grid");
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.plugins.legend.labels.boxWidth = 10;
  Chart.defaults.plugins.legend.labels.boxHeight = 10;
  Chart.defaults.plugins.legend.labels.useBorderRadius = true;
  Chart.defaults.plugins.legend.labels.borderRadius = 2;
  Chart.defaults.plugins.tooltip.backgroundColor = cssVar("--surface");
  Chart.defaults.plugins.tooltip.titleColor = cssVar("--ink");
  Chart.defaults.plugins.tooltip.bodyColor = cssVar("--ink-2");
  Chart.defaults.plugins.tooltip.borderColor = cssVar("--border");
  Chart.defaults.plugins.tooltip.borderWidth = 1;
  Chart.defaults.elements.bar.borderRadius = 4;
  Chart.defaults.elements.line.borderWidth = 2;
}

function drawChart(id, config) {
  if (charts[id]) charts[id].destroy();
  const canvas = $(id);
  charts[id] = config ? new Chart(canvas, config) : null;
}

function axes(yOpts = {}, xOpts = {}) {
  return {
    x: { grid: { display: false }, border: { color: cssVar("--axis") }, ...xOpts },
    y: { grid: { color: cssVar("--grid") }, border: { display: false }, ...yOpts },
  };
}

function renderTiles(v) {
  const s = v.summary;
  const analysedPct = s.games ? (100 * s.analysed) / s.games : 0;
  $("tiles").innerHTML = [
    tile("Games", s.games.toLocaleString(), `${s.first} to ${s.last}`),
    tile("Score", pct(s.score), `${s.wins} W · ${s.draws} D · ${s.losses} L`),
    tile("As White", pct(s.by_color.white.score), `${s.by_color.white.games} games · game accuracy ${pct(s.by_color.white.accuracy)}`),
    tile("As Black", pct(s.by_color.black.score), `${s.by_color.black.games} games · game accuracy ${pct(s.by_color.black.accuracy)}`),
    tile("Game accuracy", pct(s.accuracy, 1), "average per game, lichess formula"),
    tile("Games analysed", pct(analysedPct), `${s.analysed} / ${s.games} by Stockfish`),
  ].join("");
}

function renderInsights(v) {
  const tags = { weak: "Weakness", strong: "Strength", info: "Good to know" };
  $("insights").innerHTML = v.insights.length
    ? v.insights.map((i) => `<li class="${i.level}"><span class="tag">${tags[i.level]}</span><span>${esc(i.text)}</span></li>`).join("")
    : `<li class="empty">Not enough games (or analyses) yet to find reliable trends.</li>`;
}

function renderRating(v) {
  const series = v.rating;
  if (!series.length) return drawChart("c-rating", null);
  // Colour follows the entity (source + cadence), not its position in the filtered list.
  const keys = [];
  for (const src of ["chesscom", "lichess"]) for (const tc of ["bullet", "blitz", "rapid", "classical", "daily"]) keys.push(`${src}-${tc}`);
  const fmt = new Intl.DateTimeFormat(undefined, { month: "short", year: "2-digit" });
  drawChart("c-rating", {
    type: "line",
    data: {
      datasets: series.flatMap((s) => {
        const color = cssVar(`--series-${(keys.indexOf(`${s.source}-${s.time_class}`) % 8) + 1}`);
        const name = `${SOURCE_LABELS[s.source]} ${TC_LABELS[s.time_class].toLowerCase()}`;
        const sets = [{
          label: name,
          data: s.points.map(([t, r]) => ({ x: t * 1000, y: r })),
          borderColor: color, backgroundColor: color, borderWidth: 1.5, pointRadius: 0, pointHoverRadius: 4, tension: 0.2,
        }];
        if (s.rolling.length) {
          sets.push({
            label: `${name}, performance (${DATA.rolling_games} games)`,
            data: s.rolling.map(([t, r]) => ({ x: t * 1000, y: r })),
            borderColor: color, backgroundColor: color, borderWidth: 2.5, borderDash: [6, 4], pointRadius: 0, pointHoverRadius: 4, tension: 0.3,
          });
        }
        return sets;
      }),
    },
    options: {
      interaction: { mode: "nearest", axis: "x", intersect: false },
      scales: axes({}, {
        type: "linear",
        ticks: { callback: (t) => fmt.format(new Date(t)), maxTicksLimit: 8 },
      }),
      plugins: {
        legend: { position: "bottom" },
        tooltip: { callbacks: { title: (items) => new Date(items[0].parsed.x).toLocaleDateString() } },
      },
    },
  });
}

function renderMonthly(v) {
  const rows = v.monthly.slice(-24);
  if (!rows.length) return drawChart("c-monthly", null);
  const ds = (label, key, color) => ({ label, data: rows.map((r) => r[key]), backgroundColor: cssVar(color), borderColor: cssVar("--surface"), borderWidth: { top: 2 }, borderSkipped: false, borderRadius: 0, stack: "s" });
  drawChart("c-monthly", {
    type: "bar",
    data: {
      labels: rows.map((r) => r.month),
      datasets: [ds("Wins", "wins", "--win"), ds("Draws", "draws", "--draw"), ds("Losses", "losses", "--loss")],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: { ...axes(), x: { ...axes().x, stacked: true }, y: { ...axes().y, stacked: true } },
      plugins: {
        legend: { position: "bottom" },
        tooltip: { callbacks: { footer: (items) => `Score: ${pct(rows[items[0].dataIndex].score)}` } },
      },
    },
  });
}

function renderPhases(v) {
  const phases = ["opening", "middlegame", "endgame"];
  const p = v.phases;
  const hasData = phases.some((k) => p[k].moves > 0);
  if (!hasData) {
    drawChart("c-phases", null);
    $("t-phases").innerHTML = `<tr><td class="empty">No analysed games for this filter.</td></tr>`;
    return;
  }
  const ds = (label, key, color) => ({ label, data: phases.map((k) => p[k][key]), backgroundColor: cssVar(color) });
  drawChart("c-phases", {
    type: "bar",
    data: {
      labels: phases.map((k) => PHASE_LABELS[k]),
      datasets: [ds("Inaccuracies", "inaccuracy", "--series-4"), ds("Mistakes", "mistake", "--series-2"), ds("Blunders", "blunder", "--series-8")],
    },
    options: {
      datasets: { bar: { categoryPercentage: 0.7, barPercentage: 0.9 } },
      scales: axes({ title: { display: true, text: "per 100 moves" } }),
      plugins: { legend: { position: "bottom" }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${num(c.parsed.y, 2)} per 100 moves` } } },
    },
  });
  $("t-phases").innerHTML =
    `<tr><th>Phase</th><th class="num">Moves</th><th class="num">Move accuracy</th><th class="num">Inaccuracies</th><th class="num">Mistakes</th><th class="num">Blunders</th></tr>` +
    phases.map((k) => `<tr><td>${PHASE_LABELS[k]}</td><td class="num">${p[k].moves}</td><td class="num">${pct(p[k].accuracy, 1)}</td>` +
      `<td class="num">${num(p[k].inaccuracy, 2)}</td><td class="num">${num(p[k].mistake, 2)}</td><td class="num">${num(p[k].blunder, 2)}</td></tr>`).join("");
}

function hbars(counts) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((s, [, n]) => s + n, 0);
  if (!total) return `<p class="empty">No games.</p>`;
  return entries.map(([k, n]) =>
    `<div class="hbar"><span>${TERMINATION_LABELS[k] || esc(k)}</span><div class="track"><div class="fill" style="width:${(100 * n) / total}%"></div></div><span class="n">${Math.round((100 * n) / total)}%</span></div>`
  ).join("");
}

function renderTime(v) {
  const t = v.time;
  $("time-tiles").innerHTML = [
    tile("Blunders in time trouble", t.pressure.moves ? num(t.pressure.blunder, 2) : "–", `per 100 moves · ${t.pressure.moves} moves played with < 10% of the time`),
    tile("Blunders otherwise", t.normal.moves ? num(t.normal.blunder, 2) : "–", `per 100 moves · ${t.normal.moves} moves`),
    tile("Move accuracy in time trouble", pct(t.pressure.accuracy, 1), `vs ${pct(t.normal.accuracy, 1)} otherwise`),
  ].join("");
  $("losses-by").innerHTML = hbars(t.losses_by);
  $("wins-by").innerHTML = hbars(t.wins_by);
}

function renderOpenings(v) {
  for (const color of ["white", "black"]) {
    const rows = v.openings[color];
    $(`t-open-${color}`).innerHTML = rows.length
      ? `<tr><th>Opening</th><th class="num">Games</th><th>W / D / L</th><th class="num">Score</th><th class="num">Game accuracy</th></tr>` +
        rows.map((r) => `<tr><td title="${esc(r.main_line)}">${esc(r.family)}</td><td class="num">${r.games}</td><td>${wdlBar(r)}</td>` +
          `<td class="num">${pct(r.score)}</td><td class="num">${pct(r.accuracy, 1)}</td></tr>`).join("")
      : `<tr><td class="empty">No games.</td></tr>`;
  }
}

function scoreBarChart(id, labels, rows) {
  drawChart(id, {
    type: "bar",
    data: { labels, datasets: [{ label: "Score", data: rows.map((r) => r.score), backgroundColor: cssVar("--series-1") }] },
    options: {
      scales: axes({ min: 0, max: 100, ticks: { callback: (x) => `${x}%` } }),
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (c) => { const r = rows[c.dataIndex]; return `Score ${pct(r.score)} over ${r.games} games (${r.wins} W · ${r.draws} D · ${r.losses} L)`; } } },
      },
    },
  });
}

function renderOpponents(v) {
  const rows = v.opponents;
  drawChart("c-opponents", {
    type: "bar",
    data: {
      labels: rows.map((r) => r.label),
      datasets: [
        { label: "Your score", data: rows.map((r) => r.score), backgroundColor: cssVar("--series-1"), order: 2 },
        {
          type: "line", label: "Expected (Elo)", data: rows.map((r) => r.expected), order: 1,
          borderColor: cssVar("--series-2"), backgroundColor: cssVar("--series-2"), pointRadius: 3, pointHoverRadius: 5, spanGaps: true,
        },
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: axes({ min: 0, max: 100, ticks: { callback: (x) => `${x}%` } }, { ticks: { maxRotation: 60, autoSkip: false } }),
      plugins: {
        legend: { position: "bottom" },
        tooltip: {
          callbacks: {
            label: (c) => {
              const r = rows[c.dataIndex];
              return c.datasetIndex === 0
                ? `Score ${pct(r.score)} over ${r.games} games (${r.wins} W · ${r.draws} D · ${r.losses} L)`
                : `Expected ${pct(r.expected)}`;
            },
          },
        },
      },
    },
  });
}

function perf(x) {
  return x === null || x === undefined ? "–" : String(x);
}

function renderRatingByColor(v) {
  const rows = v.rating_by_color;
  $("t-rating-color").innerHTML = rows.length
    ? `<tr><th>Pool</th><th class="num">Current</th><th class="num">Performance</th><th class="num">As White</th><th class="num">As Black</th><th class="num">Gap</th></tr>` +
      rows.map((r) => {
        const gap = r.white.performance && r.black.performance ? r.white.performance - r.black.performance : null;
        return `<tr><td>${SOURCE_LABELS[r.source]} ${TC_LABELS[r.time_class].toLowerCase()}</td>` +
          `<td class="num">${r.current}</td><td class="num">${perf(r.overall)}</td>` +
          `<td class="num" title="${r.white.games} games, score ${pct(r.white.score)}">${perf(r.white.performance)}</td>` +
          `<td class="num" title="${r.black.games} games, score ${pct(r.black.score)}">${perf(r.black.performance)}</td>` +
          `<td class="num">${gap === null ? "–" : (gap > 0 ? "+" : "") + gap}</td></tr>`;
      }).join("")
    : `<tr><td class="empty">Not enough rated games.</td></tr>`;
}

function gameLink(g, text) {
  return `<a href="${esc(g.url)}" target="_blank" rel="noopener">${esc(text)}</a>`;
}

function renderExtremes(v) {
  const cell = (g, title, result) => g
    ? `${gameLink(g, `${g.opp_name} (${g.opp_rating})`)}<br><span class="muted small-cell">${esc(g.date)} · you ${g.rating} · ` +
      `<span class="dot ${g.color}"></span> · ${esc(g.opening)} · ${TERMINATION_LABELS[g.termination] || ""}</span>` +
      (DATA.replays[g.id] ? ` <button type="button" class="link-btn" data-replay="${esc(g.id)}" data-title="${esc(title)}" ` +
        `data-game="${esc(JSON.stringify({ ...g, result }))}">Replay</button>` : "")
    : "–";
  $("t-extremes").innerHTML = v.extremes.length
    ? `<tr><th>Pool</th><th>Best win</th><th>Worst loss</th></tr>` +
      v.extremes.map((r) => `<tr><td>${SOURCE_LABELS[r.source]} ${TC_LABELS[r.time_class].toLowerCase()}</td>` +
        `<td>${cell(r.best_win, "Best win", "win")}</td><td>${cell(r.worst_loss, "Worst loss", "loss")}</td></tr>`).join("")
    : `<tr><td class="empty">Not enough rated games.</td></tr>`;
}

function renderByTimeClass(v) {
  const rows = v.by_time_class;
  $("t-tc").innerHTML = rows.length
    ? `<tr><th>Time control</th><th class="num">Games</th><th>W / D / L</th><th class="num">Game accuracy</th>` +
      `<th class="num">Blunders / 100 moves</th><th class="num">Advantages thrown</th><th class="num">Losses on time</th></tr>` +
      rows.map((r) => `<tr><td>${TC_LABELS[r.time_class]}</td><td class="num">${r.games}</td><td>${wdlBar(r)}</td>` +
        `<td class="num">${pct(r.accuracy, 1)}</td><td class="num">${num(r.blunder, 2)}</td>` +
        `<td class="num">${pct(r.thrown)}</td><td class="num">${pct(r.timeouts)}</td></tr>`).join("")
    : `<tr><td class="empty">No games.</td></tr>`;
}

function moveColor(color, move) {
  const i = DATA.move_order[color].indexOf(move);
  return i < 0 ? cssVar("--draw") : cssVar(`--series-${(i % 8) + 1}`);
}

function renderRepertoire(v) {
  for (const color of ["white", "black"]) {
    const rep = v.repertoire[color];
    const months = rep.months.slice(-24);
    if (!months.length) {
      drawChart(`c-rep-${color}`, null);
      $(`t-rep-${color}`).innerHTML = `<tr><td class="empty">No games.</td></tr>`;
      continue;
    }
    drawChart(`c-rep-${color}`, {
      type: "bar",
      data: {
        labels: months.map((m) => m.month),
        datasets: rep.moves.map((move) => ({
          label: move, data: months.map((m) => m.counts[move] || 0), stack: "s",
          backgroundColor: moveColor(color, move), borderColor: cssVar("--surface"), borderWidth: { top: 2 }, borderSkipped: false, borderRadius: 0,
        })),
      },
      options: {
        interaction: { mode: "index", intersect: false },
        scales: { ...axes(), x: { ...axes().x, stacked: true }, y: { ...axes().y, stacked: true, title: { display: true, text: "games" } } },
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            filter: (c) => c.parsed.y > 0,
            callbacks: { label: (c) => `${c.dataset.label}: ${c.parsed.y} games, score ${pct(months[c.dataIndex].scores[c.dataset.label])}` },
          },
        },
      },
    });
    $(`t-rep-${color}`).innerHTML =
      `<tr><th>First move</th><th class="num">Games</th><th>W / D / L</th><th class="num">Score</th><th class="num">Performance</th><th>Played</th></tr>` +
      rep.totals.map((t) => `<tr><td>${esc(t.move)}</td><td class="num">${t.games}</td><td>${wdlBar(t)}</td><td class="num">${pct(t.score)}</td>` +
        `<td class="num">${perf(t.performance)}</td><td class="muted">${esc(t.first)} → ${esc(t.last)}</td></tr>`).join("");
  }
}

function renderHours(v) {
  $("tz-note").textContent = `Time the game ended (${DATA.timezone}).`;
  scoreBarChart("c-hours", v.hours.map((r) => `${r.hour}h`), v.hours);
}

function renderConversion(v) {
  const c = v.conversion;
  const rate = (a, b) => (b ? pct((100 * a) / b) : "–");
  $("conversion").innerHTML = [
    tile("Advantages converted", rate(c.converted, c.winning_games), `${c.converted} wins from ${c.winning_games} winning positions`),
    tile("Advantages thrown", rate(c.thrown, c.winning_games), `${c.thrown} losses from a winning position`),
    tile("Games saved", rate(c.saved, c.losing_games), `${c.saved} of ${c.losing_games} losing positions`),
  ].join("");
  const a = v.after_result;
  const after = (k, label) => (a[k] ? tile(label, pct(a[k].score), `score in the next game · ${a[k].games} games`) : "");
  $("after").innerHTML = after("win", "After a win") + after("draw", "After a draw") + after("loss", "After a loss") ||
    `<p class="empty">Not enough back-to-back games.</p>`;
}

function renderBlunders(v) {
  $("t-blunders").innerHTML = v.blunders.length
    ? `<tr><th>Date</th><th>Move played</th><th>Best</th><th class="num">Loss</th><th>Opening</th></tr>` +
      v.blunders.map((b) => `<tr><td><a href="${esc(b.url)}" target="_blank" rel="noopener">${esc(b.date)}</a></td><td>${esc(b.move)}</td>` +
        `<td>${esc(b.best ?? "–")}</td><td class="num">−${num(b.drop, 0)} pts</td><td>${esc(b.opening)}</td></tr>`).join("")
    : `<tr><td class="empty">No blunders found (or no analysed games).</td></tr>`;
}

function renderRecent(v) {
  $("t-recent").innerHTML =
    `<tr><th>Date</th><th>Site</th><th>Time control</th><th></th><th>Opponent</th><th>Result</th><th>Opening</th><th class="num">Game accuracy</th></tr>` +
    v.recent.map((g) => `<tr><td><a href="${esc(g.url)}" target="_blank" rel="noopener">${esc(g.date)}</a></td>` +
      `<td>${SOURCE_LABELS[g.source]}</td><td>${esc(g.time_control)}</td>` +
      `<td><span class="dot ${g.color}" title="${g.color === "white" ? "White" : "Black"}"></span></td>` +
      `<td>${esc(g.opp_name)} <span class="muted">(${g.opp_rating ?? "?"})</span></td>` +
      `<td><span class="res ${g.result}">${RESULT_LABELS[g.result]}</span> <span class="muted">${TERMINATION_LABELS[g.termination] || ""}</span></td>` +
      `<td>${esc(g.opening ?? "")}</td><td class="num">${pct(g.accuracy, 1)}</td></tr>`).join("");
}


// --- Game replay ------------------------------------------------------------
// Moves are stored as UCI; the board is replayed here without a chess library:
// only castling, en passant and promotion need special handling.

const GLYPHS = { k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
const REPLAY = { id: null, boards: [], sans: [], froms: [], tos: [], wins: [], ply: 0, flip: false };

function startBoard() {
  const board = Array(64).fill(null);
  "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR".split("/").forEach((row, i) => {
    let file = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) file += Number(ch);
      else board[(7 - i) * 8 + file++] = ch;
    }
  });
  return board;
}

const square = (name) => (name.charCodeAt(0) - 97) + (name.charCodeAt(1) - 49) * 8;

function applyMove(board, uci) {
  const next = board.slice();
  const from = square(uci.slice(0, 2)), to = square(uci.slice(2, 4));
  const piece = next[from];
  const kind = piece.toLowerCase();
  const fileDiff = (to % 8) - (from % 8);
  let capture = next[to] !== null;
  let san = null;
  if (kind === "k" && Math.abs(fileDiff) === 2) {
    const rank = Math.floor(from / 8);
    const rookFrom = rank * 8 + (fileDiff > 0 ? 7 : 0), rookTo = rank * 8 + (fileDiff > 0 ? 5 : 3);
    next[rookTo] = next[rookFrom];
    next[rookFrom] = null;
    san = fileDiff > 0 ? "O-O" : "O-O-O";
  } else if (kind === "p" && fileDiff !== 0 && !capture) {
    next[Math.floor(from / 8) * 8 + (to % 8)] = null; // en passant
    capture = true;
  }
  const promo = uci[4];
  next[to] = promo ? (piece === "P" ? promo.toUpperCase() : promo) : piece;
  next[from] = null;
  if (!san) {
    const dest = uci.slice(2, 4);
    san = kind === "p" ? (capture ? `${uci[0]}x${dest}` : dest) : `${kind.toUpperCase()}${capture ? "x" : ""}${dest}`;
    if (promo) san += `=${promo.toUpperCase()}`;
  }
  return { board: next, san, from, to };
}

function winPercent(cp) {
  const c = Math.max(-1000, Math.min(1000, cp));
  return 50 + 50 * (2 / (1 + Math.exp(-0.00368208 * c)) - 1);
}

function moveNag(ply) {
  // Same thresholds as the Python side: win% lost by the mover.
  const w = REPLAY.wins;
  if (!w.length || ply + 1 >= w.length) return null;
  const drop = ply % 2 === 0 ? w[ply] - w[ply + 1] : w[ply + 1] - w[ply];
  return drop >= 15 ? ["??", "blunder"] : drop >= 10 ? ["?", "mistake"] : drop >= 5 ? ["?!", "inaccuracy"] : null;
}

function drawBoard() {
  const board = REPLAY.boards[REPLAY.ply];
  const last = REPLAY.ply > 0 ? [REPLAY.froms[REPLAY.ply - 1], REPLAY.tos[REPLAY.ply - 1]] : [];
  let html = "";
  for (let row = 0; row < 8; row++) {
    for (let col = 0; col < 8; col++) {
      const rank = REPLAY.flip ? row : 7 - row;
      const file = REPLAY.flip ? 7 - col : col;
      const idx = rank * 8 + file;
      const piece = board[idx];
      const cls = `sq ${(rank + file) % 2 ? "light" : "dark"}${last.includes(idx) ? " hl" : ""}`;
      const coords = (row === 7 ? `<span class="coord file">${"abcdefgh"[file]}</span>` : "") +
        (col === 0 ? `<span class="coord rank">${rank + 1}</span>` : "");
      const glyph = piece ? `<span class="pc ${piece === piece.toUpperCase() ? "w" : "b"}">${GLYPHS[piece.toLowerCase()]}︎</span>` : "";
      html += `<div class="${cls}">${coords}${glyph}</div>`;
    }
  }
  $("board").innerHTML = html;
  const n = REPLAY.sans.length;
  $("v-pos").textContent = REPLAY.ply === 0 ? `Start / ${Math.ceil(n / 2)}` : `Move ${Math.ceil(REPLAY.ply / 2)} / ${Math.ceil(n / 2)}`;
  document.querySelectorAll("#movelist .move").forEach((el) => el.classList.toggle("current", Number(el.dataset.ply) === REPLAY.ply - 1));
  const current = document.querySelector("#movelist .move.current");
  if (current) current.scrollIntoView({ block: "nearest" });
  const chart = charts["c-replay"];
  if (chart) {
    chart.data.datasets[0].pointRadius = REPLAY.wins.map((_, i) => (i === REPLAY.ply ? 5 : 0));
    chart.update("none");
  }
}

function goTo(ply) {
  REPLAY.ply = Math.max(0, Math.min(REPLAY.sans.length, ply));
  drawBoard();
}

function openReplay(id, title, g) {
  const data = DATA.replays[id];
  if (!data) return;
  REPLAY.id = id;
  REPLAY.flip = g.color === "black";
  REPLAY.boards = [startBoard()];
  REPLAY.sans = []; REPLAY.froms = []; REPLAY.tos = [];
  for (const uci of data.moves.split(" ").filter(Boolean)) {
    const m = applyMove(REPLAY.boards[REPLAY.boards.length - 1], uci);
    REPLAY.boards.push(m.board); REPLAY.sans.push(m.san); REPLAY.froms.push(m.from); REPLAY.tos.push(m.to);
  }
  // Win% from White's point of view for the nags, from the player's for the chart.
  REPLAY.wins = data.evals ? data.evals.map(winPercent) : [];

  $("viewer-title").textContent = title;
  $("viewer-sub").innerHTML = `vs ${esc(g.opp_name)} (${g.opp_rating ?? "?"}) · ${esc(g.date)} · ` +
    `${g.result ? `<span class="res ${g.result}">${RESULT_LABELS[g.result]}</span> · ` : ""}` +
    `you play ${g.color === "white" ? "White" : "Black"} · <a href="${esc(g.url)}" target="_blank" rel="noopener">open on ${g.url.includes("lichess") ? "lichess" : "chess.com"}</a>`;

  let list = "";
  REPLAY.sans.forEach((san, i) => {
    if (i % 2 === 0) list += `<li class="num">${i / 2 + 1}.</li>`;
    const nag = moveNag(i);
    list += `<li><button type="button" class="move" data-ply="${i}">${esc(san)}${nag ? `<span class="nag ${nag[1]}">${nag[0]}</span>` : ""}</button></li>`;
  });
  if (REPLAY.sans.length % 2) list += "<li></li>";
  $("movelist").innerHTML = list;

  const mine = REPLAY.wins.map((w) => (g.color === "white" ? w : 100 - w));
  drawChart("c-replay", mine.length ? {
    type: "line",
    data: {
      labels: mine.map((_, i) => i),
      datasets: [{
        label: "Your win chance", data: mine, borderColor: cssVar("--series-1"), backgroundColor: cssVar("--series-1"),
        borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.2, fill: false,
      }],
    },
    options: {
      animation: false,
      interaction: { mode: "index", intersect: false },
      onClick: (_, els) => els.length && goTo(els[0].index),
      scales: axes({ min: 0, max: 100, ticks: { callback: (x) => `${x}%`, stepSize: 50 } }, { display: false }),
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { title: (items) => (items[0].dataIndex === 0 ? "Start" : `Move ${Math.ceil(items[0].dataIndex / 2)}`), label: (c) => `Your win chance ${pct(c.parsed.y)}` } },
      },
    },
  } : null);

  $("viewer").hidden = false;
  document.querySelectorAll(".notable-item").forEach((el) => el.classList.toggle("active", el.dataset.replay === id));
  goTo(0);
  $("viewer").scrollIntoView({ block: "nearest" });
}

function renderNotable(v) {
  const items = v.notable;
  $("notable").innerHTML = items.length
    ? items.map((n, i) => {
        const g = n.game;
        return `<button type="button" class="notable-item" data-replay="${esc(g.id)}" data-index="${i}">` +
          `<span class="label">${esc(n.title)}</span><span class="value">${esc(n.detail)}</span>` +
          `<span class="sub">vs ${esc(g.opp_name)} (${g.opp_rating ?? "?"}) · ${esc(g.date.slice(0, 10))} · ` +
          `${RESULT_LABELS[g.result]} · ${SOURCE_LABELS[g.source]} ${esc(g.time_control)}</span></button>`;
      }).join("")
    : `<p class="empty">No analysed games for this filter.</p>`;
  document.querySelectorAll(".notable-item").forEach((el) => {
    el.addEventListener("click", () => {
      const n = items[Number(el.dataset.index)];
      openReplay(n.game.id, `${n.title}: ${n.detail}`, n.game);
    });
  });
  if (REPLAY.id && !DATA.replays[REPLAY.id]) $("viewer").hidden = true;
}

function initReplay() {
  $("v-first").addEventListener("click", () => goTo(0));
  $("v-prev").addEventListener("click", () => goTo(REPLAY.ply - 1));
  $("v-next").addEventListener("click", () => goTo(REPLAY.ply + 1));
  $("v-last").addEventListener("click", () => goTo(REPLAY.sans.length));
  $("viewer-close").addEventListener("click", () => {
    $("viewer").hidden = true;
    document.querySelectorAll(".notable-item").forEach((el) => el.classList.remove("active"));
  });
  $("movelist").addEventListener("click", (e) => {
    const btn = e.target.closest(".move");
    if (btn) goTo(Number(btn.dataset.ply) + 1);
  });
  document.addEventListener("keydown", (e) => {
    if ($("viewer").hidden || /SELECT|INPUT|TEXTAREA/.test(document.activeElement?.tagName || "")) return;
    const keys = { ArrowLeft: -1, ArrowRight: 1 };
    if (e.key in keys) { e.preventDefault(); goTo(REPLAY.ply + keys[e.key]); }
    else if (e.key === "Home") { e.preventDefault(); goTo(0); }
    else if (e.key === "End") { e.preventDefault(); goTo(REPLAY.sans.length); }
  });
  // Replay buttons in other tables (best win / worst loss).
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".link-btn[data-replay]");
    if (!btn) return;
    openReplay(btn.dataset.replay, btn.dataset.title, JSON.parse(btn.dataset.game));
    $("notable-card").scrollIntoView({ block: "start" });
  });
}

function currentKey() {
  return `${$("f-source").value}-${$("f-tc").value}-${$("f-period").value}`;
}

function currentView(key) {
  // No "recent" view when the filter has no more games than the period: it equals "all".
  return DATA.views[key] || DATA.views[key.replace(/-recent$/, "-all")];
}

function render() {
  const key = currentKey();
  try {
    history.replaceState(null, "", `#${key}`);
  } catch {
    // Sandboxed previews may refuse URL changes; the filters still work.
  }
  const v = currentView(key);
  if (!v) {
    $("app").querySelectorAll("section").forEach((s) => (s.hidden = true));
    $("tiles").hidden = false;
    $("tiles").innerHTML = `<p class="empty">No games for this filter.</p>`;
    return;
  }
  $("app").querySelectorAll("section").forEach((s) => (s.hidden = false));
  chartDefaults();
  renderTiles(v);
  renderInsights(v);
  renderRating(v);
  renderRatingByColor(v);
  renderExtremes(v);
  renderNotable(v);
  renderByTimeClass(v);
  renderRepertoire(v);
  renderMonthly(v);
  renderPhases(v);
  renderTime(v);
  renderOpenings(v);
  renderOpponents(v);
  renderHours(v);
  renderConversion(v);
  renderBlunders(v);
  renderRecent(v);
}

function fillSelect(sel, values, labels) {
  sel.innerHTML = ["all", ...values].map((v) => `<option value="${v}">${labels[v]}</option>`).join("");
}

async function init() {
  const resp = await fetch("data.json", { cache: "no-cache" });
  DATA = await resp.json();

  const players = Object.entries(DATA.players)
    .map(([src, u]) => `<a href="${PROFILE_URLS[src](encodeURIComponent(u))}" target="_blank" rel="noopener">${esc(u)}</a> (${SOURCE_LABELS[src]})`)
    .join(" · ");
  $("subtitle").innerHTML = DATA.demo
    ? `<span class="demo-badge">Demo data</span> Fake games generated by <code>chess-analyser demo</code>, not real results.`
    : players;
  $("footer").textContent = `Updated ${new Date(DATA.generated_at).toLocaleString()} · Stockfish analysis · generated by chess-analyser`;

  fillSelect($("f-source"), DATA.sources, SOURCE_LABELS);
  fillSelect($("f-tc"), DATA.time_classes, TC_LABELS);
  $("f-period").innerHTML = `<option value="all">All games</option><option value="recent">Last ${DATA.recent_games} games</option>`;
  const [src, tc, period] = location.hash.slice(1).split("-");
  for (const [id, value] of [["f-source", src], ["f-tc", tc], ["f-period", period]]) {
    if (value && [...$(id).options].some((o) => o.value === value)) $(id).value = value;
  }
  for (const id of ["f-source", "f-tc", "f-period"]) $(id).addEventListener("change", render);
  initReplay();
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", render);
  render();
}

init().catch((err) => {
  $("subtitle").textContent = `Could not load data.json: ${err.message}`;
});
