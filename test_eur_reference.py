import copy
from fractions import Fraction
from pathlib import Path
import random
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
import eur_reference as e
import receipt

class QuoteTests(unittest.TestCase):
    def quote(self,asset="SOL",rate="100",at=990,mode="synthetic"):
        return dict(mode=mode,asset_id=e.ASSETS[asset][0],eur_per_unit=rate,timestamp=at)
    def test_exact_sol(self):self.assertEqual(e.preview(5000,"SOL",self.quote(),1000)["amount_raw"],"500000000")
    def test_usdc_ceiling(self):self.assertEqual(e.preview(5000,"USDC",self.quote("USDC","0.94"),1000)["amount_raw"],"53191490")
    def test_shorter_expiry(self):self.assertEqual(e.preview(5000,"SOL",self.quote(at=701),1000)["expires_at"],1001)
    def test_normal_expiry(self):self.assertEqual(e.preview(5000,"SOL",self.quote(),1000)["expires_at"],1120)
    def test_stale_future(self):
        for at in (700,1001):
            with self.assertRaises(ValueError):e.preview(5000,"SOL",self.quote(at=at),1000)
    def test_asset_identity(self):
        with self.assertRaises(ValueError):e.preview(5000,"USDC",self.quote(),1000)
    def test_bad_values(self):
        for rate in ("0","-1","NaN","1e2","1.2.3",True,100.0):
            with self.assertRaises(ValueError):e.preview(5000,"SOL",self.quote(rate=rate),1000)
        for cents in (0,-1,True,1.5,e.MAX_CENTS+1):
            with self.assertRaises(ValueError):e.preview(cents,"SOL",self.quote(),1000)
    def test_u64(self):
        with self.assertRaises(ValueError):e.preview(e.MAX_CENTS,"SOL",self.quote(rate="0.00000000000001"),1000)
    def test_excess_rounding(self):
        with self.assertRaises(ValueError):e.preview(1,"SOL",self.quote(rate="1000000000"),1000)
    def test_import_only(self):
        q=self.quote(mode="imported_unverified")
        self.assertEqual(e.preview(5000,"SOL",q,1000)["mode"],"imported_unverified")
        with self.assertRaises(ValueError):e.lock("a"*32,"synthetic-mainnet",receipt.SYSTEM,None,5000,"SOL",q,1000)
    def test_exact_arithmetic(self):
        rng=random.Random(20261209)
        for i in range(4096):
            asset=("SOL","USDC")[i%2];d=e.ASSETS[asset][1]
            cents=rng.randint(1,100000000);p=rng.randint(10000,500000000);scale=10**6
            rate=f"{p//scale}.{p%scale:06d}"
            out=e.preview(cents,asset,self.quote(asset,rate),1000)
            n=int(out["amount_raw"]);target=cents*scale*10**d
            self.assertLess((n-1)*100*p,target)
            self.assertGreaterEqual(n*100*p,target)
            self.assertEqual(Fraction(out["premium_eur_exact"]),Fraction(n*p,scale*10**d)-Fraction(cents,100))

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"ledger.sqlite";self.l=e.Ledger.create(self.path)
        self.a,self.x=e.fixture();self.b,self.y=e.fixture("USDC","b"*32,"B")
        self.l.register(self.a);self.l.register(self.b)
    def claim(self,t,x,now=1001):return self.l.claim(t["invoice_id"],x,now)["status"]
    def test_sol(self):self.assertEqual(self.claim(self.a,self.x),"BOUND_SYNTHETIC")
    def test_usdc(self):self.assertEqual(self.claim(self.b,self.y),"BOUND_SYNTHETIC")
    def test_replay(self):
        self.claim(self.a,self.x);self.assertEqual(self.claim(self.b,self.x),"TRANSACTION_ALREADY_BOUND")
    def test_exact_retry_after_expiry(self):
        self.claim(self.a,self.x);self.l=e.Ledger(self.path);self.assertEqual(self.claim(self.a,self.x,1200),"ALREADY_BOUND")
    def test_expiry(self):self.assertEqual(self.claim(self.a,self.x,1121),"QUOTE_WINDOW_CLOSED")
    def test_before_issue(self):self.assertEqual(self.claim(self.a,self.x,999),"QUOTE_WINDOW_CLOSED")
    def test_wrong_memo(self):
        x=copy.deepcopy(self.x);x["transaction"]["transaction"]["message"]["instructions"][-1]["parsed"]="wrong"
        self.assertEqual(self.claim(self.a,x),"REFERENCE_MISMATCH")
    def test_wrong_amount(self):
        x=copy.deepcopy(self.x);x["transaction"]["transaction"]["message"]["instructions"][0]["parsed"]["info"]["lamports"]+=1
        self.assertNotEqual(self.claim(self.a,x),"BOUND_SYNTHETIC")
    def test_block_time(self):
        x=copy.deepcopy(self.x);x["transaction"]["blockTime"]=999
        self.assertEqual(self.claim(self.a,x),"BLOCK_TIME_OUTSIDE_WINDOW")
    def test_immutable_terms(self):
        t=copy.deepcopy(self.a);t["eur_cents"]+=1
        with self.assertRaises(ValueError):self.l.register(t)
    def test_quote_commitment(self):
        q={"mode":"synthetic","asset_id":"solana","eur_per_unit":"100","timestamp":991}
        t=e.lock(self.a["invoice_id"],self.a["network"],self.a["destination"],None,5000,"SOL",q,1000)
        self.assertNotEqual(e.reference(t),e.reference(self.a))
        with self.assertRaises(ValueError):self.l.register(t)
    def test_live_evidence_rejected(self):
        x=copy.deepcopy(self.x);x["mode"]="live"
        self.assertEqual(self.claim(self.a,x),"INVALID_SYNTHETIC_EVIDENCE")
    def test_changed_evidence(self):
        self.claim(self.a,self.x);x=copy.deepcopy(self.x);x["transaction"]["slot"]+=1
        self.assertEqual(self.claim(self.a,x),"EVIDENCE_CONFLICT")
    def test_concurrent_claims(self):
        barrier=threading.Barrier(8)
        def worker(_):
            barrier.wait(timeout=10);return e.Ledger(self.path).claim(self.a["invoice_id"],self.x,1001)["status"]
        with ThreadPoolExecutor(max_workers=8) as p:results=list(p.map(worker,range(8)))
        self.assertEqual(results.count("BOUND_SYNTHETIC"),1);self.assertEqual(results.count("ALREADY_BOUND"),7)
    def test_no_payment_authority(self):
        r=self.l.claim(self.a["invoice_id"],self.x,1001)
        self.assertFalse(r["payment_certified"]);self.assertFalse(r["fulfilment_authorized"])
    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):e.Ledger.create(self.path)

if __name__=="__main__":unittest.main()
