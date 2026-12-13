"""Aggregate stored games into the JSON consumed by the static site.

Stats are precomputed for every (source, time class) filter combination so the
site needs no logic beyond rendering.
"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .metrics import classify, iter_moves

PHASES = ("opening", "middlegame", "endgame")
TIME_CLASSES = ("bullet", "blitz", "rapid", "classical", "daily")
SOURCES = ("chesscom", "lichess")
SOURCE_LABELS = {"chesscom": "chess.com", "lichess": "lichess"}
WINNING = 80.0  # win% from which a position counts as "winning"
RATING_BUCKETS = [
    (None, -200, "< -200"),
    (-200, -100, "-200 to -100"),
    (-100, 0, "-100 to 0"),
    (0, 100, "0 to +100"),
    (100, 200, "+100 to +200"),
    (200, None, "> +200"),
]
DAY_PARTS = [(0, 6, "at night"), (6, 12, "in the morning"), (12, 18, "in the afternoon"), (18, 24, "in the evening")]
PHASE_NAMES = {"opening": "the opening", "middlegame": "the middlegame", "endgame": "the endgame"}
COLOR_NAMES = {"white": "White", "black": "Black"}


def score(wins, draws, games):
    return round(100 * (wins + 0.5 * draws) / games, 1) if games else None


def _wdl(games):
    c = Counter(g["result"] for g in games)
    n = len(games)
    return {"games": n, "wins": c["win"], "draws": c["draw"], "losses": c["loss"], "score": score(c["win"], c["draw"], n)}


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def summarize_moves(game):
    """Per-game aggregation of the player's own moves (computed once, reused by every view)."""
    if not game.get("analysis"):
        return None
    phase = {p: {"moves": 0, "acc": 0.0, "inaccuracy": 0, "mistake": 0, "blunder": 0} for p in PHASES}
    pressure = {"moves": 0, "acc": 0.0, "mistake": 0, "blunder": 0}
    normal = {"moves": 0, "acc": 0.0, "mistake": 0, "blunder": 0}
    max_win, min_win = 0.0, 100.0
    base = game.get("base")
    for ply, color, ph, wb, wa, acc, clock in iter_moves(game):
        if color != game["color"]:
            continue
        kind = classify(wb - wa)
        bucket = phase[ph]
        bucket["moves"] += 1
        bucket["acc"] += acc
        if kind:
            bucket[kind] += 1
        if base and clock is not None:
            t = pressure if clock < 0.1 * base else normal
            t["moves"] += 1
            t["acc"] += acc
            if kind in ("mistake", "blunder"):
                t[kind] += 1
        if ply >= 10:
            max_win, min_win = max(max_win, wb), min(min_win, wb)
    return {
        "phase": phase,
        "pressure": pressure,
        "normal": normal,
        "max_win": max_win,
        "min_win": min_win,
        "accuracy": game["analysis"]["accuracy"].get(game["color"]),
    }


def _merge_counts(items):
    out = defaultdict(float)
    for item in items:
        for k, v in item.items():
            out[k] += v
    return out


def _rate(counts, key):
    return round(100 * counts[key] / counts["moves"], 2) if counts["moves"] else None


def _phase_stats(summaries):
    result = {}
    for p in PHASES:
        c = _merge_counts(s["phase"][p] for s in summaries)
        result[p] = {
            "moves": int(c["moves"]),
            "accuracy": round(c["acc"] / c["moves"], 1) if c["moves"] else None,
            "inaccuracy": _rate(c, "inaccuracy"),
            "mistake": _rate(c, "mistake"),
            "blunder": _rate(c, "blunder"),
        }
    return result


def _time_stats(games, summaries):
    pressure = _merge_counts(s["pressure"] for s in summaries)
    normal = _merge_counts(s["normal"] for s in summaries)
    losses = [g for g in games if g["result"] == "loss"]
    wins = [g for g in games if g["result"] == "win"]

    def block(c):
        return {
            "moves": int(c["moves"]),
            "accuracy": round(c["acc"] / c["moves"], 1) if c["moves"] else None,
            "blunder": _rate(c, "blunder"),
            "mistake": _rate(c, "mistake"),
        }

    return {
        "losses_by": dict(Counter(g["termination"] for g in losses)),
        "wins_by": dict(Counter(g["termination"] for g in wins)),
        "pressure": block(pressure),
        "normal": block(normal),
    }


