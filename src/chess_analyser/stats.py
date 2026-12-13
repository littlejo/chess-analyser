"""Aggregate stored games into the JSON consumed by the static site.

Stats are precomputed for every (source, time class, period) filter combination
so the site needs no logic beyond rendering.
"""

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .metrics import classify, iter_moves

PHASES = ("opening", "middlegame", "endgame")
TIME_CLASSES = ("bullet", "blitz", "rapid", "classical", "daily")
SOURCES = ("chesscom", "lichess")
SOURCE_LABELS = {"chesscom": "chess.com", "lichess": "lichess"}
TC_LABELS = {"bullet": "bullet", "blitz": "blitz", "rapid": "rapid", "classical": "classical", "daily": "daily"}
WINNING = 80.0  # win% from which a position counts as "winning"
RECENT_GAMES = 1000  # size of the "recent" period
MIN_FILTER_GAMES = 20  # sources / time classes with fewer games get no filter entry
PROVISIONAL_GAMES = 20  # first rated games of each rating pool, left out of the rating chart
ROLLING_GAMES = 200  # window of the rolling performance curve
NOTABLE_MIN_MOVES = 40  # minimum length (full moves) for the "most accurate game"
MIN_MOVE_GAMES = 30  # games needed before a first move gets a performance comparison
REPERTOIRE_MOVES = 5  # first moves shown individually in the repertoire chart, the rest is "Other"
DAY_PARTS = [(0, 6, "at night"), (6, 12, "in the morning"), (12, 18, "in the afternoon"), (18, 24, "in the evening")]
PHASE_NAMES = {"opening": "the opening", "middlegame": "the middlegame", "endgame": "the endgame"}
COLOR_NAMES = {"white": "White", "black": "Black"}


def _rating_buckets(step=25, edge=150):
    """Opponent rating minus yours: open-ended tails, `step`-wide buckets in between."""
    def fmt(x):
        return "0" if x == 0 else f"{x:+d}"

    buckets = [(None, -edge, f"< -{edge}")]
    for lo in range(-edge, edge, step):
        buckets.append((lo, lo + step, f"{fmt(lo)}..{fmt(lo + step)}"))
    buckets.append((edge, None, f"> +{edge}"))
    return buckets


RATING_BUCKETS = _rating_buckets()


def score(wins, draws, games):
    return round(100 * (wins + 0.5 * draws) / games, 1) if games else None


def _points(g):
    return 1.0 if g["result"] == "win" else 0.5 if g["result"] == "draw" else 0.0


def _wdl(games):
    c = Counter(g["result"] for g in games)
    n = len(games)
    return {"games": n, "wins": c["win"], "draws": c["draw"], "losses": c["loss"], "score": score(c["win"], c["draw"], n)}


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def expected_score(rating, opp_rating):
    return 1 / (1 + 10 ** ((opp_rating - rating) / 400))


def performance_rating(games, min_games=10):
    """Rating R at which the Elo-expected score against these opponents equals the actual score.

    Only rated games count: casual games (e.g. against bots shown at 3000) carry meaningless ratings.
    """
    games = [g for g in games if g.get("opp_rating") and g.get("rated", True)]
    if len(games) < min_games:
        return None
    points = sum(_points(g) for g in games)
    opps = [g["opp_rating"] for g in games]
    lo, hi = min(opps) - 800, max(opps) + 800
    for _ in range(40):
        mid = (lo + hi) / 2
        if sum(expected_score(mid, o) for o in opps) < points:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2)


def performance_se(n):
    """Standard error of a performance rating over n games (score near 50%)."""
    return 347 / math.sqrt(n)


def _rated(games):
    return [g for g in games if g["rated"] and g["rating"] and g["opp_rating"]]


def _pools(games):
    """Rated games grouped by rating pool (source, time class), biggest pool first."""
    pools = defaultdict(list)
    for g in _rated(games):
        pools[(g["source"], g["time_class"])].append(g)
    for gs in pools.values():
        gs.sort(key=lambda g: g["end_time"])
    return sorted(pools.items(), key=lambda kv: -len(kv[1]))


