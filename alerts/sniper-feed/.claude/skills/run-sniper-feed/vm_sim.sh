#!/usr/bin/env bash
# Rehearse deploy/vm-startup.sh in this container: the real boot script runs as root with stub
# curl (instance metadata) / gcloud / apt-get / systemctl on PATH, then the generated services run as
# the locked-down `sniper` user. Container-only: it writes /opt/quasi, /opt/*-venv, /usr/local/bin,
# /etc/systemd/system, /var/lib/sniper-feed and creates the `sniper` user.
#
#   vm_sim.sh boot           run vm-startup.sh (clones the COMMITTED code of the current branch)
#   vm_sim.sh both [SECS]    feed + bot together, inject a BONK alert, show both logs (default 85s)
#   vm_sim.sh feed [SECS]    run only the feed service (default 75s)
#   vm_sim.sh backup         run the hourly backup + publish once, show the gcloud calls it made
#   vm_sim.sh calls          every stubbed gcloud/systemctl/apt-get call so far
#   vm_sim.sh fresh          delete the simulated VM's databases and bot state
#
# Env: SIM_BOT=1|0, SIM_LIVE=no|yes, SIM_SEND=0|1, SIM_PUBLIC=<bucket or empty>, REF=<branch>.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (container only)" >&2; exit 1; }
FEED_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"          # alerts/sniper-feed
REPO_ROOT="$(git -C "$FEED_DIR" rev-parse --show-toplevel)"
REF="${REF:-$(git -C "$REPO_ROOT" branch --show-current)}"
SIM=/opt/sim
STATE=/var/lib/sniper-feed

stubs() {
  mkdir -p "$SIM/bin"; touch "$SIM/calls"; chmod 666 "$SIM/calls"
  cat > "$SIM/bin/curl" <<EOF
#!/bin/bash
case "\$*" in
  *attributes/sniper-repo*) echo -n "file://$REPO_ROOT";;
  *attributes/sniper-ref*) echo -n "$REF";;
  *attributes/sniper-bucket*) echo -n "test-bucket";;
  *attributes/sniper-send*) echo -n "${SIM_SEND:-0}";;
  *attributes/sniper-public-bucket*) echo -n "${SIM_PUBLIC-test-public}";;
  *attributes/solbot-enabled*) echo -n "${SIM_BOT:-1}";;
  *attributes/solbot-live*) echo -n "${SIM_LIVE:-no}";;
  *) exec /usr/bin/curl "\$@";;
esac
EOF
  cat > "$SIM/bin/gcloud" <<'EOF'
#!/bin/bash
echo "gcloud $* (user $(id -un))" >> /opt/sim/calls
case "$*" in
  *sniper-feed-moby-api-key*) echo -n proxy-injected;;   # the session proxy injects the real key
  *secrets*) exit 1;;                                     # every other secret: not set
  "storage ls"*) exit 1;;                                 # no backups exist yet
  "storage cp -q gs://"*) exit 1;;                        # downloads fail
  "storage cp"*) exit 0;;                                 # uploads succeed
esac
EOF
  printf '#!/bin/bash\necho "apt-get $*" >> /opt/sim/calls\n' > "$SIM/bin/apt-get"
  printf '#!/bin/bash\necho "systemctl $*" >> /opt/sim/calls\n' > "$SIM/bin/systemctl"
  chmod 755 "$SIM"/bin/*
  # The sniper user can't read the session's CA bundle under /root: give it a readable copy.
  cp "${REQUESTS_CA_BUNDLE:-/root/.ccr/ca-bundle.crt}" "$SIM/ca.crt" 2>/dev/null || cp /etc/ssl/certs/ca-certificates.crt "$SIM/ca.crt"
  chmod -R a+rX "$SIM"
}

as_sniper() {  # as_sniper SECONDS LOGFILE COMMAND...  (runs in the app's directory, like systemd)
  local secs="$1" log="$2"; shift 2
  timeout "$secs" runuser -u sniper -- env PATH="$SIM/bin:/usr/bin:/bin" HOME="$STATE" \
    SSL_CERT_FILE="$SIM/ca.crt" REQUESTS_CA_BUNDLE="$SIM/ca.crt" CURL_CA_BUNDLE="$SIM/ca.crt" "$@" > "$log" 2>&1 || true
}

alert() {  # insert a fresh alert the bot will buy (the feed's real output table)
  python3 - "$STATE/feed.db" <<'PYEOF'
import sqlite3, sys
from datetime import datetime, timezone
con = sqlite3.connect(sys.argv[1])
con.execute("INSERT INTO signals (kind, mint, symbol, pool, at, price, mcap, liquidity, failed, checks) VALUES "
            "('alert', 'DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263', 'Bonk', NULL, ?, 0.0000022, 0, 0, '', '[]')",
            (datetime.now(timezone.utc).isoformat(),))
con.commit()
print("alert inserted:", datetime.now(timezone.utc).strftime("%H:%M:%S"))
PYEOF
}

case "${1:-}" in
  boot)
    if [ -n "$(git -C "$REPO_ROOT" status --porcelain)" ]; then
      echo "note: uncommitted changes are NOT in the simulated VM (it clones $REF from git)" >&2
    fi
    git config --global --get-all safe.directory | grep -qx '\*' || git config --global --add safe.directory '*'
    stubs
    PATH="$SIM/bin:$PATH" bash "$FEED_DIR/deploy/vm-startup.sh"
    echo "--- generated: $(ls /usr/local/bin | grep -E 'sniper|solbot' | tr '\n' ' ')"
    grep systemctl "$SIM/calls" | tail -6 ;;
  feed)
    cd /opt/quasi/alerts/sniper-feed && as_sniper "${2:-75}" "$SIM/feed.log" /usr/local/bin/sniper-feed-run
    cat "$SIM/feed.log" ;;
  both)
    secs="${2:-85}"
    (cd /opt/quasi/alerts/sniper-feed && as_sniper "$secs" "$SIM/feed.log" /usr/local/bin/sniper-feed-run) &
    sleep 8   # the feed creates its database on start
    (cd /opt/quasi/bots/solbot && as_sniper "$((secs - 8))" "$SIM/bot.log" /usr/local/bin/solbot-run) &
    sleep 5   # the bot's first scan only notes where the alerts end; buys come after
    alert
    wait
    echo "--- feed log"; cat "$SIM/feed.log"; echo "--- bot log"; cat "$SIM/bot.log" ;;
  backup)
    : > "$SIM/calls"
    cd /opt/quasi/alerts/sniper-feed && runuser -u sniper -- env PATH="$SIM/bin:/usr/bin:/bin" HOME="$STATE" \
      /usr/local/bin/sniper-feed-backup
    echo "--- gcloud calls"; cat "$SIM/calls" ;;
  calls) cat "$SIM/calls" ;;
  fresh)
    rm -f /var/lib/sniper-feed/feed.db /var/lib/sniper-feed/backup.db /var/lib/sniper-feed/stats.json \
      /var/lib/sniper-feed/solbot/state.json /var/lib/sniper-feed/solbot/state.json.bak \
      /var/lib/sniper-feed/solbot/trades.jsonl
    echo "simulated VM state cleared" ;;
  *) sed -n '2,16p' "$0"; exit 1 ;;
esac
