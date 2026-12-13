"""Importer for the chess.com public API (https://www.chess.com/news/view/published-data-api)."""

import re
from datetime import datetime, timezone

from ..pgn import parse_pgn, parse_time_control
from . import get_with_retry, opening_family

ARCHIVES_URL = "https://api.chess.com/pub/player/{user}/games/archives"

DRAW_CODES = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}
TERMINATIONS = {
    "checkmated": "checkmate",
    "resigned": "resign",
    "timeout": "timeout",
    "abandoned": "abandoned",
}
FAMILY_WORDS = {"Opening", "Defense", "Game", "Gambit", "Attack", "System"}


def opening_from_url(eco_url):
    """'.../openings/Sicilian-Defense-Old-Sicilian-Variation-2.Nc3' -> 'Sicilian Defense: Old Sicilian Variation'."""
    if not eco_url:
        return None
    slug = eco_url.rstrip("/").rsplit("/", 1)[-1]
    # Drop the move sequence: '...-2.Nc3' or 'Pirc-Defense...4.f4-Bg7'.
    slug = re.split(r"\.\.\.|-\d+\.", slug)[0]
    words = [w for w in slug.split("-") if w]
    # Put a colon after the family name so it groups like lichess names do.
    for i, word in enumerate(words):
        if word in FAMILY_WORDS and i < len(words) - 1:
            return " ".join(words[: i + 1]) + ": " + " ".join(words[i + 1 :])
    return " ".join(words) or None


def normalize(raw, username):
    if raw.get("rules") != "chess" or "pgn" not in raw:
        return None
    user = username.lower()
    if raw["white"]["username"].lower() == user:
        color, other = "white", "black"
    elif raw["black"]["username"].lower() == user:
        color, other = "black", "white"
    else:
        return None
    me, opp = raw[color], raw[other]

    parsed = parse_pgn(raw["pgn"])
    if parsed is None:
        return None
    headers, moves, clocks = parsed

    if me["result"] == "win":
        result = "win"
        termination = TERMINATIONS.get(opp["result"], "other")
    elif me["result"] in DRAW_CODES:
        result = "draw"
        termination = "draw"
    else:
        result = "loss"
        termination = TERMINATIONS.get(me["result"], "other")

    tc = raw.get("time_control", "")
    base, inc = parse_time_control(tc)
    opening = opening_from_url(raw.get("eco") or headers.get("ECOUrl"))
    game_id = raw.get("uuid") or raw["url"].rsplit("/", 1)[-1]

    return {
        "id": f"chesscom:{game_id}",
        "source": "chesscom",
        "url": raw["url"],
        "end_time": raw["end_time"],
        "time_class": raw.get("time_class", "unknown"),
        "time_control": tc,
        "base": base,
        "inc": inc,
        "rated": bool(raw.get("rated")),
        "color": color,
        "rating": me.get("rating"),
        "opp_name": opp["username"],
        "opp_rating": opp.get("rating"),
        "result": result,
        "termination": termination,
        "eco": headers.get("ECO"),
        "opening": opening,
        "family": opening_family(opening),
        "moves": moves,
        "clocks": clocks,
        "analysis": None,
    }


def fetch_games(session, username, since=None):
    """Yield normalized games. `since` (unix seconds) skips monthly archives older than its month."""
    archives = get_with_retry(session, ARCHIVES_URL.format(user=username.lower())).json()["archives"]
    since_month = None
    if since:
        d = datetime.fromtimestamp(since, tz=timezone.utc)
        since_month = (d.year, d.month)
    for url in archives:
        year, month = (int(x) for x in url.rstrip("/").rsplit("/", 2)[-2:])
        if since_month and (year, month) < since_month:
            continue
        for raw in get_with_retry(session, url).json().get("games", []):
            game = normalize(raw, username)
            if game is not None:
                yield game
