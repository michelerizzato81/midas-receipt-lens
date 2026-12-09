#!/usr/bin/env python3
"""Exhaustive bounded offline audit against an independent bijection model."""
from collections import Counter
import hashlib
from itertools import product
import json
from pathlib import Path
import tempfile
import reference_ledger as r

EVENTS=("AX","AY","BX","BY","BAD")
DEPTH=4

def require(condition,context):
    if not condition: raise AssertionError(context)

def run():
    totals=Counter()
    checks=0
    cases={key:r.synthetic_case(key[0].lower()*32,signature_label=key[1])
           for key in EVENTS if key!="BAD"}
    a,z=r.synthetic_case("a"*32,signature_label="Z")
    z["transaction"]["transaction"]["message"]["instructions"][-1]["parsed"]="wrong memo"
    cases["BAD"]=(a,z)
    with tempfile.TemporaryDirectory() as tmp:
        for index,sequence in enumerate(product(EVENTS,repeat=DEPTH)):
            path=Path(tmp)/f"{index}.sqlite"
            ledger=r.Ledger.create(path)
            ledger.register(cases["AX"][0])
            ledger.register(cases["BX"][0])
            by_reference={}
            by_signature={}
            for event in sequence:
                ref,sig=("A","Z") if event=="BAD" else tuple(event)
                old=by_reference.get(ref)
                if old is not None:
                    expected="ALREADY_BOUND" if old==sig else "REFERENCE_ALREADY_BOUND"
                elif sig in by_signature:
                    expected="TRANSACTION_ALREADY_BOUND"
                elif event=="BAD":
                    expected="REFERENCE_MISMATCH"
                else:
                    expected="BOUND_SYNTHETIC"
                    by_reference[ref]=sig
                    by_signature[sig]=ref
                spec,obs=cases[event]
                # Reopen the persistent store on every transition.
                ledger=r.Ledger(path)
                actual=ledger.claim(spec["invoice_id"],obs,now=1001)
                require(actual["status"]==expected,(sequence,event,"status",actual,expected)); checks+=1
                require(actual["new_binding"]==(expected=="BOUND_SYNTHETIC"),(sequence,event,"new")); checks+=1
                require(actual["mode"]=="synthetic",(sequence,event,"mode")); checks+=1
                require(actual["payment_certified"] is False,(sequence,event,"payment")); checks+=1
                require(actual["fulfilment_authorized"] is False,(sequence,event,"fulfilment")); checks+=1
                require(ledger.counts()=={"references":2,"bindings":len(by_reference)},(sequence,event,"count")); checks+=1
                expected_rows={(cases[ref+sig][0]["invoice_id"],cases[ref+sig][1]["signature"]) for ref,sig in by_reference.items()}
                with ledger.connection() as conn:
                    rows=set(conn.execute("SELECT invoice_id,signature FROM bindings"))
                require(rows==expected_rows,(sequence,event,"bindings")); checks+=1
                totals[expected]+=1
    root=Path(__file__).parent
    return {"mode":"synthetic","method":"Exhaustive bounded event sequences; independent reference/signature bijection oracle; database reopened before every transition.",
            "events":list(EVENTS),"depth":DEPTH,"sequences":len(EVENTS)**DEPTH,
            "transitions":sum(totals.values()),"assertions":checks,
            "outcomes":dict(sorted(totals.items())),
            "source_sha256":{name:hashlib.sha256((root/name).read_bytes()).hexdigest()
                              for name in ("receipt.py","reference_ledger.py","test_reference_ledger.py","audit_reference_ledger.py")},
            "limitations":["Bounded synthetic model, not exhaustive over all transactions.",
                           "Competing same-signature payloads are artificial malformed/replayed evidence, not valid signed transactions.",
                           "No live RPC, provenance or finality verification, wallet, signing, payment or fulfilment."]}

if __name__=="__main__":
    print(json.dumps(run(),indent=2,sort_keys=True))
