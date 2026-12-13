import random

from zoneinfo import ZoneInfo

from chess_analyser.stats import (
    _extremes, _switch_analysis, build_report, clean_opening, first_move, normalize_openings, performance_rating,
    pre_game_ratings, rolling_performance,
)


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

    assert "all-all-all" in report["views"]
    assert "lichess-blitz-all" in report["views"]
    assert "chesscom-daily-all" not in report["views"]
    assert report["sources"] == ["chesscom", "lichess"]

    v = report["views"]["all-all-all"]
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
    v = build_report(games, {}, tz_name="UTC")["views"]["all-all-all"]
    assert not any("blunder most" in i["text"] for i in v["insights"])


def test_recent_period_view():
    rng = random.Random(1)
    games = [make_game(i, rng) for i in range(300)]
    report = build_report(games, {}, tz_name="UTC", recent_games=100)
    assert report["views"]["all-all-recent"]["summary"]["games"] == 100
    # Fewer games than the period: no separate view, the site falls back to "all".
    assert report["views"]["chesscom-rapid-all"]["summary"]["games"] < 100
    assert "chesscom-rapid-recent" not in report["views"]


def test_opening_names_are_merged_and_cleaned():
    games = [
        {"opening": "Caro-Kann Defense: Advance Variation"},
        {"opening": "Caro Kann Defense: Advance Variation"},
        {"opening": "Kings Indian Defense"},
        {"opening": "King's Indian Defense: Normal Variation"},
        {"opening": "Pirc Defense...4.f4 Bg7"},
        {"opening": None},
    ]
    out = normalize_openings(games)
    assert [g["family"] for g in out] == [
        "Caro-Kann Defense", "Caro-Kann Defense", "King's Indian Defense", "King's Indian Defense", "Pirc Defense", "Unknown",
    ]
    assert out[4]["opening"] == "Pirc Defense"
    assert clean_opening("Reti Opening: Nimzo Larsen Variation...4.e3 O O") == "Reti Opening: Nimzo Larsen Variation"


def test_performance_rating():
    even = [{"opp_rating": 1500, "result": r} for r in ["win", "loss"] * 10]
    assert performance_rating(even) == 1500
    strong = [{"opp_rating": 1500, "result": r} for r in ["win", "win", "win", "loss"] * 5]
    assert 1680 <= performance_rating(strong) <= 1720  # 75% -> about +191
    assert performance_rating(even[:4]) is None


def test_first_move_san():
    g = {"moves": "c2c4 g8f6 b1c3"}
    assert first_move(g, "white") == "1.c4"
    assert first_move(g, "black") == "1...Nf6"
    assert first_move({"moves": "e2e4"}, "black") is None


def test_repertoire_switch_is_reported():
    rng = random.Random(3)
    games = [make_game(i, rng) for i in range(600)]
    for i, g in enumerate(games):
        g["end_time"] = 1_700_000_000 + i * 43200  # two games a day over ~10 months
        g["moves"] = f"{'e2e4' if i >= 300 else 'c2c4'} d7d6"
    v = build_report(games, {}, tz_name="UTC")["views"]["all-all-all"]
    assert [t["move"] for t in v["repertoire"]["white"]["totals"]][:2] in (["1.c4", "1.e4"], ["1.e4", "1.c4"])
    assert any("switched from 1.c4 to 1.e4" in i["text"] for i in v["insights"])


def test_rating_buckets_and_expected_score():
    rng = random.Random(1)
    v = build_report([make_game(i, rng) for i in range(300)], {}, tz_name="UTC")["views"]["all-all-all"]
    labels = [r["label"] for r in v["opponents"]]
    assert labels[0] == "< -150" and labels[-1] == "> +150" and "-25..0" in labels and "0..+25" in labels
    assert all(r["expected"] is None or 0 < r["expected"] < 100 for r in v["opponents"])


