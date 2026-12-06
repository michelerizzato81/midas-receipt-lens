#!/usr/bin/env python3
"""MIDAS Receipt Lens: read-only, scoped transfer inspection. Not a checkout or invoice validator."""
import argparse, json, os, re, time, urllib.parse, urllib.request
from decimal import Decimal, localcontext

VERSION = "0.2"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SYSTEM = "11111111111111111111111111111111"
TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
PASSIVE = {"ComputeBudget111111111111111111111111111111",
           "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
           "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}
RPC = {"mainnet": "https://api.mainnet-beta.solana.com", "devnet": "https://api.devnet.solana.com"}
U64 = 2**64 - 1
LIMITATIONS = [
    "A match is a scoped on-chain transfer observation, not proof of invoice settlement, identity or control.",
    "Receipts can be reused; no invoice reference, anti-replay ledger, or automatic fulfillment is implemented.",
    "Only one top-level native SOL transfer or classic SPL transferChecked of canonical USDC is supported; complex transactions are not inferred.",
    "EUR is a current indicative mark, not historical transaction value or an executable conversion quote.",
    "Devnet and synthetic examples have no monetary value."
]
def b58encode(b):
    n=int.from_bytes(b,"big"); out=""
    while n:
        n,r=divmod(n,58);out=ALPHABET[r]+out
    return "1"*(len(b)-len(b.lstrip(b"\0")))+out
def valid58(s,nbytes):
    if not isinstance(s,str) or not 1<=len(s)<=90 or any(c not in ALPHABET for c in s): raise ValueError("Invalid public identifier")
    n=0
    for c in s:n=n*58+ALPHABET.index(c)
    if (n.bit_length()+7)//8+len(s)-len(s.lstrip("1"))!=nbytes:raise ValueError("Invalid public identifier length")
    return s
def uint(n):
    if type(n) is not int or not 0<=n<=U64:raise ValueError("Invalid integer")
    return n
def raw_amount(s,decimals):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,9})?",s):raise ValueError("Invalid expected amount")
    with localcontext() as ctx:
        ctx.prec=60
        n=Decimal(s)*10**decimals
        if n!=n.to_integral_value() or not 0<n<=U64:raise ValueError("Amount exceeds precision or range")
        return int(n)
def fmt(raw,decimals):
    return format(Decimal(raw).scaleb(-decimals),"f")
def cfg(signature,destination,asset,amount):
    if asset not in ("SOL","USDC"):raise ValueError("Unsupported asset")
    dec=9 if asset=="SOL" else 6
    return dict(signature=valid58(signature,64),destination=valid58(destination,32),asset=asset,decimals=dec,expected_raw=raw_amount(amount,dec))
def request(url,body=None,headers=None):
    h={"Accept":"application/json","User-Agent":"MIDAS-Receipt-Lens/0.2",**(headers or {})}
    data=None
    if body is not None:
        h["Content-Type"]="application/json";data=json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=h),timeout=15) as r:
        raw=r.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError("Response too large")
        return json.loads(raw,parse_float=Decimal)
def fetch_tx(signature,network,fetch=request):
    valid58(signature,64)
    r=fetch(RPC[network],{"jsonrpc":"2.0","id":1,"method":"getTransaction","params":[signature,{"commitment":"finalized","encoding":"jsonParsed","maxSupportedTransactionVersion":0}]})
    if r.get("id")!=1 or "error" in r or "result" not in r:raise ValueError("RPC rejected request")
    return r["result"]
def base(c,mode,network):
    return {"version":VERSION,"mode":mode,"network":network,"status":"UNAVAILABLE","expected_asset":c["asset"],"expected_amount":fmt(c["expected_raw"],c["decimals"]),"destination":c["destination"],"signature":c["signature"],"transfer_amount":None,"indicative_eur":None,"limitations":LIMITATIONS.copy()}
