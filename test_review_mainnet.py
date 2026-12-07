import unittest
import receipt as e
import review_mainnet as r
class Tests(unittest.TestCase):
 def test_complete_demo(self):
  d=r.demo()
  self.assertTrue(d["passed"]);self.assertEqual(d["mode"],"synthetic")
  self.assertTrue(d["wrong_amount_rejected"] and d["wrong_recipient_rejected"])
  self.assertFalse(d["independent_invoice_verified"])
  self.assertEqual(len(d["rpc_calls"]),2)
  self.assertEqual(d["supported_candidates_examined"],1)
 def test_v1_not_accepted_by_engine(self):
  c,tx=e.fixture("SOL")
  with self.assertRaises(ValueError):r.select_sample({"transactions":[{**tx,"version":1}]},tx["slot"])
 def test_bad_slot(self):
  for slot in (False,0,-1,"1"):
   with self.assertRaises(ValueError):r.block_request(slot)
 def test_wrong_rpc_method(self):
  calls=[];rpc=r.PublicRPC(1,lambda *a:calls.append(a))
  with self.assertRaises(ValueError):rpc(e.RPC["mainnet"],{"jsonrpc":"2.0","id":1,"method":"sendTransaction","params":[]})
  self.assertEqual(calls,[])
 def test_wrong_block_scope(self):
  rpc=r.PublicRPC(1,lambda *a:None)
  with self.assertRaises(ValueError):rpc(e.RPC["mainnet"],r.block_request(2))
 def test_tx_requires_selected_signature(self):
  c,tx=e.fixture("SOL");rpc=r.PublicRPC(tx["slot"],lambda *a:{"id":1,"result":{}})
  rpc(e.RPC["mainnet"],r.block_request(tx["slot"]))
  rpc.select(c["signature"])
  wrong=e.b58encode(bytes([1])*64)
  with self.assertRaises(ValueError):rpc(e.RPC["mainnet"],r.tx_request(wrong))
 def test_rpc_budget(self):
  c,tx=e.fixture("SOL");rpc=r.PublicRPC(tx["slot"],lambda *a:{"id":1,"result":{}})
  rpc(e.RPC["mainnet"],r.block_request(tx["slot"]))
  rpc.select(c["signature"])
  rpc(e.RPC["mainnet"],r.tx_request(c["signature"]))
  with self.assertRaises(ValueError):rpc(e.RPC["mainnet"],r.tx_request(c["signature"]))
 def test_stale_quote_refused(self):
  c,tx=e.fixture("SOL")
  def f(url,body):return {"id":1,"result":{"transactions":[tx],"blockTime":tx.get("blockTime")} if body["method"]=="getBlock" else tx}
  with self.assertRaises(ValueError):
   r.review(tx["slot"],r.PublicRPC(tx["slot"],f),lambda a:{"eur_per_unit":"1","timestamp":10,"access":"synthetic"},clock=lambda:1000,mode="synthetic")
