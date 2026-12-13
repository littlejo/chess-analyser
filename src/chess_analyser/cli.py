"""chess-analyser command line.

    chess-analyser fetch   --chesscom USER --lichess USER
    chess-analyser analyse [--max-minutes 30] [--depth 14] [--shard 0/16 --export FILE]
    chess-analyser site    [--out site]
    chess-analyser update  ...   (all three in a row)
    chess-analyser demo    [--out site]   (fake games, to work on the interface)

The GitHub workflow splits the analysis across parallel jobs with
`plan` (how many shards), `analyse --shard I/N --export FILE` and `merge FILE...`.
"""

import argparse
import json
import math
import os
import shutil
import sys
from importlib import resources
from pathlib import Path

from .store import Store

LICHESS_SINCE_MARGIN = 2 * 86400  # lichess filters on creation time, we store end time


def cmd_fetch(args, store):
    from .sources import chesscom, lichess, make_session

    session = make_session()
    for source, module, user in (("chesscom", chesscom, args.chesscom), ("lichess", lichess, args.lichess)):
        if not user:
            continue
        since = store.latest_end_time(source)
        if since and source == "lichess":
            since -= LICHESS_SINCE_MARGIN
        added = sum(store.add(g) for g in module.fetch_games(session, user, since=since))
        print(f"{source}: {added} new game(s) for {user}")
    store.save()


def cmd_analyse(args, store):
    from .engine import analyse_pending, find_stockfish

    path = find_stockfish(args.stockfish)
    if not path:
        sys.exit("Stockfish not found: install it (apt install stockfish) or pass --stockfish /path.")
    done = []
    try:
        done = analyse_pending(
            store, path, depth=args.depth, workers=args.workers,
            max_minutes=args.max_minutes, max_games=args.max_games, shard=args.shard,
        )
    finally:
        store.save()
        if args.export:
            with open(args.export, "w", encoding="utf-8") as f:
                for game in done:
                    f.write(json.dumps({"id": game["id"], "analysis": game["analysis"]}, separators=(",", ":")) + "\n")
    print(f"{len(done)} game(s) analysed")


def cmd_plan(args, store):
    """Print GitHub Actions outputs: how many parallel analysis jobs the pending games need."""
    pending = sum(1 for g in store.games.values() if g.get("analysis") is None)
    count = max(1, min(args.max_shards, math.ceil(pending / args.games_per_shard)))
    print(f"pending={pending}")
    print(f"count={count}")
    print(f"shards={json.dumps(list(range(count)))}")


def cmd_merge(args, store):
    """Merge analyses exported by `analyse --export` (one file per parallel job)."""
    merged = 0
    for path in args.files:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                item = json.loads(line)
                game = store.games.get(item["id"])
                if game is not None and game.get("analysis") is None:
                    game["analysis"] = item["analysis"]
                    merged += 1
    store.save()
    print(f"{merged} analysis(es) merged")


def cmd_site(args, store):
    from .stats import build_report

    players = {k: v for k, v in (("chesscom", args.chesscom), ("lichess", args.lichess)) if v}
    report = build_report(store.games.values(), players, tz_name=args.tz)
    write_site(report, args.out)
    print(f"Site generated in {args.out}/ ({len(store.games)} games)")


def cmd_demo(args, store):
    from .demo import demo_games
    from .stats import build_report

    games = demo_games()
    report = build_report(games, {"chesscom": "demo", "lichess": "demo"}, tz_name=args.tz)
    report["demo"] = True
    write_site(report, args.out)
    print(f"Demo site generated in {args.out}/ ({len(games)} fake games)")


def write_site(report, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    assets = resources.files("chess_analyser") / "site_assets"
    for asset in assets.iterdir():
        if asset.is_file():
            with resources.as_file(asset) as src:
                shutil.copy(src, out / asset.name)
    (out / "data.json").write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def cmd_update(args, store):
    cmd_fetch(args, store)
    cmd_analyse(args, store)
    cmd_site(args, store)


def parse_shard(value):
    index, _, count = value.partition("/")
    try:
        index, count = int(index), int(count)
    except ValueError:
        raise argparse.ArgumentTypeError("expected I/N, e.g. 3/16") from None
    if not 0 <= index < count:
        raise argparse.ArgumentTypeError("expected 0 <= I < N")
    return index, count


def main(argv=None):
    parser = argparse.ArgumentParser(prog="chess-analyser", description="Analyse your chess.com and lichess games.")
    parser.add_argument("--data", default=os.environ.get("CHESS_DATA", "data"), help="storage directory (default: data)")
    sub = parser.add_subparsers(dest="command", required=True)

    def users(p):
        p.add_argument("--chesscom", default=os.environ.get("CHESSCOM_USERNAME"), help="chess.com username")
        p.add_argument("--lichess", default=os.environ.get("LICHESS_USERNAME"), help="lichess username")

    def engine(p):
        p.add_argument("--stockfish", help="path to Stockfish (default: looked up in PATH)")
        p.add_argument("--depth", type=int, default=14, help="search depth (default: 14)")
        p.add_argument("--workers", type=int, help="games analysed in parallel (default: CPU count)")
        p.add_argument("--max-minutes", type=float, help="time budget; remaining games are analysed on the next run")
        p.add_argument("--max-games", type=int, help="maximum number of games to analyse")
        p.add_argument("--shard", type=parse_shard, help="only analyse shard I of N, e.g. 3/16")
        p.add_argument("--export", help="also write the new analyses to this JSONL file (see `merge`)")

    def site(p):
        p.add_argument("--out", default="site", help="site output directory (default: site)")
        p.add_argument("--tz", default=os.environ.get("TIMEZONE", "UTC"), help="time zone, e.g. Europe/Paris")

    p = sub.add_parser("fetch", help="download new games")
    users(p)
    p.set_defaults(func=cmd_fetch)
    p = sub.add_parser("analyse", help="analyse games with Stockfish")
    engine(p)
    p.set_defaults(func=cmd_analyse)
    p = sub.add_parser("plan", help="print how many parallel analysis jobs are needed (GitHub outputs)")
    p.add_argument("--games-per-shard", type=int, default=800)
    p.add_argument("--max-shards", type=int, default=16)
    p.set_defaults(func=cmd_plan)
    p = sub.add_parser("merge", help="merge analyses exported by parallel jobs")
    p.add_argument("files", nargs="*")
    p.set_defaults(func=cmd_merge)
    p = sub.add_parser("site", help="generate the static site")
    users(p)
    site(p)
    p.set_defaults(func=cmd_site)
    p = sub.add_parser("demo", help="generate the site from fake games, to work on the interface")
    site(p)
    p.set_defaults(func=cmd_demo)
    p = sub.add_parser("update", help="fetch + analyse + site")
    users(p)
    engine(p)
    site(p)
    p.set_defaults(func=cmd_update)

    args = parser.parse_args(argv)
    if args.command in ("fetch", "update") and not (args.chesscom or args.lichess):
        parser.error("provide at least --chesscom or --lichess")
    args.func(args, Store(args.data))


if __name__ == "__main__":
    main()
