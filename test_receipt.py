import unittest,copy
import receipt as r
class Tests(unittest.TestCase):
 def setUp(self):self.c,self.t=r.fixture()
 def check(self,t=None,c=None):return r.inspect(self.c if c is None else c,self.t if t is None else t,"synthetic","synthetic")
 def test_sol(self):self.assertEqual(self.check()["status"],"MATCH")
 def test_usdc(self):
  c,t=r.fixture("USDC");self.assertEqual(self.check(t,c)["status"],"MATCH")
 def test_amount_mismatch(self):self.assertEqual(self.check(c={**self.c,"expected_raw":1})["status"],"MISMATCH")
 def test_destination_mismatch(self):self.assertEqual(self.check(c={**self.c,"destination":r.SYSTEM})["status"],"MISMATCH")
 def test_wrong_asset(self):
  self.assertEqual(self.check(c={**self.c,"asset":"USDC"})["status"],"MISMATCH")
 def test_failed(self):
  self.t["meta"]["err"]={"error":"failed"};self.assertEqual(self.check()["status"],"FAILED")
 def test_missing(self):self.assertEqual(r.inspect(self.c,None)["status"],"UNAVAILABLE")
 def test_wrong_signature(self):
  self.t["transaction"]["signatures"]=["wrong"];self.assertEqual(self.check()["status"],"UNAVAILABLE")
 def test_missing_err(self):
  del self.t["meta"]["err"];self.assertEqual(self.check()["status"],"UNAVAILABLE")
 def test_cpi(self):
  self.t["meta"]["innerInstructions"]=[{}];self.assertEqual(self.check()["status"],"UNSUPPORTED")
 def test_unknown_inner(self):
  self.t["meta"]["innerInstructions"]=None;self.assertEqual(self.check()["status"],"UNSUPPORTED")
 def test_extra_transfer(self):
  i=self.t["transaction"]["message"]["instructions"];i.append(copy.deepcopy(i[0]));self.assertEqual(self.check()["status"],"UNSUPPORTED")
 def test_other_program(self):
  self.t["transaction"]["message"]["instructions"].append({"programId":"other"});self.assertEqual(self.check()["status"],"UNSUPPORTED")
 def test_bad_balance(self):
  self.t["meta"]["postBalances"][1]+=1;self.assertEqual(self.check()["status"],"UNAVAILABLE")
 def test_bad_mint(self):
  c,t=r.fixture("USDC");t["transaction"]["message"]["instructions"][0]["parsed"]["info"]["mint"]=r.SYSTEM;self.assertEqual(self.check(t,c)["status"],"UNSUPPORTED")
 def test_bad_token_delta(self):
  c,t=r.fixture("USDC");t["meta"]["postTokenBalances"][1]["uiTokenAmount"]["amount"]="0";self.assertEqual(self.check(t,c)["status"],"UNAVAILABLE")
 def test_token_metadata(self):
  c,t=r.fixture("USDC");del t["meta"]["postTokenBalances"][1]["programId"];self.assertEqual(self.check(t,c)["status"],"UNAVAILABLE")
 def test_token_owner_change(self):
  c,t=r.fixture("USDC");t["meta"]["postTokenBalances"][1]["owner"]=r.SYSTEM;self.assertEqual(self.check(t,c)["status"],"UNAVAILABLE")
 def test_bad_amount(self):
  for v in ("0","NaN","-1","1e-2","0.0000000011"):
   with self.assertRaises(ValueError):r.raw_amount(v,9)
 def test_usdc_precision(self):
  with self.assertRaises(ValueError):r.raw_amount("0.0000001",6)
 def test_current_eur(self):
  o=r.value(self.check(),{"eur_per_unit":"100"});self.assertEqual(o["indicative_eur"],"50.00")
 def test_devnet_no_value(self):
  o=r.inspect(self.c,self.t,"live","devnet");self.assertIsNone(r.value(o,{"eur_per_unit":"100"})["indicative_eur"])
 def test_stale_price(self):
  with self.assertRaises(ValueError):r.quote("SOL",fetch=lambda *a,**k:{"solana":{"eur":100,"last_updated_at":1}},clock=lambda:1000,public=True)
 def test_price_no_hardcode(self):
  q=r.quote("USDC",fetch=lambda *a,**k:{r.USDC:{"eur":"0.83","last_updated_at":990}},clock=lambda:1000,public=True);self.assertEqual(q["eur_per_unit"],"0.83")
 def test_no_key(self):
  with self.assertRaises(ValueError):r.quote("SOL")
 def test_fixture_labels(self):
  self.assertEqual([x["status"] for x in r.demo()["cases"]],["MATCH","MATCH","MISMATCH","FAILED","UNAVAILABLE"])
if __name__=="__main__":unittest.main()
