"""Render a captioned demonstration from screenshots of the working synthetic app."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import textwrap
P=Path(__file__).resolve().parent
W,H=1920,1080
BG="#eef2f5"; DARK="#142333"; MUTED="#546779"; GREEN="#17665a"; AMBER="#9c7020"; RED="#a63b32"
def font(size,bold=False): return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans"+("-Bold" if bold else "")+".ttf",size)
def text(d,x,y,s,size=30,fill=DARK,bold=False):d.text((x,y),s,font=font(size,bold),fill=fill)
def lines(d,x,y,s,limit=39,size=30,fill=MUTED):
 for l in textwrap.wrap(s,width=limit):
  text(d,x,y,l,size,fill);y+=int(size*1.52)
 return y
def base(title):
 im=Image.new("RGB",(W,H),BG);d=ImageDraw.Draw(im);d.rectangle((0,0,W,10),fill=GREEN)
 text(d,70,42,"MIDAS / LONG TAIL CONSUMER APPS",25,GREEN,True)
 text(d,70,96,title,43,DARK,True)
 d.line((70,164,1850,164),fill="#cad5de",width=2)
 return im,d
def footer(d,n):
 d.line((70,989,1850,989),fill="#cad5de",width=2)
 text(d,70,1014,"Receipt Lens v0.2  •  All receipt and price examples are synthetic",23,MUTED)
 text(d,1775,1014,f"{n:02}/06",22,MUTED)
def save(im,n):im.save(P/f"frame-{n}.png")
im,d=base("Understand a transfer. Never send money.")
text(d,70,225,"Receipt Lens",99,DARK,True)
text(d,76,365,"A simple Solana receipt inspector",43,GREEN,True)
lines(d,76,465,"Compare a public transaction with the recipient and amount you expected.",43,38,DARK)
lines(d,76,650,"No wallet connection. No private keys. No payments. No proof of invoice settlement.",49,31,MUTED)
scr=Image.open(P.parent/"screenshots/mobile-verified.png").convert("RGB")
scr.thumbnail((360,775),Image.Resampling.LANCZOS)
im.paste(scr,(1370,195));footer(d,1);save(im,0)
stages=[
("Check an expected SOL transfer","desktop-verified.png","MATCH","The demo compares the transfer instruction and recipient balance delta.",["Expected amount: 0.5 SOL","Indicative current value: EUR 50.00","Simulated price and transaction"],GREEN),
("Check an exact USDC token amount","scenario-1.png","MATCH","Classic SPL USDC is checked by its canonical mint and exact token account.",["Expected amount: 25 USDC","Indicative current value: EUR 23.50","A stablecoin is not assumed to be worth one euro"],GREEN),
("Detect a mismatched receipt","scenario-2.png","MISMATCH","A different expected amount produces a clear discrepancy, not a payment confirmation.",["Observed and expected data remain distinct","Do not release goods based on this prototype"],RED),
("Missing evidence is not success","scenario-4.png","UNAVAILABLE","If a finalized transaction is not available, Receipt Lens does not infer a payment.",["No assumed success or zero valuation","No automatic retry or transaction"],AMBER)]
for k,(title,file,status,desc,points,color) in enumerate(stages,1):
 im,d=base(title)
 scr=Image.open(P.parent/"screenshots"/file).convert("RGB");scr.thumbnail((760,795),Image.Resampling.LANCZOS)
 im.paste(scr,(70,181));x=870
 text(d,x,225,status,57,color,True)
 y=lines(d,x,332,desc,43,33,DARK)+42
 for point in points:
  d.ellipse((x,y+12,x+11,y+23),fill=color)
  y=lines(d,x+30,y,point,40,28,MUTED)+24
 footer(d,k+1);save(im,k)
im,d=base("Reproducible, with explicit limitations")
text(d,72,225,"59 / 59",90,GREEN,True)
text(d,80,345,"Automated tests passed",35,DARK,True)
text(d,1030,225,"5 × 2",90,GREEN,True)
text(d,1036,345,"Scenarios × browser viewports",31,DARK,True)
d.rounded_rectangle((76,463,1844,895),radius=18,fill="white",outline="#cad5de",width=2)
text(d,112,495,"Actual working build",39,DARK,True)
for i,s in enumerate(["Read-only Solana getTransaction adapter and fresh CoinGecko EUR quote adapter.","Local interface, explicit consent, structured JSON export, and offline demonstration.","Live external integrations remain unverified for this release.","Not a payment confirmation, anti-replay ledger, invoice validator or trading tool."]):
 text(d,112,585+i*68,s,29,MUTED)
footer(d,6);save(im,5)
