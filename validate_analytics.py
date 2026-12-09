"""
Independent validation of docs/analytics.html.

1. Unit tests of docs/analytics-core.js against hand-computed values (Node).
2. Every calculated series and window statistic the page shows is recomputed here with pandas/numpy from
   data/processed/permian.csv and compared with what the page computes in a headless browser.

Run:  python validate_analytics.py        (needs node, pandas, numpy, playwright + chromium)
Exit code 1 on any mismatch.
"""
import json, subprocess, sys, re, calendar
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).parent
DOCS = ROOT / "docs"
fails, checks = [], 0

def ok(name, cond, detail=""):
    global checks
    checks += 1
    if not cond:
        fails.append(f"{name} {detail}")
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if (detail and not cond) else ""))

def close(a, b, tol=1e-9):
    a = np.array(a, dtype=float); b = np.array(b, dtype=float)
    if a.shape != b.shape: return False
    both_nan = np.isnan(a) & np.isnan(b)
    return bool(np.all(both_nan | (np.abs(a - b) <= tol * np.maximum(1, np.abs(b)))))

# ---------------------------------------------------------------- 1. core unit tests (Node)
NODE = r"""
const P=require('./docs/analytics-core.js');const out=[];const t=(n,c)=>out.push([n,!!c]);
const near=(a,b,e=1e-9)=>Math.abs(a-b)<=e*Math.max(1,Math.abs(b));
t('pct',near(P.pct(110,100),10)&&P.pct(1,0)===null&&P.pct(null,1)===null);
t('mom/yoy',near(P.mom([100,105],1),5)&&P.mom([100],0)===null&&near(P.yoy(Array.from({length:13},(_,i)=>i==0?100:0).map((v,i)=>i==12?120:v),12),20));
t('rolling',near(P.rolling([1,2,3,4],3,4),2.5)&&P.rolling([1,null,3,4],3,4)===null&&P.rolling([1,2],1,4)===null);
t('cagr',near(P.cagr(100,121,24),10)&&near(P.cagr(100,200,12),100)&&P.cagr(0,1,12)===null);
t('pearson',near(P.pearson([1,2,3,4],[2,4,6,8]),1)&&near(P.pearson([1,2,3,4],[8,6,4,2]),-1)&&P.pearson([1,1,1],[1,2,3])===null&&P.pearson([1,2],[1,2])===null);
const lr=P.linreg([1,2,3,4],[3,5,7,9]);t('linreg',near(lr.slope,2)&&near(lr.intercept,1)&&near(lr.r,1)&&lr.n===4);
t('decline',near(P.declinePct(-486,6.86),486/6860*100)&&P.declinePct(null,6)===null);
t('annualize',near(P.annualize(10),100*(1-Math.pow(0.9,12)))&&near(P.annualize(0),0));
t('days',P.daysInMonth('2024-02-01')===29&&P.daysInMonth('2025-02-01')===28&&P.daysInMonth('2026-12-01')===31);
t('volume',near(P.volume(6.86,30),205.8));
t('gross',near(P.grossValueB(6.86,89.37,30),6.86*30*89.37/1000));
const y=P.yoyArr([...Array(12).fill(100),110,120]);t('yoyArr',y[11]===null&&near(y[12],10)&&near(y[13],20));
const lead=Array.from({length:40},(_,i)=>Math.sin(i/3)),fol=Array.from({length:40},(_,i)=>i>=2?lead[i-2]:null);
const pr=P.lagProfile(lead,fol,0,39,6,5);const best=pr.filter(p=>p.r!==null).sort((a,b)=>b.r-a.r)[0];t('lagProfile finds planted lag 2',best&&best.lag===2&&near(best.r,1,1e-9));
console.log(JSON.stringify(out));
"""
res = subprocess.run(["node", "-e", NODE], cwd=ROOT, capture_output=True, text=True)
if res.returncode:
    ok("node unit tests run", False, res.stderr[-300:])
else:
    for name, passed in json.loads(res.stdout.strip().splitlines()[-1]):
        ok("core: " + name, passed)

# ---------------------------------------------------------------- 2. page vs pandas
df = pd.read_csv(ROOT / "data/processed/permian.csv", parse_dates=["period"])
df["p"] = df["period"].dt.strftime("%Y-%m-%d")
ia = int(df.index[df["active_rigs"].notna()].max())
last_actual = df.loc[ia, "p"]
meta = json.loads(re.search(r'window\.PERMIAN = (\{.*\});?\s*$', (DOCS / "data.js").read_text(encoding="utf-8"), re.S).group(1))
ok("data.js last actual == csv last actual", meta["updated"] == last_actual, f"{meta['updated']} vs {last_actual}")

