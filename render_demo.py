"""Generate offline receipt inspector demo from actual engine output."""
import pathlib,json,html
P=pathlib.Path
d=json.loads(P("demo.json").read_text())
assert d["mode"]=="synthetic" and len(d["cases"])==5
assert all(x["mode"]=="synthetic" for x in d["cases"])
data=json.dumps(d,ensure_ascii=True).replace("<","\\u003c")
page="""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>MIDAS Receipt Lens</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f8;color:#142333;font:16px/1.6 system-ui,sans-serif}main{max-width:760px;margin:auto;padding:32px 20px}header{margin-bottom:20px}h1{font-size:clamp(34px,6vw,56px);line-height:1.04;letter-spacing:-.05em;margin:8px 0}.kicker{color:#17665a;font-size:12px;font-weight:800;letter-spacing:.15em}.muted{color:#546779}.notice{background:#fff7e2;border-left:4px solid #a47722;padding:12px 16px;margin:22px 0}.panel{padding:24px;border:1px solid #d5dfe6;background:#fff;border-radius:16px;margin:16px 0}label{display:block;font-weight:700;margin-bottom:8px}select,button{font:inherit;width:100%;padding:12px;border:1px solid #adbcc8;background:white;border-radius:8px;color:#142333}button{background:#142333;color:white;cursor:pointer;margin-top:12px}button:hover{background:#28485a}h2{font-size:30px;margin:6px 0;letter-spacing:-.03em}.result{border-left:5px solid #698294}.result[data-status=MATCH]{border-left-color:#16806c}.result[data-status=MISMATCH],.result[data-status=FAILED]{border-left-color:#b24735}.result[data-status=UNAVAILABLE]{border-left-color:#b18432}.reason{font-size:17px}.metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:20px 0}.metrics div{background:#f3f5f8;padding:14px;border-radius:10px}.metrics span{display:block;color:#546779;font-size:13px}.metrics strong{font-size:25px;display:block;overflow-wrap:anywhere;letter-spacing:-.04em}.row{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid #e1e6eb;padding:10px 0}.row span:last-child{text-align:right;font-weight:700;overflow-wrap:anywhere}code,pre{font:13px/1.5 ui-monospace,monospace;overflow-wrap:anywhere;white-space:pre-wrap}details{margin-top:14px}summary{cursor:pointer;color:#17665a;font-weight:700}footer{font-size:13px;color:#546779}a{color:#17665a}@media(max-width:480px){main{padding:24px 12px}.panel{padding:18px}.metrics{grid-template-columns:1fr}}
</style></head><body><main><header><span class="kicker">MIDAS / CONSUMER APPS / V0.2</span><h1>Receipt Lens</h1><p class="muted">Understand a Solana transfer before accepting a receipt. No wallet connection, no private keys, no payments.</p></header>
<div class="notice"><b>OFFLINE SYNTHETIC DEMO</b><br>All examples and EUR quotes below are simulated. No live transaction or invoice is being validated.</div>
<div class="panel"><label for="scenario">Choose a receipt scenario</label><select id="scenario"></select><button id="check">Inspect receipt</button></div>
<section id="result" class="panel result" aria-live="polite"></section>
<div class="panel"><h3>What this check can and cannot tell you</h3><p>A match only means the supplied details agree with a supported direct transfer and its observed net recipient credit. It is not proof of invoice settlement, account ownership, payment replay protection or a historical EUR value.</p><p>Live adapter design: <a href="https://solana.com/developers/docs/rpc/http/gettransaction">Solana finalized RPC</a> and <a href="https://www.coingecko.com/en/api">Data provided by CoinGecko</a>. Demo quotes are synthetic, not sourced market data.</p></div>
<footer>Receipt Lens v0.2 · candidate only · open-source-ready read-only prototype.</footer></main>
<script type="application/json" id="data">DATA_TOKEN</script><script>
const data=JSON.parse(document.getElementById("data").textContent);
const sel=document.getElementById("scenario"),root=document.getElementById("result");
const labels={MATCH:"Transfer details match",MISMATCH:"Details do not match",FAILED:"Transaction failed",UNAVAILABLE:"Cannot confirm",UNSUPPORTED:"Unsupported transaction"};
const node=(tag,text,klass)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(klass)n.className=klass;return n};
data.cases.forEach((v,i)=>{const o=node("option",v.label);o.value=String(i);sel.append(o)});
function render(){const r=data.cases[Number(sel.value)];root.replaceChildren();root.dataset.status=r.status;root.append(node("span","SYNTHETIC RESULT","kicker"),node("h2",labels[r.status]||r.status),node("p",r.reason,"reason"));
const metrics=node("div",null,"metrics");
for(const [label,v] of [["Observed transfer",r.transfer_amount!=null?r.transfer_amount+" "+r.observed_asset:"Not established"],["Indicative current EUR",r.indicative_eur!=null?"€"+r.indicative_eur:"Unavailable"]]){const n=node("div");n.append(node("span",label),node("strong",v));metrics.append(n)}root.append(metrics);
for(const [label,v] of [["Expected amount",r.expected_amount+" "+r.expected_asset],["Execution evidence",r.status==="FAILED"?"Failed":r.slot!=null?"Synthetic slot "+r.slot:"Unavailable"],["EUR reference",r.indicative_eur!=null?"Synthetic current quote":"No quote established"]]){const n=node("div",null,"row");n.append(node("span",label),node("span",v));root.append(n)}
const detail=node("details");detail.append(node("summary","Inspect structured evidence"),node("pre",JSON.stringify(r,null,2)));root.append(detail);}
document.getElementById("check").addEventListener("click",render);sel.addEventListener("change",render);render();
</script></body></html>"""
P("docs").mkdir(exist_ok=True)
P("docs/index.html").write_text(page.replace("DATA_TOKEN",data),encoding="utf-8")
print("Offline browser demo generated:",len(d["cases"]),"scenarios")
