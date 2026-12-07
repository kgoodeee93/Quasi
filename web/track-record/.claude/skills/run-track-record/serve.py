"""Serve web/track-record the way Vercel does, with the real api/stats.py.

  python3 .claude/skills/run-track-record/serve.py --stats FILE [--port 8766] [--join URL]

- public/ as static files, with the response headers from vercel.json (so a CSP violation shows up
  here, not only after deploying); GET /api/stats -> api/stats.py's handler, unmodified.
- The function only accepts an https:// STATS_URL, so FILE is served over local HTTPS with a
  self-signed certificate (openssl). SSL_CERT_FILE makes the function trust it and NO_PROXY keeps
  the request off the session's egress proxy.
"""
import argparse
import importlib.util
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # web/track-record


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stats", required=True, help="a stats.json (e.g. from `sniper_feed publish`)")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--https-port", type=int, default=8443)
    p.add_argument("--join", default="", help="JOIN_URL for the call-to-action button")
    a = p.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="track-record-"))
    (tmp / "https").mkdir()
    shutil.copy(a.stats, tmp / "https" / "stats.json")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-keyout", str(tmp / "key.pem"), "-out", str(tmp / "cert.pem"), "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], check=True, capture_output=True)
    stats_srv = ThreadingHTTPServer(("127.0.0.1", a.https_port), partial(Quiet, directory=str(tmp / "https")))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp / "cert.pem", tmp / "key.pem")
    stats_srv.socket = ctx.wrap_socket(stats_srv.socket, server_side=True)
    threading.Thread(target=stats_srv.serve_forever, daemon=True).start()

    os.environ["STATS_URL"] = f"https://localhost:{a.https_port}/stats.json"
    os.environ["SSL_CERT_FILE"] = str(tmp / "cert.pem")
    for k in ("NO_PROXY", "no_proxy"):
        os.environ[k] = ",".join(filter(None, [os.environ.get(k, ""), "localhost", "127.0.0.1"]))
    if a.join:
        os.environ["JOIN_URL"] = a.join
    else:
        os.environ.pop("JOIN_URL", None)

    spec = importlib.util.spec_from_file_location("stats", ROOT / "api" / "stats.py")
    stats = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stats)
    headers = [(h["key"], h["value"]) for rule in json.loads((ROOT / "vercel.json").read_text())["headers"]
               for h in rule["headers"]]

    class Site(Quiet):
        def end_headers(self):
            for k, v in headers:
                self.send_header(k, v)
            super().end_headers()

        def do_GET(self):
            if self.path.split("?")[0] == "/api/stats":
                return stats.handler.do_GET(self)
            return super().do_GET()

    site = ThreadingHTTPServer(("127.0.0.1", a.port), partial(Site, directory=str(ROOT / "public")))
    print(f"ready http://127.0.0.1:{a.port}  (stats from {a.stats})", flush=True)
    site.serve_forever()


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


if __name__ == "__main__":
    main()