def _openings(games, summaries_by_id, color, limit=15):
    groups = defaultdict(list)
    for g in games:
        if g["color"] == color:
            groups[g["family"] or "Unknown"].append(g)
    rows = []
    for family, gs in groups.items():
        row = {"family": family, **_wdl(gs)}
        row["accuracy"] = _mean(summaries_by_id[g["id"]]["accuracy"] for g in gs if g["id"] in summaries_by_id)
        variations = Counter(g["opening"] for g in gs if g["opening"])
        row["main_line"] = variations.most_common(1)[0][0] if variations else None
        rows.append(row)
    rows.sort(key=lambda r: -r["games"])
    return rows[:limit]


def _rating_series(games):
    series = defaultdict(dict)
    for g in sorted(games, key=lambda g: g["end_time"]):
        if g["rated"] and g["rating"]:
            day = g["end_time"] // 86400 * 86400
            series[(g["source"], g["time_class"])][day] = g["rating"]
    return [
        {"label": f"{SOURCE_LABELS[src]} {tc}", "source": src, "time_class": tc, "points": sorted(pts.items())}
        for (src, tc), pts in sorted(series.items())
        if len(pts) >= 2
    ]


def _monthly(games, tz):
    months = defaultdict(list)
    for g in games:
        months[datetime.fromtimestamp(g["end_time"], tz).strftime("%Y-%m")].append(g)
    return [{"month": m, **_wdl(gs)} for m, gs in sorted(months.items())]


def _opponents(games):
    rows = []
    for lo, hi, label in RATING_BUCKETS:
        gs = [
            g for g in games
            if g["rating"] and g["opp_rating"]
            and (lo is None or g["opp_rating"] - g["rating"] >= lo)
            and (hi is None or g["opp_rating"] - g["rating"] < hi)
        ]
        rows.append({"label": label, **_wdl(gs)})
    return rows


def _hours(games, tz):
    by_hour = defaultdict(list)
    for g in games:
        by_hour[datetime.fromtimestamp(g["end_time"], tz).hour].append(g)
    return [{"hour": h, **_wdl(by_hour[h])} for h in range(24)]


def _after_result(games):
    """Score in the next game, depending on the previous game's result (same session: < 1h apart)."""
    ordered = sorted(games, key=lambda g: g["end_time"])
    after = defaultdict(list)
    for prev, cur in zip(ordered, ordered[1:]):
        if cur["end_time"] - prev["end_time"] < 3600:
            after[prev["result"]].append(cur)
    return {k: _wdl(v) for k, v in after.items()}


def _conversion(games, summaries_by_id):
    analysed = [g for g in games if g["id"] in summaries_by_id]
    winning = [g for g in analysed if summaries_by_id[g["id"]]["max_win"] >= WINNING]
    losing = [g for g in analysed if summaries_by_id[g["id"]]["min_win"] <= 100 - WINNING]
    return {
        "winning_games": len(winning),
        "converted": sum(g["result"] == "win" for g in winning),
        "thrown": sum(g["result"] == "loss" for g in winning),
        "losing_games": len(losing),
        "saved": sum(g["result"] != "loss" for g in losing),
    }


def _game_row(g, summaries_by_id, tz):
    s = summaries_by_id.get(g["id"])
    return {
        "date": datetime.fromtimestamp(g["end_time"], tz).strftime("%Y-%m-%d %H:%M"),
        "source": g["source"],
        "time_class": g["time_class"],
        "time_control": g["time_control"],
        "color": g["color"],
        "rating": g["rating"],
        "opp_name": g["opp_name"],
        "opp_rating": g["opp_rating"],
        "result": g["result"],
        "termination": g["termination"],
        "opening": g["opening"],
        "accuracy": s["accuracy"] if s else None,
        "url": g["url"],
    }


