"""Agent driver for the trading bot. Always dry run: it forces SOLBOT_LIVE=no and refuses otherwise.

  smoke [--ticks N] [--interval S] [--mint M --symbol S]
        the real Bot with live Jupiter prices: one tick to start the feed cursor, inject an alert,
        one scan tick (simulated buy), then N manage ticks S seconds apart; prints the report.
  ladder
        the real Bot against a scripted price path (fake Jupiter, fake clock): buys at 1.0x, takes
        TP1 at 2.1x and TP2 at 4.2x, then a minute closing at 1.5x breaks the 2x ratchet. Prints
        every journal row and the P&L. For changes to manage()/sell()/the ladder.
  newfeed DB          create an empty feed database (the feed's `signals` table) for the real loop
  alert DB [--mint M --symbol S]
                      insert a fresh alert into a feed database, as the feed would

Run from bots/solbot:  python3 .claude/skills/run-solbot/driver.py smoke
"""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

BOT_DIR = Path(__file__).resolve().parents[3]  # bots/solbot
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
SCHEMA = "CREATE TABLE IF NOT EXISTS signals (id INTEGER PRIMARY KEY, kind TEXT, mint TEXT, symbol TEXT, at TEXT, price REAL)"


def insert_alert(db, mint, symbol, at=None):
    con = sqlite3.connect(db)
    con.execute(SCHEMA)
    at = at or datetime.now(timezone.utc).isoformat()
    con.execute("INSERT INTO signals (kind, mint, symbol, at, price) VALUES ('alert', ?, ?, ?, 0)", (mint, symbol, at))
    con.commit()
    con.close()
    print(f"alert: {symbol} {mint} at {at}")


def load_bot(state_dir, feed_db):
    """Import the bot with a scratch state dir, the given feed, and no way to trade or ping."""
    os.environ.update({"SOLBOT_STATE_DIR": str(state_dir), "FEED_DB": str(feed_db), "ENTRY_SOURCE": "feed",
                       "SOLBOT_LIVE": "no", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""})  # beats any .env
    sys.path.insert(0, str(BOT_DIR))
    import bot
    import config
    if not config.DRY_RUN:
        sys.exit("refusing: config.DRY_RUN is False")
    return bot, config


def smoke(args):
    tmp = Path(tempfile.mkdtemp(prefix="solbot-smoke-"))
    db = tmp / "feed.db"
    sqlite3.connect(db).execute(SCHEMA)
    bot, config = load_bot(tmp, db)
    b = bot.Bot()
    b.tick(0)                                  # first scan: cursor starts at the latest alert
    insert_alert(db, args.mint, args.symbol)
    b.tick(config.SCAN_EVERY_TICKS)            # scan tick: buys the alert (simulated)
    pos = b.positions.get(args.mint)
    if not pos:
        sys.exit("FAIL: no position opened (see the [scan]/BUY lines above)")
    for i in range(args.ticks):
        time.sleep(args.interval)
        b.tick(1)                              # manage-only tick
        p = b.positions.get(args.mint)
        if p:
            print(f"tick {i + 1}: high water ${p.high_water:.10g}, tokens left {p.tokens_remaining}")
    bot.report()
    print(f"state: {tmp}")


class ScriptedJupiter:
    def __init__(self, mint):
        self.mint, self.mult, self.wallet = mint, 1.0, None

    def price_info(self, mints):
        px = {"So11111111111111111111111111111111111111112": (100.0, 9), self.mint: (0.00002 * self.mult, 6)}
        return {m: {"usdPrice": px[m][0], "decimals": px[m][1]} for m in mints if m in px}

    def prices(self, mints):
        return {m: v["usdPrice"] for m, v in self.price_info(mints).items()}

    def price(self, mint):
        return self.prices([mint]).get(mint)


def ladder(_args):
    tmp = Path(tempfile.mkdtemp(prefix="solbot-ladder-"))
    db = tmp / "feed.db"
    sqlite3.connect(db).execute(SCHEMA)
    bot, config = load_bot(tmp, db)
    from clients import FeedSource
    clock = [1_800_000_000.0]
    jup = ScriptedJupiter(BONK)
    b = bot.Bot(jup=jup, feed=FeedSource(str(db)), clock=lambda: clock[0], sleep=lambda s: None)
    b.tick(0)
    insert_alert(db, BONK, "SCRIPTED", datetime.fromtimestamp(clock[0], timezone.utc).isoformat())
    b.tick(config.SCAN_EVERY_TICKS)
    entry = b.positions[BONK].entry_price
    path = [1.0, 2.1, 2.0, 4.2, 3.0, 1.5, 1.5]   # multiples of the quoted price at alert time
    for m in path:
        clock[0] += 60                          # one minute per step, so minute closes form
        jup.mult = m
        b.tick(1)
        state = b.positions.get(BONK)
        print(f"price {m:.1f}x (vs entry {0.00002 * m / entry:.2f}x): "
              + (f"tokens left {state.tokens_remaining}, TPs hit {state.tp_hits}" if state else "CLOSED"))
    rows = [json.loads(line) for line in (tmp / "trades.jsonl").read_text().splitlines()]
    for r in rows:
        print(f"  {r['side']:<5} {r.get('reason', ''):<22} sol {r.get('sol', 0):+.4f}")
    bot.report()


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("smoke")
    s.add_argument("--ticks", type=int, default=3)
    s.add_argument("--interval", type=float, default=5)
    s.add_argument("--mint", default=BONK)
    s.add_argument("--symbol", default="Bonk")
    sub.add_parser("ladder")
    n = sub.add_parser("newfeed")
    n.add_argument("db")
    a = sub.add_parser("alert")
    a.add_argument("db")
    a.add_argument("--mint", default=BONK)
    a.add_argument("--symbol", default="Bonk")
    args = p.parse_args()
    if args.cmd == "smoke":
        smoke(args)
    elif args.cmd == "ladder":
        ladder(args)
    elif args.cmd == "newfeed":
        sqlite3.connect(args.db).execute(SCHEMA)
        print(f"feed database ready: {args.db}")
    else:
        insert_alert(args.db, args.mint, args.symbol)


if __name__ == "__main__":
    main()
