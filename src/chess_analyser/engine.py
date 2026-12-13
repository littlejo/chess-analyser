"""Stockfish analysis of stored games."""

import os
import shutil
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

import chess
import chess.engine

from .metrics import MATE_SCORE, classify, game_accuracy, win_percent

INITIAL_CP = 15  # lichess' assumed evaluation of the starting position


def find_stockfish(explicit=None):
    for candidate in (explicit, os.environ.get("STOCKFISH_PATH"), shutil.which("stockfish"), "/usr/games/stockfish"):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def detect_phases(board_states):
    """Return (middlegame_start_ply, endgame_start_ply), each None if never reached.

    Simplified version of lichess' Divider: the middlegame starts when few minor/major
    pieces are left, back ranks are cleared or move 12 is reached; the endgame
    starts when at most 6 minor/major pieces remain.
    """
    mid = end = None
    for ply, board in enumerate(board_states):
        pieces = chess.popcount(board.occupied & ~board.pawns & ~board.kings)
        if end is None and pieces <= 6:
            end = ply
            if mid is None:
                mid = ply
            break
        if mid is None:
            white_back = chess.popcount(board.occupied_co[chess.WHITE] & chess.BB_RANK_1)
            black_back = chess.popcount(board.occupied_co[chess.BLACK] & chess.BB_RANK_8)
            if pieces <= 10 or white_back < 4 or black_back < 4 or ply >= 24:
                mid = ply
    return mid, end


def _terminal_score(board):
    if board.is_checkmate():
        return -MATE_SCORE if board.turn == chess.WHITE else MATE_SCORE
    return 0


def replay(moves):
    """Boards before each ply, plus the final position (len == plies + 1)."""
    board = chess.Board()
    boards = [board.copy(stack=False)]
    for uci in moves.split():
        board.push_uci(uci)
        boards.append(board.copy(stack=False))
    return boards


def build_analysis(game, boards, evals, best, engine):
    """`evals[i]`/`best[i]`: evaluation and best move (chess.Move or None) of the position before ply i."""
    played_moves = game["moves"].split()
    # Keep the best move only for mistakes and blunders (both colours).
    errors = []
    for ply in range(len(boards) - 1):
        before, after = win_percent(evals[ply]), win_percent(evals[ply + 1])
        if ply % 2 == 1:
            before, after = 100 - before, 100 - after
        kind = classify(before - after)
        if kind in ("mistake", "blunder"):
            pos = boards[ply]
            suggestion = best[ply]
            errors.append({
                "ply": ply,
                "kind": kind,
                "drop": round(before - after, 1),
                "played": pos.san(chess.Move.from_uci(played_moves[ply])),
                "best": pos.san(suggestion) if suggestion and pos.is_legal(suggestion) else None,
                "fen": pos.fen(),
            })

    return {
        "engine": engine,
        "evals": evals,
        "phases": list(detect_phases(boards)),
        "accuracy": game_accuracy(evals),
        "errors": errors,
    }


def analyse_game(engine, game, limit, engine_label):
    boards = replay(game["moves"])
    evals, best = [], []
    for pos in boards:
        if pos.is_game_over():
            evals.append(_terminal_score(pos))
            best.append(None)
            continue
        info = engine.analyse(pos, limit)
        evals.append(info["score"].white().score(mate_score=MATE_SCORE))
        pv = info.get("pv")
        best.append(pv[0] if pv else None)
    return build_analysis(game, boards, evals, best, engine_label)


def analysis_from_lichess(game, entries):
    """Build an analysis from the server-side evals lichess exports with `evals=true`.

    `entries[i]` is the evaluation after ply i ({"eval": cp} or {"mate": n}, White's
    point of view), with "best" (UCI) on judged moves. Returns None if the data
    doesn't line up with the moves, in which case Stockfish analyses the game later.
    """
    boards = replay(game["moves"])
    plies = len(boards) - 1
    if len(entries) not in (plies, plies - 1):
        return None
    evals = [INITIAL_CP]  # lichess does not evaluate the starting position
    best = []
    for entry in entries:
        if "eval" in entry:
            evals.append(entry["eval"])
        elif "mate" in entry:
            mate = entry["mate"]
            evals.append(MATE_SCORE - mate if mate > 0 else -MATE_SCORE - mate)
        else:
            return None
        best.append(chess.Move.from_uci(entry["best"]) if entry.get("best") else None)
    if len(evals) == plies:
        # The final position is usually omitted when the game ends in mate.
        evals.append(_terminal_score(boards[-1]) if boards[-1].is_game_over() else evals[-1])
    best += [None] * (len(boards) - len(best))
    return build_analysis(game, boards, evals, best, "lichess")


def in_shard(game_id, shard):
    """`shard` is (index, count); games are spread by a stable hash of their id."""
    index, count = shard
    return zlib.crc32(game_id.encode()) % count == index


def pending_games(store, shard=None):
    games = (g for g in store.games.values() if g.get("analysis") is None)
    if shard:
        games = (g for g in games if in_shard(g["id"], shard))
    return sorted(games, key=lambda g: g["end_time"], reverse=True)


def analyse_pending(store, stockfish_path, depth=14, workers=None, max_minutes=None, max_games=None,
                    shard=None, log=print):
    """Analyse not-yet-analysed games, newest first, within the given budget.

    Returns the games analysed. Each worker owns one single-threaded engine:
    for shallow searches, parallel games beat a multi-threaded engine.
    """
    pending = pending_games(store, shard)
    if max_games is not None:
        pending = pending[:max_games]
    if not pending:
        return []

    workers = workers or os.cpu_count() or 1
    deadline = time.monotonic() + max_minutes * 60 if max_minutes else None
    limit = chess.engine.Limit(depth=depth)
    local = threading.local()
    engines = []
    lock = threading.Lock()

    def get_engine():
        if not hasattr(local, "engine"):
            local.engine = chess.engine.SimpleEngine.popen_uci(stockfish_path)
            local.engine.configure({"Threads": 1, "Hash": 64})
            with lock:
                engines.append(local.engine)
        return local.engine

    def work(game):
        if deadline and time.monotonic() > deadline:
            return game, None
        engine = get_engine()
        label = f"{engine.id.get('name', 'Stockfish')} d{depth}"
        try:
            return game, analyse_game(engine, game, limit, label)
        except (ValueError, chess.engine.EngineError) as exc:
            log(f"  {game['id']} skipped: {exc}")
            return game, None

    done = []
    log(f"Analysing {len(pending)} game(s) with {workers} worker(s), depth {depth}...")
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(work, g) for g in pending]
            for future in as_completed(futures):
                game, analysis = future.result()
                if analysis is None:
                    continue
                game["analysis"] = analysis
                done.append(game)
                if len(done) % 25 == 0:
                    log(f"  {len(done)}/{len(pending)} games analysed")
    finally:
        for engine in engines:
            engine.quit()
    if len(done) < len(pending):
        log(f"Time budget reached: {len(pending) - len(done)} game(s) left to analyse.")
    return done
