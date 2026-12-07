---
name: run-sniper-feed
description: Build, run, test and drive the sniper feed (Solana momentum alert screen, track record, VM deploy scripts). Use when asked to run or start the feed, do a live scan, check alerts or near misses, seed or inspect the track record (stats, publish, stats.json), replay exits on real candles, rehearse or debug the VM deploy (vm-startup.sh, systemd services, backups), or run its tests.
---

The feed is a Python CLI, `python3 -m sniper_feed {scan,run,track,stats,publish,backup}`, writing a
SQLite track record. Drive it with the CLI itself plus two helpers in this skill:
`.claude/skills/run-sniper-feed/driver.py` (seed demo data, replay exits on real candles) and
`.claude/skills/run-sniper-feed/vm_sim.sh` (run the real VM boot script in this container).

All paths are relative to `alerts/sniper-feed/`.

## Prerequisites

Python 3.11 and outbound HTTPS to api.geckoterminal.com, api.rugcheck.xyz and mcp.moby.win.

```bash
python3 -m pip install -q -r requirements-dev.txt
```

## Run (agent path)

**Live scan.** One pass over ~60 trending/new Solana pools; prints alerts and near misses, posts
nothing (no `--send`). In a cloud session the Moby key is a network secret the proxy injects, so
pass a placeholder:

```bash
MOBY_API_KEY=proxy-injected python3 -m sniper_feed scan --db /tmp/feed-live.db
```

Output is a summary line such as `scan: 59 candidates, 1 passed 5m activity, 0 alert(s)`, then a
`miss` line per token that passed the 5-minute checks but failed a safety check (e.g.
`Bundled supply no data (limit 5); Moby safety tier not red: red`). **Zero alerts is the normal
result**; assert on the summary line, not on alert counts.

**Track record with data.** Live alerts are rare, so seed a scratch database (4 aged alerts with
spot returns and both exit replays, one fresh alert, one near miss; one alert is named
`<b>FIONA</b>` and one returns exactly 0%, for rendering checks), then read it like the VM does:

```bash
rm -f /tmp/feed-demo.db
python3 .claude/skills/run-sniper-feed/driver.py seed /tmp/feed-demo.db
python3 -m sniper_feed stats --db /tmp/feed-demo.db
python3 -m sniper_feed publish --db /tmp/feed-demo.db --to /tmp/feed-demo-stats.json
```

`seed` prints `{"alerts": 5, "misses": 1, "ladder_avg_trade_pct": 154.4}`; `publish` lists 4
alerts (the fresh one is inside the 24h delay). `/tmp/feed-demo-stats.json` is what
`web/track-record` renders (see its run skill).

**Exit replays on real candles** (`store.replay_exit` / `replay_ladder` on GeckoTerminal 5-minute
candles; touch this when changing either replay):

```bash
python3 .claude/skills/run-sniper-feed/driver.py replay
```

Defaults to JIMMY bought at $0.002074 on 2026-11-25 03:20 UTC: 290 candles, `tp_sl` = `sl` after
35 min (best +4.07%, worst −71.52%), `ladder` = −34.31% (SL1 at 40 min, SL2 at 215 min). Other
trades: `--pool <pool address> --at <ISO time> --price <entry>`.

**Rehearse the VM deploy** (as root; container only: it writes `/opt`, `/usr/local/bin`,
`/etc/systemd/system`, `/var/lib/sniper-feed` and creates the `sniper` user). The real
`deploy/vm-startup.sh` runs with stub `curl` (instance metadata), `gcloud`, `apt-get` and `systemctl`;
then the generated services run as `sniper`:

```bash
.claude/skills/run-sniper-feed/vm_sim.sh fresh
.claude/skills/run-sniper-feed/vm_sim.sh boot
.claude/skills/run-sniper-feed/vm_sim.sh both 85
.claude/skills/run-sniper-feed/vm_sim.sh backup
```

- `boot` ends with `sniper-feed: running <sha> from <branch> (send=0, bot=dry run)` and the six
  `systemctl` calls (enable/restart both services, start the backup timer).
- `both` runs the feed and the trading bot together for 85 s, inserts a BONK alert into the feed's
  database, and prints both logs: the bot shows `FEED ALERT Bonk` then `BUY … [dry run]`.
- `backup` prints the five uploads: `feed.db`, `daily/feed-<date>.db`, `solbot/state.json`,
  `solbot/trades.jsonl`, and `stats.json` to the public bucket with `--cache-control`.
- Also: `vm_sim.sh feed 75` (feed alone), `vm_sim.sh calls` (every stubbed call).
  Env: `SIM_BOT=0`, `SIM_LIVE=yes`, `SIM_SEND=1`, `SIM_PUBLIC=` (no public bucket), `REF=<branch>`.

## Test

```bash
python3 -m pytest -q tests
bash -n deploy/deploy-vm.sh && bash -n deploy/vm-startup.sh
```

`24 passed`, all HTTP mocked.

## Run (human path)

`python3 -m sniper_feed run --every 60 --send` with `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` set
loops forever and posts alerts. The real deploy is `./deploy/deploy-vm.sh` from Google Cloud Shell;
it needs gcloud auth, which this container doesn't have (use `vm_sim.sh` instead).

## Gotchas

- **`pip` here belongs to another Python** (3.13; `python3` is 3.11): installs "succeed" and then
  `ModuleNotFoundError`. Always `python3 -m pip`.
- **GeckoTerminal rate-limits the cloud session**: its keyless 30 calls/min is per IP and the
  session's egress IP is shared, so a scan can 429 on its first call. The client retries after 10 s
  and 20 s, then raises `SourceError: GeckoTerminal rate limit … still hit after retries`. Wait a
  minute; don't lower the scan interval to "fix" it.
- **Most near misses say `no data`**: Moby often has no sniper figure and RugCheck no bundle
  networks, and a missing number fails the check by design. `SOLANA_TRACKER_API_KEY` fills those in.
- **`vm_sim.sh boot` deploys committed code only**: the boot script clones `REF` from
  `file://<repo>`. Commit first; uncommitted edits print a `note:` and are absent from the VM.
- **The `sniper` user can't read the session's CA bundle** (`/root/.ccr/ca-bundle.crt`), and
  `runuser` passes root's `REQUESTS_CA_BUNDLE` through, so requests fail with `Could not find a
  suitable TLS CA certificate bundle`. `vm_sim.sh` copies the bundle to `/opt/sim/ca.crt` and points
  `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE` at it.
- **A failing stub upload stops the backup early**: the backup script is `set -e`, so a stub
  `gcloud storage cp` that exits 1 ends it after the first upload, and piping it through `| tail`
  hides the exit code. The stub lets uploads succeed and downloads fail (no backup yet).
- **The bot only buys alerts that arrive after its first scan**, and only within 180 s: the first
  scan just records where the alerts end. `both` inserts the alert 5 s after the bot starts and
  needs ~70 s more for the bot's next scan (every 4 ticks of 15 s).
- **`Session terminated, killing shell... ...killed.`** in `vm_sim.sh` output is `runuser` being
  stopped by its `timeout`: expected.

## Troubleshooting

- `run as root (container only)` from `vm_sim.sh`: it needs root for `runuser` and the system paths.
- `publish: wrote … (0 alerts listed)`: every alert in that database is under 24 h old. Seed one,
  or pass `--delay-hours 0`.
