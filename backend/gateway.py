#!/usr/bin/env python3
"""MIDAS CoinGecko gateway staging candidate. No live CLI or credential loading."""
import datetime as dt
import email.utils
import json
import os
import pathlib
import socketserver
import sqlite3
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from dataclasses import dataclass
from contextlib import contextmanager, closing

HOST = "https://pro-api.coingecko.com/api/v3"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
MSOL = "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So"
PROJECTS = ("solana-observatory", "treasury-sentinel", "receipt-lens", "range-lab", "pocket-scan")
# Deliberately conservative LOCAL allocation, not the provider's plan limit.
GLOBAL_MINUTE = 12
PROJECT_MINUTE = 6
DAILY = 1000
TOTAL = 5000
MAX_BODY = 2_000_000
MAX_REQUEST = 4096
MAX_PRICE_AGE = 300
# Stop at start of 31 December in Italy, ahead of the advertised access expiry.
CUTOFF = int(dt.datetime(2026,12,30,23,tzinfo=dt.timezone.utc).timestamp())

class Denied(Exception):
    def __init__(self,code):
        super().__init__(code); self.code=code

class UpstreamFailure(Exception):
    def __init__(self,status,delay=0):
        super().__init__("upstream_failure")
        self.status=status
        self.delay=delay

@dataclass(frozen=True)
class Scope:
    project:str
    operation:str
    currency:str
    mints:tuple
    url:str
    ttl:int
    as_of:int|None=None

def pubkey(value):
    alphabet="123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    if not isinstance(value,str) or not 32<=len(value)<=44 or any(c not in alphabet for c in value):
        raise Denied("invalid_public_address")
    n=0
    for c in value:n=n*58+alphabet.index(c)
    if len(value)-len(value.lstrip("1"))+(n.bit_length()+7)//8!=32:
        raise Denied("invalid_public_address")
    return value

def scope(data):
    if not isinstance(data,dict) or set(data) not in ({"project","operation","currency","mints"},{"project","operation","currency","mints","as_of"}):
        raise Denied("invalid_request")
    project,op,currency,mints=(data[k] for k in ("project","operation","currency","mints"))
    if not all(isinstance(v,str) for v in (project,op,currency)) or project not in PROJECTS or not isinstance(mints,list) or not all(isinstance(x,str) for x in mints):
        raise Denied("invalid_request")
    if len(mints)>2 or len(set(mints))!=len(mints):
        raise Denied("invalid_mints")
    mints=tuple(sorted(mints))
    if project=="range-lab":
        if len(mints)!=1 or currency!="token" or op not in ("pool_metadata","pool_ohlcv"):
            raise Denied("operation_not_allowed")
        pool=pubkey(mints[0])
        base=HOST+"/onchain/networks/solana/pools/"+pool
        if op=="pool_metadata":
            if "as_of" in data:raise Denied("invalid_request")
            return Scope(project,op,currency,mints,base,0)
        end=data.get("as_of")
        if type(end) is not int or not 3600<=end<CUTOFF:raise Denied("invalid_as_of")
        params={"aggregate":"1","before_timestamp":end-end%3600-1,"limit":"168","currency":"token","token":"base","include_empty_intervals":"true"}
        return Scope(project,op,currency,mints,base+"/ohlcv/hour?"+urllib.parse.urlencode(params),0,end)
    if "as_of" in data:raise Denied("invalid_request")
    if project=="pocket-scan" and op=="token_pools":
        if currency!="" or len(mints)!=1:raise Denied("operation_not_allowed")
        mint=pubkey(mints[0])
        return Scope(project,op,currency,mints,HOST+"/onchain/networks/solana/tokens/"+mint+"/pools?page=1",0)
    if op=="trending_pools":
        if project!="solana-observatory" or currency!="" or mints:
            raise Denied("operation_not_allowed")
        return Scope(project,op,currency,mints,HOST+"/onchain/networks/solana/trending_pools",0)
    if project=="treasury-sentinel":
        allowed=currency=="usd" and all(x in (USDC,MSOL) for x in mints)
    elif project=="receipt-lens":
        allowed=currency=="eur" and all(x==USDC for x in mints)
    elif project=="pocket-scan":
        allowed=currency=="eur" and op=="token_price" and len(mints)==1 and bool(pubkey(mints[0]))
    else:
        allowed=False
    if not allowed or op not in ("sol_price","token_price"):
        raise Denied("operation_not_allowed")
    params={"vs_currencies":currency,"include_last_updated_at":"true","precision":"full"}
    if op=="sol_price":
        if mints:raise Denied("invalid_mints")
        path="/simple/price"; params["ids"]="solana"
    else:
        if not mints:raise Denied("invalid_mints")
        path="/simple/token_price/solana";params["contract_addresses"]=",".join(mints)
    return Scope(project,op,currency,mints,HOST+path+"?"+urllib.parse.urlencode(params),30)

