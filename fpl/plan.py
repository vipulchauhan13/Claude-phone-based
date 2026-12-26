"""Project, optimise, and simulate against real managers.
usage: plan.py DATA_DIR [overrides.json] [--budget 1000] [--first 18] [--weeks 4]"""
import argparse, glob, json, math
from collections import defaultdict
import numpy as np
from model import load, Model, GOAL, CS
from solver import solve

ap = argparse.ArgumentParser(); ap.add_argument("data"); ap.add_argument("overrides", nargs="?")
ap.add_argument("--budget", type=int, default=1000); ap.add_argument("--first", type=int, default=18)
ap.add_argument("--weeks", type=int, default=4); ap.add_argument("--sims", type=int, default=4000)
ap.add_argument("--out"); A = ap.parse_args()
boot, fixtures, P, rows = load(A.data)
O = json.load(open(A.overrides)) if A.overrides else {}
S = O.get("start", {})          # {"player id": {"18": .7, ...}} from the scouts
ODDS = O.get("odds", {})        # {"HOM-AWA": [home, draw, away]} decimal bookmaker prices
MARKET = .65                    # weight on the market versus our own team ratings
gws = list(range(A.first, A.first + A.weeks)); M = Model(P, rows, A.first); T = {t["id"]: t["short_name"] for t in boot["teams"]}
base = M.lam
FX = defaultdict(list)
for f in fixtures:
    if f["event"] in gws: FX[f["event"]].append(f)
def market(h, a, odds):
    """Keep our total goals, move the split until the Poisson home-minus-away edge matches the odds."""
    inv = [1 / o for o in odds]; edge = (inv[0] - inv[2]) / sum(inv); total = base(h, a, True) + base(a, h, False); lo, hi = .02, .98
    pmf = lambda l: np.array([math.exp(-l) * l ** k / math.factorial(k) for k in range(12)])
    for _ in range(40):
        q = (lo + hi) / 2; J = np.outer(pmf(total * q), pmf(total * (1 - q)))
        if np.tril(J, -1).sum() - np.triu(J, 1).sum() < edge: lo = q
        else: hi = q
    return total * q, total * (1 - q)
TID = {v: k for k, v in T.items()}; W = {tuple(TID[x] for x in k.split("-")): market(*(TID[x] for x in k.split("-")), v) for k, v in ODDS.items()}
def lam(team, opp, home):
    k = (team, opp) if home else (opp, team); v = base(team, opp, home)
    return (1 - MARKET) * v + MARKET * W[k][0 if home else 1] if k in W else v


def start(i, g):
    s = M.R[i]["pst"]; o = S.get(str(i), {})
    if str(g) in o: return o[str(g)]
    p = P[i]
    if p["status"] in "uns" and p["chance"] in (0, None): return 0 if p["status"] in "un" or g == A.first else s
    if p["status"] == "i" and not p["chance"]: return 0
    return s * (p["chance"] if p["chance"] is not None else 100) / 100 if g <= A.first + 1 else s


EP = {i: {g: 0.0 for g in gws} for i in P}
M.lam = lam
for g in gws:
    for f in FX[g]:
        for i, p in P.items():
            if p["team"] in (f["team_h"], f["team_a"]):
                h = p["team"] == f["team_h"]; EP[i][g] += M.ep(i, f["team_a"] if h else f["team_h"], h, start(i, g))
tot = {i: sum(e.values()) for i, e in EP.items()}
pool = set()
for pos in (1, 2, 3, 4):
    c = [i for i in P if P[i]["pos"] == pos]
    pool |= set(sorted(c, key=lambda i: -tot[i])[:45]) | set(sorted(c, key=lambda i: -tot[i] / P[i]["price"])[:25])
cand = {i: EP[i] for i in pool}