def inspect(c,tx,mode="live",network="mainnet"):
    out=base(c,mode,network)
    if tx is None:
        out["reason"]="No transaction returned at finalized commitment; absence is not proof of failure."
        return out
    def stop(status,reason):
        out.update(status=status,reason=reason)
        return out
    try:
        version=tx.get("version","legacy")
        if version!="legacy" and (type(version) is not int or version!=0):return stop("UNSUPPORTED","Unsupported transaction version")
        t=tx["transaction"];m=tx["meta"]
        if not isinstance(m,dict) or "err" not in m:return stop("UNAVAILABLE","Execution metadata is unavailable")
        sigs=t["signatures"]
        if not sigs or sigs[0]!=c["signature"]:return stop("UNAVAILABLE","Transaction identifier does not match request")
        block_time=tx.get("blockTime")
        if block_time is not None:uint(block_time)
        out.update(slot=uint(tx["slot"]),fee_lamports=uint(m["fee"]),block_time=block_time)
        if m["err"] is not None:return stop("FAILED","Finalized transaction execution failed")
        if m.get("innerInstructions")!=[]:return stop("UNSUPPORTED","Inner-instruction evidence is missing or complex")
        msg=t["message"];keys=msg["accountKeys"]
        if not isinstance(keys,list) or not 1<=len(keys)<=256:return stop("UNSUPPORTED","Unsupported account list")
        addresses=[valid58(k["pubkey"],32) for k in keys]
        if len(set(addresses))!=len(addresses):return stop("UNAVAILABLE","Duplicate account keys")
        if any(type(k.get("writable")) is not bool or type(k.get("signer")) is not bool for k in keys):raise ValueError("Invalid account metadata")
        transfers=[]
        instructions=msg["instructions"]
        if not isinstance(instructions,list) or not 1<=len(instructions)<=64:return stop("UNSUPPORTED","Unsupported instruction count")
        for ix in instructions:
            pid=ix["programId"]
            if pid in PASSIVE:continue
            if pid not in (SYSTEM,TOKEN):return stop("UNSUPPORTED","Transaction invokes another program")
            parsed=ix.get("parsed")
            if not isinstance(parsed,dict):return stop("UNSUPPORTED","Unparsed transfer instruction")
            typ=parsed["type"];info=parsed["info"]
            if pid==SYSTEM and typ=="transfer":
                transfers.append(("SOL",info, uint(info["lamports"])))
            elif pid==TOKEN and typ=="transferChecked" and info["mint"]==USDC:
                amount=info["tokenAmount"]
                if type(amount["decimals"]) is not int or amount["decimals"]!=6:return stop("UNAVAILABLE","Unexpected USDC precision")
                raw=amount["amount"]
                if not isinstance(raw,str) or not re.fullmatch("[0-9]{1,20}",raw):raise ValueError("Invalid token amount")
                transfers.append(("USDC",info,uint(int(raw))))
            else:return stop("UNSUPPORTED","Unsupported transfer or additional instruction")
        if len(transfers)!=1:return stop("UNSUPPORTED","Exactly one supported direct transfer is required")
        asset,info,raw=transfers[0];src=valid58(info["source"],32);dst=valid58(info["destination"],32)
        if raw==0 or src==dst:return stop("UNSUPPORTED","Zero-value or self transfer")
        si,di=addresses.index(src),addresses.index(dst)
        if not keys[si]["writable"] or not keys[di]["writable"]:return stop("UNAVAILABLE","Transfer account metadata is inconsistent")
        if asset=="SOL":
            if not keys[si]["signer"]:return stop("UNSUPPORTED","Native sender is not an explicit signer")
            if di==0:return stop("UNSUPPORTED","Recipient is the fee payer; exact net credit is ambiguous")
            pre,post=m["preBalances"],m["postBalances"]
            if len(pre)!=len(keys) or len(post)!=len(keys):raise ValueError("Balance lengths differ")
            if uint(post[di])-uint(pre[di])!=raw or uint(pre[si])-uint(post[si])!=raw+(out["fee_lamports"] if si==0 else 0):
                return stop("UNAVAILABLE","Native balance delta does not match instruction")
        else:
            authority=valid58(info["authority"],32)
            if authority not in addresses or not keys[addresses.index(authority)]["signer"]:return stop("UNSUPPORTED","Token authority is not an explicit signer")
            def token_at(rows,index):
                matches=[b for b in rows if type(b.get("accountIndex")) is int and b["accountIndex"]==index]
                if len(matches)!=1:raise ValueError("Missing or duplicate token balance")
                b=matches[0];a=b["uiTokenAmount"]
                if b["mint"]!=USDC or b.get("programId")!=TOKEN or type(a["decimals"]) is not int or a["decimals"]!=6:raise ValueError("Token metadata mismatch")
                valid58(b["owner"],32)
                if not isinstance(a["amount"],str) or not re.fullmatch("[0-9]{1,20}",a["amount"]):raise ValueError("Invalid raw balance")
                return uint(int(a["amount"])),b["owner"]
            sb,so=token_at(m["preTokenBalances"],si);sa,so2=token_at(m["postTokenBalances"],si)
            db,do=token_at(m["preTokenBalances"],di);da,do2=token_at(m["postTokenBalances"],di)
            if so!=so2 or do!=do2 or sb-sa!=raw or da-db!=raw:return stop("UNAVAILABLE","SPL balance delta or authority differs")
            out["recipient_token_authority"]=do
        out.update(observed_asset=asset,transfer_amount=fmt(raw,9 if asset=="SOL" else 6),observed_destination=dst,observed_source=src)
        if asset!=c["asset"] or dst!=c["destination"] or raw!=c["expected_raw"]:
            return stop("MISMATCH","Observed asset, destination or amount differs from the expected receipt")
        return stop("MATCH","Finalized direct transfer and net recipient credit match the supplied details")
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError):
        return stop("UNAVAILABLE","Malformed or incomplete transaction evidence")
