import json

from chess_analyser.cli import main
from chess_analyser.store import Store


def make_store(tmp_path, n):
    store = Store(tmp_path)
    for i in range(n):
        store.add({"id": f"lichess:{i}", "source": "lichess", "end_time": 1_700_000_000 + i, "analysis": None})
    store.save()


def test_plan_scales_shards_with_pending_games(tmp_path, capsys):
    make_store(tmp_path, 2000)
    main(["--data", str(tmp_path), "plan", "--games-per-shard", "800", "--max-shards", "16"])
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    assert out["pending"] == "2000"
    assert out["count"] == "3"
    assert json.loads(out["shards"]) == [0, 1, 2]


def test_merge_fills_missing_analyses_only(tmp_path):
    make_store(tmp_path, 3)
    export = tmp_path / "shard.jsonl"
    export.write_text(
        json.dumps({"id": "lichess:0", "analysis": {"engine": "a"}}) + "\n"
        + json.dumps({"id": "lichess:999", "analysis": {"engine": "b"}}) + "\n"
    )
    main(["--data", str(tmp_path), "merge", str(export)])
    games = Store(tmp_path).games
    assert games["lichess:0"]["analysis"] == {"engine": "a"}
    assert games["lichess:1"]["analysis"] is None
    assert "lichess:999" not in games