def rolling_performance(games, window=ROLLING_GAMES):
    """Performance over the last `window` games of each pool, one point per day.

    Uses the average-opponent formula (avg + 400·log10(s / (1 − s))), which is
    within a few points of the exact performance when opponents are close in
    rating, as matchmaking ensures.
    """
    out = {}
    for pool, gs in _pools(games):
        if len(gs) < window:
            continue
        points, days = 0.0, {}
        opp_sum = 0
        for i, g in enumerate(gs):
            points += _points(g)
            opp_sum += g["opp_rating"]
            if i >= window:
                old = gs[i - window]
                points -= _points(old)
                opp_sum -= old["opp_rating"]
            if i >= window - 1:
                s = min(0.98, max(0.02, points / window))
                days[g["end_time"] // 86400 * 86400] = round(opp_sum / window + 400 * math.log10(s / (1 - s)))
        out[pool] = sorted(days.items())
    return out


# --- Openings ---------------------------------------------------------------

def clean_opening(name):
    """Drop move sequences chess.com appends to names: 'Pirc Defense...4.f4 Bg7' -> 'Pirc Defense'."""
    if not name:
        return None
    return re.split(r"\.\.\.|\s\d+\.", name)[0].strip(" :,") or None


# chess.com family names that lichess calls differently (keys as built by _family_key).
FAMILY_ALIASES = {
    "indiangame": "indiandefense",
    "queenspawnopening": "queenspawngame",
    "kingspawnopening": "kingspawngame",
}


def _family_key(family):
    """Same key for 'Caro-Kann Defense' / 'Caro Kann Defense', "King's Indian" / 'Kings Indian'."""
    key = re.sub(r"[^a-z0-9]", "", family.lower())
    return FAMILY_ALIASES.get(key, key)


def normalize_openings(games):
    """Return copies of the games with cleaned opening names and one spelling per family.

    chess.com and lichess spell the same family differently; the spelling with
    punctuation (lichess style) wins, then the most common one.
    """
    cleaned = []
    spellings = defaultdict(Counter)
    for g in games:
        opening = clean_opening(g.get("opening"))
        family = opening.split(":")[0].split(",")[0].strip() if opening else "Unknown"
        spellings[_family_key(family)][family] += 1
        cleaned.append((g, opening, family))
    display = {
        key: max(names, key=lambda n: ((("'" in n) + ("-" in n)), names[n]))
        for key, names in spellings.items()
    }
    return [{**g, "opening": opening, "family": display[_family_key(family)]} for g, opening, family in cleaned]


def pre_game_ratings(games):
    """Return copies of the games where `rating` / `opp_rating` are the ratings before the game.

    lichess exports pre-game ratings, chess.com post-game ones. For chess.com the
    player's pre-game rating is the rating after their previous game in the same
    pool, and the opponent's is estimated by undoing the same rating change.
    `rating_after` keeps the post-game rating when it is known.
    """
    out, last = [], {}
    for g in sorted(games, key=lambda g: g["end_time"]):
        if g["source"] != "chesscom" or not g["rated"] or not g["rating"]:
            out.append(g)
            continue
        pool = g["time_class"]
        before = last.get(pool, g["rating"])
        last[pool] = g["rating"]
        delta = g["rating"] - before
        opp = g["opp_rating"] + delta if g["opp_rating"] and abs(delta) < 60 else g["opp_rating"]
        out.append({**g, "rating": before, "opp_rating": opp, "rating_after": g["rating"]})
    return out


def first_move(game, color):
    """SAN of the player's first move ('1.e4', '1...d6'); only pawns and knights can move first."""
    moves = game["moves"].split()
    index = 0 if color == "white" else 1
    if len(moves) <= index:
        return None
    uci = moves[index]
    san = ("N" if uci[:2] in ("b1", "g1", "b8", "g8") else "") + uci[2:4]
    return f"1.{san}" if color == "white" else f"1...{san}"


# --- Per-game summaries -----------------------------------------------------

def summarize_moves(game):
    """Per-game aggregation of the player's own moves (computed once, reused by every view)."""
    if not game.get("analysis"):
        return None
    phase = {p: {"moves": 0, "acc": 0.0, "inaccuracy": 0, "mistake": 0, "blunder": 0} for p in PHASES}
    pressure = {"moves": 0, "acc": 0.0, "mistake": 0, "blunder": 0}
    normal = {"moves": 0, "acc": 0.0, "mistake": 0, "blunder": 0}
    max_win, min_win = 0.0, 100.0
    won_moves = lost_moves = 0  # own moves played from a won (>= 90%) / lost (<= 10%) position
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
            won_moves += wb >= 90
            lost_moves += wb <= 10
    return {
        "phase": phase,
        "pressure": pressure,
        "normal": normal,
        "max_win": max_win,
        "min_win": min_win,
        "won_moves": won_moves,
        "lost_moves": lost_moves,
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


# --- View sections ----------------------------------------------------------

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
            groups[g["family"]].append(g)
    rows = []
    for family, gs in groups.items():
        row = {"family": family, **_wdl(gs)}
        row["accuracy"] = _mean(summaries_by_id[g["id"]]["accuracy"] for g in gs if g["id"] in summaries_by_id)
        variations = Counter(g["opening"] for g in gs if g["opening"])
        row["main_line"] = variations.most_common(1)[0][0] if variations else None
        rows.append(row)
    rows.sort(key=lambda r: -r["games"])
    return rows[:limit]


def _rating_series(games, provisional, rolling):
    series = defaultdict(dict)
    for g in sorted(games, key=lambda g: g["end_time"]):
        if g["rated"] and g["rating"] and g["id"] not in provisional:
            day = g["end_time"] // 86400 * 86400
            series[(g["source"], g["time_class"])][day] = g.get("rating_after", g["rating"])
    first = min(g["end_time"] for g in games) // 86400 * 86400
    last = max(g["end_time"] for g in games)
    return [
        {"source": src, "time_class": tc, "points": sorted(pts.items()),
         # The rolling curve covers the whole pool history; keep the part inside this view's dates.
         "rolling": [(d, r) for d, r in rolling.get((src, tc), []) if first <= d <= last]}
        for (src, tc), pts in sorted(series.items())
        if len(pts) >= 2
    ]


def _extreme_game(g, tz):
    return {
        "id": g["id"],
        "date": datetime.fromtimestamp(g["end_time"], tz).strftime("%Y-%m-%d"),
        "opp_name": g["opp_name"],
        "opp_rating": g["opp_rating"],
        "rating": g["rating"],
        "color": g["color"],
        "termination": g["termination"],
        "opening": g["family"],
        "url": g["url"],
    }


def _extremes(games, tz, provisional):
    """Per rating pool: win against the highest-rated opponent, loss against the lowest-rated one.

    Provisional games are left out: ratings are still settling then.
    """
    rows = []
    for (src, tc), gs in _pools([g for g in games if g["id"] not in provisional]):
        if len(gs) < MIN_FILTER_GAMES:
            continue
        wins = [g for g in gs if g["result"] == "win"]
        losses = [g for g in gs if g["result"] == "loss"]
        rows.append({
            "source": src,
            "time_class": tc,
            "best_win": _extreme_game(max(wins, key=lambda g: (g["opp_rating"], g["end_time"])), tz) if wins else None,
            "worst_loss": _extreme_game(min(losses, key=lambda g: (g["opp_rating"], -g["end_time"])), tz) if losses else None,
        })
    return rows


def _main_pool_moves(games):
    """First-move performance inside the biggest rating pool only (ratings of different pools don't compare)."""
    pools = _pools(games)
    if not pools:
        return None
    (src, tc), gs = pools[0]
    out = {"source": src, "time_class": tc}
    for color in ("white", "black"):
        groups = defaultdict(list)
        for g in gs:
            if g["color"] == color:
                groups[first_move(g, color)].append(g)
        out[color] = sorted(
            ({"move": m, "games": len(v), "performance": performance_rating(v)}
             for m, v in groups.items() if m and len(v) >= MIN_MOVE_GAMES),
            key=lambda r: -r["games"],
        )
    return out


def _switch_analysis(games, color):
    """Detect a first-move switch and measure it inside one rating pool.

    The pool is the one where both moves were played the most. The other
    colour's performance over the same two periods separates the effect of the
    switch from general progress.
    """
    months = defaultdict(Counter)
    for g in games:
        if g["color"] == color and first_move(g, color):
            months[datetime.fromtimestamp(g["end_time"], timezone.utc).strftime("%Y-%m")][first_move(g, color)] += 1
    switch = _repertoire_switch({"months": [{"month": m, "counts": dict(c)} for m, c in sorted(months.items())]})
    if not switch:
        return None
    old, new, month = switch
    result = {"old": old, "new": new, "month": month}
    best = None
    for (src, tc), gs in _pools(games):
        o = [g for g in gs if g["color"] == color and first_move(g, color) == old]
        n = [g for g in gs if g["color"] == color and first_move(g, color) == new]
        k = min(len(o), len(n))
        if k >= MIN_MOVE_GAMES and (best is None or k > best[0]):
            best = (k, src, tc, gs, o, n)
    if best:
        _, src, tc, gs, o, n = best
        other = [g for g in gs if g["color"] != color]

        def during(period):
            return [g for g in other if period[0]["end_time"] <= g["end_time"] <= period[-1]["end_time"]]

        result.update({
            "source": src, "time_class": tc,
            "old_games": len(o), "new_games": len(n),
            "old_perf": performance_rating(o), "new_perf": performance_rating(n),
            "other_old": performance_rating(during(o)), "other_new": performance_rating(during(n)),
        })
    return result


def _notable(games, summaries_by_id, tz, provisional):
    """A handful of remarkable games, each with the reason it was picked."""
    analysed = [g for g in games if g["id"] in summaries_by_id]
    summary = lambda g: summaries_by_id[g["id"]]  # noqa: E731
    plies = lambda g: len(g["moves"].split())  # noqa: E731
    wins = [g for g in analysed if g["result"] == "win"]
    out = []

    def pick(key, title, candidates, sort_key, detail):
        if candidates:
            # Ties go to the most recent game.
            g = max(candidates, key=lambda g: (sort_key(g), g["end_time"]))
            out.append({"key": key, "title": title, "detail": detail(g), "game": _game_row(g, summaries_by_id, tz)})

    pick("accurate", f"Most accurate game ({NOTABLE_MIN_MOVES}+ moves)",
         [g for g in analysed if plies(g) >= 2 * NOTABLE_MIN_MOVES and summary(g)["accuracy"] is not None],
         lambda g: summary(g)["accuracy"], lambda g: f"{summary(g)['accuracy']:.1f}% accuracy")
    # Many games hit the 2% / 98% cap of the win% scale: among them, prefer the longest stretch lost / won.
    pick("comeback", "Biggest comeback", wins,
         lambda g: (-round(summary(g)["min_win"]), summary(g)["lost_moves"]),
         lambda g: f"won from {summary(g)['min_win']:.0f}% win chance, lost for {summary(g)['lost_moves']} moves")
    pick("painful", "Most painful loss", [g for g in analysed if g["result"] == "loss"],
         lambda g: (round(summary(g)["max_win"]), summary(g)["won_moves"]),
         lambda g: f"lost from {summary(g)['max_win']:.0f}% win chance, won for {summary(g)['won_moves']} moves")
    pick("upset", "Biggest upset",
         [g for g in wins if g["rated"] and g["rating"] and g["opp_rating"] and g["id"] not in provisional],
         lambda g: g["opp_rating"] - g["rating"], lambda g: f"beat a player rated {g['opp_rating'] - g['rating']:+d} above you")
    pick("fastest", "Fastest checkmate", [g for g in wins if g["termination"] == "checkmate"],
         lambda g: -plies(g), lambda g: f"mate in {(plies(g) + 1) // 2} moves")
    pick("longest", "Longest game", [g for g in games if g["moves"]],
         plies, lambda g: f"{(plies(g) + 1) // 2} moves")
    return out


def _by_time_class(games, summaries_by_id):
    rows = []
    for tc in TIME_CLASSES:
        gs = [g for g in games if g["time_class"] == tc]
        if len(gs) < MIN_FILTER_GAMES:
            continue
        summaries = [summaries_by_id[g["id"]] for g in gs if g["id"] in summaries_by_id]
        conv = _conversion(gs, summaries_by_id)
        losses = [g for g in gs if g["result"] == "loss"]
        moves = _merge_counts(s["phase"][p] for s in summaries for p in PHASES)
        rows.append({
            "time_class": tc,
            **_wdl(gs),
            "analysed": len(summaries),
            "accuracy": _mean(s["accuracy"] for s in summaries),
            "blunder": _rate(moves, "blunder"),
            "thrown": round(100 * conv["thrown"] / conv["winning_games"], 1) if conv["winning_games"] else None,
            "timeouts": round(100 * sum(g["termination"] == "timeout" for g in losses) / len(losses), 1) if losses else None,
        })
    return rows


def _rating_by_color(games):
    """Current rating and performance rating as White / Black, per rating pool."""
    pools = defaultdict(list)
    for g in games:
        if g["rated"] and g["rating"]:
            pools[(g["source"], g["time_class"])].append(g)
    rows = []
    for (src, tc), gs in sorted(pools.items(), key=lambda kv: -len(kv[1])):
        if len(gs) < MIN_FILTER_GAMES:
            continue
        gs.sort(key=lambda g: g["end_time"])
        row = {"source": src, "time_class": tc, "games": len(gs), "current": gs[-1].get("rating_after", gs[-1]["rating"]),
               "overall": performance_rating(gs)}
        for color in ("white", "black"):
            cg = [g for g in gs if g["color"] == color]
            row[color] = {"games": len(cg), "performance": performance_rating(cg), **_wdl(cg)}
        rows.append(row)
    return rows


def _monthly(games, tz):
    months = defaultdict(list)
    for g in games:
        months[datetime.fromtimestamp(g["end_time"], tz).strftime("%Y-%m")].append(g)
    return [{"month": m, **_wdl(gs)} for m, gs in sorted(months.items())]


def _repertoire(games, tz, color, order):
    """First move per month for one colour; moves outside `order` are grouped as 'Other'."""
    shown = set(order)
    months = defaultdict(lambda: defaultdict(list))
    totals = defaultdict(list)
    for g in games:
        if g["color"] != color:
            continue
        move = first_move(g, color)
        if move is None:
            continue
        label = move if move in shown else "Other"
        months[datetime.fromtimestamp(g["end_time"], tz).strftime("%Y-%m")][label].append(g)
        totals[label].append(g)
    moves = [m for m in order + ["Other"] if m in totals]
    return {
        "moves": moves,
        "months": [
            {"month": m, "counts": {k: len(v) for k, v in by_move.items()},
             "scores": {k: score(sum(g["result"] == "win" for g in v), sum(g["result"] == "draw" for g in v), len(v))
                        for k, v in by_move.items()}}
            for m, by_move in sorted(months.items())
        ],
        "totals": [
            {"move": m, **_wdl(totals[m]), "performance": performance_rating(totals[m]),
             "first": datetime.fromtimestamp(min(g["end_time"] for g in totals[m]), tz).strftime("%Y-%m-%d"),
             "last": datetime.fromtimestamp(max(g["end_time"] for g in totals[m]), tz).strftime("%Y-%m-%d")}
            for m in moves
        ],
    }


def _opponents(games):
    rows = []
    for lo, hi, label in RATING_BUCKETS:
        gs = [
            g for g in games
            if g["rated"] and g["rating"] and g["opp_rating"]
            and (lo is None or g["opp_rating"] - g["rating"] >= lo)
            and (hi is None or g["opp_rating"] - g["rating"] < hi)
        ]
        expected = _mean([100 * expected_score(g["rating"], g["opp_rating"]) for g in gs])
        rows.append({"label": label, **_wdl(gs), "expected": expected})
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
        "id": g["id"],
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


# --- Insights ---------------------------------------------------------------

def _z(score_pct, ref_pct, n):
    """How many standard errors an opening's score sits from the reference score."""
    p = min(0.99, max(0.01, ref_pct / 100))
    return (score_pct - ref_pct) / (100 * math.sqrt(p * (1 - p) / n))


def _pool_name(row):
    return f"{SOURCE_LABELS[row['source']]} {TC_LABELS[row['time_class']]}"


def _repertoire_switch(rep):
    """(old move, new move, month) if the dominant first move changed and stayed changed."""
    dominant = []
    for m in rep["months"]:
        total = sum(m["counts"].values())
        if total < MIN_FILTER_GAMES:
            continue
        move, n = max(m["counts"].items(), key=lambda kv: kv[1])
        if n / total > 0.5 and move != "Other":
            dominant.append((m["month"], move))
    for i in range(len(dominant) - 1, 0, -1):
        (_, prev), (month, cur) = dominant[i - 1], dominant[i]
        if prev != cur:
            # Only report a switch that is still the current choice.
            if all(mv == cur for _, mv in dominant[i:]) and len(dominant) - i >= 2:
                return prev, cur, month
            return None
    return None


def insights(view):
    """Plain-language weaknesses/strengths, most important first."""
    out = []
    s = view["summary"]
    if s["games"] < 20:
        return out

    # Colour imbalance, measured as performance rating in the main rating pool.
    pools = [r for r in view["rating_by_color"] if r["white"]["games"] >= 100 and r["black"]["games"] >= 100]
    if pools:
        r = pools[0]
        w, b = r["white"]["performance"], r["black"]["performance"]
        if w and b and abs(w - b) >= 50:
            weak = "black" if w > b else "white"
            out.append(("weak", f"On {_pool_name(r)} you perform at {w} as White and {b} as Black "
                                f"(current rating {r['current']}): your {COLOR_NAMES[weak]} repertoire costs you points."))

    # Repertoire switch.
    for color in ("white", "black"):
        sw = view["switches"][color]
        if sw:
            text = f"As {COLOR_NAMES[color]} you switched from {sw['old']} to {sw['new']} around {sw['month']}."
            if sw.get("source") and None not in (sw["old_perf"], sw["new_perf"], sw["other_old"], sw["other_new"]):
                delta = sw["new_perf"] - sw["old_perf"]
                other_delta = sw["other_new"] - sw["other_old"]
                gain = delta - other_delta
                verdict = "a gain" if gain > 25 else "a loss" if gain < -25 else "no clear difference"
                other = COLOR_NAMES["black" if color == "white" else "white"]
                text += (f" On {_pool_name(sw)}: {sw['new_perf']} with {sw['new']} ({sw['new_games']} games) vs "
                         f"{sw['old_perf']} with {sw['old']} ({sw['old_games']} games), {delta:+d}. Over the same "
                         f"periods your {other} performance moved {other_delta:+d}, so the switch itself is worth "
                         f"about {gain:+d} points: {verdict}.")
            out.append(("info", text))

    # First moves that perform clearly worse than another one of the same colour (main pool only).
    mp = view["main_pool_moves"]
    for color in ("white", "black") if mp else ():
        total = sum(r["games"] for r in mp[color])
        rows = [r for r in mp[color] if r["performance"] and r["games"] >= 0.1 * total]
        if len(rows) < 2:
            continue
        best = max(rows, key=lambda r: r["performance"])
        worst = min(rows, key=lambda r: r["performance"])
        diff = best["performance"] - worst["performance"]
        se = math.hypot(performance_se(best["games"]), performance_se(worst["games"]))
        if diff >= 40 and diff >= 2 * se:
            out.append(("weak", f"On {_pool_name(mp)}, as {COLOR_NAMES[color]} you perform at {worst['performance']} "
                                f"with {worst['move']} ({worst['games']} games) but {best['performance']} with "
                                f"{best['move']} ({best['games']} games): consider playing {best['move']} more."))

    # Weakest time control, on engine-based measures (scores are always near 50% with matchmaking).
    tcs = [r for r in view["by_time_class"] if r["analysed"] >= 100 and r["accuracy"] is not None]
    if len(tcs) >= 2:
        worst = min(tcs, key=lambda r: r["accuracy"])
        best = max(tcs, key=lambda r: r["accuracy"])
        if best["accuracy"] - worst["accuracy"] >= 2:
            text = (f"{TC_LABELS[worst['time_class']].capitalize()} is your weakest time control: game accuracy "
                    f"{worst['accuracy']:.0f}% vs {best['accuracy']:.0f}% in {TC_LABELS[best['time_class']]}")
            if worst["thrown"] is not None and best["thrown"] is not None and worst["thrown"] >= best["thrown"] + 5:
                text += f", and {worst['thrown']:.0f}% of winning positions thrown vs {best['thrown']:.0f}%"
            out.append(("weak", text + "."))

    # Openings whose score is significantly below/above the rest of that colour's games.
    for color in ("white", "black"):
        c = s["by_color"][color]
        weak_rows, strong_rows = [], []
        for r in view["openings"][color]:
            rest = c["games"] - r["games"]
            if r["games"] < 30 or rest < 30 or r["family"] == "Unknown":
                continue
            rest_points = c["score"] * c["games"] / 100 - r["score"] * r["games"] / 100
            ref = 100 * rest_points / rest
            z = _z(r["score"], ref, r["games"])
            if z <= -2.5 and r["score"] <= ref - 4:
                weak_rows.append((z, r, ref))
            elif z >= 2.5 and r["score"] >= ref + 4:
                strong_rows.append((-z, r, ref))
        for _, r, ref in sorted(weak_rows, key=lambda x: x[0])[:2]:
            out.append(("weak", f"As {COLOR_NAMES[color]}, the {r['family']} is not working for you: {r['score']:.0f}% "
                                f"over {r['games']} games, vs {ref:.0f}% in your other games."))
        for _, r, ref in sorted(strong_rows, key=lambda x: x[0])[:1]:
            out.append(("strong", f"As {COLOR_NAMES[color]}, the {r['family']} is your weapon: {r['score']:.0f}% "
                                  f"over {r['games']} games, vs {ref:.0f}% in your other games."))

    # Phase with the highest blunder rate.
    phases = {p: v for p, v in view["phases"].items() if v["moves"] >= 150 and v["blunder"] is not None}
    if len(phases) >= 2:
        worst = max(phases, key=lambda p: phases[p]["blunder"])
        others = [phases[p]["blunder"] for p in phases if p != worst]
        if phases[worst]["blunder"] > 0 and phases[worst]["blunder"] >= 1.3 * max(others):
            out.append(("weak", f"You blunder most in {PHASE_NAMES[worst]}: "
                                f"{phases[worst]['blunder']:.1f} blunders per 100 moves "
                                f"(move accuracy {phases[worst]['accuracy']:.0f}%)."))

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


# --- Report -----------------------------------------------------------------

def build_view(games, summaries_by_id, tz, ctx):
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
            "sources": sorted({g["source"] for g in games}),
            "accuracy": _mean(s["accuracy"] for s in summaries),
            "by_color": by_color,
            "first": datetime.fromtimestamp(min(g["end_time"] for g in games), tz).strftime("%Y-%m-%d"),
            "last": datetime.fromtimestamp(max(g["end_time"] for g in games), tz).strftime("%Y-%m-%d"),
        },
        "rating": _rating_series(games, ctx["provisional"], ctx["rolling"]),
        "rating_by_color": _rating_by_color(games),
        "extremes": _extremes(games, tz, ctx["provisional"]),
        "notable": _notable(games, summaries_by_id, tz, ctx["provisional"]),
        "main_pool_moves": _main_pool_moves(games),
        "by_time_class": _by_time_class(games, summaries_by_id),
        "monthly": _monthly(games, tz),
        "repertoire": {c: _repertoire(games, tz, c, ctx["move_order"][c]) for c in ("white", "black")},
        "openings": {c: _openings(games, summaries_by_id, c) for c in ("white", "black")},
        "switches": {c: _switch_analysis(games, c) for c in ("white", "black")},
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
    # Games the site can replay: their moves and evaluations are stored once, in report["replays"].
    ctx["replays"].update(n["game"]["id"] for n in view["notable"])
    for row in view["extremes"]:
        ctx["replays"].update(g["id"] for g in (row["best_win"], row["worst_loss"]) if g)
    return view


def _provisional_ids(games):
    """Ids of the first rated games of each rating pool (source, time class)."""
    pools = defaultdict(list)
    for g in games:
        if g["rated"]:
            pools[(g["source"], g["time_class"])].append(g)
    ids = set()
    for gs in pools.values():
        gs.sort(key=lambda g: g["end_time"])
        ids.update(g["id"] for g in gs[:PROVISIONAL_GAMES])
    return ids


def _move_order(games):
    """Most played first moves per colour, in a fixed order shared by every view (stable chart colours)."""
    order = {}
    for color in ("white", "black"):
        counts = Counter(first_move(g, color) for g in games if g["color"] == color)
        counts.pop(None, None)
        order[color] = [m for m, _ in counts.most_common(REPERTOIRE_MOVES)]
    return order


def build_report(games, players, tz_name="UTC", recent_games=RECENT_GAMES):
    tz = ZoneInfo(tz_name)
    games = pre_game_ratings(normalize_openings([g for g in games if g["time_class"] in TIME_CLASSES]))
    summaries_by_id = {}
    for g in games:
        s = summarize_moves(g)
        if s is not None:
            summaries_by_id[g["id"]] = s

    sources = [s for s in SOURCES if sum(g["source"] == s for g in games) >= MIN_FILTER_GAMES]
    time_classes = [tc for tc in TIME_CLASSES if sum(g["time_class"] == tc for g in games) >= MIN_FILTER_GAMES]
    ctx = {"provisional": _provisional_ids(games), "move_order": _move_order(games),
           "rolling": rolling_performance(games), "replays": set()}

    views = {}
    for src in ("all",) + tuple(sources):
        for tc in ("all",) + tuple(time_classes):
            subset = sorted(
                (g for g in games
                 if (src == "all" or g["source"] == src) and (tc == "all" or g["time_class"] == tc)),
                key=lambda g: g["end_time"],
            )
            if not subset:
                continue
            views[f"{src}-{tc}-all"] = build_view(subset, summaries_by_id, tz, ctx)
            # The site falls back to the "all" view when there are no more games than the period holds.
            if len(subset) > recent_games:
                views[f"{src}-{tc}-recent"] = build_view(subset[-recent_games:], summaries_by_id, tz, ctx)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "timezone": tz_name,
        "players": players,
        "recent_games": recent_games,
        "rolling_games": ROLLING_GAMES,
        "sources": sources,
        "time_classes": time_classes,
        "move_order": ctx["move_order"],
        "views": views,
        "replays": {
            g["id"]: {"moves": g["moves"], "evals": g["analysis"]["evals"] if g.get("analysis") else None}
            for g in games if g["id"] in ctx["replays"]
        },
    }
