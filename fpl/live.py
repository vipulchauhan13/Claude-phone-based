"""Improved forecasts for the next gameweek, compared with an existing squad.
usage: live.py HIST_DIR DATA_DIR overrides.json GW [squad.json]"""
import sys, json
import learn
from solver import solve
H, D, OV, g = *sys.argv[1:4], int(sys.argv[4]); learn.LIVE = g
b = json.load(open(D + "/bootstrap-static.json")); O = json.load(open(OV)); S = O["start"]; data = learn.snapshots(H, D); s = learn.SEASONS[-1]
o = data[s]; o["S"] = {g: o["S"][g]}; EP0 = learn.forecast(o, learn.fit(data, learn.SEASONS[1:5]), 4)[g]
T = {t["id"]: t["short_name"] for t in b["teams"]}; P, EP = {}, {}
for p in b["elements"]:
    if p["code"] not in EP0: continue
    i = p["id"]; P[i] = dict(name=p["web_name"], pos=p["element_type"], team=p["team"], price=p["now_cost"], t=T[p["team"]]); e = {}
    for k, v in EP0[p["code"]].items():
        c = p["chance_of_playing_next_round"]; f = 1 if c is None or k > g + 1 else c / 100
        if str(i) in S and str(k) in S[str(i)]: f = min(1, S[str(i)][str(k)] / .92)      # scouts can only lower a forecast
        e[k] = float(v * f)
    EP[i] = e
wk = list(range(g, g + 4)); tot = lambda i: sum(EP[i].values()); pool = set()
for pos in (1, 2, 3, 4):
    c = [i for i in P if P[i]["pos"] == pos]; pool |= set(sorted(c, key=lambda i: -tot(i))[:35]) | set(sorted(c, key=lambda i: -tot(i) / P[i]["price"])[:15])
mine = json.load(open(sys.argv[5]))["squad"] if len(sys.argv) > 5 else []
for pos in (1, 2, 3, 4): print("GK DEF MID FWD".split()[pos - 1], " | ".join(f"{'*' if i in mine else ''}{P[i]['name']} {P[i]['t']} {P[i]['price']/10} " + "/".join(f"{EP[i][k]:.1f}" for k in wk) for i in sorted((i for i in P if P[i]["pos"] == pos), key=lambda i: -tot(i))[:13]))
def go(lab, **kw):
    c = {i: EP[i] for i in pool | set(mine)}; R = [(solve(P, c, wk, 1000, decay=.8, chips=ch, **kw), ch) for ch in ({g: "tc", g + 1: "bb"}, {g: "bb", g + 1: "tc"})]; r, ch = max(R, key=lambda x: x[0]["obj"])
    print(f"\n== {lab}: objective {r['obj']:.1f} (other chip order {min(x[0]['obj'] for x in R):.1f})", ch, "cost", sum(P[i]["price"] for i in r["squad"]) / 10)
    for k in wk: print(" GW", k, "C", P[r["cap"][k]]["name"], "XI", [P[i]["name"] for i in r["xi"][k]], "bench", [P[i]["name"] for i in r["squad"] if i not in r["xi"][k]])
    return r
if mine: go("current squad", lock=mine)
r = go("best squad"); print("\nIN ", [P[i]["name"] for i in r["squad"] if i not in mine], "\nOUT", [P[i]["name"] for i in mine if i not in r["squad"]])
hl = next(i for i in P if P[i]["name"] == "Haaland"); go("with Haaland", lock=[hl]); go("without Haaland", ban=[hl])
