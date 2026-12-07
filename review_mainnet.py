#!/usr/bin/env python3
"""Reviewer: reproduce one finalized Mainnet transfer/quote compatibility check.

Uses a bounded public block sample, then independently fetches the selected
transaction. The expected details are derived from the sampled instructions:
this is NOT an independent invoice or proof of payment to a merchant.
No signing, transactions, private wallet data or raw quote values are persisted.
"""
from __future__ import annotations
import argparse, datetime as dt, json, os, pathlib, sys, time, urllib.request
from decimal import Decimal
import receipt as engine

ROOT=pathlib.Path(__file__).resolve().parent
REVIEW_SLOT=478621691
BLOCK_LIMIT=16_000_000
TX_LIMIT=1_000_000

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):raise ValueError("Unexpected redirect")

def block_request(slot):
    if type(slot) is not int or not 1<=slot<=2**53-1:raise ValueError("Invalid finalized block slot")
    return {"jsonrpc":"2.0","id":1,"method":"getBlock","params":[slot,{"commitment":"finalized","encoding":"jsonParsed","transactionDetails":"full","maxSupportedTransactionVersion":1,"rewards":False}]}

def tx_request(signature):
    engine.valid58(signature,64)
    return {"jsonrpc":"2.0","id":1,"method":"getTransaction","params":[signature,{"commitment":"finalized","encoding":"jsonParsed","maxSupportedTransactionVersion":0}]}

class PublicRPC:
    def __init__(self,slot,transport=None):
        self.slot=slot
        self.transport=transport
        self.selected_signature=None
        self.calls=[]
    def select(self,signature):
        if len(self.calls)!=1 or self.selected_signature is not None:raise ValueError("Unexpected sample selection order")
        self.selected_signature=engine.valid58(signature,64)
    def __call__(self,url,body=None,headers=None):
        if url!=engine.RPC["mainnet"] or headers or len(self.calls)>=2:raise ValueError("Request outside review budget")
        method="getBlock" if not self.calls else "getTransaction"
        expected=block_request(self.slot) if not self.calls else tx_request(self.selected_signature)
        if body!=expected or type(body.get("id")) is not int:raise ValueError("Request outside reviewed RPC scope")
        row={"method":method,"http":None}
        self.calls.append(row)
        limit=BLOCK_LIMIT if method=="getBlock" else TX_LIMIT
        if self.transport is None:
            req=urllib.request.Request(url,data=json.dumps(body).encode(),headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":"MIDAS-Receipt-Reviewer/1"},method="POST")
            with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=22) as r:
                row["http"]=r.status
                if r.status!=200:raise ValueError("RPC unavailable")
                raw=r.read(limit+1)
            if not raw or len(raw)>limit:raise ValueError("Invalid response size")
            reply=json.loads(raw,parse_float=Decimal)
        else:
            reply=self.transport(url,body)
        if not isinstance(reply,dict) or reply.get("jsonrpc","2.0")!="2.0" or type(reply.get("id")) is not int or reply["id"]!=1 or "error" in reply or "result" not in reply:
            raise ValueError("Invalid RPC envelope")
        return reply

def select_sample(block,slot):
    if not isinstance(block,dict):raise ValueError("Finalized block unavailable")
    rows=block.get("transactions")
    if not isinstance(rows,list) or len(rows)>10000:raise ValueError("Unexpected block transaction count")
    count=0
    for row in rows:
        try:
            v=row.get("version","legacy")
            if v!="legacy" and (type(v) is not int or v!=0):continue
            if row["meta"]["err"] is not None:continue
            tx=row["transaction"]
            candidates=[i["parsed"]["info"] for i in tx["message"]["instructions"] if i.get("programId")==engine.SYSTEM and i.get("parsed",{}).get("type")=="transfer"]
            if len(candidates)!=1:continue
            count+=1
            info=candidates[0];amount=engine.uint(info["lamports"])
            if amount<=0:continue
            config=engine.cfg(tx["signatures"][0],info["destination"],"SOL",engine.fmt(amount,9))
            sample={**row,"slot":slot,"blockTime":block.get("blockTime")}
            if engine.inspect(config,sample,"live","mainnet")["status"]=="MATCH":
                return config,{"block_transactions":len(rows),"supported_candidates_examined":count}
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,ArithmeticError):continue
    raise ValueError("No supported direct SOL transfer in this bounded block")

