#!/usr/bin/env python3
"""Receipt Lens reference binding and anti-replay laboratory.

SYNTHETIC ONLY. No RPC, wallet, signing, checkout, payment or fulfilment.
The existing inspector checks a supplied transaction result, not cryptographic
finality or provenance. The ledger intentionally cannot accept live evidence.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from contextlib import contextmanager
import receipt

VERSION = "1"
MEMO = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
MEMO_PROGRAMS = {MEMO, "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}
PREFIX = "MIDAS-RECEIPT-V1:"
MAX_SECONDS = 7 * 86400
MAX_BYTES = 1_000_000
NETWORKS = {"synthetic-mainnet", "synthetic-devnet"}

def timestamp(n):
    if type(n) is not int or not 1<=n<=2**53-1:
        raise ValueError("Invalid timestamp")
    return n

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")

def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()

def validate_spec(spec):
    fields={"invoice_id","network","asset","destination","amount_raw",
            "issued_at","expires_at","recipient_authority"}
    if not isinstance(spec,dict) or set(spec)!=fields:
        raise ValueError("Invalid reference terms")
    i=spec["invoice_id"]
    if not isinstance(i,str) or not re.fullmatch(r"[a-f0-9]{32}",i):
        raise ValueError("Use a unique 128-bit hexadecimal identifier")
    if spec["network"] not in NETWORKS or spec["asset"] not in ("SOL","USDC"):
        raise ValueError("Synthetic supported asset/network only")
    receipt.valid58(spec["destination"],32)
    raw=spec["amount_raw"]
    if not isinstance(raw,str) or not re.fullmatch(r"[1-9][0-9]{0,19}",raw) or int(raw)>receipt.U64:
        raise ValueError("Invalid canonical raw amount")
    start=timestamp(spec["issued_at"]); end=timestamp(spec["expires_at"])
    if not 0<end-start<=MAX_SECONDS:
        raise ValueError("Invalid reference window")
    authority=spec["recipient_authority"]
    if spec["asset"]=="USDC":receipt.valid58(authority,32)
    elif authority is not None:raise ValueError("Native SOL must not carry a token authority")
    return dict(spec)

def reference(spec):
    return PREFIX+digest(validate_spec(spec))

def spec_from_amount(invoice_id,network,asset,destination,amount,issued_at,expires_at,
                     recipient_authority=None):
    if asset not in ("SOL","USDC"):raise ValueError("Unsupported asset")
    return validate_spec({"invoice_id":invoice_id,"network":network,"asset":asset,
                          "destination":destination,"amount_raw":str(receipt.raw_amount(amount,9 if asset=="SOL" else 6)),
                          "issued_at":issued_at,"expires_at":expires_at,
                          "recipient_authority":recipient_authority})

def evidence(network,signature,transaction):
    """Fixture constructor, not a way of authenticating external data."""
    return {"mode":"synthetic","network":network,"signature":signature,"transaction":transaction}

def normalize_evidence(obj):
    if not isinstance(obj,dict) or set(obj)!={"mode","network","signature","transaction"}:
        raise ValueError("Invalid evidence envelope")
    if obj["mode"]!="synthetic" or obj["network"] not in NETWORKS:
        raise ValueError("Only synthetic observations are accepted")
    receipt.valid58(obj["signature"],64)
    blob=canonical(obj)
    if len(blob)>MAX_BYTES:raise ValueError("Evidence too large")
    # Freeze caller-owned objects before validation/claim and hash exactly this snapshot.
    return json.loads(blob),hashlib.sha256(blob).hexdigest()

def check_match(spec,obs,now):
    if obs["network"]!=spec["network"]:return "NETWORK_MISMATCH"
    tx=obs["transaction"]
    c={"signature":obs["signature"],"destination":spec["destination"],"asset":spec["asset"],
       "decimals":9 if spec["asset"]=="SOL" else 6,"expected_raw":int(spec["amount_raw"])}
    result=receipt.inspect(c,tx,"synthetic",spec["network"])
    if result["status"]!="MATCH":return "TRANSFER_"+result["status"]
    if spec["asset"]=="USDC" and result.get("recipient_token_authority")!=spec["recipient_authority"]:
        return "TOKEN_AUTHORITY_MISMATCH"
    try:
        # Exactly one recognized Memo instruction. The supported form is the
        # JSON-parsed UTF-8 string from the current SPL Memo program.
        memos=[ix for ix in tx["transaction"]["message"]["instructions"]
               if ix.get("programId") in MEMO_PROGRAMS]
        if len(memos)!=1 or memos[0].get("programId")!=MEMO:
            return "REFERENCE_MISSING_OR_AMBIGUOUS"
        if type(memos[0].get("parsed")) is not str or memos[0]["parsed"]!=reference(spec):
            return "REFERENCE_MISMATCH"
        block_time=timestamp(result["block_time"])
        if not spec["issued_at"]<=block_time<=spec["expires_at"] or block_time>now:
            return "BLOCK_TIME_OUTSIDE_WINDOW"
    except (ValueError,TypeError,KeyError,AttributeError):
        return "INVALID_REFERENCE_EVIDENCE"
    if now<spec["issued_at"] or now>spec["expires_at"]:
        return "REFERENCE_NOT_ACTIVE"
    return "ELIGIBLE_SYNTHETIC"

SCHEMA = """
CREATE TABLE metadata (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    schema_version TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode='synthetic')
);
INSERT INTO metadata VALUES(1,'1','synthetic');
CREATE TABLE invoices (
    invoice_id TEXT PRIMARY KEY NOT NULL,
    terms TEXT NOT NULL, reference TEXT NOT NULL UNIQUE,
    network TEXT NOT NULL CHECK(network IN ('synthetic-mainnet','synthetic-devnet')),
    UNIQUE(invoice_id,network)
);
CREATE TABLE bindings (
    network TEXT NOT NULL, signature TEXT NOT NULL,
    invoice_id TEXT NOT NULL UNIQUE,
    evidence_sha256 TEXT NOT NULL, bound_at INTEGER NOT NULL,
    PRIMARY KEY(network,signature),
    FOREIGN KEY(invoice_id,network) REFERENCES invoices(invoice_id,network)
);
"""

class Ledger:
    """One trusted, private SQLite file, no deletion or rollback API.

    Database paths/permissions and reference issuance are trusted operator
    responsibilities. Never treat this laboratory ledger as a payment system.
    """
    def __init__(self,path):
        self.path=Path(path).absolute()
        if not self.path.is_file() or self.path.is_symlink():
            raise ValueError("Existing private ledger required")
        with self.connection() as conn:
            self.check_schema(conn)
    @classmethod
    def create(cls,path):
        path=Path(path).absolute()
        # Exclusive creation; a missing ledger is not silently reset on reopen.
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        conn=sqlite3.connect(path)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=FULL")
            conn.executescript("BEGIN IMMEDIATE;"+SCHEMA+"COMMIT;")
        finally:conn.close()
        return cls(path)
    @contextmanager
    def connection(self):
        conn=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=10,isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=FULL")
            yield conn
        finally:conn.close()
    @staticmethod
    def check_schema(conn):
        if conn.execute("SELECT schema_version,mode FROM metadata WHERE singleton=1").fetchone()!=(VERSION,"synthetic"):
            raise ValueError("Incompatible ledger")
    @contextmanager
    def transaction(self):
        with self.connection() as conn:
            self.check_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
    def register(self,spec):
        spec=validate_spec(spec)
        terms=canonical(spec).decode("ascii");ref=reference(spec)
        with self.transaction() as conn:
            old=conn.execute("SELECT terms,reference FROM invoices WHERE invoice_id=?",(spec["invoice_id"],)).fetchone()
            if old:
                if old!=(terms,ref):raise ValueError("Immutable reference terms conflict")
                return ref
            conn.execute("INSERT INTO invoices(invoice_id,terms,reference,network) VALUES(?,?,?,?)",
                         (spec["invoice_id"],terms,ref,spec["network"]))
        return ref
    def claim(self,invoice_id,obj,*,now):
        timestamp(now)
        if not isinstance(invoice_id,str) or not re.fullmatch(r"[a-f0-9]{32}",invoice_id):
            raise ValueError("Invalid invoice identifier")
        try:obs,fp=normalize_evidence(obj)
        except (ValueError,TypeError,OverflowError,RecursionError):return outcome("INVALID_SYNTHETIC_EVIDENCE")
        with self.transaction() as conn:
            row=conn.execute("SELECT terms,reference FROM invoices WHERE invoice_id=?",(invoice_id,)).fetchone()
            if row is None:return outcome("UNKNOWN_REFERENCE")
            spec=validate_spec(json.loads(row[0]))
            if reference(spec)!=row[1]:raise ValueError("Reference terms corrupted")
            if obs["network"]!=spec["network"]:return outcome("NETWORK_MISMATCH")
            old=conn.execute("SELECT network,signature,evidence_sha256 FROM bindings WHERE invoice_id=?",(invoice_id,)).fetchone()
            if old:
                if old==(obs["network"],obs["signature"],fp):return outcome("ALREADY_BOUND")
                if old[:2]==(obs["network"],obs["signature"]):return outcome("EVIDENCE_CONFLICT")
                return outcome("REFERENCE_ALREADY_BOUND")
            other=conn.execute("SELECT invoice_id FROM bindings WHERE network=? AND signature=?",(obs["network"],obs["signature"])).fetchone()
            if other:return outcome("TRANSACTION_ALREADY_BOUND")
            status=check_match(spec,obs,now)
            if status!="ELIGIBLE_SYNTHETIC":return outcome(status)
            conn.execute("INSERT INTO bindings(network,signature,invoice_id,evidence_sha256,bound_at) VALUES(?,?,?,?,?)",
                         (obs["network"],obs["signature"],invoice_id,fp,now))
            return outcome("BOUND_SYNTHETIC",True)
    def counts(self):
        with self.connection() as conn:
            self.check_schema(conn)
            return {"references":conn.execute("SELECT count(*) FROM invoices").fetchone()[0],
                    "bindings":conn.execute("SELECT count(*) FROM bindings").fetchone()[0]}

def outcome(status,created=False):
    return {"mode":"synthetic","status":status,"new_binding":created,
            "payment_certified":False,"fulfilment_authorized":False}

def synthetic_case(invoice_id,asset="SOL",network="synthetic-mainnet",signature_label="A"):
    """Build deterministic offline data; never a signed transaction."""
    c,tx=receipt.fixture(asset)
    sig=receipt.b58encode(hashlib.sha512(("Receipt Lens synthetic "+signature_label).encode()).digest())
    tx["transaction"]["signatures"][0]=sig
    authority=c["destination"] if asset=="USDC" else None
    spec=spec_from_amount(invoice_id,network,asset,c["destination"],
                          "0.5" if asset=="SOL" else "25",900,1100,authority)
    tx["transaction"]["message"]["instructions"].append({"programId":MEMO,"parsed":reference(spec)})
    return spec,evidence(network,sig,tx)