def quote(asset,fetch=request,clock=time.time,key=None,public=False):
    if asset not in ("SOL","USDC"):raise ValueError("Unsupported asset")
    if not public and not key:raise ValueError("Authorized API key required for live quotes")
    host="https://api.coingecko.com/api/v3" if public else "https://pro-api.coingecko.com/api/v3"
    params={"vs_currencies":"eur","include_last_updated_at":"true","precision":"full"}
    if asset=="SOL":path="/simple/price";params["ids"]="solana";lookup="solana"
    else:path="/simple/token_price/solana";params["contract_addresses"]=USDC;lookup=USDC
    data=fetch(host+path+"?"+urllib.parse.urlencode(params),headers={} if public else {"x-cg-pro-api-key":key})
    p=data[lookup];v=Decimal(str(p["eur"]));t=uint(p["last_updated_at"])
    if not v.is_finite() or v<=0 or v.adjusted()<-20 or v.adjusted()>12 or len(v.as_tuple().digits)>35 or not -30<=int(clock())-t<=300:raise ValueError("Missing or stale quote")
    return {"eur_per_unit":format(v,"f"),"timestamp":t,"source":"CoinGecko","access":"public_one_shot" if public else "authorized_pro"}
def value(out,q=None):
    # A testnet transaction has no monetary value; a synthetic quote is explicit.
    if out["mode"]=="live" and out["network"]!="mainnet":return out
    if out["status"] not in ("MATCH","MISMATCH") or q is None or out.get("transfer_amount") is None:return out
    with localcontext() as ctx:
        ctx.prec=70
        price=Decimal(q["eur_per_unit"])
        if not price.is_finite() or price<=0:raise ValueError("Invalid quote")
        out["indicative_eur"]=format((Decimal(out["transfer_amount"])*price).quantize(Decimal("0.01")),"f")
        out["quote"]=q
    return out
