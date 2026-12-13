"""Game storage: one JSONL file per source and month, so git diffs stay small.

data/games/<source>/<YYYY-MM>.jsonl
"""

import json
from datetime import datetime, timezone
from pathlib import Path


class Store:
    def __init__(self, data_dir):
        self.root = Path(data_dir) / "games"
        self.games = {}
        if self.root.exists():
            for path in sorted(self.root.glob("*/*.jsonl")):
                with path.open(encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            game = json.loads(line)
                            self.games[game["id"]] = game

    def latest_end_time(self, source):
        times = [g["end_time"] for g in self.games.values() if g["source"] == source]
        return max(times) if times else None

    def add(self, game):
        """Insert a game; returns False if it was already stored (existing analysis is kept)."""
        if game["id"] in self.games:
            return False
        self.games[game["id"]] = game
        return True

    def save(self):
        buckets = {}
        for game in self.games.values():
            month = datetime.fromtimestamp(game["end_time"], tz=timezone.utc).strftime("%Y-%m")
            buckets.setdefault((game["source"], month), []).append(game)
        for (source, month), games in buckets.items():
            path = self.root / source / f"{month}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            games.sort(key=lambda g: (g["end_time"], g["id"]))
            # Deterministic output so unchanged months produce no git diff.
            content = "".join(
                json.dumps(g, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n" for g in games
            )
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                path.write_text(content, encoding="utf-8")
