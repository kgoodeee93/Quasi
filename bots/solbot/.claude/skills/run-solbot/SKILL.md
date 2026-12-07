---
name: run-solbot
description: Build, run, test and drive the Solana memecoin trading bot (bots/solbot) in dry run. Use when asked to run or start the bot, smoke-test it, check a change to buying, selling, stops, take-profits or the exit ladder, feed it an alert, read its P&L report, or run its tests.
---

The bot is a Python loop (`bot.py`) that buys the sniper feed's alerts and manages the exits. It
reads the alerts from the feed's SQLite `signals` table. Drive it with
`.claude/skills/run-solbot/driver.py`, which imports the real `Bot` with a scratch state dir,
forces dry run and steps its ticks directly, so a check takes seconds instead of the loop's
60-second scans. The real loop is the second path below.

All paths are relative to `bots/solbot/`. Everything here is dry run: no wallet key, nothing signed.

## Prerequisites

Python 3.11 and outbound HTTPS to api.jup.ag (Jupiter's price API works without a key).

```bash
python3 -m pip install -q -r requirements-dev.txt
```

## Run (agent path)

**Smoke with live prices.** The run goes: first tick (sets the feed cursor) → a BONK alert is
inserted → scan tick (simulated buy at the live Jupiter price) → 3 manage ticks 5 s apart →
P&L report:

```bash
python3 .claude/skills/run-solbot/driver.py smoke
```

Look for `[scan] FEED ALERT Bonk`, then `BUY  Bonk (...) with 0.2 SOL [dry run]` and
`filled: <~6.7e11> base units @ $<price>`, three `tick N:` lines, and a report with
`"buys": 1, "closed": 0`. It prints the scratch state dir (`trades.jsonl`, `state.json`) last, and
exits 1 with `FAIL: no position opened` if nothing was bought. `--ticks N --interval S` set the
manage ticks; `--mint M --symbol S` pick another token.

**The exit ladder on a scripted price path** (fake Jupiter, fake clock; use for any change to
`manage()`, `sell()`, the stops or `config.py`'s ladder):

```bash
python3 .claude/skills/run-solbot/driver.py ladder
```

Expected: a buy at 1.0x, `TP1 @ 2.0x` on the 2.1x spike with 85% still held, `TP2 @ 4.0x` on 4.2x,
then `ratchet stop (lock 2.0x)` once a minute closes at 1.5x. The journal shows
`buy -0.2000`, `+0.0618`, `+0.2058`, `+0.1764`, and `close +0.2440` SOL; the report shows 1 closed,
1 win.

**The real loop.** The feed's database must exist before the bot starts, and the alert must be
inserted after the bot starts:

```bash
RUN=$(mktemp -d /tmp/solbot-run-XXXX)
python3 .claude/skills/run-solbot/driver.py newfeed $RUN/feed.db
(SOLBOT_LIVE=no SOLBOT_STATE_DIR=$RUN ENTRY_SOURCE=feed FEED_DB=$RUN/feed.db PYTHONUNBUFFERED=1 timeout 90 python3 bot.py > $RUN/bot.log 2>&1 &)
sleep 5 && python3 .claude/skills/run-solbot/driver.py alert $RUN/feed.db
sleep 80 && cat $RUN/bot.log && SOLBOT_STATE_DIR=$RUN python3 bot.py report
```

The buy lands on the second scan, about 60 s in. To run the bot next to the feed on a simulated VM,
use the feed's skill (`alerts/sniper-feed`, `vm_sim.sh both`).

## Test

```bash
python3 -m pytest -q tests
```

`18 passed`, everything faked (no network, nothing signed).

## Run (human path)

`cp .env.example .env && python3 bot.py` loops every 15 s until Ctrl-C (dry run unless the
environment says `SOLBOT_LIVE=yes`). On the VM it's the `solbot` systemd service installed by
`alerts/sniper-feed/deploy/deploy-vm.sh`. Going live is the owner's decision, never an agent's:
don't set `SOLBOT_LIVE=yes` here.

## Gotchas

- **`pip` here belongs to another Python** (3.13; `python3` is 3.11): `pip install solders`
  "succeeded" and `import solders` still failed. Always `python3 -m pip`.
- **`bot.py` loads `.env` when imported, and `config.py` reads `SOLBOT_LIVE` from the
  environment.** A stray `.env` could switch a run to live. The driver sets `SOLBOT_LIVE=no` and
  blank Telegram settings before importing (`load_dotenv` never overrides a variable that's
  already set) and refuses to run if `config.DRY_RUN` is False. Pass `SOLBOT_LIVE=no` to the real
  loop too.
- **The first scan only records where the alerts end**: alerts already in the database when the
  bot starts are never bought, and any alert older than 180 s is skipped. Insert alerts after the
  bot starts.
- **A feed database created after the bot starts** logs `[feed] read failed: unable to open
  database file` once, then the cursor starts at 0 and the next alert is bought. Before this was
  fixed, the bot skipped that alert. On a fresh VM both services start together, so this is the
  normal first-boot path.
- **Prices are live in `smoke`**: amounts and P&L change every run. Assert on the lines and
  counts, not the numbers. Within a few ticks nothing hits a stop or a take-profit; `ladder` is
  how to see the exits.

## Troubleshooting

- `ladder` sells everything right after `TP1`: the new breakeven stop was confirmed by the minute
  that closed before the spike. Take-profits record `stop_raised_at`, and `MinuteCloses.last_close`
  ignores minutes that ended before it.
- `no Jupiter price yet; skipped` after `[JUP] price failed: Could not find a suitable TLS CA
  certificate bundle, invalid path: …`: the process can't read the CA bundle its environment points
  at. This happens when running as another user; point `REQUESTS_CA_BUNDLE` at a readable copy (the
  feed's `vm_sim.sh` does).