def simulate(g, n, seed=1):
    """Correlated points for every player: team-mates share goals and clean sheets."""
    r = np.random.default_rng(seed + g); pts, played = {i: np.zeros(n) for i in P}, {i: np.zeros(n, bool) for i in P}
    for f in FX[g]:
        G = {t: r.poisson(M.lam(t, o, t == f["team_h"]), n) for t, o in ((f["team_h"], f["team_a"]), (f["team_a"], f["team_h"]))}
        for i, p in P.items():
            if p["team"] not in G: continue
            h = p["team"] == f["team_h"]; o = f["team_a"] if h else f["team_h"]; q, R, pos = M.params(i, o, h, start(i, g)), M.R[i], p["pos"]
            st = r.random(n) < q["pst"]; sub = ~st & (r.random(n) < R["sub"])
            full = st & (r.random(n) < min(.97, max(.5, (q["mst"] - 35) / 48))); m = np.where(st, q["mst"], np.where(sub, 20, 0)) / 90
            sc = q["scale"] / q["lf"]
            go = r.binomial(G[p["team"]], np.clip(m * R["xg"] * M.g_cal * sc, 0, .9)); a = r.binomial(G[p["team"]], np.clip(m * R["xa"] * M.a_cal * sc, 0, .9))
            x = st.astype(float) + full + sub + GOAL[pos] * go + 3 * a + CS[pos] * (full & (G[o] == 0))
            if pos <= 2: x = x - (st * (r.binomial(G[o], np.clip(m, 0, 1)) // 2))
            if pos == 1: x = x + r.poisson(m * R["sv"]) // 3
            x = x + 2 * (r.random(n) < R["dchit"] * m) - (r.random(n) < R["yc"] * m)
            good = (go + a > 0) | ((pos <= 2) & full & (G[o] == 0)); b = np.where(good, 2.2, .35) * R["bonus"] * m
            x = x + 2 * (r.random(n) < np.clip(b / 2, 0, .95)); pts[i] += x; played[i] |= st | sub
    return pts, played


def score(order, cap, vice, pts, pl, chip=None):
    """order = 11 starters then bench. Applies auto-subs (keeper for keeper) and vice-captain."""
    if chip == "bb": tot_ = sum(pts[i] for i in order)
    else:
        xi, bn = order[:11], order[11:]; tot_ = sum(pts[i] for i in xi)
        gk = [i for i in xi if P[i]["pos"] == 1][0]; bg = [i for i in bn if P[i]["pos"] == 1][0]
        tot_ = tot_ + ~pl[gk] * pts[bg]; miss = sum((~pl[i]).astype(int) for i in xi if i != gk)
        for i in bn:
            if i != bg: use = pl[i] & (miss > 0); tot_ = tot_ + use * pts[i]; miss = miss - use
    return tot_ + (2 if chip == "tc" else 1) * np.where(pl[cap], pts[cap], pts[vice])


def lineup(r, g):
    xi = sorted(r["xi"][g], key=lambda i: (P[i]["pos"], -EP[i][g])); bn = sorted(set(r["squad"]) - set(xi), key=lambda i: (P[i]["pos"] != 1, -EP[i][g]))
    return xi, bn, r["cap"][g], max((i for i in xi if i != r["cap"][g] and P[i]["pos"] >= 3), key=lambda i: EP[i][g])


if __name__ == "__main__":
    print("home adv %.3f  goals/team %.2f" % (M.hadv, M.mu))
    print("attack :", " ".join(f"{T[t]} {M.att[t]:.2f}" for t in sorted(T, key=lambda t: -M.att[t])))
    print("concede:", " ".join(f"{T[t]} {M.dfn[t]:.2f}" for t in sorted(T, key=lambda t: M.dfn[t])))
    for pos in (1, 2, 3, 4):
        print("\n" + "GK DEF MID FWD".split()[pos - 1])
        for i in sorted((i for i in P if P[i]["pos"] == pos), key=lambda i: -tot[i])[:14]:
            print(f"  {i:4d} {P[i]['name']:18s} {T[P[i]['team']]} {P[i]['price']/10:5.1f} own {P[i]['own']:4.1f}% start {start(i, gws[0]):.2f} | " + " ".join(f"{EP[i][g]:4.1f}" for g in gws) + f" | {tot[i]:.1f} {P[i]['status']}")
    # First-half chips expire after GW19, so both must be spent before then; no chip is forced later.
    CHIPS = ({18: "bb", 19: "tc"}, {18: "tc", 19: "bb"}) if A.first == 18 else ({},)
    best = None
    lock, ban = O.get("lock", []), O.get("ban", [])
    for ch in CHIPS:
        r = solve(P, cand, gws, A.budget, chips=ch, lock=lock, ban=ban); print("\nchips", ch, "objective %.2f" % r["obj"], [P[i]["name"] for i in r["squad"]])
        if (best is None or r["obj"] > best[0]["obj"]): best = (r, ch)
    r, ch = best; print("\n=== CHOSEN", ch, "cost", sum(P[i]["price"] for i in r["squad"]) / 10)
    field = [json.load(open(f)) for f in glob.glob(A.data + "/mg/*.json")]
    field = [m for m in field if m["chip"] != "freehit" and len(m["picks"]) == 15 and any(c[2] for c in m["picks"])]
    cu, cf, rep, rng = 0, 0, [], np.random.default_rng(5)
    for g in gws:
        pts, pl = simulate(g, A.sims); xi, bn, c, v = lineup(r, g); us = score(xi + bn, c, v, pts, pl, ch.get(g))
        plain = score(xi + bn, c, v, pts, pl)
        for i in r["squad"]: assert abs(pts[i].mean() - EP[i][g]) < .6, f"simulation disagrees with projection: {P[i]['name']} {pts[i].mean():.2f} vs {EP[i][g]:.2f}"
        F = []
        for m in field:
            chip = rng.choice(["bb", "tc", None], p=[.15, .15, .7]) if g <= 19 else None
            F.append(score([k[0] for k in m["picks"]], next(k[0] for k in m["picks"] if k[2]), next(k[0] for k in m["picks"] if k[3]), pts, pl, chip))
        F = np.array(F); q99 = np.percentile(F, 99, axis=0); cu, cf = cu + us, cf + F
        print(f"\nGW{g} {ch.get(g, '')}: us {us.mean():.1f} (no chip {plain.mean():.1f}, sd {us.std():.0f}) | field mean {F.mean():.1f}, top-1% line {q99.mean():.1f} | P(top 1%) {(us > q99).mean():.1%} P(beat average) {(us > F.mean(0)).mean():.0%} mean pctile {(us > F).mean():.0%}")
        nm = lambda i: f"{P[i]['name']} ({T[P[i]['team']]} {EP[i][g]:.1f})"
        print("  XI:", ", ".join(map(nm, xi)), "\n  bench:", ", ".join(map(nm, bn)), "\n  C", P[c]["name"], "VC", P[v]["name"])
        rep.append(dict(gw=g, chip=ch.get(g), xi=xi, bench=bn, c=c, v=v, us=us.mean(), field=F.mean(), q99=q99.mean(), ptop=(us > q99).mean(), pct=(us > F).mean(), lo=np.percentile(us, 10), hi=np.percentile(us, 90)))
    q = np.percentile(cf, 99, axis=0)
    print(f"\nGW{gws[0]}-{gws[-1]} total, no transfers: us {np.mean(cu):.0f}, field {cf.mean():.0f}, top-1% line {q.mean():.0f}, P(top 1%) {(cu > q).mean():.1%}, mean pctile {(cu > cf).mean():.0%}")
    if A.out: json.dump(dict(weeks=rep, squad=r["squad"], cum=dict(us=cu.mean(), field=cf.mean(), q99=q.mean(), ptop=(cu > q).mean(), pct=(cu > cf).mean())), open(A.out, "w"), default=float)
