#!/usr/bin/env python3
"""Synthetic EUR reference lock and replay laboratory; no payment or network calls.

Uses the original Receipt Lens inspector on artificial transaction objects only.
An imported quote can be previewed, never registered. One intact private ledger
is the boundary of the uniqueness guarantee; no chain provenance is established.
"""
import argparse
from contextlib import contextmanager
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import receipt

ASSETS={"SOL":("solana",9),"USDC":(receipt.USDC,6)}
NETWORKS={"synthetic-mainnet","synthetic-devnet"}
MEMO="MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
MEMOS={MEMO,"Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}
PREFIX="MIDAS-EUR-V1:"
MAX_AGE=300
TTL=120
MAX_CENTS=100_000_000

def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)

def stamp(x):
    if type(x) is not int or not 1<=x<=2**53-1:raise ValueError("Invalid timestamp")
    return x

def rate_text(s):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{1,13}(?:\.[0-9]{1,35})?",s):
        raise ValueError("Use a bounded positive decimal EUR price")
    d=Decimal(s)
    if not d or not -20<=d.adjusted()<=12 or len(d.as_tuple().digits)>35:
        raise ValueError("Price outside bounds")
    out=format(d,"f")
    return out.rstrip("0").rstrip(".") if "." in out else out

def preview(cents,asset,quote,issued_at):
    """Quote freshness and conversion only. No executable price or offer."""
    stamp(issued_at)
    if type(cents) is not int or not 1<=cents<=MAX_CENTS or asset not in ASSETS:
        raise ValueError("Unsupported amount or asset")
    if not isinstance(quote,dict) or set(quote)!={"mode","asset_id","eur_per_unit","timestamp"}:
        raise ValueError("Invalid quote schema")
    ident,decimals=ASSETS[asset]
    if quote["mode"] not in ("synthetic","imported_unverified") or quote["asset_id"]!=ident:
        raise ValueError("Quote mode or exact asset mismatch")
    at=stamp(quote["timestamp"])
    if not 0<=issued_at-at<MAX_AGE:raise ValueError("Stale or future quote")
    expiry=min(issued_at+TTL,at+MAX_AGE);stamp(expiry)
    rate=rate_text(quote["eur_per_unit"])
    price=Fraction(rate)
    target=Fraction(cents,100)
    units=target*10**decimals/price
    raw=-(-units.numerator//units.denominator)
    if not 0<raw<=receipt.U64:raise ValueError("Token amount outside u64")
    premium=Fraction(raw,10**decimals)*price-target
    if not 0<=premium<price/10**decimals or premium>Fraction(1,100):
        raise ValueError("Rounding premium exceeds one cent")
    return {"mode":quote["mode"],"asset":asset,"asset_id":ident,"eur_cents":cents,
            "eur_per_unit":rate,"quote_at":at,"issued_at":issued_at,"expires_at":expiry,
            "amount_raw":str(raw),"rounding":"ceiling_to_atomic_unit",
            "premium_eur_exact":str(premium),"payment_certified":False}

def lock(invoice_id,network,destination,recipient_authority,cents,asset,quote,issued_at):
    if not isinstance(invoice_id,str) or not re.fullmatch(r"[0-9a-f]{32}",invoice_id):
        raise ValueError("Unique 128-bit hexadecimal identifier required")
    if network not in NETWORKS or not isinstance(quote,dict) or quote.get("mode")!="synthetic":
        raise ValueError("Synthetic references only")
    receipt.valid58(destination,32)
    if asset=="USDC":receipt.valid58(recipient_authority,32)
    elif recipient_authority is not None:raise ValueError("Native SOL has no token authority")
    return {**preview(cents,asset,quote,issued_at),"invoice_id":invoice_id,"network":network,
            "destination":destination,"recipient_authority":recipient_authority}

def validate(terms):
    if not isinstance(terms,dict):raise ValueError("Invalid terms")
    quote={"mode":terms["mode"],"asset_id":terms["asset_id"],"eur_per_unit":terms["eur_per_unit"],"timestamp":terms["quote_at"]}
    expected=lock(terms["invoice_id"],terms["network"],terms["destination"],terms["recipient_authority"],terms["eur_cents"],terms["asset"],quote,terms["issued_at"])
    if canonical(terms)!=canonical(expected):raise ValueError("Noncanonical or altered terms")
    return expected

def reference(terms):
    return PREFIX+hashlib.sha256(canonical(validate(terms)).encode("ascii")).hexdigest()

def outcome(status,new=False):
    return {"mode":"synthetic","status":status,"new_binding":new,"payment_certified":False,"fulfilment_authorized":False}

SCHEMA="""
CREATE TABLE metadata (id INTEGER PRIMARY KEY CHECK(id=1),version TEXT NOT NULL);
INSERT INTO metadata VALUES(1,'eur-v1-synthetic');
CREATE TABLE refs (invoice_id TEXT PRIMARY KEY NOT NULL, terms TEXT NOT NULL,
 reference TEXT NOT NULL UNIQUE, network TEXT NOT NULL, UNIQUE(invoice_id,network));
CREATE TABLE bindings (network TEXT NOT NULL, signature TEXT NOT NULL,
 invoice_id TEXT NOT NULL UNIQUE,evidence_sha256 TEXT NOT NULL,
 PRIMARY KEY(network,signature),FOREIGN KEY(invoice_id,network) REFERENCES refs(invoice_id,network));
"""

class Ledger:
    def __init__(self,path):
        self.path=Path(path).absolute()
        if not self.path.is_file() or self.path.is_symlink():raise ValueError("Existing private ledger required")
        with self.transaction() as con:pass
    @classmethod
    def create(cls,path):
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        con=sqlite3.connect(path)
        try:con.executescript("BEGIN IMMEDIATE;"+SCHEMA+"COMMIT;")
        finally:con.close()
        return cls(path)
    @contextmanager
    def transaction(self):
        con=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=10,isolation_level=None)
        try:
            con.execute("PRAGMA foreign_keys=ON");con.execute("PRAGMA synchronous=FULL")
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT version FROM metadata WHERE id=1").fetchone()!=("eur-v1-synthetic",):raise ValueError("Incompatible ledger")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:con.execute("ROLLBACK")
            raise
        finally:con.close()
    def register(self,terms):
        t=validate(terms);encoded=canonical(t);ref=reference(t)
        with self.transaction() as con:
            old=con.execute("SELECT terms,reference FROM refs WHERE invoice_id=?",(t["invoice_id"],)).fetchone()
            if old:
                if old!=(encoded,ref):raise ValueError("Immutable terms conflict")
            else:con.execute("INSERT INTO refs VALUES(?,?,?,?)",(t["invoice_id"],encoded,ref,t["network"]))
        return ref
    def claim(self,invoice_id,obs,now):
        stamp(now)
        if not isinstance(invoice_id,str) or not re.fullmatch(r"[0-9a-f]{32}",invoice_id):raise ValueError("Invalid invoice identifier")
        try:
            if not isinstance(obs,dict) or set(obs)!={"mode","network","signature","transaction"} or obs["mode"]!="synthetic" or obs["network"] not in NETWORKS:raise ValueError()
            receipt.valid58(obs["signature"],64)
            blob=canonical(obs).encode("ascii")
            if len(blob)>1_000_000:raise ValueError()
            obs=json.loads(blob);fp=hashlib.sha256(blob).hexdigest()
        except (ValueError,TypeError,KeyError,RecursionError,OverflowError):return outcome("INVALID_SYNTHETIC_EVIDENCE")
        with self.transaction() as con:
            row=con.execute("SELECT terms,reference FROM refs WHERE invoice_id=?",(invoice_id,)).fetchone()
            if row is None:return outcome("UNKNOWN_REFERENCE")
            t=validate(json.loads(row[0]))
            if row[1]!=reference(t):raise ValueError("Reference corrupted")
            net,sig=obs["network"],obs["signature"]
            if net!=t["network"]:return outcome("NETWORK_MISMATCH")
            old=con.execute("SELECT network,signature,evidence_sha256 FROM bindings WHERE invoice_id=?",(invoice_id,)).fetchone()
            if old:
                if old==(net,sig,fp):return outcome("ALREADY_BOUND")
                return outcome("EVIDENCE_CONFLICT" if old[:2]==(net,sig) else "REFERENCE_ALREADY_BOUND")
            if con.execute("SELECT 1 FROM bindings WHERE network=? AND signature=?",(net,sig)).fetchone():return outcome("TRANSACTION_ALREADY_BOUND")
            if not t["issued_at"]<=now<=t["expires_at"]:return outcome("QUOTE_WINDOW_CLOSED")
            c={"signature":sig,"destination":t["destination"],"asset":t["asset"],"decimals":ASSETS[t["asset"]][1],"expected_raw":int(t["amount_raw"])}
            tx=obs["transaction"];r=receipt.inspect(c,tx,"synthetic",net)
            if r["status"]!="MATCH":return outcome("TRANSFER_"+r["status"])
            if t["asset"]=="USDC" and r.get("recipient_token_authority")!=t["recipient_authority"]:return outcome("TOKEN_AUTHORITY_MISMATCH")
            try:
                memos=[i for i in tx["transaction"]["message"]["instructions"] if i.get("programId") in MEMOS]
                if len(memos)!=1 or memos[0].get("programId")!=MEMO or memos[0].get("parsed")!=row[1]:return outcome("REFERENCE_MISMATCH")
                at=stamp(r["block_time"])
                if not t["issued_at"]<=at<=min(now,t["expires_at"]):return outcome("BLOCK_TIME_OUTSIDE_WINDOW")
            except (ValueError,KeyError,TypeError,AttributeError):return outcome("INVALID_REFERENCE_EVIDENCE")
            con.execute("INSERT INTO bindings VALUES(?,?,?,?)",(net,sig,invoice_id,fp))
            return outcome("BOUND_SYNTHETIC",True)