def loads(s):
    def pairs(xs):
        result={}
        for k,v in xs:
            if k in result:raise ValueError("duplicate key")
            result[k]=v
        return result
    def invalid(_):raise ValueError("invalid number")
    return json.loads(s,parse_float=Decimal,object_pairs_hook=pairs,parse_constant=invalid)

def validate(body,s,now):
    if not isinstance(body,bytes) or not 1<=len(body)<=MAX_BODY:
        raise Denied("invalid_provider_response")
    try:
        data=loads(body.decode("utf-8"))
        if not isinstance(data,dict):raise ValueError()
        if s.operation=="trending_pools":
            if not isinstance(data.get("data"),list) or not 1<=len(data["data"])<=100:
                raise ValueError()
        elif s.operation=="pool_metadata":
            item=data["data"]
            if item["id"]!="solana_"+s.mints[0] or item["attributes"]["address"]!=s.mints[0]:raise ValueError()
            rel=item["relationships"]
            ids=[rel[k]["data"]["id"] for k in ("base_token","quote_token")]
            if len(set(ids))!=2 or any(not isinstance(x,str) or not x.startswith("solana_") for x in ids):raise ValueError()
            for x in ids:pubkey(x[7:])
        elif s.operation=="pool_ohlcv":
            item=data["data"]
            rows=item["attributes"]["ohlcv_list"]
            if item["type"]!="ohlcv_request_response" or not isinstance(rows,list) or not 2<=len(rows)<=168:raise ValueError()
            meta=data["meta"];base=pubkey(meta["base"]["address"]);quote=pubkey(meta["quote"]["address"])
            if base==quote:raise ValueError()
            times=[]
            for row in rows:
                if not isinstance(row,list) or len(row)!=6:raise ValueError()
                t=row[0]
                if type(t) is not int or t<0 or t%3600 or t+3600>s.as_of:raise ValueError()
                times.append(t)
                vals=[]
                for x in row[1:]:
                    if isinstance(x,bool) or not isinstance(x,(str,int,Decimal)):raise ValueError()
                    v=Decimal(str(x))
                    if not v.is_finite() or v<0 or (v and not -18<=v.adjusted()<=18) or len(v.as_tuple().digits)>35:raise ValueError()
                    vals.append(v)
                o,h,l,c,v=vals
                if min(o,h,l,c)<=0 or h<max(o,l,c) or l>min(o,h,c):raise ValueError()
            times.sort()
            if any(b-a!=3600 for a,b in zip(times,times[1:])):raise ValueError()
        elif s.operation=="token_pools":
            rows=data["data"]
            if not isinstance(rows,list) or len(rows)>20:raise ValueError()
            seen=set()
            for row in rows:
                a=row["attributes"];address=pubkey(a["address"])
                rel=row["relationships"]
                ids=[rel[k]["data"]["id"] for k in ("base_token","quote_token")]
                if row["id"]!="solana_"+address or address in seen or "solana_"+s.mints[0] not in ids or len(set(ids))!=2:raise ValueError()
                seen.add(address)
                for x in ids:
                    if not isinstance(x,str) or not x.startswith("solana_"):raise ValueError()
                    pubkey(x[7:])
                reserve=a.get("reserve_in_usd")
                if reserve is not None:
                    if isinstance(reserve,bool) or not isinstance(reserve,(str,int,Decimal)):raise ValueError()
                    v=Decimal(str(reserve))
                    if not v.is_finite() or v<0 or (v and v.adjusted()>18):raise ValueError()
        else:
            keys=("solana",) if s.operation=="sol_price" else s.mints
            for key in keys:
                p=data[key];t=p["last_updated_at"];v=p[s.currency]
                if isinstance(v,bool) or not isinstance(v,(str,int,Decimal)):
                    raise ValueError()
                v=Decimal(str(v))
                if not v.is_finite() or v<=0 or v.adjusted()<-30 or v.adjusted()>18 or len(v.as_tuple().digits)>35 or type(t) is not int or not -30<=now-t<=MAX_PRICE_AGE:
                    raise ValueError()
        return data
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
        raise Denied("invalid_or_stale_provider_response") from None

