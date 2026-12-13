"""Fake but internally consistent games, to work on the site without real data or Stockfish.

    chess-analyser demo --out site
"""

import random

from .metrics import classify, game_accuracy, win_percent

START = 1_700_000_000  # Nov 2023
DAY = 86400

# (source, time class, base seconds, increment, games, rating start, rating end)
POOLS = [
    ("chesscom", "blitz", 180, 2, 520, 1180, 1430),
    ("chesscom", "rapid", 600, 0, 260, 1290, 1480),
    ("chesscom", "bullet", 60, 0, 160, 1050, 1120),
    ("lichess", "blitz", 180, 0, 560, 1520, 1690),
    ("lichess", "rapid", 600, 5, 300, 1600, 1720),
    ("lichess", "classical", 1800, 20, 60, 1650, 1700),
]
# Opening family -> how well it suits the player (added to their error rate: < 1 is good).
OPENINGS = {
    "white": {"Italian Game": 0.8, "London System": 0.75, "Ruy Lopez": 1.1, "Queen's Gambit": 1.0,
              "Vienna Game": 0.9, "Scotch Game": 1.3},
    "black": {"Sicilian Defense": 1.45, "Caro-Kann Defense": 0.75, "French Defense": 1.1,
              "Scandinavian Defense": 1.0, "King's Indian Defense": 1.2, "Queen's Gambit Declined": 0.9},
}
VARIATIONS = ["Main Line", "Exchange Variation", "Classical Variation", "Modern Variation"]
OPPONENTS = ["Kasparov_fan", "pawnstorm", "NimzoLarsen", "zugzwang42", "TalWasRight", "rookie_rook",
             "BishopPair", "endgame_enjoyer", "f7_hunter", "QueenTrap", "knightmare", "Fianchetto"]
SAN = ["Qxd5", "Nf3", "Bxh7+", "Rd1", "exd5", "Nd4", "Qh5", "Rxe8+", "Kg2", "b4", "Bc4", "Nxe5", "Rc7", "h3"]


def _player_move(rng, phase, pressure, factor):
    """Win% the player loses with one move."""
    blunder = 0.012 * factor * {"opening": 0.5, "middlegame": 1.0, "endgame": 1.6}[phase] * (2.6 if pressure else 1)
    r = rng.random()
    if r < blunder:
        return rng.uniform(16, 45)
    if r < blunder * 3:
        return rng.uniform(10, 15)
    if r < blunder * 7:
        return rng.uniform(5, 10)
    return rng.uniform(0, 3.5)


def _cp_from_win(w):
    import math
    w = min(99.0, max(1.0, w))
    return round(-math.log(100 / w - 1) / 0.00368208)


def _make_game(rng, i, source, tc, base, inc, t, rating, tilt):
    color = "white" if rng.random() < 0.5 else "black"
    # The demo player switches from 1.c4 to 1.e4 halfway through.
    white_move = ("e2e4" if t > START + 365 * DAY else "c2c4") if rng.random() < 0.9 else rng.choice(["d2d4", "g1f3"])
    black_move = rng.choice(["d7d6", "d7d6", "d7d6", "g7g6", "c7c5"])
    family = rng.choice(list(OPENINGS[color]))
    opp_rating = rating + round(rng.gauss(0, 110))
    hour = int(rng.choice([8, 12, 13, 18, 19, 20, 21, 21, 22, 22, 23, 0, 1]) + rng.random())
    end_time = t - t % DAY + hour * 3600 + rng.randint(0, 3599) - 3600  # local evening ~ UTC+1
    night = hour in (0, 1, 2)
    factor = OPENINGS[color][family] * (1.35 if night else 1) * (1.3 if tilt else 1)
    opp_factor = 1.0 + (rating - opp_rating) / 400

    plies = rng.randint(36, 120)
    mid, end = rng.randint(14, 24), rng.randint(50, 90)
    me = 0 if color == "white" else 1
    win_white = win_percent(20)
    evals, clocks = [20], []
    remaining = {0: float(base), 1: float(base)}
    for ply in range(plies):
        phase = "endgame" if ply >= end else "middlegame" if ply >= mid else "opening"
        mover = ply % 2
        spend = rng.expovariate(1 / (base / 45))
        remaining[mover] = max(0.5, remaining[mover] - spend + inc)
        clocks.append(round(remaining[mover], 1))
        pressure = remaining[mover] < 0.1 * base
        loss = _player_move(rng, phase, pressure, factor if mover == me else max(0.5, opp_factor))
        win_mover = (win_white if mover == 0 else 100 - win_white) - loss
        win_white = win_mover if mover == 0 else 100 - win_mover
        evals.append(_cp_from_win(win_white))

    final = win_white if color == "white" else 100 - win_white
    if final > 70:
        result = "win"
    elif final < 30:
        result = "loss"
    else:
        result = rng.choice(["draw", "win", "loss"])
    low_clock = remaining[me] < 0.05 * base
    termination = ("timeout" if low_clock and result == "loss" else
                   "draw" if result == "draw" else rng.choice(["resign", "resign", "checkmate"]))

    accuracy = game_accuracy(evals)
    errors = []
    for ply in range(plies):
        wb, wa = win_percent(evals[ply]), win_percent(evals[ply + 1])
        if ply % 2:
            wb, wa = 100 - wb, 100 - wa
        kind = classify(wb - wa)
        if kind in ("mistake", "blunder"):
            errors.append({"ply": ply, "kind": kind, "drop": round(wb - wa, 1), "played": rng.choice(SAN),
                           "best": rng.choice(SAN), "fen": ""})

    opening = f"{family}: {rng.choice(VARIATIONS)}"
    gid = f"demo{i:05d}"
    return {
        "id": f"{source}:{gid}",
        "source": source,
        "url": "https://lichess.org/" if source == "lichess" else "https://www.chess.com/",
        "end_time": end_time,
        "time_class": tc,
        "time_control": f"{base}+{inc}" if inc else str(base),
        "base": base,
        "inc": inc,
        "rated": True,
        "color": color,
        "rating": round(rating),
        "opp_name": rng.choice(OPPONENTS),
        "opp_rating": opp_rating,
        "result": result,
        "termination": termination,
        "eco": None,
        "opening": opening,
        "family": family,
        "moves": f"{white_move} {black_move}",
        "clocks": clocks,
        "analysis": {"engine": "demo", "evals": evals, "phases": [mid, end if end < plies else None],
                     "accuracy": accuracy, "errors": errors},
    }


def demo_games(seed=7, days=730):
    rng = random.Random(seed)
    games, i = [], 0
    for source, tc, base, inc, n, r0, r1 in POOLS:
        times = sorted(START + rng.randint(0, days * DAY) for _ in range(n))
        last = None
        for k, t in enumerate(times):
            rating = r0 + (r1 - r0) * k / n + rng.gauss(0, 25)
            tilt = last is not None and last["result"] == "loss" and t - last["end_time"] < 3600
            last = _make_game(rng, i, source, tc, base, inc, t, rating, tilt)
            games.append(last)
            i += 1
    # The oldest games are not analysed yet, like a real backlog.
    games.sort(key=lambda g: g["end_time"])
    for g in games[: len(games) // 8]:
        g["analysis"] = None
    return games