from playwright.sync_api import sync_playwright
STUB = "window.Plotly={react:function(){},purge:function(){},newPlot:function(){},Plots:{resize:function(){}}};"
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1300, "height": 900}); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith("file:") else r.abort())
    pg.add_init_script(STUB)
    pg.goto((DOCS / "analytics.html").as_uri()); pg.wait_for_timeout(1500)
    ok("page ran without script errors", pg.evaluate("window.__analyticsReady===true") and not errs, str(errs[:2]))
    dump = pg.evaluate("""()=>{const A=window.__ANALYTICS,PA=A.PA,w=A.win();
      const pairs={rigs_crude:['rigs','crude'],wti_rigs:['wti','rigs'],rigs_nw:['rigs','nw']},prof={},lr={};
      for(const k in pairs){prof[k]=PA.lagProfile(A.YOY[pairs[k][0]],A.YOY[pairs[k][1]],w.i0,w.iA,12,24);
        const best=prof[k].filter(p=>p.r!==null).sort((a,b)=>b.r-a.r)[0];const pp=PA.pairs(A.YOY[pairs[k][0]],A.YOY[pairs[k][1]],best.lag,w.i0,w.iA);lr[k]={lag:best.lag,reg:PA.linreg(pp.x,pp.y)};}
      const roll=A.S.crude.map((_,i)=>i<=A.ia?PA.rolling(A.S.crude,i,12):null);
      const mom=A.S.crude.map((_,i)=>PA.mom(A.S.crude,i)),yoy=A.S.crude.map((_,i)=>PA.yoy(A.S.crude,i));
      const ab=A.ABM.map(r=>[r[1],A.periodAvg(r[3],2024,2024),A.periodAvg(r[3],2025,2025)]);
      return {w,ia:A.ia,X:A.X,S:A.S,perRig:A.perRig,declPct:A.declPct,repl:A.repl,dCrude:A.dCrude,dCrude12:A.dCrude12,sumNet12:A.sumNet12,resid:A.resid,cover:A.cover,dDuc:A.dDuc,
              roll,mom,yoy,prof,lr,ab,
              kpis:document.getElementById('kpis').innerText,vol:document.querySelector('#t-vol tbody').innerText,checks:window.__PA_CHECKS}}""")
    b.close()

def nz(a): return [np.nan if v is None else v for v in a]
ok("index of last actual month matches", dump["ia"] == ia)
s = df.set_index("p")
crude, rigs, wti = df["crude_oil_prod"], df["active_rigs"], df["wti"]
act = lambda x: x.where(df.index <= ia)

exp = {
    "perRig": act(crude * 1000 / rigs),
    "declPct": act(-df["existing_oil_change"] / (crude.shift(1) * 1000) * 100),
    "repl": act(df["newwell_oil_prod"] / df["existing_oil_change"].abs()),
    "dCrude": act(crude.diff() * 1000),
    "dCrude12": act((crude - crude.shift(12)) * 1000),
    "sumNet12": act(df["net_oil_change"].rolling(12).sum()),
    "cover": act(df["ducs"] / df["new_wells_completed"]),
    "dDuc": act(df["ducs"].diff()),
    "roll": act(crude.rolling(12).mean()),
    "mom": (crude / crude.shift(1) - 1) * 100,
    "yoy": (crude / crude.shift(12) - 1) * 100,
}
exp["resid"] = df["net_oil_change"] - exp["dCrude"]
exp["resid"] = exp["resid"].where(exp["dCrude"].notna())
for k, e in exp.items():
    ok(f"series {k}: {int(e.notna().sum())} values match pandas", close(nz(dump[k]), e.to_numpy(), 1e-9))
for k, col in {"crude": "crude_oil_prod", "rigs": "active_rigs", "wti": "wti", "ducs": "ducs", "nw": "newwell_oil_prod", "ex": "existing_oil_change", "net": "net_oil_change", "nwpr": "newwell_oil_per_rig"}.items():
    ok(f"source series {k} == csv", close(nz(dump["S"][k]), df[col].to_numpy(), 1e-9))

