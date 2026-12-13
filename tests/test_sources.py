import pytest

pytest.importorskip("chess")

from chess_analyser.sources import chesscom, lichess  # noqa: E402

PGN = """[Event "Live Chess"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]
[ECO "C20"]

1. e4 {[%clk 0:02:59.9]} 1... e5 {[%clk 0:02:58.1]} 2. Qh5 {[%clk 0:02:57]} 2... Nc6 {[%clk 0:02:55]}
3. Bc4 {[%clk 0:02:50]} 3... Nf6 {[%clk 0:02:40]} 4. Qxf7# {[%clk 0:02:45]} 1-0
"""


def test_chesscom_normalize():
    raw = {
        "url": "https://www.chess.com/game/live/123",
        "uuid": "abc",
        "pgn": PGN,
        "time_control": "180+2",
        "end_time": 1700000000,
        "rated": True,
        "time_class": "blitz",
        "rules": "chess",
        "eco": "https://www.chess.com/openings/Kings-Pawn-Opening-Wayward-Queen-Attack-2...Nc6-3.Bc4",
        "white": {"username": "Alice", "rating": 1500, "result": "win"},
        "black": {"username": "Bob", "rating": 1450, "result": "checkmated"},
    }
    g = chesscom.normalize(raw, "bob")
    assert g["color"] == "black"
    assert g["result"] == "loss"
    assert g["termination"] == "checkmate"
    assert g["moves"].split()[:2] == ["e2e4", "e7e5"]
    assert g["clocks"][0] == 179.9
    assert (g["base"], g["inc"]) == (180, 2)
    assert g["opening"] == "Kings Pawn Opening: Wayward Queen Attack"
    assert g["family"] == "Kings Pawn Opening"
    assert chesscom.normalize({**raw, "rules": "chess960"}, "bob") is None


def test_lichess_normalize():
    raw = {
        "id": "xyz",
        "rated": True,
        "variant": "standard",
        "speed": "blitz",
        "status": "mate",
        "lastMoveAt": 1700000000123,
        "players": {
            "white": {"user": {"name": "Alice"}, "rating": 1600},
            "black": {"user": {"name": "Bob"}, "rating": 1550},
        },
        "winner": "white",
        "opening": {"eco": "C20", "name": "King's Pawn Game: Wayward Queen Attack"},
        "clock": {"initial": 180, "increment": 2},
        "pgn": PGN,
    }
    g = lichess.normalize(raw, "alice")
    assert g["color"] == "white"
    assert g["result"] == "win"
    assert g["end_time"] == 1700000000
    assert g["family"] == "King's Pawn Game"
    assert g["time_control"] == "180+2"


def test_lichess_server_evals_become_analysis():
    raw = {
        "id": "xyz",
        "rated": True,
        "variant": "standard",
        "speed": "blitz",
        "status": "mate",
        "lastMoveAt": 1700000000123,
        "players": {
            "white": {"user": {"name": "Alice"}, "rating": 1600},
            "black": {"user": {"name": "Bob"}, "rating": 1550},
        },
        "winner": "white",
        "pgn": PGN,
        # 7 plies; lichess omits the final (mate) position.
        "analysis": [
            {"eval": 30}, {"eval": 25}, {"eval": 20}, {"eval": 35}, {"eval": 30},
            {"mate": 1, "best": "g7g6", "judgment": {"name": "Blunder"}},
        ],
    }
    g = lichess.normalize(raw, "bob")
    a = g["analysis"]
    assert a["engine"] == "lichess"
    assert len(a["evals"]) == 8
    assert a["evals"][-1] == 10000
    assert a["evals"][-2] == 9999
    blunder = [e for e in a["errors"] if e["ply"] == 5][0]
    assert blunder["kind"] == "blunder"
    assert blunder["played"] == "Nf6"
    assert blunder["best"] == "g6"


def test_lichess_misaligned_evals_are_ignored():
    raw = {
        "id": "xyz", "variant": "standard", "status": "mate", "lastMoveAt": 1700000000123, "winner": "white",
        "players": {"white": {"user": {"name": "Alice"}}, "black": {"user": {"name": "Bob"}}},
        "pgn": PGN, "analysis": [{"eval": 30}],
    }
    assert lichess.normalize(raw, "bob")["analysis"] is None


def test_chesscom_opening_url_with_black_move_suffix():
    assert chesscom.opening_from_url("https://www.chess.com/openings/Pirc-Defense...4.f4-Bg7") == "Pirc Defense"