def review(slot,rpc,quote_fetch,*,clock=time.time,mode="live"):
    if mode not in ("live","synthetic"):raise ValueError("Unsupported evidence mode")
    block=rpc(engine.RPC["mainnet"],block_request(slot))["result"]
    config,aggregate=select_sample(block,slot)
    rpc.select(config["signature"])
    tx=engine.fetch_tx(config["signature"],"mainnet",fetch=rpc)
    report=engine.inspect(config,tx,mode,"mainnet")
    if report["status"]!="MATCH" or report["slot"]!=slot:raise ValueError("Separate finalized transaction does not match block evidence")
    bad_amount=engine.inspect({**config,"expected_raw":config["expected_raw"]+1},tx,mode,"mainnet")
    bad_destination=engine.inspect({**config,"destination":report["observed_source"]},tx,mode,"mainnet")
    if bad_amount["status"]!="MISMATCH" or bad_destination["status"]!="MISMATCH":raise ValueError("Mismatch tests failed")
    q=quote_fetch("SOL")
    if not isinstance(q,dict) or q.get("access")!=("authorized_gateway" if mode=="live" else "synthetic"):raise ValueError("Unexpected quote evidence mode")
    timestamp=q.get("timestamp")
    if type(timestamp) is not int or not -30<=int(clock())-timestamp<=300:raise ValueError("Missing or stale quote")
    if mode=="live" and q.get("source")!="CoinGecko":raise ValueError("Unexpected quote provider")
    valued=engine.value(report,q)
    if valued["indicative_eur"] is None:raise ValueError("Valuation unavailable")
    return {"mode":mode,"network":"mainnet" if mode=="live" else "synthetic fixture only",
            "finalized_slot":slot if mode=="live" else None,"fixture_slot":slot if mode=="synthetic" else None,
            **aggregate,"direct_transfer_matched":True,"wrong_amount_rejected":True,"wrong_recipient_rejected":True,
            "quote_validated":True,"quote_timestamp":timestamp if mode=="live" else None,
            "sample_derived_expectation":True,"independent_invoice_verified":False,
            "valuation_scope":"current indicative EUR, not historical or executable price",
            "rpc_calls":rpc.calls,"quote_requests":1,"provider_access":q["access"],
            "data_attribution":"Data by CoinGecko API" if mode=="live" else "Synthetic fixtures only",
            "transactions_created_or_signed":False,"passed":True}

def demo():
    c,tx=engine.fixture("SOL")
    slot=tx["slot"]
    now=1760000000
    v1={**tx,"version":1}
    def transport(url,body):
        return {"jsonrpc":"2.0","id":1,"result":{"transactions":[v1,tx],"blockTime":tx.get("blockTime")} if body["method"]=="getBlock" else tx}
    def quote(asset):
        if asset!="SOL":raise ValueError("Unexpected fixture asset")
        return {"eur_per_unit":"123.45","timestamp":now-10,"source":"Synthetic quote","access":"synthetic"}
    return review(slot,PublicRPC(slot,transport),quote,clock=lambda:now,mode="synthetic")

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo",action="store_true");mode.add_argument("--live",action="store_true")
    p.add_argument("--slot",type=int,default=REVIEW_SLOT)
    p.add_argument("--gateway-socket",type=pathlib.Path)
    p.add_argument("--output",type=pathlib.Path)
    a=p.parse_args()
    if a.demo:
        if a.gateway_socket:p.error("Demo accepts no gateway")
        result=demo()
    else:
        if not a.gateway_socket:p.error("Supply an already authorized private gateway socket")
        sys.path.insert(0,str(ROOT/"backend"))
        from client import Client
        client=Client(a.gateway_socket,mode="live")
        status=client.request({"status":True})["status"]
        if status["mode"]!="live" or "receipt-lens" not in status["counts"]:raise ValueError("Approved gateway unavailable")
        result=review(a.slot,PublicRPC(a.slot),client.receipt_quote)
        result["subscription_tier_independently_verified"]=False
    if a.output:
        fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:json.dump(result,f,indent=2);f.write("\n")
    print(json.dumps(result,indent=2))
if __name__=="__main__":
    try:main()
    except Exception as e:raise SystemExit("Stopped safely ("+type(e).__name__+")")
