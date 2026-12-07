"""Private Unix-socket client. Never accepts or transmits a CoinGecko credential."""
import datetime as dt
import json
import socket
from decimal import Decimal
from gateway import USDC, MSOL, MAX_BODY, Denied

class Client:
    def __init__(self,path,*,mode="live"):
        if mode not in ("live","synthetic"):raise ValueError("invalid evidence mode")
        self.path=str(path);self.mode=mode
    def request(self,payload):
        # Outer framing is bounded; escaped JSON bodies may be larger than raw provider bytes.
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
                s.settimeout(24);s.connect(self.path)
                s.sendall(json.dumps(payload,separators=(",",":")).encode()+b"\n")
                with s.makefile("rb") as f:raw=f.readline(MAX_BODY*6+4096)
            if not raw.endswith(b"\n"):raise ValueError()
            reply=json.loads(raw)
        except Exception:raise Denied("gateway_unavailable") from None
        if not reply.get("ok"):raise Denied(reply.get("error","gateway_unavailable"))
        return reply
    def get(self,project,operation,currency="",mints=(),as_of=None):
        request={"project":project,"operation":operation,"currency":currency,"mints":list(mints)}
        if as_of is not None:request["as_of"]=as_of
        reply=self.request(request)
        if reply.get("mode")!=self.mode or reply.get("operation")!=operation or reply.get("currency")!=currency:
            raise Denied("evidence_mode_mismatch")
        data=json.loads(reply["data_json"],parse_float=Decimal)
        return data,reply["fetched_at"],reply["cached"]
    def receipt_quote(self,asset):
        if asset=="SOL":
            data,_,_=self.get("receipt-lens","sol_price","eur");key="solana"
        elif asset=="USDC":
            data,_,_=self.get("receipt-lens","token_price","eur",[USDC]);key=USDC
        else:raise Denied("unsupported_asset")
        p=data[key]
        return {"eur_per_unit":format(Decimal(str(p["eur"])),"f"),"timestamp":p["last_updated_at"],"source":"CoinGecko" if self.mode=="live" else "Synthetic quote","access":"authorized_gateway" if self.mode=="live" else "synthetic"}
    def treasury_prices(self,assets):
        result={}
        assets=tuple(sorted(set(assets)))
        if not assets or not set(assets)<={"SOL",USDC,MSOL}:raise Denied("unsupported_asset")
        if "SOL" in assets:
            d,_,_=self.get("treasury-sentinel","sol_price","usd")
            result["SOL"]=d["solana"]
        mints=[a for a in assets if a!="SOL"]
        if mints:
            d,_,_=self.get("treasury-sentinel","token_price","usd",mints)
            result.update({a:d[a] for a in mints})
        return {a:{"usd":format(Decimal(str(p["usd"])),"f"),"at":p["last_updated_at"]} for a,p in result.items()}
    def observatory_snapshot(self):
        d,at,_=self.get("solana-observatory","trending_pools")
        return {"source_mode":"live_coingecko" if self.mode=="live" else "synthetic_fixture","collected_at":dt.datetime.fromtimestamp(at,dt.timezone.utc).isoformat(),"data":d["data"][:20]}

    def range_market(self,pool,as_of):
        meta,mt,_=self.get("range-lab","pool_metadata","token",[pool])
        candles,ct,_=self.get("range-lab","pool_ohlcv","token",[pool],as_of=as_of)
        return {"mode":self.mode,"pool_metadata":meta,"ohlcv":candles,"fetched_at":[mt,ct]}
    def pocket_market(self,mint):
        price,pt,_=self.get("pocket-scan","token_price","eur",[mint])
        pools,lt,_=self.get("pocket-scan","token_pools","",[mint])
        return {"mode":self.mode,"mint":mint,"price":price,"pools":pools["data"][:5],"fetched_at":[pt,lt],"source":"Synthetic fixtures" if self.mode=="synthetic" else "CoinGecko","limitation":"Pool reserves are reported by provider, not independently verified or executable liquidity."}
