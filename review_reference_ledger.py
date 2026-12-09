#!/usr/bin/env python3
"""Reproduce the synthetic reference ledger review; no network access."""
import argparse
from copy import deepcopy
from html import escape
import json
from pathlib import Path
import tempfile
import reference_ledger as r

def run():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"review.sqlite"
        ledger=r.Ledger.create(path)
        a,x=r.synthetic_case("a"*32,signature_label="A")
        b,y=r.synthetic_case("b"*32,signature_label="B")
        c,z=r.synthetic_case("c"*32,asset="USDC",signature_label="C")
        d,w=r.synthetic_case("d"*32,signature_label="D")
        for spec in (a,b,c,d):
            ledger.register(spec)
        rows=[]
        def attempt(label,spec,obs,expected,now=1001):
            out=r.Ledger(path).claim(spec["invoice_id"],obs,now=now)
            if out["status"]!=expected: raise AssertionError((label,out,expected))
            rows.append({"scenario":label,**out,"stored_bindings":ledger.counts()["bindings"]})
        attempt("Valid reference A",a,x,"BOUND_SYNTHETIC")
        attempt("Exact repeat of A",a,x,"ALREADY_BOUND")
        attempt("Reuse A transaction for B",b,x,"TRANSACTION_ALREADY_BOUND")
        bad=deepcopy(y)
        bad["transaction"]["transaction"]["message"]["instructions"][-1]["parsed"]="wrong memo"
        attempt("Incorrect reference memo",b,bad,"REFERENCE_MISMATCH")
        attempt("Independent reference B",b,y,"BOUND_SYNTHETIC")
        changed=deepcopy(x)
        changed["transaction"]["transaction"]["message"]["instructions"][-1]["parsed"]="changed"
        attempt("Altered evidence for bound signature",a,changed,"EVIDENCE_CONFLICT")
        attempt("Canonical USDC reference C",c,z,"BOUND_SYNTHETIC")
        attempt("Expired reference D",d,w,"REFERENCE_NOT_ACTIVE",now=1101)
        return {"mode":"synthetic","cases":rows,"counts":ledger.counts(),
                "payment_certified":False,"fulfilment_authorized":False}

def render(report):
    if report["mode"]!="synthetic": raise ValueError("Synthetic report required")
    rows="".join("<tr><td>"+escape(item["scenario"])+"</td><td><code>"+escape(item["status"])+"</code></td><td>"+str(item["stored_bindings"])+"</td></tr>" for item in report["cases"])
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>MIDAS Receipt Lens | Synthetic Reference Ledger</title>
<style>body{font:16px/1.6 system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 20px;color:#1b2837;background:#f8fafc}h1{font-size:clamp(25px,5vw,36px);line-height:1.2}h2{font-size:20px}.eyebrow{font-size:12px;font-weight:700;letter-spacing:1.6px;color:#475569}.table{overflow-x:auto}table{width:100%;border-collapse:collapse;background:white}th,td{text-align:left;padding:12px;border-bottom:1px solid #dce2e8}th{background:#e8eef4}code{font-size:12px;overflow-wrap:anywhere}p{max-width:76ch}a{color:#154a85}</style></head>
<body><p class="eyebrow">MIDAS / RECEIPT LENS / OFFLINE REVIEW</p>
<h1>Reference binding and replay prevention</h1>
<p><strong>Synthetic evidence only.</strong> The lab binds immutable reference terms to a SHA-256 memo and accepts at most one synthetic transaction per reference and one reference per network/signature in a single SQLite ledger. Exact retries are idempotent.</p>
<h2>Reproducible demonstration</h2><p>Each row is produced by reopening the same temporary SQLite database and executing the listed claim. No wallet or live transaction is involved.</p>
<div class="table"><table><thead><tr><th>Scenario</th><th>Result</th><th>Stored bindings</th></tr></thead><tbody>"""+rows+"""</tbody></table></div>
<h2>Scope and limitations</h2><p>These are artificial parsed transaction fixtures, not independently authenticated blockchain evidence. This lab does not certify payment or authorize fulfilment. It does not prevent rollback or replacement of the entire database, or coordinate independent ledgers. A live implementation would need trusted finalized transaction acquisition, reference issuance, reconciliation and protected persistent storage.</p>
<p><a href="https://github.com/michelerizzato81/midas-receipt-lens">Source and reproducibility instructions</a></p></body></html>\n"""

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--html",type=Path)
    args=p.parse_args()
    report=run()
    if args.html: args.html.write_text(render(report),encoding="utf-8")
    print(json.dumps(report,indent=2,sort_keys=True))
