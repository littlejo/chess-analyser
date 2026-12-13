"""Importer for the lichess API (https://lichess.org/api#tag/Games/operation/apiGamesUser)."""

import json
import os

from ..engine import analysis_from_lichess
from ..pgn import parse_pgn
from . import get_with_retry, opening_family

GAMES_URL = "https://lichess.org/api/games/user/{user}"

SPEEDS = {
    "ultraBullet": "bullet",
    "bullet": "bullet",
    "blitz": "blitz",
    "rapid": "rapid",
    "classical": "classical",
    "correspondence": "daily",
}
TERMINATIONS = {
    "mate": "checkmate",
    "resign": "resign",
    "outoftime": "timeout",
    "timeout": "abandoned",
    "draw": "draw",
    "stalemate": "draw",
}
SKIPPED_STATUSES = {"created", "started", "aborted", "noStart", "unknownFinish"}


def normalize(raw, username):
    if raw.get("variant") != "standard" or raw.get("status") in SKIPPED_STATUSES or "pgn" not in raw:
        return None
    user = username.lower()
    players = raw["players"]
    names = {c: players[c].get("user", {}).get("name", "") for c in ("white", "black")}
    if names["white"].lower() == user:
        color, other = "white", "black"
    elif names["black"].lower() == user:
        color, other = "black", "white"
    else:
        return None

    parsed = parse_pgn(raw["pgn"])
    if parsed is None:
        return None
    headers, moves, clocks = parsed

    winner = raw.get("winner")
    if winner is None:
        result = "draw"
    else:
        result = "win" if winner == color else "loss"
    termination = TERMINATIONS.get(raw.get("status"), "other")

    clock = raw.get("clock")
    base = clock["initial"] if clock else None
    inc = clock["increment"] if clock else None
    opening = raw.get("opening", {})
    opp = players[other]
    opp_name = names[other] or f"Stockfish level {opp.get('aiLevel', '?')}"

    game = {
        "id": f"lichess:{raw['id']}",
        "source": "lichess",
        "url": f"https://lichess.org/{raw['id']}" + ("/black" if color == "black" else ""),
        "end_time": raw["lastMoveAt"] // 1000,
        "time_class": SPEEDS.get(raw.get("speed"), "unknown"),
        "time_control": f"{base}+{inc}" if clock else "-",
        "base": base,
        "inc": inc,
        "rated": bool(raw.get("rated")),
        "color": color,
        "rating": players[color].get("rating"),
        "opp_name": opp_name,
        "opp_rating": opp.get("rating"),
        "result": result,
        "termination": termination,
        "eco": opening.get("eco") or headers.get("ECO"),
        "opening": opening.get("name") or headers.get("Opening"),
        "family": opening_family(opening.get("name") or headers.get("Opening")),
        "moves": moves,
        "clocks": clocks,
        "analysis": None,
    }
    # Games already analysed on lichess come with server evals: no need to run Stockfish again.
    if raw.get("analysis"):
        game["analysis"] = analysis_from_lichess(game, raw["analysis"])
    return game


def fetch_games(session, username, since=None):
    """Yield normalized games. `since` (unix seconds) only fetches games created after it."""
    params = {"pgnInJson": "true", "clocks": "true", "opening": "true", "evals": "true"}
    if since:
        params["since"] = int(since * 1000)
    headers = {"Accept": "application/x-ndjson"}
    token = os.environ.get("LICHESS_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = get_with_retry(session, GAMES_URL.format(user=username), params=params, headers=headers, stream=True)
    for line in resp.iter_lines():
        if not line:
            continue
        game = normalize(json.loads(line), username)
        if game is not None:
            yield game