def fixture(asset="SOL",identifier="a"*32,signature_label="A"):
    c,tx=receipt.fixture(asset)
    q={"mode":"synthetic","asset_id":ASSETS[asset][0],"eur_per_unit":"100" if asset=="SOL" else "0.94","timestamp":990}
    t=lock(identifier,"synthetic-mainnet",c["destination"],c["destination"] if asset=="USDC" else None,5000,asset,q,1000)
    raw=int(t["amount_raw"]);sig=receipt.b58encode(hashlib.sha512(("EUR fixture "+signature_label).encode()).digest())
    tx["transaction"]["signatures"][0]=sig
    ix=tx["transaction"]["message"]["instructions"][0]["parsed"]["info"]
    m=tx["meta"]
    if asset=="SOL":
        ix["lamports"]=raw;m.update(preBalances=[raw+100000,1000],postBalances=[95000,1000+raw])
    else:
        ix["tokenAmount"]["amount"]=str(raw)
        m["preTokenBalances"][0]["uiTokenAmount"]["amount"]=str(raw+100)
        m["postTokenBalances"][1]["uiTokenAmount"]["amount"]=str(raw+100)
    tx["transaction"]["message"]["instructions"].append({"programId":MEMO,"parsed":reference(t)})
    return t,{"mode":"synthetic","network":t["network"],"signature":sig,"transaction":tx}

def demo():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"demo.sqlite";ledger=Ledger.create(p)
        a,x=fixture();b,y=fixture("USDC","b"*32,"B")
        ledger.register(a);ledger.register(b)
        rows=[ledger.claim(a["invoice_id"],x,1001),Ledger(p).claim(a["invoice_id"],x,1121),ledger.claim(b["invoice_id"],x,1001),ledger.claim(b["invoice_id"],y,1001)]
        return {"mode":"synthetic","quotes":[{k:t[k] for k in ("asset","eur_cents","eur_per_unit","amount_raw","premium_eur_exact","expires_at")} for t in (a,b)],"claims":rows,"scope":"Synthetic fixture only; no payment, live quote or transaction."}
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--demo",action="store_true",required=True);parser.parse_args()
    print(json.dumps(demo(),indent=2,sort_keys=True))
