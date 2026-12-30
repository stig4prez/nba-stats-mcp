# 🏀 NBA MCP Server

[![PyPI version](https://badge.fury.io/py/nba-stats-mcp.svg)](https://badge.fury.io/py/nba-stats-mcp)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Tests](https://img.shields.io/badge/tests-passing-brightgreen.svg)](https://github.com/labeveryday/nba-stats-mcp)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)

Access comprehensive NBA statistics via Model Context Protocol

A Model Context Protocol (MCP) server that provides access to live and historical NBA data including player stats, game scores, team information, and advanced analytics. **v0.3.0**: All 21 tools accept human names (not just IDs), return structured data + compact text, and default season to current. Optimized for both large and small LLM clients.

## Quick Start with Claude Desktop

1. Install the server:
```bash
# Using uvx (recommended - no install required)
uvx nba-stats-mcp

# Or using pip
pip install nba-stats-mcp

# Or from source
git clone https://github.com/labeveryday/nba-stats-mcp.git
cd nba-stats-mcp
uv sync
```

2. Add to your Claude Desktop config file:

**MacOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
**Windows**: `%APPDATA%/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "nba-stats": {
      "command": "uvx",
      "args": ["nba-stats-mcp"]
    }
  }
}
```

Or if you installed from source:
```json
{
  "mcpServers": {
    "nba-stats": {
      "command": "uv",
      "args": [
        "--directory",
        "/absolute/path/to/nba-stats-mcp/",
        "run",
        "nba-stats-mcp"
      ]
    }
  }
}
```

3. Restart Claude Desktop

## What You Can Ask

- "Show me today's NBA games"
- "What are LeBron James' stats this season?"
- "Get the box score for Lakers vs Warriors"
- "Who are the top 10 scorers this season?"
- "Show me all-time assists leaders"
- "When do the Celtics play next?"
- "Get Stephen Curry's shot chart"
- "Who are the league leaders in deflections?"
- "Show me Giannis' career awards"

## Available Tools (21 total)

All tools accept **human names** — no need to resolve IDs first. Every response includes structured `data` + compact `text`.

### Player Tools
- `get_player_info(player)` - Player bio and details (accepts name or ID)
- `get_player_stats(player, stat_type)` - Season, career, game log, hustle, defense, or advanced stats
- `get_player_awards(player)` - All awards and accolades
- `get_shooting_data(player, data_type)` - Shot chart or shooting splits

### Team Tools
- `get_team_roster(team)` - Team roster (accepts team name or ID)
- `get_team_advanced_stats(team)` - Team efficiency metrics (ORtg, DRtg, pace)
- `get_schedule(team)` - Upcoming games
- `get_standings()` - League standings by conference

### Game Tools
- `get_scoreboard(date?)` - Games for a date (defaults to today)
- `find_game(team1, team2?, date?)` - Find game_id by team matchup
- `get_game_details(game_id)` - Live game info with team stats
- `get_box_score(game_id)` - Full box score with player stats
- `get_play_by_play(game_id)` - Play-by-play with timestamps
- `get_game_rotation(game_id)` - Player rotation/substitution data

### League Tools
- `get_leaders(category, scope)` - Current season, all-time, or hustle leaders
- `get_season_awards(season?)` - Season MVP and major awards

### Composite Tools (new in v0.3.0)
- `compare_players(player1, player2)` - Side-by-side player comparison
- `daily_summary(date?)` - All games + scores for a date
- `team_overview(team)` - Roster + record + upcoming schedule

### Resolution Tools
- `resolve_player_id(query)` - Fuzzy match player name to ID
- `resolve_team_id(query)` - Fuzzy match team name to ID

## Visual Assets (Public NBA CDN)

This MCP server also returns **public NBA CDN asset URLs** (no API key) alongside IDs in several tool responses, so UI clients can render visuals.

- **Player headshots**:
  - Full size: `https://cdn.nba.com/headshots/nba/latest/1040x760/{playerId}.png`
  - Thumbnail: `https://cdn.nba.com/headshots/nba/latest/260x190/{playerId}.png`
- **Team logos (SVG)**:
  - `https://cdn.nba.com/logos/nba/{teamId}/global/L/logo.svg`

Tools that include these URLs:
- **players**: `resolve_player_id`, `get_player_info`, `get_player_stats`
- **teams**: `resolve_team_id`, `get_standings`, `get_team_roster`

## Installation Options

### With uv (recommended)
```bash
git clone https://github.com/labeveryday/nba-stats-mcp.git
cd nba-stats-mcp
uv sync
```

### With pip
```bash
pip install nba-stats-mcp
```

### From source
```bash
git clone https://github.com/labeveryday/nba-stats-mcp.git
cd nba-stats-mcp
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e .
```

## Usage with Other MCP Clients

### Python/Strands
```python
from mcp import stdio_client, StdioServerParameters
from strands.tools.mcp import MCPClient

mcp_client = MCPClient(lambda: stdio_client(
    StdioServerParameters(
        command="uvx",
        args=["nba-stats-mcp"]
    )
))
```

### Running Standalone (for testing)
```bash
# If installed via pip/uvx (stdio, default)
nba-stats-mcp

# Or from source
uv run nba-stats-mcp
# or
python -m nba_mcp_server
```

### Streamable HTTP Transport (new in v0.2.0)
```bash
# Run as an HTTP server instead of stdio
nba-stats-mcp --transport streamable-http --host 127.0.0.1 --port 8000

# Also supports SSE transport
nba-stats-mcp --transport sse --port 8000
```

### MCP Inspector
```bash
npx @modelcontextprotocol/inspector
# In the Inspector UI, configure a stdio server:
# - Command: uv
# - Args: --directory /absolute/path/to/nba-stats-mcp run nba-stats-mcp
#   (or Command: python, Args: -m nba_mcp_server)
```

## JSON Response Format (v3.0)

All tools return a **single JSON object** (encoded as the MCP `TextContent.text` string). The top-level schema is:

- **`tool_name`**: tool that ran
- **`arguments`**: arguments passed
- **`text`**: compact 1-3 line summary (clean — no IDs or CDN URLs)
- **`data`**: structured dict with all machine-readable values (primary output for programmatic use)
- **`entities`**: extracted IDs + asset URLs for UI rendering

### Visual Assets (Public NBA CDN)

The server includes public CDN URLs (no API key required) in `entities`:

- **Player headshots**:
  - `headshot_url`: `https://cdn.nba.com/headshots/nba/latest/1040x760/{playerId}.png`
  - `thumbnail_url`: `https://cdn.nba.com/headshots/nba/latest/260x190/{playerId}.png`
- **Team logos**:
  - `team_logo_url`: `https://cdn.nba.com/logos/nba/{teamId}/global/L/logo.svg`

## Configuration

### Logging Levels

Control logging verbosity with the `NBA_MCP_LOG_LEVEL` environment variable (default: WARNING):

```bash
export NBA_MCP_LOG_LEVEL=INFO  # For debugging
nba-stats-mcp
```

In Claude Desktop config:
```json
{
  "mcpServers": {
    "nba-stats": {
      "command": "uvx",
      "args": ["nba-stats-mcp"],
      "env": {
        "NBA_MCP_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

### Performance & Reliability Tuning

You can tune request behavior (helpful when agents do parallel tool calls) via env vars:

- **`NBA_MCP_HTTP_TIMEOUT_SECONDS`**: Per-request timeout (default: `30`)
- **`NBA_MCP_MAX_CONCURRENCY`**: Max concurrent outbound NBA API requests (default: `8`)
- **`NBA_MCP_RETRIES`**: Retries for transient failures (429 / 5xx / network) (default: `2`)
- **`NBA_MCP_CACHE_TTL_SECONDS`**: Cache TTL for stats endpoints (default: `120`)
- **`NBA_MCP_LIVE_CACHE_TTL_SECONDS`**: Cache TTL for live endpoints (default: `5`)
- **`NBA_MCP_TLS_VERIFY`**: TLS verification enabled (default: `1`). If you see `PermissionError` reading CA bundles (common in sandboxed/macOS privacy contexts), set to `0`.

Example Claude Desktop config:

```json
{
  "mcpServers": {
    "nba-stats": {
      "command": "uvx",
      "args": ["nba-stats-mcp"],
      "env": {
        "NBA_MCP_LOG_LEVEL": "INFO",
        "NBA_MCP_MAX_CONCURRENCY": "8",
        "NBA_MCP_CACHE_TTL_SECONDS": "120",
        "NBA_MCP_LIVE_CACHE_TTL_SECONDS": "5",
        "NBA_MCP_RETRIES": "2",
        "NBA_MCP_HTTP_TIMEOUT_SECONDS": "30"
      }
    }
  }
}
```

## Data Sources

This server uses official NBA APIs:
- **Live Data API** - Real-time scores and game data
- **Stats API** - Player stats, team info, historical data
- **Schedule API** - Full season schedule including future games

## Development

### Running Tests
```bash
uv sync --all-extras
uv run pytest
uv run pytest --cov=nba_mcp_server --cov-report=html
```

### Code Quality
```bash
uv run ruff check src/
uv run ruff format src/
```

### Security (Bandit)

Static security analysis:

```bash
uv sync --all-extras
uv run bandit -c pyproject.toml -r src/
```

## Releasing to PyPI

This project uses Hatchling for builds. Recommended release steps:

```bash
# 1) Ensure clean env + tests
uv sync --all-extras
uv run pytest
uv run ruff check src/ tests/
uv run bandit -c pyproject.toml -r src/

# 2) Build distributions
uv run python -m build

# 3) Upload
uv run twine upload dist/*
```

Tip: for TestPyPI uploads, use `twine upload --repository testpypi dist/*`.

## Requirements

- Python 3.10+
- mcp >= 1.23.0
- httpx >= 0.27.0

## License

MIT License - see LICENSE file for details.

## Contributing

Contributions welcome! Please submit a Pull Request.

## About the Author

>This project was created by **Du'An Lightfoot**, a developer passionate about AI agents, cloud infrastructure, and teaching in public.
>
>Learn more and connect:
>- 🌐 Website: [duanlightfoot.com](https://duanlightfoot.com)
>- 📺 YouTube: [@LabEveryday](https://www.youtube.com/@LabEveryday)
>- 🐙 GitHub: [@labeveryday](https://github.com/labeveryday)

## STIG full slate

See the [STIG-3PT backup and recovery runbook](docs/stig-3pt/recovery.md) for Render Free.

Call `get_stig_full_slate(day="2026-12-18")` on the MCP server or run
`python -m nba_mcp_server.full_slate 2026-12-18` to write a standalone HTML dashboard.
The HTTP server serves completed results at `/stig/YYYY-MM-DD`. The December 18,
2026 pregame snapshot is bundled as a fallback. A new run replaces the saved
result only after every team succeeds.

The runner joins ESPN rosters to NBA IDs and calls `get_stig_slate_rankings`
and `get_stig_three_point_slate` in batches of 50. It uses NBA league game
logs and player zone totals for the original minutes and attempt checks.
Defender splits that fail those checks remain diagnostic. The dashboard marks
fallback values with an asterisk and shows reasons under player names.

ESPN requests run five at a time with up to four attempts. Repeat the call
to resume. Schedule, roster and engine checkpoints expire after 15 minutes.
Completed boxes and finished slates persist in SQLite. Set `STIG_DB` to a
writable file on a persistent volume for durability across Render replacements.
The default is `stig-slate.sqlite3` in the working directory.

The bundled NBA report applies only to December 18. Other dates use ESPN
roster statuses. Current rosters cannot reconstruct historical availability.
The legacy calibration field describes ESPN fallback rates only.
See the [coverage and validation report](COVERAGE.md) and [player audit](audit.csv).

## Historical NHL anytime goal scorers

Set `ODDSPAPI_API_KEY` in the server environment. All four tools are read-only.
[Fixture](https://oddspapi.io/docs/get-fixtures) and [market](https://oddspapi.io/docs/get-markets)
lookups use quota. [Historical odds](https://oddspapi.io/docs/get-historical-odds)
are quota-free and available from January 2026.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `get_nhl_fixtures` | `{"start_date":"2026-04-01","days":3}` | Completed games by UTC start date, sport 15, tournament 234, status 2 |
| `get_nhl_goal_scorer_markets` | `{}` | Hockey anytime scorer market and outcome IDs by period |
| `get_nhl_historical_odds` | `{"fixture_id":"<fixtureId>","bookmakers":["fanduel"]}` | Full-game anytime scorer observations for one completed game |
| `diagnose_nhl_historical_odds` | `{"start_date":"2026-04-01"}` | One game for Fanatics, FanDuel and DraftKings in the following seven UTC days, including the start date |

The diagnostic defaults to April 1, 2026 and prefers the earliest game marked as having odds.
Check `data.status` before interpreting coverage. On success, each book reports whether it was returned,
its total market count, matching full-game market IDs, eligible price updates and final observation count.
Each observation is the latest active decimal price strictly before `trueStartTime` (or scheduled
`startTime` when missing), grouped by book, market, outcome and player. Both Yes and No can count
for one player. Use `outcomeName` to select a side. If actual start is unknown, an early puck drop
can affect the scheduled cutoff. Explicitly live entries are excluded.

Supply one to three distinct bookmaker slugs. Each server process waits five seconds between
uncached history calls and keeps up to 16 compressed responses in memory, scoped by credential.
History expires after three days and discovery data after 15 minutes. Processes sharing a key
must coordinate their requests to avoid provider rate limits.

### Paper-only historical calibration

Call `run_nhl_historical_study` with either of these inputs.

- `{"fixture_id":"id1500023472909834"}` selects New Jersey versus Detroit.
- `{"start_date":"2026-04-01","game_count":10}` selects the first completed NHL games from that UTC date. Supported counts are 1, 10, 50 and 100. Discovery stops after 108 days. Games without prices still count toward the requested sample.

The tool makes read-only requests. A cold 100-game run takes at least eight minutes under
the five-second cooldown. Allow a long MCP request timeout. Player and settlement requests
can consume API quota. Rate limits and authorization errors can end the batch early.
Check `gamesProcessed`, `gamesWithSamples`, per-game errors and `excluded` before using the summary.

Historical observations retain the original OddsPapi ID. The server requests
`GET /v4/players` with `sportId=15` and `language=en`. OddsPapi lists this endpoint in
its [quota](https://oddspapi.io/docs/requests-and-quota) and
[rate limit](https://oddspapi.io/docs/errors) tables. A directory lookup costs one request.
The directory groups players by participant ID. The resolver reads each participant’s
`players` array and converts numeric `playerId` values to strings. Both caches retain
roster memberships. When a membership matches a fixture team, it must agree with the
game-day NHL team for the skater to be matched. A unique fixture membership is
reported as `participantId`. A directory name alone cannot establish participation.
For missing IDs, the fallback reads `playerName` from [fixture odds](https://oddspapi.io/docs/get-odds)
at verbosity 3. The server caches identities by credential and ID for three days.

Inspect `games[].identityLookup` in study results or `identityLookup` in historical responses.
Requested, resolved and unresolved counts refer to distinct player IDs. `matchedObservations`
counts prices matched to NHL skaters before settlement checks. Each attempt reports the
endpoint, cache use, HTTP status when received, and a sanitized reason on failure.
A null HTTP status means a cache hit or a failure before response headers arrived.
`studyCacheHit` indicates a replay of the original study diagnostics. A successful HTTP
response with missing IDs does not establish a player match.

For a single game, inspect `identityLookup.historySchema` and each attempt’s
`responseSchema`. These report JSON types, allowlisted field names and a bounded
sample of nested structure, including array lengths. Documented OddsPapi error
codes appear in `providerCode` even on HTTP 200. Unknown codes are masked as
`UNRECOGNIZED_CODE`. Dynamic keys appear as `<id>` or `<other>` and scalar
values are omitted. Batches retain the first sample per endpoint and failure reason.

The [historical response](https://oddspapi.io/docs/get-historical-odds) maps player IDs
to arrays of price updates. The entry ID identifies an update, not a skater.
[Current odds](https://oddspapi.io/docs/get-odds) can contain `playerName` inside a
player pricing object. The [OddsPapi FAQ](https://oddspapi.io/docs/faq) says finished
games have no current odds and player props are currently unsettled. A missing
`bookmakerOdds` on a finished game can therefore be expected. The public v4 docs
do not specify a separate historical player directory. Participant IDs are never
substituted for player IDs. Resolved names alone do not qualify a price for grading.

`games[].matchingStages` counts observations (prices), while `identityLookup`
counts distinct player IDs. The identity stage separates resolved and missing names.
The name stage checks resolved names against unique NHL roster entries, converting
explicit `Surname, Given` names to given-name-first order. The team stage checks the
matched skater’s game-day team against the fixture and directory membership.
Missing names and team conflicts exclude only affected observations. A missing
bookmaker feed for unresolved IDs does not block grading of verified matches.
The settlement stage reports lookup status, included prices and exclusions by reason.
A verified match still needs a confirmed outcome before it contributes to metrics.

The server matches the scheduled UTC time and
both teams against NHL scores, then joins [gamecenter roster names](https://api-web.nhle.com/v1/gamecenter/2026020496/play-by-play)
and [box scores](https://api-web.nhle.com/v1/gamecenter/2026020496/boxscore)
by NHL player and team ID. Names must match uniquely after case, accent and punctuation
normalization. Missing names or team matches remain null. The server caches NHL responses
in memory and retains up to 256 graded game summaries for three days.

Only full-game **Yes** prices for skaters with positive ice time and recorded goals
(including zero) qualify. The [settlement](https://oddspapi.io/docs/get-settlements)
must be WIN or LOSE and agree with whether the skater scored. Voids, scratches, unknown
settlements and unmatched players contribute no samples. A sportsbook with no eligible
observations has null metrics.

Each sportsbook reports mean implied probability (1 / decimal price, including margin),
observed scoring frequency, mean squared probability error (Brier score), mean negative
natural log likelihood, and absolute difference between mean probability and frequency.
The same metrics are grouped by rounded American odds. Expected calibration error is the
count-weighted mean of the groups’ absolute differences. Each eligible player quote has
equal weight. The study does not place wagers.

### Regular-season defense

Pass an NBA season such as `2026-27` and optionally a numeric team ID.

* `get_opponent_shooting` supports `zones` (LeagueDashTeamShotLocations),
  `proximity` (LeagueDashOppPtShot, optional distance such as `6+ Feet - Wide Open`)
  and `defended` (LeagueDashPtTeamDefend for threes). Corner 3 already includes
  both corners. Backcourt is separate. Distance and observed accuracy provide
  context for shot quality, not a modeled expected percentage.
* `get_defensive_play_types` queries SynergyPlayTypes for one of `Spotup`,
  `PRBallHandler`, `PRRollman`, `Handoff` or `OffScreen`. PPP measures points
  allowed per possession. POSS_PCT measures the opponent play type's share.
  None of these endpoints identifies switching, drop coverage or zone frequency.
* `get_defensive_matchups` queries LeagueSeasonMatchups for one required
  `defender_id` and optional `offensive_player_id`. Pass the returned
  `next_offset` as `offset` for subsequent pages of up to 25 rows.

### Player offense and three-point tracking

* `get_three_point_tracking(split="Pull-Up", player="1628983")` returns player
  pull-ups under `groups.Pullups`. Use `level="team", team="Phoenix"` for team
  totals. Leaving out the team returns all teams in team mode. In the default
  player mode, a team filter retains the individual player rows.
* `get_offensive_play_types(play_type="Spotup")` returns Synergy player
  possessions (POSS), frequency (POSS_PCT), PPP, FG_PCT, EFG_PCT and PERCENTILE.
  Also accepts OffScreen, Handoff, PRBallHandler and PRRollman.
* `get_player_three_point_locations()` returns NBA player makes, attempts and
  percentages separately for left corner, right corner and above the break.
  Backcourt attempts are excluded.

Both new player tools default to the current regular season. Omit numeric
`team_id` and `player_id` for league-wide results. The server filters NBA rows
by their reported IDs before pagination. Pages default to 50 rows (maximum 100).
Pass `next_offset` as `offset` until null. Filters and pages share one cached
league query per season and play type or location dataset.
