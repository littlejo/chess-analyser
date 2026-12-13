import random

from chess_analyser.stats import build_report


def make_game(i, rng):
    color = "white" if i % 2 else "black"
    n = 60
    evals = [20]
    for _ in range(n):
        evals.append(evals[-1] + rng.choice([-30, -10, 0, 10, 30, -400 if rng.random() < 0.03 else 5]))
    return {
        "id": f"lichess:{i}",
        "source": "lichess" if i % 3 else "chesscom",
        "url": f"https://lichess.org/{i}",
        "end_time": 1_700_000_000 + i * 1800,
        "time_class": "blitz" if i % 4 else "rapid",
        "time_control": "180+2",
        "base": 180,
        "inc": 2,
        "rated": True,
        "color": color,
        "rating": 1500 + i,
        "opp_name": f"opp{i}",
        "opp_rating": 1500 + rng.randint(-300, 300),
        "result": rng.choice(["win", "loss", "draw", "win", "loss"]),
        "termination": rng.choice(["resign", "timeout", "checkmate"]),
        "eco": "B20",
        "opening": "Sicilian Defense: Najdorf Variation" if i % 5 else "French Defense: Winawer",
        "family": "Sicilian Defense" if i % 5 else "French Defense",
        "moves": "e2e4 " * n,
        "clocks": [max(1.0, 180 - k * 3) for k in range(n)],
        "analysis": {
            "evals": evals,
            "phases": [20, 45],
            "accuracy": {"white": 80.0, "black": 75.0},
            "errors": [{"ply": 31 - (color == "white"), "kind": "blunder", "drop": 30.0,
                        "played": "Qh5", "best": "Nf3", "fen": "8/8/8/8/8/8/8/8 w - - 0 1"}],
        } if i % 7 else None,
    }


def test_build_report_views_and_shapes():
    rng = random.Random(1)
    games = [make_game(i, rng) for i in range(300)]
    report = build_report(games, {"lichess": "me"}, tz_name="Europe/Paris")

    assert "all-all" in report["views"]
    assert "lichess-blitz" in report["views"]
    assert "chesscom-daily" not in report["views"]
    assert report["sources"] == ["chesscom", "lichess"]

    v = report["views"]["all-all"]
    s = v["summary"]
    assert s["games"] == 300
    assert s["wins"] + s["draws"] + s["losses"] == 300
    assert 0 < s["analysed"] < 300
    assert {r["family"] for r in v["openings"]["white"]} == {"Sicilian Defense", "French Defense"}
    assert sum(p["moves"] for p in v["phases"].values()) > 0
    assert len(v["hours"]) == 24
    assert len(v["recent"]) == 40
    assert v["blunders"] and all(b["drop"] == 30.0 for b in v["blunders"])
    assert all(i["level"] in ("weak", "strong", "info") for i in v["insights"])


def test_empty_report():
    report = build_report([], {}, tz_name="UTC")
    assert report["views"] == {}


def test_no_phase_insight_without_blunders():
    rng = random.Random(1)
    games = [make_game(i, rng) for i in range(300)]
    for g in games:
        if g["analysis"]:
            g["analysis"]["evals"] = [20] * len(g["analysis"]["evals"])
    v = build_report(games, {}, tz_name="UTC")["views"]["all-all"]
    assert not any("blunder most" in i["text"] for i in v["insights"])