# window stats (default window 2018 → last actual)
i0 = int(df.index[df["period"].dt.year >= 2018][0]); w = dump["w"]
ok("window indices", w["i0"] == i0 and w["iA"] == ia, str(w))
yo = lambda x: (x / x.shift(12) - 1) * 100
Y = {"rigs": yo(rigs), "crude": yo(crude), "wti": yo(wti), "nw": yo(df["newwell_oil_prod"])}
def lagr(lead, follow, L):
    xs, ys = [], []
    for i in range(max(i0, 12 + L), ia + 1):
        a, b_ = lead.iloc[i - L], follow.iloc[i]
        if pd.notna(a) and pd.notna(b_): xs.append(a); ys.append(b_)
    return np.array(xs), np.array(ys)
for k, (le, fo) in {"rigs_crude": ("rigs", "crude"), "wti_rigs": ("wti", "rigs"), "rigs_nw": ("rigs", "nw")}.items():
    rs = []
    for L in range(13):
        xs, ys = lagr(Y[le], Y[fo], L)
        rs.append(float(np.corrcoef(xs, ys)[0, 1]) if len(xs) >= 24 else np.nan)
    pr = [np.nan if p["r"] is None else p["r"] for p in dump["prof"][k]]
    ok(f"lag profile {k}: 13 correlations match numpy", close(pr, rs, 1e-9))
    bl = int(np.nanargmax(rs)); xs, ys = lagr(Y[le], Y[fo], bl)
    slope, inter = np.polyfit(xs, ys, 1)
    g = dump["lr"][k]
    ok(f"best lag {k} = {bl} and regression slope/intercept match", g["lag"] == bl and abs(g["reg"]["slope"] - slope) < 1e-9 and abs(g["reg"]["intercept"] - inter) < 1e-9)

# KPI cards (DOM text) vs pandas
txt = dump["kpis"].replace("\n", " ")
sl = slice(i0, ia + 1)
avg_c = crude[sl].mean()
iS = int(crude[sl].first_valid_index()); months = ia - iS
cagr = ((crude[ia] / crude[iS]) ** (12 / months) - 1) * 100
inc = (crude[ia] - crude[iS]) * 1000
def has(label, val): ok(f"KPI {label} = {val}", val in txt, f"not in KPI text")
has("avg crude", f"{avg_c:.2f}"); has("CAGR", f"{cagr:.1f}"); has("incremental", f"+{inc:,.0f}")
has("avg rigs", f"{rigs[sl].mean():.0f}"); has("avg output/rig", f"{act(crude*1000/rigs)[sl].mean():.1f}")
has("avg decline", f"{exp['declPct'][sl].mean():.1f}"); has("avg cover", f"{exp['cover'][sl].mean():.1f}")
mavg = (wti[sl] - 67).mean(); has("avg margin", f"+{mavg:.0f}" if mavg >= 0 else f"−{abs(mavg):.0f}")
ab_pct = ((wti[sl] > 67).sum() / wti[sl].notna().sum()) * 100; has("months above breakeven", f"{ab_pct:.0f}% of months positive")

# cumulative volume table
days = df["period"].apply(lambda d: calendar.monthrange(d.year, d.month)[1])
vol_page = {int(m.group(1)): m.group(2) for m in re.finditer(r"^(\d{4})(?: PARTIAL)?\t\d+\t[\d.,]+\t([\d,]+)\t", dump["vol"], re.M)}
for y in range(2018, 2026):
    m = (df["period"].dt.year == y) & (df.index <= ia)
    v = (crude[m] * days[m]).sum()
    ok(f"cumulative crude volume {y}: {v:,.0f} M bbl", vol_page.get(y) == f"{v:,.0f}", str(vol_page.get(y)))

# period A/B averages
for key, a24, a25 in dump["ab"]:
    col = {"crude_oil_prod": crude, "active_rigs": rigs, "perrig": act(crude * 1000 / rigs), "newwell_oil_prod": df["newwell_oil_prod"], "decline": exp["declPct"],
           "ducs": df["ducs"], "cover": exp["cover"], "wti": wti}[key]
    for yr, got in ((2024, a24), (2025, a25)):
        m = (df["period"].dt.year == yr) & (df.index <= ia)
        ok(f"period avg {key} {yr}", abs(col[m].mean() - got) < 1e-9)

# live checks reported by the page
st = {c[1]: c[0] for c in dump["checks"]}
ok("page identity checks all pass", all(v in ("pass", "info") for v in st.values()), str(st))
dd = (df["ducs"].diff() - (df["new_wells_drilled"] - df["new_wells_completed"])).abs()[1:ia + 1].max()
ok(f"max |Δducs − (drilled − completed)| = {dd:g} ≤ 1", dd <= 1)

print(f"\n{checks - len(fails)}/{checks} checks passed")
if fails:
    print("FAILED:", *fails, sep="\n  "); sys.exit(1)
