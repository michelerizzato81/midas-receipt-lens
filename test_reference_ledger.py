"""Offline reference binding regression tests."""
import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import receipt
import reference_ledger as r

class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.sqlite"
        self.ledger=r.Ledger.create(self.path)
        self.a,self.x=r.synthetic_case("a"*32)
        self.b,self.y=r.synthetic_case("b"*32,signature_label="B")
        self.ledger.register(self.a)
        self.ledger.register(self.b)

    def claim(self, spec, obs, expected, now=1001):
        out=self.ledger.claim(spec["invoice_id"],obs,now=now)
        self.assertEqual(out,r.outcome(expected,expected=="BOUND_SYNTHETIC"))
        return out

    def assert_empty(self):
        self.assertEqual(self.ledger.counts(),{"references":2,"bindings":0})

    @staticmethod
    def memo(obs):
        return obs["transaction"]["transaction"]["message"]["instructions"][-1]

    def test_original_repeat_match(self):
        c,tx=receipt.fixture("SOL")
        self.assertEqual(receipt.inspect(c,tx,"synthetic","synthetic-mainnet")["status"],"MATCH")
        self.assertEqual(receipt.inspect(c,tx,"synthetic","synthetic-mainnet")["status"],"MATCH")

    def test_reference_commits_terms(self):
        self.assertTrue(r.reference(self.a).startswith(r.PREFIX))
        self.assertNotEqual(r.reference(self.a),r.reference(self.b))
        for field,value in [("amount_raw","1"),("issued_at",901),("expires_at",1099),
                            ("network","synthetic-devnet"),("destination",receipt.b58encode(bytes([7])*32))]:
            with self.subTest(field=field):
                self.assertNotEqual(r.reference(self.a),r.reference(dict(self.a,**{field:value})))

    def test_immutable_registration(self):
        self.assertEqual(self.ledger.register(self.a),r.reference(self.a))
        with self.assertRaises(ValueError):
            self.ledger.register(dict(self.a,amount_raw="1"))
        self.assert_empty()

    def test_exact_binding_and_idempotency(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        self.claim(self.a,copy.deepcopy(self.x),"ALREADY_BOUND")
        self.claim(self.a,self.x,"ALREADY_BOUND",now=1101)
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_replay_different_reference(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        self.claim(self.b,self.x,"TRANSACTION_ALREADY_BOUND")
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_reference_cannot_consume_second_transaction(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        _,z=r.synthetic_case("a"*32,signature_label="C")
        self.claim(self.a,z,"REFERENCE_ALREADY_BOUND")
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_same_signature_changed_evidence(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        changed=copy.deepcopy(self.x)
        self.memo(changed)["parsed"]="altered"
        self.claim(self.a,changed,"EVIDENCE_CONFLICT")
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_two_distinct_bindings(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        self.claim(self.b,self.y,"BOUND_SYNTHETIC")
        self.assertEqual(self.ledger.counts()["bindings"],2)

    def test_missing_memo(self):
        self.x["transaction"]["transaction"]["message"]["instructions"].pop()
        self.claim(self.a,self.x,"REFERENCE_MISSING_OR_AMBIGUOUS")
        self.assert_empty()

    def test_wrong_memo(self):
        self.memo(self.x)["parsed"]=r.reference(self.b)
        self.claim(self.a,self.x,"REFERENCE_MISMATCH")
        self.assert_empty()

    def test_ambiguous_memo(self):
        self.x["transaction"]["transaction"]["message"]["instructions"].append(copy.deepcopy(self.memo(self.x)))
        self.claim(self.a,self.x,"REFERENCE_MISSING_OR_AMBIGUOUS")
        self.assert_empty()

    def test_legacy_memo_rejected(self):
        self.memo(self.x)["programId"]=next(v for v in r.MEMO_PROGRAMS if v!=r.MEMO)
        self.claim(self.a,self.x,"REFERENCE_MISSING_OR_AMBIGUOUS")
        self.assert_empty()

    def test_memo_not_string(self):
        self.memo(self.x)["parsed"]={"memo":r.reference(self.a)}
        self.claim(self.a,self.x,"REFERENCE_MISMATCH")
        self.assert_empty()

    def test_wrong_amount(self):
        c=dict(self.a,invoice_id="c"*32,amount_raw="1")
        self.ledger.register(c)
        self.memo(self.x)["parsed"]=r.reference(c)
        self.claim(c,self.x,"TRANSFER_MISMATCH")
        self.assertEqual(self.ledger.counts()["bindings"],0)

    def test_wrong_destination(self):
        c=dict(self.a,invoice_id="c"*32,destination=receipt.b58encode(bytes([7])*32))
        self.ledger.register(c)
        self.memo(self.x)["parsed"]=r.reference(c)
        self.claim(c,self.x,"TRANSFER_MISMATCH")

    def test_wrong_asset(self):
        c,obs=r.synthetic_case("c"*32,asset="USDC")
        self.ledger.register(c)
        self.memo(self.x)["parsed"]=r.reference(c)
        self.claim(c,self.x,"TRANSFER_MISMATCH")

    def test_usdc_matching_authority(self):
        c,obs=r.synthetic_case("c"*32,asset="USDC")
        self.ledger.register(c)
        self.claim(c,obs,"BOUND_SYNTHETIC")

    def test_usdc_wrong_expected_authority(self):
        c,obs=r.synthetic_case("c"*32,asset="USDC")
        c["recipient_authority"]=receipt.b58encode(bytes([7])*32)
        self.ledger.register(c)
        self.memo(obs)["parsed"]=r.reference(c)
        self.claim(c,obs,"TOKEN_AUTHORITY_MISMATCH")

    def test_missing_block_time(self):
        self.x["transaction"]["blockTime"]=None
        self.claim(self.a,self.x,"INVALID_REFERENCE_EVIDENCE")
        self.assert_empty()

    def test_preissue_and_future_block(self):
        for block,now in [(899,1001),(1002,1001),(1101,1101)]:
            obs=copy.deepcopy(self.x)
            obs["transaction"]["blockTime"]=block
            with self.subTest(block=block,now=now):
                self.claim(self.a,obs,"BLOCK_TIME_OUTSIDE_WINDOW",now)
        self.assert_empty()

    def test_expired_reference(self):
        self.claim(self.a,self.x,"REFERENCE_NOT_ACTIVE",1101)
        self.assert_empty()

    def test_boundary_inclusive(self):
        self.x["transaction"]["blockTime"]=900
        self.claim(self.a,self.x,"BOUND_SYNTHETIC",900)

    def test_wrong_network(self):
        self.x["network"]="synthetic-devnet"
        self.claim(self.a,self.x,"NETWORK_MISMATCH")
        self.assert_empty()

    def test_separate_networks(self):
        c,z=r.synthetic_case("c"*32,network="synthetic-devnet")
        self.ledger.register(c)
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        self.claim(c,z,"BOUND_SYNTHETIC")
        self.assertEqual(self.ledger.counts()["bindings"],2)

    def test_live_and_imported_evidence_rejected(self):
        for mode,network in [("live","mainnet"),("live","synthetic-mainnet"),("imported_unverified","synthetic-mainnet"),("synthetic","mainnet")]:
            with self.subTest(mode=mode,network=network):
                self.claim(self.a,dict(self.x,mode=mode,network=network),"INVALID_SYNTHETIC_EVIDENCE")
        self.assert_empty()

    def test_bad_signature(self):
        self.claim(self.a,dict(self.x,signature="1"),"INVALID_SYNTHETIC_EVIDENCE")
        self.assert_empty()

    def test_missing_transaction(self):
        self.claim(self.a,dict(self.x,transaction=None),"TRANSFER_UNAVAILABLE")
        self.assert_empty()

    def test_failed_transaction(self):
        self.x["transaction"]["meta"]["err"]={"InstructionError":[0,"Custom"]}
        self.claim(self.a,self.x,"TRANSFER_FAILED")
        self.assert_empty()

    def test_unknown_reference(self):
        self.claim({"invoice_id":"c"*32},self.x,"UNKNOWN_REFERENCE")
        self.assert_empty()

    def test_invalid_spec(self):
        for d in [{"invoice_id":"A"*32},{"amount_raw":"01"},{"amount_raw":"0"},
                  {"amount_raw":str(receipt.U64+1)},{"network":"mainnet"},{"issued_at":True},
                  {"expires_at":900},{"expires_at":900+r.MAX_SECONDS+1},{"recipient_authority":"bad"}]:
            with self.subTest(d=d), self.assertRaises(ValueError):
                self.ledger.register(dict(self.a,**d))
        self.assert_empty()

    def test_json_and_size_guard(self):
        self.claim(self.a,dict(self.x,transaction={"extra":"x"*r.MAX_BYTES}),"INVALID_SYNTHETIC_EVIDENCE")
        self.claim(self.a,dict(self.x,transaction={"bad":float("nan")}),"INVALID_SYNTHETIC_EVIDENCE")
        self.assert_empty()

    def test_existing_database_persists(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        self.ledger=r.Ledger(self.path)
        self.claim(self.a,self.x,"ALREADY_BOUND")
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_no_silent_reinitialization(self):
        with self.assertRaises(ValueError):
            r.Ledger(self.path.with_name("missing.sqlite"))
        with self.assertRaises(FileExistsError):
            r.Ledger.create(self.path)
        self.assert_empty()

    def test_private_creation(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)

    def test_rollback_on_error(self):
        with self.assertRaises(RuntimeError):
            with self.ledger.transaction() as con:
                con.execute("INSERT INTO bindings VALUES(?,?,?,?,?)",(self.a["network"],self.x["signature"],self.a["invoice_id"],"test",1001))
                raise RuntimeError("abort")
        self.assert_empty()

    def test_database_uniqueness(self):
        self.claim(self.a,self.x,"BOUND_SYNTHETIC")
        for spec,obs in [(self.b,self.x),(self.a,self.y)]:
            with self.assertRaises(sqlite3.IntegrityError):
                with self.ledger.transaction() as con:
                    con.execute("INSERT INTO bindings VALUES(?,?,?,?,?)",(spec["network"],obs["signature"],spec["invoice_id"],"test",1001))
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def parallel(self, attempts):
        barrier=threading.Barrier(len(attempts),timeout=10)
        def one(pair):
            spec,obs=pair
            ledger=r.Ledger(self.path)
            barrier.wait()
            return ledger.claim(spec["invoice_id"],obs,now=1001)["status"]
        with ThreadPoolExecutor(max_workers=len(attempts)) as pool:
            return list(pool.map(one,attempts))

    def test_concurrent_exact_repeat(self):
        statuses=self.parallel([(self.a,self.x)]*8)
        self.assertEqual(statuses.count("BOUND_SYNTHETIC"),1)
        self.assertEqual(statuses.count("ALREADY_BOUND"),7)
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_concurrent_competing_transactions(self):
        _,z=r.synthetic_case("a"*32,signature_label="C")
        statuses=self.parallel([(self.a,self.x)]*4+[(self.a,z)]*4)
        self.assertEqual(statuses.count("BOUND_SYNTHETIC"),1)
        self.assertEqual(statuses.count("ALREADY_BOUND"),3)
        self.assertEqual(statuses.count("REFERENCE_ALREADY_BOUND"),4)
        self.assertEqual(self.ledger.counts()["bindings"],1)

    def test_concurrent_competing_references(self):
        _,z=r.synthetic_case("b"*32,signature_label="A")
        statuses=self.parallel([(self.a,self.x)]*4+[(self.b,z)]*4)
        self.assertEqual(statuses.count("BOUND_SYNTHETIC"),1)
        self.assertEqual(statuses.count("ALREADY_BOUND"),3)
        self.assertEqual(statuses.count("TRANSACTION_ALREADY_BOUND"),4)
        self.assertEqual(self.ledger.counts()["bindings"],1)

if __name__=="__main__":
    unittest.main()
