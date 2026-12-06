#!/usr/bin/env python3
"""Loopback-only Receipt Lens UI. No external API requests unless explicitly enabled."""
import argparse
import hmac
import json
import os
import pathlib
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import receipt

MAX_BODY = 4096
MAX_REQUESTS_PER_MINUTE = 6
HERE = pathlib.Path(__file__).resolve().parent
LIMITATIONS = "This is not a payment confirmation, invoice validator or historical exchange-rate service."

class App:
    def __init__(self, *, live=False, runner=None, clock=time.monotonic):
        self.live = live
        self.runner = runner or self.run_live
        self.clock = clock
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.requests = []
        self.busy = False

    def run_live(self, c, network):
        # Caller starts this application with --enable-live and supplies their own
        # authorized key via the environment. No keyless fallback or retry here.
        return receipt.run(c, network, key=os.environ.get("RECEIPT_COINGECKO_API_KEY"))

    def execute(self, payload):
        if not isinstance(payload, dict) or set(payload) != {"signature", "destination", "asset", "amount", "network", "consent"}:
            raise ValueError("Unexpected request fields")
        if payload["consent"] is not True:
            raise ValueError("Explicit consent to a one-time public lookup is required")
        if payload["network"] not in ("mainnet", "devnet"):
            raise ValueError("Invalid network")
        if not all(isinstance(payload[k],str) for k in ("signature","destination","asset","amount","network")):
            raise ValueError("Inputs must be text")
        c = receipt.cfg(payload["signature"],payload["destination"],payload["asset"],payload["amount"])
        if not self.live:
            return 403, {"error":"Live mode disabled. Use the synthetic demo or start locally with --enable-live."}
        with self.lock:
            now = self.clock()
            self.requests = [t for t in self.requests if now - t < 60]
            if self.busy or len(self.requests) >= MAX_REQUESTS_PER_MINUTE:
                return 429, {"error":"Local request limit reached. No lookup started."}
            self.busy = True
            self.requests.append(now)
        try:
            result = self.runner(c,payload["network"])
            if (not isinstance(result,dict) or result.get("mode") != "live" or result.get("network") != payload["network"] or result.get("status") not in {"MATCH","MISMATCH","FAILED","UNAVAILABLE","UNSUPPORTED"} or result.get("signature") != c["signature"] or result.get("destination") != c["destination"] or result.get("expected_asset") != c["asset"] or result.get("expected_amount") != receipt.fmt(c["expected_raw"],c["decimals"])):
                raise RuntimeError("Unexpected evidence mode")
            return 200,result
        except Exception:
            return 502,{"error":"Evidence unavailable; no payment conclusion or automatic retry."}
        finally:
            with self.lock:self.busy = False

def make_handler(app, port):
    allowed_hosts = {"127.0.0.1:"+str(port), "localhost:"+str(port)}
    allowed_origins = {"http://"+host for host in allowed_hosts}
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        server_version = "ReceiptLens"
        sys_version = ""
        def log_message(self,*args):pass  # No signature, recipient, path or request logs.
        def setup(self):
            super().setup()
            self.connection.settimeout(15)
        def headers_ok(self, post=False):
            if self.headers.get("Host") not in allowed_hosts:return False
            if post:
                if self.headers.get("Origin") not in allowed_origins:return False
                token=self.headers.get("X-Receipt-Token","")
                if not hmac.compare_digest(token,app.token):return False
            return True
        def respond(self,status,data,mime="application/json"):
            if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=True).encode()
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if not self.headers_ok():return self.respond(403,{"error":"Only the local app origin is allowed."})
            if self.path=="/api/config":
                return self.respond(200,{"live_enabled":app.live,"token":app.token,"limit":MAX_REQUESTS_PER_MINUTE,"version":receipt.VERSION})
            routes={"/":("app.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),"/app.css":("app.css","text/css; charset=utf-8"),"/demo.json":("demo.json","application/json")}
            if self.path not in routes:return self.respond(404,{"error":"Not found"})
            f,m=routes[self.path]
            return self.respond(200,(HERE/f).read_bytes(),m)
        def do_POST(self):
            if self.path!="/api/inspect":return self.respond(404,{"error":"Not found"})
            if not self.headers_ok(True):return self.respond(403,{"error":"Invalid local request origin or token."})
            if self.headers.get("Content-Type","").split(";")[0].strip()!="application/json":
                return self.respond(415,{"error":"Expected JSON"})
            if self.headers.get("Transfer-Encoding"):
                return self.respond(400,{"error":"Unsupported body framing"})
            try:
                n=int(self.headers.get("Content-Length",""))
                if not 0<n<=MAX_BODY:return self.respond(413,{"error":"Request size outside limit"})
                raw=self.rfile.read(n)
                if len(raw)!=n:raise ValueError("Incomplete body")
                def no_duplicate(pairs):
                    d={}
                    for k,v in pairs:
                        if k in d:raise ValueError("Duplicate JSON field")
                        d[k]=v
                    return d
                data=json.loads(raw,object_pairs_hook=no_duplicate)
                status,out=app.execute(data)
                return self.respond(status,out)
            except (ValueError,TypeError,UnicodeError,KeyError):
                return self.respond(400,{"error":"Invalid or incomplete request. Check the public signature, exact destination and amount."})
        def do_OPTIONS(self):return self.respond(405,{"error":"Cross-origin requests are not supported"})
    return Handler

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--enable-live",action="store_true",help="Allow one-shot user-requested public blockchain lookups; price quotes require an authorized key.")
    args=parser.parse_args()
    if not 1024<=args.port<=65535:parser.error("Choose an unprivileged port")
    app=App(live=args.enable_live)
    with ThreadingHTTPServer(("127.0.0.1",args.port),make_handler(app,args.port)) as server:
        print(f"Receipt Lens listening only on http://127.0.0.1:{args.port}/",flush=True)
        print("Live requests enabled" if app.live else "Synthetic demo only",flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=="__main__":main()
