---
name: run-track-record
description: Build, run, test and drive the sniper feed's public track-record page (web/track-record, deployed on Vercel). Use when asked to run, serve, preview or screenshot the page, check its layout on desktop, phone or dark mode, test /api/stats, or debug its Vercel deploy.
---

The page is static files in `public/` plus one Python function, `api/stats.py` (`GET /api/stats`,
which fetches the `stats.json` the feed VM publishes and lets Vercel's CDN cache it). Drive it
with two helpers in this skill:
- `serve.py`: serves it the way Vercel does. It runs the real, unmodified function, applies the
  `vercel.json` headers, and serves the stats file over local HTTPS.
- `shoot.js`: Playwright. It takes desktop, phone and dark-mode screenshots and prints what
  rendered.

All paths are relative to `web/track-record/`.

## Prerequisites

`python3` (standard library only), `openssl`, and Node with the preinstalled Playwright
(`require('playwright')`). The tests need `pytest`.

## Run (agent path)

Serve the bundled sample track record (4 listed alerts; one named `<b>FIONA</b>` with a 0.0%
return, to check escaping and neutral colouring), wait for the function, then shoot:

```bash
nohup python3 .claude/skills/run-track-record/serve.py --stats .claude/skills/run-track-record/sample-stats.json --join https://t.me/example > /tmp/track-record.log 2>&1 &
timeout 20 bash -c 'until curl -sf localhost:8766/api/stats >/dev/null; do sleep 0.5; done'
node .claude/skills/run-track-record/shoot.js http://127.0.0.1:8766 /tmp/track-shots
```

`shoot.js` prints one line per shot and exits 1 on any page or console error, including CSP
violations:

```
desktop {"alerts":"5","listed":["CATE","JIMMY","<b>FIONA</b>","DCTY"],"empty":null,"cta":"https://t.me/example","overflow":false}
phone {...same...}
desktop-dark {...same...}
errors: (none)
```

Then **open** `/tmp/track-shots/desktop.png`, `phone.png` and `desktop-dark.png` and look at
them. On the phone, the table shows only Posted, Token and Bot exits, with no sideways scroll.

To check the function's own response (cache header and CSP header):

```bash
curl -s -D - localhost:8766/api/stats -o /dev/null | grep -iE "^HTTP|cache-control|content-security"
```

For other data, pass any `stats.json` to `--stats`: the feed's run skill makes one with
`driver.py seed` + `sniper_feed publish` (`/tmp/feed-demo-stats.json`), or use a real one from the VM.
Without `--join` the call-to-action button stays hidden.

Stop (both servers are one process):

```bash
lsof -ti:8766 -sTCP:LISTEN | xargs -r kill
```

## Test

```bash
python3 -m pytest -q tests
```

`3 passed`: the function runs in a local server with the fetch stubbed.

## Run (human path)

Vercel project → Root Directory `web/track-record`, framework preset **Other**, env `STATS_URL`
(the VM's public `stats.json` URL) and optionally `JOIN_URL`; every push deploys. Not possible from
this container: no Vercel login.

## Gotchas

- **The function only takes an `https://` STATS_URL**, so `serve.py` serves the stats file over
  local HTTPS with a throwaway self-signed certificate and sets `SSL_CERT_FILE` to trust it.
- **The session's HTTPS proxy catches `https://localhost`**: without `NO_PROXY`, the function's
  fetch dies with `URLError <urlopen error [Errno 104] Connection reset by peer>`. `serve.py` adds
  `localhost,127.0.0.1` to `NO_PROXY`.
- **A plain static server would hide CSP problems**: `vercel.json` sets a strict
  Content-Security-Policy (no inline scripts or styles) that only Vercel applies. `serve.py` sends
  the same headers, so a violation becomes a console error that `shoot.js` fails on.
- **The Vercel project's Root Directory decides everything**: pointed anywhere else (the
  `sniper-feed` project was set to `alerts/sniper-feed`), every deploy shows `Error` with nothing in
  the code to fix. Without a Vercel login, read the setting from vercel[bot]'s PR comment, whose
  `[vc]: #…:<payload>` line is base64 JSON (replace `10` with the PR number):

  ```bash
  gh api repos/kgoodeee93/Quasi/issues/10/comments --jq '.[] | select(.user.login=="vercel[bot]") | .body' | head -1 | sed -E 's/^\[vc\]: #[^:]+:([A-Za-z0-9+/=]+).*/\1/' | base64 -d | python3 -c "import json,sys; print([(p['name'], p.get('rootDirectory'), p.get('nextCommitStatus')) for p in json.load(sys.stdin)['projects']])"
  ```

  It printed `[('sniper-feed', 'alerts/sniper-feed', 'FAILED')]`.
- **`sample-stats.json` is a snapshot** (alerts dated Nov 28–29, 2026). Regenerate it from the
  feed skill's seed + publish if the format changes.
- `.vercelignore` keeps `.claude/` and `tests/` out of Vercel uploads.

## Troubleshooting

- Page shows "The track record couldn't be loaded right now. Try again in a minute." and
  `shoot.js` exits 1 with `Failed to load resource: the server responded with a status of 502`:
  `/api/stats` failed. `curl localhost:8766/api/stats` shows why: `{"error": "track record
  unavailable (ValueError)"}` when `--stats` isn't a sniper-feed stats.json (or `STATS_URL` is
  missing or not `https://`), `(URLError)` when the stats URL can't be reached.
