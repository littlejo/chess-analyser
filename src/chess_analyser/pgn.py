"""PGN parsing helpers shared by the chess.com and lichess importers."""

import io

import chess
import chess.pgn


def parse_pgn(pgn_text):
    """Return (headers, uci_moves, clocks) or None if the game is unusable.

    `clocks[i]` is the clock of the player who made move i, right after it
    (seconds), or None when the PGN carries no %clk comments.
    """
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        return None
    headers = dict(game.headers)
    fen = headers.get("FEN")
    if fen and fen != chess.STARTING_FEN:
        return None

    moves, clocks = [], []
    for node in game.mainline():
        moves.append(node.move.uci())
        clk = node.clock()
        clocks.append(None if clk is None else round(clk, 1))

    if not moves:
        return None
    if all(c is None for c in clocks):
        clocks = None
    return headers, " ".join(moves), clocks


def parse_time_control(tc):
    """'180+2' -> (180, 2); '600' -> (600, 0); daily ('1/86400') or '-' -> (None, None)."""
    if not tc or tc == "-" or "/" in tc:
        return None, None
    base, _, inc = tc.partition("+")
    try:
        return int(base), int(inc or 0)
    except ValueError:
        return None, None
