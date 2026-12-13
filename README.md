# chess-analyser

Analyse all your **chess.com** and **lichess** games with Stockfish and publish
the results as a static GitHub Pages site, updated every day.

The site shows:

- overall score, score per colour, average accuracy (lichess method);
- automatically detected **things to work on**: openings that don't work for
  you, the game phase where you blunder most, blunders in time trouble, losses
  on time, thrown advantages, tilt after a loss, times of day when you play worse;
- rating history per site and time control, and **rating by colour**: the
  performance rating your results as White and as Black correspond to;
- **repertoire over time**: your first move as White and first reply as Black,
  month by month, with automatic detection of a repertoire switch;
- results per month, per opening (White / Black), per rating difference, per hour;
- errors per phase (opening / middlegame / endgame), time management, conversion;
- latest blunders (move played and best move), latest games.

Everything can be filtered by site, time control and period (all games or
the last 1000 games).

## Setting it up on GitHub

1. Push this repository to GitHub.
2. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
3. **Settings → Secrets and variables → Actions → Variables**, add:
   - `CHESSCOM_USERNAME`: your chess.com username
   - `LICHESS_USERNAME`: your lichess username
   - optional: `TIMEZONE` (default `Europe/Paris`), `MAX_MINUTES` (Stockfish budget per job, default 45),
     `MAX_SHARDS` (maximum parallel analysis jobs, default 16)
   - optional, as a *secret*: `LICHESS_TOKEN` (a token with no scopes is enough; it speeds up downloads)
4. **Actions → Daily analysis → Run workflow** for the first run.

The workflow then runs every day at 05:17 UTC: it downloads new games,
analyses them, commits `data/` and redeploys the site. The `Tests` workflow
runs `pytest` on every push.

### First import

The first run downloads your whole history and analyses all of it in one go:

- games you already had analysed on lichess reuse lichess' own evaluations,
  so Stockfish doesn't run on them again;
- the remaining games are split across up to 16 parallel jobs
  (`MAX_SHARDS`, 800 games per job), each running Stockfish on 4 cores.
  On a public repository these jobs are free.

On a normal day there are only a few new games and a single analysis job.
If a job runs out of its time budget (`MAX_MINUTES`, 45 min by default), the
games it didn't get to are picked up by the next run.

## Running locally

```bash
sudo apt install stockfish python3-venv
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'

chess-analyser update --chesscom MyUsername --lichess MyUsername --tz Europe/Paris
python3 -m http.server -d site 8000   # then open http://localhost:8000
```

The steps can also be run separately:

| Command | Purpose |
|---|---|
| `chess-analyser fetch --chesscom X --lichess Y` | download new games into `data/` |
| `chess-analyser analyse [--depth 14] [--max-minutes N] [--workers N]` | analyse games not analysed yet with Stockfish |
| `chess-analyser site [--out site] [--tz Europe/Paris]` | generate the static site |
| `chess-analyser update ...` | all three in a row |
| `chess-analyser demo [--out site]` | build the site from fake games, to work on the interface |
| `chess-analyser plan` / `analyse --shard I/N --export F` / `merge F...` | split the analysis across parallel jobs (used by the workflow) |

Usernames can also come from the `CHESSCOM_USERNAME` and `LICHESS_USERNAME`
environment variables.

## How it works

- `sources/`: imports from the chess.com public API (monthly archives) and the
  lichess API (NDJSON stream, incremental via `since`, with lichess' own
  evaluations when the game was analysed there). Only standard chess games are kept.
- `store.py`: one JSON line per game, one file per site and month in
  `data/games/`, which keeps git diffs small.
- `engine.py`: Stockfish evaluation of every position, game phase detection,
  blunders with the best move.
- `metrics.py`: lichess formulas (win%, per-move and per-game accuracy,
  inaccuracy / mistake / blunder thresholds = a drop of 5 / 10 / 15 win% points).
- `stats.py`: aggregations and weakness detection, precomputed for every
  filter combination. It also merges opening names spelled differently by the
  two sites, and rebuilds pre-game ratings for chess.com, which exports
  post-game ones.
- `site_assets/`: the page (HTML/CSS/JS + Chart.js), which reads `data.json`.
  Chess pieces: "cburnett" set by Colin M. L. Burnett (Wikimedia Commons,
  BSD / GPL / GFDL / CC BY-SA 3.0), see `pieces.css`.

Tests: `pytest`.
