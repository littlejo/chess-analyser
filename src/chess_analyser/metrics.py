"""Win%, accuracy and move classification, following lichess' published formulas.

See https://lichess.org/page/accuracy. Evaluations are centipawns from White's
point of view; mates are stored as +/-MATE_SCORE (minus distance).
"""

import math
import statistics

MATE_SCORE = 10000

# Thresholds on the mover's win% drop (lichess: 0.1/0.2/0.3 winning chances = 5/10/15 win%).
INACCURACY, MISTAKE, BLUNDER = 5.0, 10.0, 15.0


def win_percent(cp):
    cp = max(-1000, min(1000, cp))
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def move_accuracy(win_before, win_after):
    """Both arguments from the mover's point of view."""
    if win_after >= win_before:
        return 100.0
    raw = 103.1668100711649 * math.exp(-0.04354415386753951 * (win_before - win_after)) - 3.166924740191411
    return max(0.0, min(100.0, raw + 1))


def classify(drop):
    if drop >= BLUNDER:
        return "blunder"
    if drop >= MISTAKE:
        return "mistake"
    if drop >= INACCURACY:
        return "inaccuracy"
    return None


def _harmonic_mean(xs):
    if not xs or any(x <= 0 for x in xs):
        return 0.0
    return len(xs) / sum(1 / x for x in xs)


def game_accuracy(evals):
    """Lichess game accuracy for each colour: mean of a volatility-weighted mean and a harmonic mean.

    `evals[i]` is the evaluation of the position before ply i; len(evals) == plies + 1.
    Returns {"white": float|None, "black": float|None}.
    """
    wins = [win_percent(e) for e in evals]
    n_moves = len(wins) - 1
    if n_moves < 1:
        return {"white": None, "black": None}
    window = max(2, min(8, n_moves // 10))
    windows = [wins[:window]] * max(0, min(window, len(wins)) - 2)
    windows += [wins[i : i + window] for i in range(len(wins) - window + 1)]
    weights = [max(0.5, min(12.0, statistics.pstdev(w))) for w in windows]

    per_color = {"white": [], "black": []}
    for ply in range(n_moves):
        before, after = wins[ply], wins[ply + 1]
        if ply % 2 == 0:
            acc, color = move_accuracy(before, after), "white"
        else:
            acc, color = move_accuracy(100 - before, 100 - after), "black"
        per_color[color].append((acc, weights[ply]))

    result = {}
    for color, items in per_color.items():
        if not items:
            result[color] = None
            continue
        accs = [a for a, _ in items]
        weighted = sum(a * w for a, w in items) / sum(w for _, w in items)
        result[color] = round((weighted + _harmonic_mean(accs)) / 2, 1)
    return result


def iter_moves(game):
    """Yield per-ply facts for an analysed game:
    (ply, mover_color, phase, win_before, win_after, accuracy, clock_before).

    Win% values are from the mover's point of view. `clock_before` is the
    mover's remaining time before playing, or None.
    """
    analysis = game["analysis"]
    evals = analysis["evals"]
    mid, end = analysis["phases"]
    clocks = game.get("clocks")
    base = game.get("base")
    for ply in range(len(evals) - 1):
        color = "white" if ply % 2 == 0 else "black"
        wb, wa = win_percent(evals[ply]), win_percent(evals[ply + 1])
        if color == "black":
            wb, wa = 100 - wb, 100 - wa
        if end is not None and ply >= end:
            phase = "endgame"
        elif mid is not None and ply >= mid:
            phase = "middlegame"
        else:
            phase = "opening"
        clock_before = None
        if clocks and ply < len(clocks):
            clock_before = clocks[ply - 2] if ply >= 2 else base
        yield ply, color, phase, wb, wa, move_accuracy(wb, wa), clock_before