@contextmanager
def connection(path):
    with closing(sqlite3.connect(path,timeout=5)) as db:
        with db:yield db

class Ledger:
    """SQLite stores request counts/statuses only, never provider data or credentials."""
    def __init__(self,path):
        self.path=str(path)
        with connection(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS control (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS calls_ts ON calls(ts)")
            db.execute("CREATE TABLE IF NOT EXISTS cache_hits (project TEXT PRIMARY KEY, count INTEGER NOT NULL)")
    def _value(self,db,key):
        row=db.execute("SELECT value FROM control WHERE key=?",(key,)).fetchone()
        return row[0] if row else 0
    def reserve(self,project,now):
        with connection(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if self._value(db,"pause_until")>now:raise Denied("provider_paused")
            if self._value(db,"last_clock")>now:raise Denied("clock_regressed")
            checks=[
                ("SELECT count(*) FROM calls WHERE kind='upstream' AND ts>?",(now-60,),GLOBAL_MINUTE),
                ("SELECT count(*) FROM calls WHERE kind='upstream' AND ts>? AND project=?",(now-60,project),PROJECT_MINUTE),
                ("SELECT count(*) FROM calls WHERE kind='upstream' AND ts>=?",(now-now%86400,),DAILY),
                ("SELECT count(*) FROM calls WHERE kind='upstream'",(),TOTAL)]
            for q,args,limit in checks:
                if db.execute(q,args).fetchone()[0]>=limit:raise Denied("local_budget_exhausted")
            db.execute("INSERT INTO calls(ts,project,kind) VALUES (?,?,'upstream')",(now,project))
            db.execute("INSERT OR REPLACE INTO control(key,value) VALUES ('last_clock',?)",(now,))
    def pause(self,until):
        with connection(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            until=max(until,self._value(db,"pause_until"))
            db.execute("INSERT OR REPLACE INTO control(key,value) VALUES ('pause_until',?)",(until,))
    def assert_available(self,now):
        with connection(self.path) as db:
            if self._value(db,"pause_until")>now:raise Denied("provider_paused")
            if self._value(db,"last_clock")>now:raise Denied("clock_regressed")
    def hit(self,project,now):
        with connection(self.path) as db:
            db.execute("INSERT INTO cache_hits(project,count) VALUES (?,1) ON CONFLICT(project) DO UPDATE SET count=count+1",(project,))
    def summary(self):
        with connection(self.path) as db:
            rows=db.execute("SELECT project,kind,count(*) FROM calls GROUP BY project,kind ORDER BY project,kind").fetchall()
            rows += [(p,"cache",n) for p,n in db.execute("SELECT project,count FROM cache_hits")]
            return {"counts":{p:{k:sum(n for a,b,n in rows if a==p and b==k) for k in ("upstream","cache")} for p in PROJECTS},"paused_until":self._value(db,"pause_until"),"local_limits":{"global_minute":GLOBAL_MINUTE,"project_minute":PROJECT_MINUTE,"daily_utc":DAILY,"total":TOTAL}}

class Gate:
    def __init__(self,ledger,*,mode="disabled",upstream=None,clock=time.time,approved=False):
        if mode not in ("disabled","synthetic","live"):raise ValueError("invalid mode")
        if mode=="live" and (approved is not True or upstream is None):raise Denied("live_approval_required")
        if mode=="synthetic" and upstream is None:raise ValueError("synthetic transport required")
        self.ledger,self.mode,self.upstream,self.clock=ledger,mode,upstream,clock
        self.cache={};self.lock=threading.Lock()
    def get(self,data):
        s=scope(data)
        if self.mode=="disabled":raise Denied("live_pending_provider_confirmation")
        with self.lock:
            now=int(self.clock())
            if now>=CUTOFF:raise Denied("local_hackathon_cutoff")
            if s.as_of is not None and s.as_of>now:raise Denied("invalid_as_of")
            self.ledger.assert_available(now)
            item=self.cache.get(s.url)
            if item and 0<=now-item[0]<s.ttl:
                try:validate(item[1],s,now)
                except Denied:self.cache.pop(s.url,None)
                else:
                    self.ledger.hit(s.project,now)
                    return self.result(s,item[1],item[0],True)
            self.ledger.reserve(s.project,now)
            try:
                raw=self.upstream(s)
            except UpstreamFailure as e:
                if e.status in (401,403):self.ledger.pause(CUTOFF)
                elif e.status==429:self.ledger.pause(max(now,int(self.clock()))+max(60,e.delay))
                raise Denied("provider_access_denied" if e.status in (401,403) else "provider_unavailable") from None
            except Exception:
                raise Denied("provider_unavailable") from None
            fetched=int(self.clock())
            if fetched<now:raise Denied("clock_regressed")
            if fetched>=CUTOFF:raise Denied("local_hackathon_cutoff")
            validate(raw,s,fetched)
            if s.ttl:
                if len(self.cache)>=64:self.cache.pop(next(iter(self.cache)))
                self.cache[s.url]=(fetched,raw)
            return self.result(s,raw,fetched,False)
    def result(self,s,raw,at,cached):
        return {"ok":True,"mode":self.mode,"operation":s.operation,"currency":s.currency,"fetched_at":at,"cached":cached,"data_json":raw.decode("utf-8")}
    def status(self):
        return {"mode":self.mode,"cutoff_utc":dt.datetime.fromtimestamp(CUTOFF,dt.timezone.utc).isoformat(),**self.ledger.summary()}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise Denied("provider_redirect_denied")

def authorized_transport(api_key):
    """Inactive transport factory. Only an operator-approved, supplied key is accepted.
    This module does not retrieve a key from storage or environment.
    """
    if not isinstance(api_key,str) or not 12<=len(api_key)<=256 or any(not 33<=ord(c)<=126 for c in api_key):
        raise Denied("invalid_operator_credential")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def fetch(s):
        if not isinstance(s,Scope) or scope({"project":s.project,"operation":s.operation,"currency":s.currency,"mints":list(s.mints),**({"as_of":s.as_of} if s.as_of is not None else {})})!=s:
            raise Denied("invalid_scope")
        req=urllib.request.Request(s.url,headers={"Accept":"application/json","User-Agent":"MIDAS-Gateway/0.2","x-cg-pro-api-key":api_key},method="GET")
        try:
            with opener.open(req,timeout=15) as r:
                if r.status!=200:raise UpstreamFailure(r.status)
                return r.read(MAX_BODY+1)
        except urllib.error.HTTPError as e:
            delay=0
            raw=e.headers.get("Retry-After","") if e.headers else ""
            try:
                delay=int(raw) if raw.isdigit() else int(email.utils.parsedate_to_datetime(raw).timestamp()-time.time()) if raw else 0
            except (ValueError,TypeError,OverflowError):pass
            raise UpstreamFailure(e.code,max(0,delay)) from None
    return fetch

def private_root(path):
    p=pathlib.Path(path)
    p.mkdir(parents=True,exist_ok=True,mode=0o700)
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
        raise Denied("private_directory_required")
    return p

def make_handler(gate):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(4)
            try:
                raw=self.rfile.readline(MAX_REQUEST+1)
                if not raw or len(raw)>MAX_REQUEST or not raw.endswith(b"\n"):raise Denied("invalid_request_size")
                request=loads(raw)
                if request=={"status":True}:
                    result={"ok":True,"status":gate.status()}
                else:result=gate.get(request)
            except Denied as e:result={"ok":False,"error":e.code}
            except Exception:result={"ok":False,"error":"invalid_or_unavailable"}
            try:self.wfile.write(json.dumps(result,ensure_ascii=True,separators=(",",":")).encode()+b"\n")
            except OSError:pass
    return Handler

class LocalServer(socketserver.UnixStreamServer):
    """One local operating-system user, one serialized gateway process."""
    def __init__(self,root,gate):
        self.root=private_root(root)
        self.socket_path=self.root/"gateway.sock"
        if os.path.lexists(self.socket_path):raise Denied("socket_already_exists")
        super().__init__(str(self.socket_path),make_handler(gate),bind_and_activate=False)
        try:
            self.server_bind();self.identity=self.socket_path.lstat().st_ino;os.chmod(self.socket_path,0o600);self.server_activate()
        except BaseException:
            self.server_close();raise
    def server_close(self):
        super().server_close()
        p=self.socket_path
        if hasattr(self,"identity") and p.exists() and p.lstat().st_ino==self.identity and stat.S_ISSOCK(p.lstat().st_mode):
            p.unlink()
