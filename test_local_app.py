import copy
import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
import local_app as appmod
import receipt

def payload(asset="SOL"):
    c,_=receipt.fixture(asset)
    return dict(signature=c["signature"],destination=c["destination"],asset=asset,
        amount="0.5" if asset=="SOL" else "25",network="mainnet",consent=True)

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        self.now=100
        def stub(c,network):
            self.calls.append((c,network))
            _,t=receipt.fixture(c["asset"])
            return receipt.inspect(c,t,"live",network)
        self.stub=stub
        self.app=appmod.App(live=True,runner=stub,clock=lambda:self.now)
    def test_default_no_network(self):
        a=appmod.App(runner=self.stub)
        self.assertEqual(a.execute(payload())[0],403)
        self.assertFalse(self.calls)
    def test_explicit_live(self):
        status,out=self.app.execute(payload())
        self.assertEqual((status,out["status"],out["mode"]),(200,"MATCH","live"))
        self.assertEqual(len(self.calls),1)
    def test_missing_consent(self):
        with self.assertRaises(ValueError):self.app.execute({**payload(),"consent":False})
        self.assertFalse(self.calls)
    def test_consent_type(self):
        with self.assertRaises(ValueError):self.app.execute({**payload(),"consent":"yes"})
    def test_no_extra_fields(self):
        with self.assertRaises(ValueError):self.app.execute({**payload(),"key":"not accepted"})
    def test_invalid_network(self):
        with self.assertRaises(ValueError):self.app.execute({**payload(),"network":"unknown"})
        self.assertFalse(self.calls)
    def test_numeric_amount_rejected(self):
        with self.assertRaises(ValueError):self.app.execute({**payload(),"amount":0.5})
    def test_invalid_signature(self):
        with self.assertRaises(ValueError):self.app.execute({**payload(),"signature":"invalid"})
        self.assertFalse(self.calls)
    def test_limits(self):
        for i in range(appmod.MAX_REQUESTS_PER_MINUTE):self.assertEqual(self.app.execute(payload())[0],200)
        self.assertEqual(self.app.execute(payload())[0],429)
        self.assertEqual(len(self.calls),appmod.MAX_REQUESTS_PER_MINUTE)
        self.now+=60
        self.assertEqual(self.app.execute(payload())[0],200)
    def test_busy(self):
        self.app.busy=True
        self.assertEqual(self.app.execute(payload())[0],429)
        self.assertFalse(self.calls)
    def test_runner_error(self):
        def fail(*args):raise RuntimeError("private diagnostic detail")
        self.app.runner=fail
        status,result=self.app.execute(payload())
        self.assertEqual(status,502)
        self.assertNotIn("private diagnostic",json.dumps(result))
        self.assertFalse(self.app.busy)
    def test_wrong_mode(self):
        self.app.runner=lambda c,n:receipt.demo()["cases"][0]
        self.assertEqual(self.app.execute(payload())[0],502)
    def test_wrong_network(self):
        self.app.runner=lambda c,n:{"mode":"live","network":"devnet"}
        self.assertEqual(self.app.execute(payload())[0],502)
    def test_wrong_report_signature(self):
        def wrong(c,n):
            r=self.stub(c,n);r["signature"]="wrong";return r
        self.app.runner=wrong
        self.assertEqual(self.app.execute(payload())[0],502)
    def test_wrong_report_status(self):
        def wrong(c,n):
            r=self.stub(c,n);r["status"]="PAID";return r
        self.app.runner=wrong
        self.assertEqual(self.app.execute(payload())[0],502)
    def test_usdc(self):
        self.assertEqual(self.app.execute(payload("USDC"))[1]["status"],"MATCH")

class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=appmod.App()
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),appmod.make_handler(cls.app,0))
        cls.port=cls.server.server_address[1]
        cls.server.RequestHandlerClass=appmod.make_handler(cls.app,cls.port)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(timeout=3)
    def request(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=5)
        try:
            c.request(method,path,body=body,headers=headers or {})
            r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
        finally:c.close()
    def post(self,body=None,headers=None):
        defaults={"Content-Type":"application/json","Origin":"http://127.0.0.1:"+str(self.port),"X-Receipt-Token":self.app.token}
        defaults.update(headers or {})
        return self.request("POST","/api/inspect",json.dumps(payload()).encode() if body is None else body,defaults)
    def test_home(self):
        status,h,b=self.request("GET","/")
        self.assertEqual(status,200)
        self.assertIn(b"Receipt Lens",b)
        self.assertIn("Content-Security-Policy",h)
        self.assertEqual(h["Cache-Control"],"no-store")
    def test_config(self):
        status,h,b=self.request("GET","/api/config")
        self.assertEqual(status,200)
        self.assertFalse(json.loads(b)["live_enabled"])
    def test_demo(self):
        status,h,b=self.request("GET","/demo.json")
        self.assertEqual(status,200)
        self.assertEqual(json.loads(b)["mode"],"synthetic")
    def test_arbitrary_path(self):
        self.assertEqual(self.request("GET","/.env")[0],404)
        self.assertEqual(self.request("GET","/../receipt.py")[0],404)
    def test_invalid_host(self):
        self.assertEqual(self.request("GET","/api/config",headers={"Host":"external.invalid"})[0],403)
    def test_invalid_origin(self):
        self.assertEqual(self.post(headers={"Origin":"https://external.invalid"})[0],403)
    def test_invalid_token(self):
        self.assertEqual(self.post(headers={"X-Receipt-Token":"wrong"})[0],403)
    def test_wrong_content_type(self):
        self.assertEqual(self.post(headers={"Content-Type":"text/plain"})[0],415)
    def test_body_limit(self):
        self.assertEqual(self.post(b"x"*4097)[0],413)
    def test_duplicate_json(self):
        self.assertEqual(self.post(b'{"consent":true,"consent":false}')[0],400)
    def test_disabled_endpoint(self):
        self.assertEqual(self.post()[0],403)
    def test_options(self):
        self.assertEqual(self.request("OPTIONS","/api/inspect")[0],405)

class MoreReceiptTests(unittest.TestCase):
    def test_boolean_version(self):
        c,t=receipt.fixture();t["version"]=False
        self.assertEqual(receipt.inspect(c,t)["status"],"UNSUPPORTED")
    def test_bad_block_time(self):
        c,t=receipt.fixture();t["blockTime"]="invalid"
        self.assertEqual(receipt.inspect(c,t)["status"],"UNAVAILABLE")
    def test_excess_instructions(self):
        c,t=receipt.fixture()
        t["transaction"]["message"]["instructions"] *= 65
        self.assertEqual(receipt.inspect(c,t)["status"],"UNSUPPORTED")
    def test_fee_payer_recipient(self):
        c,t=receipt.fixture()
        msg=t["transaction"]["message"]
        msg["accountKeys"].reverse()
        self.assertEqual(receipt.inspect(c,t)["status"],"UNSUPPORTED")
    def test_zero_transfer(self):
        c,t=receipt.fixture()
        t["transaction"]["message"]["instructions"][0]["parsed"]["info"]["lamports"]=0
        self.assertEqual(receipt.inspect(c,t)["status"],"UNSUPPORTED")

if __name__=="__main__":unittest.main()
