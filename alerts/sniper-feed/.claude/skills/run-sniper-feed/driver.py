"""Agent driver for the sniper feed: things the CLI alone can't do quickly.

  seed DB            fill a scratch database with a realistic track record (aged alerts with spot
                     returns and both exit replays, one fresh alert, one near miss), so `stats` and
                     `publish` have something to show. Live alerts are rare: most scans find none.
  replay [--pool P --at ISO --price X]
                     fetch real 5-minute candles from GeckoTerminal for a pool and run both exit
                     replays (tp_sl and the bot's ladder). Defaults: JIMMY on 2026-11-25 03:20 UTC.

Run from alerts/sniper-feed:  python3 .claude/skills/run-sniper-feed/driver.py seed /tmp/feed-demo.db
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # alerts/sniper-feed

import httpx  # noqa: E402

from sniper_feed import sources  # noqa: E402
from sniper_feed.store import DEFAULT_LADDER, Store, now, replay_exit, replay_ladder  # noqa: E402

DEMO = [  # symbol, hours ago, 1h %, 24h %, ladder result, tp_sl result
    ("CATE", 30, 61.0, 140.2, ("closed", 144.0), ("tp", 50)),
    ("JIMMY", 40, -8.2, -55.1, ("closed", -34.3), ("sl", -25)),
    ("<b>FIONA</b>", 50, 0.0, -12.4, ("open", -12.4), ("open", -12.4)),  # hostile name, 0% return
    ("DCTY", 60, 12.5, 230.8, ("closed", 520.5), ("tp", 50)),
]


def seed(db: str) -> None:
    s = Store(db)
    for i, (sym, hours, r1, r24, lad, tps) in enumerate(DEMO):
        mint = f"Demo{i}Mint11111111111111111111111111111111"[:44]
        sid = s.add_signal("alert", {"mint": mint, "symbol": sym, "price": 1.0, "mcap": 1_500_000 + i * 400_000,
                                     "liquidity": 150_000, "pool": f"Demo{i}Pool1111111111111111111111111111111"[:44]},
                           [], at=now() - timedelta(hours=hours))
        s.add_outcome(sid, "1h", 1.0, 1 + r1 / 100)
        s.add_outcome(sid, "24h", 1.0, 1 + r24 / 100)
        common = {"minutes_to_exit": 30, "max_up_pct": 0, "max_down_pct": 0, "candles": 288}
        s.add_exit(sid, "ladder", {"result": lad[0], "return_pct": lad[1], **common}, {"fills": []})
        s.add_exit(sid, "tp_sl", {"result": tps[0], "return_pct": tps[1], **common}, {"tp_pct": 50, "sl_pct": 25})
    s.add_signal("alert", {"mint": "Fresh1Mint1111111111111111111111111111111111", "symbol": "FRESH", "price": 1.0},
                 [], at=now() - timedelta(minutes=5))
    s.add_signal("miss", {"mint": "Miss1Mint11111111111111111111111111111111111", "symbol": "MISS", "price": 1.0},
                 [{"rule": "bundled_max_pct", "label": "Bundled supply", "limit": 5, "value": 6.1, "ok": False}],
                 at=now() - timedelta(hours=30))
    st = s.stats()
    print(json.dumps({"db": db, "alerts": st["alerts"]["count"], "misses": st["misses"]["count"],
                      "ladder_avg_trade_pct": (st["alerts"]["exits"] or {}).get("ladder", {}).get("avg_trade_pct")}))


async def replay(pool: str, at: str, price: float) -> None:
    start = datetime.fromisoformat(at).timestamp()
    async with httpx.AsyncClient(timeout=20, headers={"user-agent": "sniper-feed-driver/1.0"}) as c:
        candles = await sources.gecko_candles(c, pool, start, 86400)
    tp = replay_exit(candles, start, price, 50, 25)
    lad = replay_ladder(candles, start, price, DEFAULT_LADDER)
    print(json.dumps({"candles": len(candles), "tp_sl": tp,
                      "ladder": {k: lad[k] for k in ("result", "return_pct", "minutes_to_exit", "tps_hit", "fills")}
                      if lad else None}, indent=1))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sd = sub.add_parser("seed")
    sd.add_argument("db")
    rp = sub.add_parser("replay")
    rp.add_argument("--pool", default="FnHWfV49ywCtGCDTyf34AVN8BiXxcgXUKqLctkrkP1gQ")   # JIMMY / SOL
    rp.add_argument("--at", default="2026-11-25T03:20:00+00:00")
    rp.add_argument("--price", type=float, default=0.002074)
    a = p.parse_args()
    if a.cmd == "seed":
        seed(a.db)
    else:
        asyncio.run(replay(a.pool, a.at, a.price))


if __name__ == "__main__":
    main()
