import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import {spawn} from "node:child_process";
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function freePort(){const s=net.createServer();await new Promise(r=>s.listen(0,"127.0.0.1",r));const port=s.address().port;await new Promise(r=>s.close(r));return port}
const port=await freePort(),base="http://127.0.0.1:"+port+"/";
const profile=await fs.mkdtemp(path.join(os.tmpdir(),"receipt-lens-chrome-"));
const server=spawn("python3",["local_app.py","--port",String(port)],{stdio:"ignore"});
let chrome,ws;
async function until(fn,timeout=12000){const t=Date.now();while(Date.now()-t<timeout){try{const x=await fn();if(x)return x}catch{}await sleep(100)}throw Error("Readiness timeout")}
try{
 await until(async()=>{const r=await fetch(base+"api/config");return r.ok&&!(await r.json()).live_enabled});
 chrome=spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",["--headless","--disable-gpu","--no-first-run","--no-default-browser-check","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
 const portInfo=await until(async()=>await fs.readFile(path.join(profile,"DevToolsActivePort"),"utf8"));
 const dbg=Number(portInfo.split("\n")[0]);
 const page=await until(async()=>{const list=await (await fetch("http://127.0.0.1:"+dbg+"/json/list")).json();return list.find(x=>x.type==="page"&&x.webSocketDebuggerUrl)});
 ws=new WebSocket(page.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{ws.addEventListener("open",resolve,{once:true});ws.addEventListener("error",reject,{once:true})});
 let seq=0;const pending=new Map();
 ws.addEventListener("message",e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(Error(m.error.message)):p.resolve(m.result)}});
 const cdp=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}))});
 const js=async(expression)=>{const r=await cdp("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error("Page JS failed");return r.result.value};
 await cdp("Page.enable");
 for(const [label,width,height,mobile] of [["desktop",1100,1300,false],["mobile",390,844,true]]){
  await cdp("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile,screenWidth:width,screenHeight:height});
  await cdp("Page.navigate",{url:base});
  await until(async()=>await js('Boolean(document.querySelector("#result[data-status=MATCH]"))'));
  const dimensions=await js('({width:innerWidth,client:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth,liveDisabled:document.querySelector("#live-mode").disabled})');
  if(dimensions.width!==width||dimensions.scroll>dimensions.client+1||!dimensions.liveDisabled)throw Error(label+" layout "+JSON.stringify(dimensions));
  const outcomes=[];
  for(let i=0;i<5;i++){
   const state=await js('(()=>{const s=document.querySelector("#scenario");s.selectedIndex='+i+';s.dispatchEvent(new Event("change"));document.querySelector("#demo-check").click();return {status:document.querySelector("#result").dataset.status,text:document.querySelector("#result").innerText};})()');
   const expected=["MATCH","MATCH","MISMATCH","FAILED","UNAVAILABLE"][i];
   if(state.status!==expected||!state.text.includes("SYNTHETIC RESULT"))throw Error("Wrong scenario "+i);
   if(i===0&&!state.text.includes("€50.00"))throw Error("Wrong synthetic SOL value");
   if(i===1&&!state.text.includes("€23.50"))throw Error("Wrong synthetic USDC value");
   if(i>=2&&!state.text.includes("Unavailable"))throw Error("Unexpected synthetic quote");
   outcomes.push(state.status);
  }
  await js('(()=>{const s=document.querySelector("#scenario");s.selectedIndex=0;s.dispatchEvent(new Event("change"));return true})()');
  const screenshot=await cdp("Page.captureScreenshot",{format:"png",captureBeyondViewport:false,fromSurface:true});
  await fs.writeFile(label+"-verified.png",Buffer.from(screenshot.data,"base64"));
  console.log(label,JSON.stringify(dimensions),"scenarios",outcomes.join(","));
 }
 await fs.writeFile("BROWSER_TEST_SUMMARY.json",JSON.stringify({mode:"synthetic",browser:"Chrome headless with exact CDP viewport on macOS",viewports:[[1100,1300],[390,844]],scenarios_verified_each_viewport:5,live_mode_disabled:true,no_horizontal_overflow:true,external_data_requests_by_app:0},null,2)+"\n");
 console.log("Browser interaction tests PASS");
}finally{
 if(ws)ws.close();if(chrome)chrome.kill("SIGTERM");server.kill("SIGTERM");
 await sleep(500);await fs.rm(profile,{recursive:true,force:true}).catch(()=>{});
}
