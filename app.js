"use strict";
const by=id=>document.getElementById(id);
const node=(tag,text,klass)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(klass)n.className=klass;return n};
const labels={MATCH:"Transfer details match",MISMATCH:"Details do not match",FAILED:"Transaction failed",UNAVAILABLE:"Cannot confirm",UNSUPPORTED:"Unsupported transaction"};
const result=by("result"),error=by("error"),scenario=by("scenario");
let config=null, demos=[], current=null, generation=0;
function showError(message){error.textContent=message;error.hidden=false;result.hidden=true;current=null}
function choose(mode){
 generation++;
 const live=mode==="live";by("demo-panel").hidden=live;by("live-panel").hidden=!live;
 by("demo-mode").setAttribute("aria-pressed",String(!live));by("live-mode").setAttribute("aria-pressed",String(live));
 result.hidden=true;error.hidden=true;current=null;
 if(!live&&demos.length)render(demos[Number(scenario.value)||0]);
}
function render(r){
 if(!r||!labels[r.status]||!["synthetic","live"].includes(r.mode))throw Error("Invalid report");
 error.hidden=true;result.hidden=false;result.replaceChildren();result.className="panel result";result.dataset.status=r.status;current=r;
 const isDemo=r.mode==="synthetic",testnet=!isDemo&&r.network==="devnet";
 result.append(node("span",isDemo?"SYNTHETIC RESULT":testnet?"DEVNET / NO MONETARY VALUE":"LIVE PUBLIC RPC OBSERVATION","kicker"),node("h2",labels[r.status]),node("p",r.reason));
 const metrics=node("div",null,"metrics");
 for(const [label,value] of [["Observed transfer",r.transfer_amount!=null?r.transfer_amount+" "+r.observed_asset:"Not established"],["Indicative current EUR",r.indicative_eur!=null?"€"+r.indicative_eur:"Unavailable"]]){
  const n=node("div");n.append(node("span",label),node("strong",value));metrics.append(n)
 }
 result.append(metrics);
 const rows=[["Expected amount",r.expected_amount+" "+r.expected_asset],["Expected recipient",r.destination],["Observed recipient",r.observed_destination||"Not established"],["Execution evidence",r.status==="FAILED"?"Failed":r.slot!=null?(isDemo?"Synthetic slot ":"Finalized slot ")+r.slot:"Unavailable"],["EUR reference",r.quote?(isDemo?"Synthetic quote":r.quote.source+" · "+new Date(r.quote.timestamp*1000).toISOString()):"No quote established"]];
 for(const [label,value] of rows){const n=node("div",null,"row");n.append(node("span",label),node("span",value));result.append(n)}
 result.append(node("p","A match does not establish that an invoice has been paid. Receipts may be reused.","small"));
 const detail=node("details");detail.append(node("summary","Inspect structured evidence"),node("pre",JSON.stringify(r,null,2)));result.append(detail);
 const save=node("button","Save JSON report","secondary");save.type="button";save.addEventListener("click",()=>{
  if(current!==r)return;
  const url=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)+"\n"],{type:"application/json"}));
  const a=document.createElement("a");a.href=url;a.download="receipt-lens-"+r.mode+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)
 });result.append(save);
}
by("demo-mode").addEventListener("click",()=>choose("demo"));by("live-mode").addEventListener("click",()=>{if(config&&config.live_enabled)choose("live")});
by("demo-check").addEventListener("click",()=>{if(demos.length)render(demos[Number(scenario.value)])});scenario.addEventListener("change",()=>{if(demos.length)render(demos[Number(scenario.value)])});
by("live-form").addEventListener("submit",async e=>{
 e.preventDefault();if(!config||!config.live_enabled)return showError("Live mode is disabled.");
 const runGeneration=++generation;const button=by("live-check");button.disabled=true;button.textContent="Inspecting public evidence…";result.hidden=true;error.hidden=true;
 try{
  const payload={signature:by("signature").value.trim(),destination:by("destination").value.trim(),asset:by("asset").value,amount:by("amount").value.trim(),network:by("network").value,consent:by("consent").checked};
  const response=await fetch("/api/inspect",{method:"POST",headers:{"Content-Type":"application/json","X-Receipt-Token":config.token},body:JSON.stringify(payload)});
  const body=await response.json();if(runGeneration!==generation)return;if(!response.ok)throw Error(body.error||"Evidence unavailable.");render(body);
 }catch(e){if(runGeneration===generation)showError(e.message||"Unable to obtain evidence.")}finally{button.disabled=false;button.textContent="Inspect transfer";by("consent").checked=false}
});
Promise.all([fetch("/api/config").then(r=>r.json()),fetch("/demo.json").then(r=>r.json())]).then(([c,d])=>{
 if(d.mode!=="synthetic"||!Array.isArray(d.cases)||d.cases.some(x=>x.mode!=="synthetic"))throw Error("Invalid demo data");
 config=c;demos=d.cases;demos.forEach((v,i)=>{const o=node("option",v.label);o.value=String(i);scenario.append(o)});
 by("live-mode").disabled=!c.live_enabled;by("mode-note").textContent=c.live_enabled?"Local inspection enabled. A single public lookup occurs only after you submit and consent. The demo remains synthetic.":"Demo mode only — all examples are synthetic. Live network lookup is disabled.";choose("demo")
}).catch(()=>showError("Unable to load the local application."));