def _blunders(games, tz, limit=20):
    rows = []
    for g in sorted(games, key=lambda g: -g["end_time"]):
        if not g.get("analysis"):
            continue
        own = 0 if g["color"] == "white" else 1
        for e in g["analysis"]["errors"]:
            if e["kind"] == "blunder" and e["ply"] % 2 == own:
                url = g["url"] + f"#{e['ply'] + 1}" if g["source"] == "lichess" else g["url"]
                rows.append({
                    "date": datetime.fromtimestamp(g["end_time"], tz).strftime("%Y-%m-%d"),
                    "move": f"{e['ply'] // 2 + 1}{'.' if own == 0 else '...'} {e['played']}",
                    "best": e["best"],
                    "drop": e["drop"],
                    "opening": g["family"],
                    "time_class": g["time_class"],
                    "fen": e["fen"],
                    "url": url,
                })
        if len(rows) >= limit:
            break
    return rows[:limit]


def insights(view):
    """Plain-language weaknesses/strengths, most important first."""
    out = []
    s = view["summary"]
    if s["games"] < 20:
        return out

    # Colour imbalance.
    w, b = s["by_color"]["white"], s["by_color"]["black"]
    if w["games"] >= 20 and b["games"] >= 20 and abs(w["score"] - b["score"]) >= 8:
        weak = "black" if w["score"] > b["score"] else "white"
        out.append(("weak", f"You score {w['score']:.0f}% with White but {b['score']:.0f}% with Black: "
                            f"your {COLOR_NAMES[weak]} repertoire needs work."))

    # Openings clearly below the colour average.
    for color in ("white", "black"):
        ref = s["by_color"][color]["score"]
        min_games = max(6, s["by_color"][color]["games"] // 30)
        rows = [r for r in view["openings"][color] if r["games"] >= min_games and r["family"] != "Unknown"]
        for r in sorted(rows, key=lambda r: r["score"])[:2]:
            if ref is not None and r["score"] <= ref - 10:
                out.append(("weak", f"As {COLOR_NAMES[color]}, the {r['family']} is not working for you: {r['score']:.0f}% "
                                    f"over {r['games']} games (your average: {ref:.0f}%)."))
        best = sorted(rows, key=lambda r: -r["score"])[:1]
        for r in best:
            if ref is not None and r["score"] >= ref + 10:
                out.append(("strong", f"As {COLOR_NAMES[color]}, the {r['family']} is your weapon: {r['score']:.0f}% "
                                      f"over {r['games']} games."))

    # Phase with the highest blunder rate.
    phases = {p: v for p, v in view["phases"].items() if v["moves"] >= 150 and v["blunder"] is not None}
    if len(phases) >= 2:
        worst = max(phases, key=lambda p: phases[p]["blunder"])
        others = [phases[p]["blunder"] for p in phases if p != worst]
        if phases[worst]["blunder"] > 0 and phases[worst]["blunder"] >= 1.3 * max(others):
            out.append(("weak", f"You blunder most in {PHASE_NAMES[worst]}: "
                                f"{phases[worst]['blunder']:.1f} blunders per 100 moves "
                                f"(accuracy {phases[worst]['accuracy']:.0f}%)."))

    # Time management.
    t = view["time"]
    p, n = t["pressure"], t["normal"]
    if p["moves"] >= 80 and n["blunder"] and p["blunder"] and p["blunder"] >= 1.5 * n["blunder"]:
        out.append(("weak", f"In time trouble (less than 10% of the initial time), your blunder rate is "
                            f"{p['blunder'] / n['blunder']:.1f}× higher ({p['blunder']:.1f} vs {n['blunder']:.1f} per 100 moves)."))
    losses = s["losses"]
    timeouts = t["losses_by"].get("timeout", 0)
    if losses >= 15 and timeouts / losses >= 0.25:
        out.append(("weak", f"{100 * timeouts / losses:.0f}% of your losses are on time: "
                            f"play faster in simple positions."))

    # Converting advantages.
    c = view["conversion"]
    if c["winning_games"] >= 15 and c["thrown"] / c["winning_games"] >= 0.15:
        out.append(("weak", f"You lost {c['thrown']} of the {c['winning_games']} games where you were winning "
                            f"({100 * c['thrown'] / c['winning_games']:.0f}%): work on converting advantages."))
    if c["losing_games"] >= 15 and c["saved"] / c["losing_games"] >= 0.3:
        out.append(("strong", f"You save {100 * c['saved'] / c['losing_games']:.0f}% of your lost positions: good fighting spirit."))

    # Tilt.
    after = view["after_result"]
    if "loss" in after and after["loss"]["games"] >= 20 and after["loss"]["score"] <= s["score"] - 6:
        out.append(("weak", f"After a loss, you only score {after['loss']['score']:.0f}% in the next game "
                            f"(vs {s['score']:.0f}% overall): take a break after losing."))

    # Time of day.
    parts = []
    for lo, hi, label in DAY_PARTS:
        hs = [h for h in view["hours"] if lo <= h["hour"] < hi]
        games = sum(h["games"] for h in hs)
        if games >= 25:
            pts = sum(h["wins"] + 0.5 * h["draws"] for h in hs)
            parts.append((100 * pts / games, games, label))
    if len(parts) >= 2:
        parts.sort()
        (low, ng, lname), (high, _, hname) = parts[0], parts[-1]
        if high - low >= 8:
            out.append(("info", f"You play worse {lname} ({low:.0f}% over {ng} games) than {hname} ({high:.0f}%)."))

    order = {"weak": 0, "info": 1, "strong": 2}
    return [{"level": lvl, "text": txt} for lvl, txt in sorted(out, key=lambda x: order[x[0]])]


def build_view(games, summaries_by_id, tz):
    summaries = [summaries_by_id[g["id"]] for g in games if g["id"] in summaries_by_id]
    by_color = {}
    for color in ("white", "black"):
        gs = [g for g in games if g["color"] == color]
        by_color[color] = {
            **_wdl(gs),
            "accuracy": _mean(summaries_by_id[g["id"]]["accuracy"] for g in gs if g["id"] in summaries_by_id),
        }
    recent = sorted(games, key=lambda g: -g["end_time"])
    view = {
        "summary": {
            **_wdl(games),
            "analysed": len(summaries),
            "accuracy": _mean(s["accuracy"] for s in summaries),
            "by_color": by_color,
            "first": datetime.fromtimestamp(min(g["end_time"] for g in games), tz).strftime("%Y-%m-%d"),
            "last": datetime.fromtimestamp(max(g["end_time"] for g in games), tz).strftime("%Y-%m-%d"),
        },
        "rating": _rating_series(games),
        "monthly": _monthly(games, tz),
        "openings": {c: _openings(games, summaries_by_id, c) for c in ("white", "black")},
        "phases": _phase_stats(summaries),
        "time": _time_stats(games, summaries),
        "opponents": _opponents(games),
        "hours": _hours(games, tz),
        "after_result": _after_result(games),
        "conversion": _conversion(games, summaries_by_id),
        "recent": [_game_row(g, summaries_by_id, tz) for g in recent[:40]],
        "blunders": _blunders(games, tz),
    }
    view["insights"] = insights(view)
    return view


def build_report(games, players, tz_name="UTC"):
    tz = ZoneInfo(tz_name)
    games = [g for g in games if g["time_class"] in TIME_CLASSES]
    summaries_by_id = {}
    for g in games:
        s = summarize_moves(g)
        if s is not None:
            summaries_by_id[g["id"]] = s

    views = {}
    for src in ("all",) + SOURCES:
        for tc in ("all",) + TIME_CLASSES:
            subset = [
                g for g in games
                if (src == "all" or g["source"] == src) and (tc == "all" or g["time_class"] == tc)
            ]
            if subset:
                views[f"{src}-{tc}"] = build_view(subset, summaries_by_id, tz)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "timezone": tz_name,
        "players": players,
        "sources": [s for s in SOURCES if any(g["source"] == s for g in games)],
        "time_classes": [tc for tc in TIME_CLASSES if any(g["time_class"] == tc for g in games)],
        "views": views,
    }