def test_chesscom_post_game_ratings_become_pre_game():
    base = {"source": "chesscom", "time_class": "blitz", "rated": True}
    games = [
        {**base, "id": "a", "end_time": 1, "rating": 1500, "opp_rating": 1500, "result": "win"},
        {**base, "id": "b", "end_time": 2, "rating": 1508, "opp_rating": 1492, "result": "win"},
        {**base, "id": "c", "end_time": 3, "rating": 1500, "opp_rating": 1530, "result": "loss"},
        {**base, "source": "lichess", "id": "d", "end_time": 4, "rating": 1600, "opp_rating": 1600, "result": "win"},
    ]
    out = {g["id"]: g for g in pre_game_ratings(games)}
    assert (out["b"]["rating"], out["b"]["opp_rating"], out["b"]["rating_after"]) == (1500, 1500, 1508)
    assert (out["c"]["rating"], out["c"]["opp_rating"]) == (1508, 1522)
    assert out["d"]["rating"] == 1600 and "rating_after" not in out["d"]


def _rated_game(i, result, opp, rating=1500, color="white", first="e2e4"):
    return {"id": f"g{i}", "source": "lichess", "time_class": "blitz", "rated": True, "end_time": 1_700_000_000 + i * 3600,
            "rating": rating, "opp_rating": opp, "result": result, "color": color, "moves": f"{first} e7e5",
            "opp_name": f"o{i}", "termination": "resign", "family": "X", "url": f"u{i}"}


def test_rolling_performance_tracks_recent_results():
    games = [_rated_game(i, "win" if i % 2 else "loss", 1500) for i in range(300)]
    games += [_rated_game(300 + i, "win" if i % 4 else "loss", 1500) for i in range(200)]
    curve = rolling_performance(games, window=200)[("lichess", "blitz")]
    assert abs(curve[0][1] - 1500) <= 5  # 50% against 1500
    assert 1680 <= curve[-1][1] <= 1710  # 75% against 1500


def test_extremes_pick_best_win_and_worst_loss():
    games = [_rated_game(i, "win", 1400 + i) for i in range(30)] + [_rated_game(30 + i, "loss", 1600 - i) for i in range(30)]
    row = _extremes(games, ZoneInfo("UTC"), provisional={"g29"})[0]
    assert row["best_win"]["opp_rating"] == 1428  # g29 (1429) is provisional
    assert row["worst_loss"]["opp_rating"] == 1571


def test_switch_is_measured_against_the_other_colour():
    games = []
    for i in range(400):
        # Both colours go from 50% to 75% after game 200: the switch itself is worth ~0.
        k = i // 2  # index among this colour's games
        win = k % 4 != 0 if i >= 200 else k % 2 == 0
        g = _rated_game(i, "win" if win else "loss", 1500, color="white" if i % 2 else "black",
                        first="e2e4" if i >= 200 else "c2c4")
        g["end_time"] = 1_700_000_000 + i * 43200  # two games a day over ~7 months
        games.append(g)
    sw = _switch_analysis(games, "white")
    assert (sw["old"], sw["new"]) == ("1.c4", "1.e4")
    assert sw["new_perf"] - sw["old_perf"] > 100
    assert abs((sw["new_perf"] - sw["old_perf"]) - (sw["other_new"] - sw["other_old"])) < 60


def test_notable_games_and_replays():
    rng = random.Random(1)
    games = [make_game(i, rng) for i in range(300)]
    for g in games:
        g["moves"] = " ".join(["e2e4", "e7e5"] * (41 if g["id"].endswith("3") else 20))  # some games of 41 moves
    report = build_report(games, {}, tz_name="UTC")
    notable = report["views"]["all-all-all"]["notable"]
    assert [n["key"] for n in notable] == ["accurate", "comeback", "painful", "upset", "fastest", "longest"]
    for n in notable:
        assert n["game"]["id"] in report["replays"]
    best = notable[0]["game"]
    assert best["accuracy"] == max(
        g["analysis"]["accuracy"][g["color"]] for g in games if g["analysis"] and len(g["moves"].split()) >= 80
    )