def run(c,network="mainnet",fetch=request,clock=time.time,public=False,key=None):
    try:out=inspect(c,fetch_tx(c["signature"],network,fetch),"live",network)
    except Exception:
        out=base(c,"live",network);out["reason"]="Solana source unavailable; no retry or receipt inference"
    if out["status"] in ("MATCH","MISMATCH") and network=="mainnet":
        try:value(out,quote(out["observed_asset"],fetch,clock,key,public))
        except Exception:out["quote_status"]="UNAVAILABLE"
    return out
def fixture(asset="SOL"):
    import hashlib
    addr=lambda s:b58encode(hashlib.sha256(("MIDAS Receipt Lens synthetic "+s).encode()).digest())
    sig=b58encode(hashlib.sha512(b"MIDAS Receipt Lens synthetic signature").digest())
    src,dst,owner=addr("sender"),addr("recipient"),addr("authority")
    c=cfg(sig,dst,asset,"0.5" if asset=="SOL" else "25")
    raw=c["expected_raw"]
    keys=[{"pubkey":src,"signer":True,"writable":True},{"pubkey":dst,"signer":False,"writable":True}]
    m={"err":None,"fee":5000,"innerInstructions":[]}
    if asset=="SOL":
        ix={"programId":SYSTEM,"parsed":{"type":"transfer","info":{"source":src,"destination":dst,"lamports":raw}}}
        m.update(preBalances=[raw+100000,1000],postBalances=[95000,1000+raw])
    else:
        keys.append({"pubkey":owner,"signer":True,"writable":False})
        ix={"programId":TOKEN,"parsed":{"type":"transferChecked","info":{"source":src,"destination":dst,"authority":owner,"mint":USDC,"tokenAmount":{"amount":str(raw),"decimals":6}}}}
        def tb(i,n,a):return {"accountIndex":i,"mint":USDC,"programId":TOKEN,"owner":a,"uiTokenAmount":{"amount":str(n),"decimals":6}}
        m.update(preTokenBalances=[tb(0,raw+100,owner),tb(1,100,dst)],postTokenBalances=[tb(0,100,owner),tb(1,raw+100,dst)])
    return c,{"version":"legacy","slot":100,"blockTime":1000,"meta":m,"transaction":{"signatures":[sig],"message":{"accountKeys":keys,"instructions":[ix]}}}
def demo():
    cases=[]
    for asset in ("SOL","USDC"):
        c,t=fixture(asset);o=inspect(c,t,"synthetic","synthetic")
        value(o,{"eur_per_unit":"100" if asset=="SOL" else "0.94","timestamp":1000,"source":"Synthetic quote","access":"synthetic"})
        cases.append({"label":asset+" exact match",**o})
    c,t=fixture();bad={**c,"expected_raw":c["expected_raw"]+1}
    cases.append({"label":"Wrong amount",**inspect(bad,t,"synthetic","synthetic")})
    t["meta"]["err"]={"InstructionError":[0,"Custom"]};cases.append({"label":"Failed transaction",**inspect(c,t,"synthetic","synthetic")})
    cases.append({"label":"No finalized evidence",**inspect(c,None,"synthetic","synthetic")})
    return {"mode":"synthetic","cases":cases}
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("--demo",action="store_true");a.add_argument("--signature");a.add_argument("--destination");a.add_argument("--asset",choices=("SOL","USDC"),default="SOL");a.add_argument("--amount");a.add_argument("--network",choices=("mainnet","devnet"),default="mainnet");a.add_argument("--public-diagnostic",action="store_true");x=a.parse_args()
    if x.demo:print(json.dumps(demo(),indent=2));return
    if not all((x.signature,x.destination,x.amount)):a.error("Supply signature, destination and expected amount")
    c=cfg(x.signature,x.destination,x.asset,x.amount)
    print(json.dumps(run(c,x.network,public=x.public_diagnostic,key=os.environ.get("RECEIPT_COINGECKO_API_KEY")),indent=2))
if __name__=="__main__":
    try:main()
    except Exception as e:raise SystemExit("Stopped safely ("+type(e).__name__+")")
